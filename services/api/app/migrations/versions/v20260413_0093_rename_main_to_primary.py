"""Rename default account_id from 'MAIN' to 'primary' across all tables."""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, "UPDATE portfolio_positions SET account_id = 'primary' WHERE account_id = 'MAIN'")
    _safe(conn, "UPDATE portfolio_lots SET account_id = 'primary' WHERE account_id = 'MAIN'")
    _safe(conn, "UPDATE client_portfolio_metadata SET account_id = 'primary' WHERE account_id = 'MAIN'")
    _safe(conn, "UPDATE broker_connections SET account_id = 'primary' WHERE account_id = 'MAIN'")
    _safe(conn, "UPDATE portfolio_factor_exposure SET account_id = 'primary' WHERE account_id = 'MAIN'")
    _safe(conn, "UPDATE performance_attribution SET account_id = 'primary' WHERE account_id = 'MAIN'")
