from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS doc_ingestion_state (
              symbol TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              last_submission_accession TEXT NULL,
              last_submission_filed_at {ts_type} NULL,
              last_facts_filed_at {ts_type} NULL,
              last_facts_404_at {ts_type} NULL,
              last_probe_at {ts_type} NULL,
              last_ingest_at {ts_type} NULL,
              updated_at {ts_type} NOT NULL DEFAULT {now_expr},
              PRIMARY KEY (symbol, region)
            )
            """
        )
    )

    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_doc_ingestion_state_region_updated
            ON doc_ingestion_state (region, updated_at DESC)
            """
        )
    )

