# app/migrations/versions/v20260616_0184_fund_flow_signals.py
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fund_flow_signals (
          sector              TEXT NOT NULL,
          region              TEXT NOT NULL DEFAULT 'us',
          asof_date           TEXT NOT NULL,
          flow_score          REAL,
          flow_direction      TEXT,
          dollar_volume_5d    REAL,
          dollar_volume_20d   REAL,
          flow_acceleration   REAL,
          sector_rotation_rank INTEGER,
          created_at          {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (sector, asof_date)
        )
    """))
