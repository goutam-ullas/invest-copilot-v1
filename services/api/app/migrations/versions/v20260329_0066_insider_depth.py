# app/migrations/versions/v20260329_0066_insider_depth.py
"""Add cluster buy detection, trade size context, and short interest to insider_signals."""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"

    # Cluster buy: 3+ insiders buying within 14 days
    _safe(conn, f"ALTER TABLE insider_signals ADD COLUMN cluster_buy_flag {bool_type}")
    _safe(conn, "ALTER TABLE insider_signals ADD COLUMN cluster_buy_count INTEGER")
    _safe(conn, "ALTER TABLE insider_signals ADD COLUMN cluster_buy_window_days INTEGER")

    # Trade size context
    _safe(conn, "ALTER TABLE insider_signals ADD COLUMN avg_buy_value_usd REAL")
    _safe(conn, "ALTER TABLE insider_signals ADD COLUMN max_buy_value_usd REAL")
    _safe(conn, "ALTER TABLE insider_signals ADD COLUMN buy_sell_ratio REAL")

    # Short interest (from Finnhub/market_data)
    _safe(conn, "ALTER TABLE insider_signals ADD COLUMN short_interest_pct REAL")
    _safe(conn, "ALTER TABLE insider_signals ADD COLUMN short_interest_trend TEXT")
