# app/migrations/versions/v20260616_0183_market_price_ohlc.py
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE market_price_daily ADD COLUMN open REAL")
    _safe(conn, "ALTER TABLE market_price_daily ADD COLUMN high REAL")
    _safe(conn, "ALTER TABLE market_price_daily ADD COLUMN low REAL")
