from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS data_freshness (
          symbol     TEXT NOT NULL,
          source     TEXT NOT NULL,
          region     TEXT NOT NULL DEFAULT 'us',
          last_refreshed {ts_type},
          next_due   {ts_type},
          created_at {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (symbol, source, region)
        )
    """))

    if not is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_data_freshness_next_due "
            "ON data_freshness(source, next_due)"
        ))
