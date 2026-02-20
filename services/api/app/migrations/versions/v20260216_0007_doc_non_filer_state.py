from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS doc_non_filer_state (
              symbol TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              reason TEXT NULL,
              source TEXT NULL,
              confidence INTEGER NOT NULL DEFAULT 80,
              first_seen_at {ts_type} NOT NULL DEFAULT {now_expr},
              last_seen_at {ts_type} NOT NULL DEFAULT {now_expr},
              expires_at {ts_type} NULL,
              metadata_json TEXT NULL,
              updated_at {ts_type} NOT NULL DEFAULT {now_expr},
              PRIMARY KEY (symbol, region)
            )
            """
        )
    )

    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_doc_non_filer_region_expires
            ON doc_non_filer_state (region, expires_at)
            """
        )
    )

