"""Add account_type column to client_portfolio_metadata for 401k/IRA/Roth support."""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    # Add account_type column (defaults to 'taxable' for brokerage accounts)
    _safe(conn, "ALTER TABLE client_portfolio_metadata ADD COLUMN account_type TEXT DEFAULT 'taxable'")

    # Backfill: ensure every user with positions has a metadata row for their MAIN account
    is_sqlite = conn.engine.dialect.name == "sqlite"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    if is_sqlite:
        _safe(conn, f"""
            INSERT OR IGNORE INTO client_portfolio_metadata (user_id, account_id, account_type, created_at, updated_at)
            SELECT DISTINCT user_id, 'MAIN', 'taxable', {now_expr}, {now_expr}
            FROM portfolio_positions
            WHERE user_id IS NOT NULL
        """)
    else:
        _safe(conn, f"""
            INSERT INTO client_portfolio_metadata (user_id, account_id, account_type, created_at, updated_at)
            SELECT DISTINCT user_id, 'MAIN', 'taxable', {now_expr}, {now_expr}
            FROM portfolio_positions
            WHERE user_id IS NOT NULL
            ON CONFLICT (user_id, account_id) DO NOTHING
        """)
