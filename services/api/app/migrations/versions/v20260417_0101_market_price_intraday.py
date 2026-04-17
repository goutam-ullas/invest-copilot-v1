# app/migrations/versions/v20260417_0101_market_price_intraday.py
"""
Migration 0101: Create market_price_intraday table.

Powers the 15-min intraday price polling job (job_intraday_price_poll)
and feeds event_monitor.check_price_moves so big intraday moves (NFLX
-10%, flash crash, etc.) surface within ~15 min instead of ~9 hours.

Append-only: each poll inserts a new row. Retention handled by
job_market_price_intraday_cleanup (7-day default).
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS market_price_intraday (
          symbol     TEXT NOT NULL,
          region     TEXT NOT NULL DEFAULT 'us',
          ts         {ts_type} NOT NULL,
          price      REAL NOT NULL,
          volume     REAL,
          source     TEXT DEFAULT 'polygon',
          created_at {ts_type} DEFAULT {now_expr}
        )
    """)

    if is_sqlite:
        _safe(conn, """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_market_price_intraday
            ON market_price_intraday(symbol, region, ts)
        """)
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS idx_mpi_sym_region_ts
            ON market_price_intraday(symbol, region, ts)
        """)
    else:
        _safe(conn, """
            DO $$ BEGIN
                ALTER TABLE market_price_intraday
                ADD CONSTRAINT pk_market_price_intraday PRIMARY KEY (symbol, region, ts);
            EXCEPTION WHEN others THEN NULL;
            END $$
        """)
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS idx_mpi_sym_region_ts
            ON market_price_intraday(symbol, region, ts DESC)
        """)
