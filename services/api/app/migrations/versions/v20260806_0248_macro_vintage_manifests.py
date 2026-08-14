"""Immutable manifests for normalized macro-vintage archive baselines."""

from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    timestamp = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    boolean = "INTEGER" if is_sqlite else "BOOLEAN"
    false_value = "0" if is_sqlite else "FALSE"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fund_macro_vintage_manifests (
          manifest_hash                  TEXT PRIMARY KEY,
          research_profile_id            TEXT NOT NULL,
          source_registry_hash           TEXT NOT NULL,
          source_id                      TEXT NOT NULL,
          series_ids_json                {json_type} NOT NULL,
          retrieval_batch_id             TEXT NOT NULL,
          as_of_timestamp                {timestamp} NOT NULL,
          coverage_json                  {json_type} NOT NULL,
          row_count                      INTEGER NOT NULL,
          dataset_hash                   TEXT NOT NULL,
          archive_class                  TEXT NOT NULL,
          raw_provider_payloads_retained {boolean} NOT NULL DEFAULT {false_value},
          manifest_json                  {json_type} NOT NULL,
          status                         TEXT NOT NULL,
          created_at                     {timestamp} NOT NULL DEFAULT {now_expr},
          CHECK (length(manifest_hash) = 64),
          CHECK (length(source_registry_hash) = 64),
          CHECK (length(dataset_hash) = 64),
          CHECK (row_count > 0),
          CHECK (archive_class = 'normalized_baseline'),
          CHECK (raw_provider_payloads_retained = {false_value}),
          CHECK (status = 'sealed')
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_fund_macro_vintage_manifest_batch "
        "ON fund_macro_vintage_manifests(research_profile_id, source_id, retrieval_batch_id)"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_fund_macro_vintage_manifest_scope "
        "ON fund_macro_vintage_manifests(research_profile_id, source_id, as_of_timestamp)"
    ))
    if is_sqlite:
        conn.execute(text("""
            CREATE TRIGGER IF NOT EXISTS trg_fund_macro_source_vintages_no_update
            BEFORE UPDATE ON fund_macro_source_vintages
            BEGIN
              SELECT RAISE(ABORT, 'macro-vintage source rows are append-only');
            END
        """))
        conn.execute(text("""
            CREATE TRIGGER IF NOT EXISTS trg_fund_macro_source_vintages_no_delete
            BEFORE DELETE ON fund_macro_source_vintages
            BEGIN
              SELECT RAISE(ABORT, 'macro-vintage source rows are append-only');
            END
        """))
        conn.execute(text("""
            CREATE TRIGGER IF NOT EXISTS trg_fund_macro_vintage_manifests_no_update
            BEFORE UPDATE ON fund_macro_vintage_manifests
            BEGIN
              SELECT RAISE(ABORT, 'sealed macro-vintage manifests are immutable');
            END
        """))
        conn.execute(text("""
            CREATE TRIGGER IF NOT EXISTS trg_fund_macro_vintage_manifests_no_delete
            BEFORE DELETE ON fund_macro_vintage_manifests
            BEGIN
              SELECT RAISE(ABORT, 'sealed macro-vintage manifests are immutable');
            END
        """))
    else:
        conn.execute(text("""
            CREATE OR REPLACE FUNCTION reject_fund_macro_source_vintage_mutation()
            RETURNS trigger AS $$
            BEGIN
              RAISE EXCEPTION 'macro-vintage source rows are append-only';
            END;
            $$ LANGUAGE plpgsql
        """))
        conn.execute(text("""
            DROP TRIGGER IF EXISTS trg_fund_macro_source_vintages_append_only
            ON fund_macro_source_vintages
        """))
        conn.execute(text("""
            CREATE TRIGGER trg_fund_macro_source_vintages_append_only
            BEFORE UPDATE OR DELETE ON fund_macro_source_vintages
            FOR EACH ROW EXECUTE FUNCTION reject_fund_macro_source_vintage_mutation()
        """))
        conn.execute(text("""
            CREATE OR REPLACE FUNCTION reject_fund_macro_vintage_manifest_mutation()
            RETURNS trigger AS $$
            BEGIN
              RAISE EXCEPTION 'sealed macro-vintage manifests are immutable';
            END;
            $$ LANGUAGE plpgsql
        """))
        conn.execute(text("""
            DROP TRIGGER IF EXISTS trg_fund_macro_vintage_manifests_immutable
            ON fund_macro_vintage_manifests
        """))
        conn.execute(text("""
            CREATE TRIGGER trg_fund_macro_vintage_manifests_immutable
            BEFORE UPDATE OR DELETE ON fund_macro_vintage_manifests
            FOR EACH ROW EXECUTE FUNCTION reject_fund_macro_vintage_manifest_mutation()
        """))


def downgrade(conn) -> None:
    return None
