"""Add international holdings support columns and fx_rates table."""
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
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    # --- Add columns to portfolio_positions ---
    # exchange_suffix: e.g. ".L", ".T", NULL for US
    _safe(conn, "ALTER TABLE portfolio_positions ADD COLUMN exchange_suffix TEXT")
    # region: "us", "uk", "eu", "jp", "hk", "sg"
    _safe(conn, "ALTER TABLE portfolio_positions ADD COLUMN region TEXT DEFAULT 'us'")
    # local_currency: native currency of the exchange (e.g. "GBP")
    _safe(conn, "ALTER TABLE portfolio_positions ADD COLUMN local_currency TEXT DEFAULT 'USD'")

    # --- fx_rates table for caching forex rates ---
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fx_rates (
            pair        TEXT PRIMARY KEY,
            rate        REAL NOT NULL,
            fetched_at  {ts_type} NOT NULL DEFAULT {now_expr}
        )
    """))

    # Index for quick lookup of international positions
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_portfolio_positions_region "
        "ON portfolio_positions(region)"
    )
