"""Immutable raw source response payloads and exact-batch manifests."""

from __future__ import annotations

from sqlalchemy import text


def dialect_types(dialect_name: str) -> dict[str, str]:
    return {
        "timestamp": "TEXT" if dialect_name == "sqlite" else "TIMESTAMPTZ",
        "json": "TEXT" if dialect_name == "sqlite" else "JSONB",
        "bytes": "BLOB" if dialect_name == "sqlite" else "BYTEA",
        "boolean": "INTEGER" if dialect_name == "sqlite" else "BOOLEAN",
        "false": "0" if dialect_name == "sqlite" else "FALSE",
        "now": "CURRENT_TIMESTAMP" if dialect_name == "sqlite" else "now()",
    }


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    types = dialect_types(conn.engine.dialect.name)
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fund_raw_source_archive_manifests (
          manifest_hash            TEXT PRIMARY KEY,
          retrieval_batch_id       TEXT NOT NULL,
          research_profile_id      TEXT NOT NULL,
          payload_count            INTEGER NOT NULL,
          total_content_length     BIGINT NOT NULL,
          manifest_json            {types['json']} NOT NULL,
          historical_pit_authority {types['boolean']} NOT NULL DEFAULT {types['false']},
          status                   TEXT NOT NULL,
          created_at               {types['timestamp']} NOT NULL DEFAULT {types['now']},
          UNIQUE (research_profile_id, retrieval_batch_id),
          CHECK (length(manifest_hash) = 64),
          CHECK (payload_count > 0),
          CHECK (total_content_length >= 0),
          CHECK (historical_pit_authority = {types['false']}),
          CHECK (status = 'sealed_raw_source_batch_zero_authority')
        )
    """))
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fund_raw_source_archive_payloads (
          archive_entry_hash   TEXT PRIMARY KEY,
          manifest_hash        TEXT NOT NULL,
          retrieval_batch_id   TEXT NOT NULL,
          research_profile_id  TEXT NOT NULL,
          logical_payload_name TEXT NOT NULL,
          source_id            TEXT NOT NULL,
          canonical_url        TEXT NOT NULL,
          retrieved_at         {types['timestamp']} NOT NULL,
          content_type         TEXT NOT NULL,
          content_length       BIGINT NOT NULL,
          payload_sha256       TEXT NOT NULL,
          response_bytes       {types['bytes']} NOT NULL,
          FOREIGN KEY (manifest_hash)
            REFERENCES fund_raw_source_archive_manifests(manifest_hash),
          UNIQUE (manifest_hash, logical_payload_name),
          UNIQUE (research_profile_id, retrieval_batch_id, logical_payload_name),
          CHECK (length(archive_entry_hash) = 64),
          CHECK (length(payload_sha256) = 64),
          CHECK (content_length >= 0)
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_fund_raw_source_archive_batch "
        "ON fund_raw_source_archive_payloads(research_profile_id,retrieval_batch_id)"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_fund_raw_source_archive_source "
        "ON fund_raw_source_archive_payloads(source_id,retrieved_at)"
    ))

    tables = (
        "fund_raw_source_archive_manifests",
        "fund_raw_source_archive_payloads",
    )
    if is_sqlite:
        for table_name in tables:
            for operation in ("UPDATE", "DELETE"):
                conn.execute(text(f"""
                    CREATE TRIGGER IF NOT EXISTS trg_{table_name}_no_{operation.lower()}
                    BEFORE {operation} ON {table_name}
                    BEGIN
                      SELECT RAISE(ABORT, 'sealed raw-source archive is immutable');
                    END
                """))
        conn.execute(text("""
            CREATE TRIGGER IF NOT EXISTS trg_fund_raw_source_archive_payloads_insert_guard
            BEFORE INSERT ON fund_raw_source_archive_payloads
            WHEN NOT EXISTS (
              SELECT 1 FROM fund_raw_source_archive_manifests
              WHERE manifest_hash = NEW.manifest_hash
                AND research_profile_id = NEW.research_profile_id
                AND retrieval_batch_id = NEW.retrieval_batch_id
            ) OR (
              SELECT count(*) FROM fund_raw_source_archive_payloads
              WHERE manifest_hash = NEW.manifest_hash
            ) >= (
              SELECT payload_count FROM fund_raw_source_archive_manifests
              WHERE manifest_hash = NEW.manifest_hash
            )
            BEGIN
              SELECT RAISE(ABORT, 'sealed raw-source archive rejects extra or orphan payloads');
            END
        """))
    else:
        conn.execute(text("""
            CREATE OR REPLACE FUNCTION reject_fund_raw_source_archive_mutation()
            RETURNS trigger AS $$
            BEGIN
              RAISE EXCEPTION 'sealed raw-source archive is immutable';
            END;
            $$ LANGUAGE plpgsql
        """))
        for table_name in tables:
            trigger_name = f"trg_{table_name}_immutable"
            conn.execute(text(f"DROP TRIGGER IF EXISTS {trigger_name} ON {table_name}"))
            conn.execute(text(f"""
                CREATE TRIGGER {trigger_name}
                BEFORE UPDATE OR DELETE ON {table_name}
                FOR EACH ROW EXECUTE FUNCTION reject_fund_raw_source_archive_mutation()
            """))
        conn.execute(text("""
            CREATE OR REPLACE FUNCTION guard_fund_raw_source_archive_payload_insert()
            RETURNS trigger AS $$
            DECLARE expected_count integer;
            DECLARE existing_count integer;
            BEGIN
              SELECT payload_count INTO expected_count
              FROM fund_raw_source_archive_manifests
              WHERE manifest_hash = NEW.manifest_hash
                AND research_profile_id = NEW.research_profile_id
                AND retrieval_batch_id = NEW.retrieval_batch_id
              FOR UPDATE;
              IF expected_count IS NULL THEN
                RAISE EXCEPTION 'sealed raw-source archive rejects orphan payloads';
              END IF;
              SELECT count(*) INTO existing_count
              FROM fund_raw_source_archive_payloads
              WHERE manifest_hash = NEW.manifest_hash;
              IF existing_count >= expected_count THEN
                RAISE EXCEPTION 'sealed raw-source archive rejects extra payloads';
              END IF;
              RETURN NEW;
            END;
            $$ LANGUAGE plpgsql
        """))
        conn.execute(text("""
            DROP TRIGGER IF EXISTS trg_fund_raw_source_archive_payloads_insert_guard
            ON fund_raw_source_archive_payloads
        """))
        conn.execute(text("""
            CREATE TRIGGER trg_fund_raw_source_archive_payloads_insert_guard
            BEFORE INSERT ON fund_raw_source_archive_payloads
            FOR EACH ROW EXECUTE FUNCTION guard_fund_raw_source_archive_payload_insert()
        """))


def downgrade(conn) -> None:
    return None
