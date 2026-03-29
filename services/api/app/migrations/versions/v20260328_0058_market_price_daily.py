# app/migrations/versions/v20260328_0058_market_price_daily.py
"""
Migration 0058: Ensure market_price_daily table exists.

Previously created lazily in market_data.py _ensure_price_store().
This migration makes it deterministic so downstream engines
(risk_analytics, portfolio_metrics, stress_test) can rely on it.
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
        CREATE TABLE IF NOT EXISTS market_price_daily (
          symbol     TEXT NOT NULL,
          region     TEXT NOT NULL DEFAULT 'us',
          ts         {ts_type} NOT NULL,
          close      REAL NOT NULL,
          volume     REAL,
          source     TEXT,
          created_at {ts_type} DEFAULT {now_expr},
          updated_at {ts_type} DEFAULT {now_expr}
        )
    """)

    if is_sqlite:
        _safe(conn, """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_market_price_daily
            ON market_price_daily(symbol, region, ts)
        """)
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS idx_mpd_sym_region_ts
            ON market_price_daily(symbol, region, ts)
        """)
    else:
        _safe(conn, """
            DO $$ BEGIN
                ALTER TABLE market_price_daily
                ADD CONSTRAINT pk_market_price_daily PRIMARY KEY (symbol, region, ts);
            EXCEPTION WHEN others THEN NULL;
            END $$
        """)
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS idx_mpd_sym_region_ts
            ON market_price_daily(symbol, region, ts DESC)
        """)
