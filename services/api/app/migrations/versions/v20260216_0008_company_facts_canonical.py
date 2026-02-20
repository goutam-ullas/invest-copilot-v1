from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS company_facts_canonical (
              canonical_hash TEXT PRIMARY KEY,
              symbol TEXT NOT NULL,
              target_run_ts {ts_type} NOT NULL,
              concept TEXT NOT NULL,
              label TEXT NULL,
              unit TEXT NOT NULL,
              value DOUBLE PRECISION NULL,
              period_end {ts_type} NULL,
              fy INTEGER NULL,
              fp TEXT NULL,
              form TEXT NULL,
              filed {ts_type} NULL,
              accn TEXT NULL,
              frame TEXT NULL,
              source TEXT NULL,
              source_url TEXT NULL,
              ingest_version TEXT NULL,
              metadata_json TEXT NULL,
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )

    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_company_facts_canonical_symbol_run_concept_period
            ON company_facts_canonical (symbol, target_run_ts, concept, period_end DESC, filed DESC)
            """
        )
    )

