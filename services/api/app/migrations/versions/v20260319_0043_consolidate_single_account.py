# app/migrations/versions/v20260319_0043_consolidate_single_account.py
"""
Consolidate all portfolio data into a single 'MAIN' account per user.

Previously, CSV imports defaulted to IBKR_MAIN while frontend used MAIN,
causing duplicate positions. This migration merges everything into MAIN.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str, params: dict | None = None) -> None:
    try:
        with conn.begin_nested():
            if params:
                conn.execute(text(sql), params)
            else:
                conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"

    # -----------------------------------------------------------------------
    # 1. portfolio_positions: merge non-MAIN rows into MAIN
    # -----------------------------------------------------------------------
    # For rows where MAIN already has the symbol, update MAIN if the other
    # account has better data (non-zero avg_cost and the MAIN row has 0).
    # Then delete the non-MAIN rows.

    if is_sqlite:
        # SQLite: UPDATE ... FROM not supported, use subquery approach
        # Update MAIN rows with better avg_cost from non-MAIN rows
        _safe(conn, """
            UPDATE portfolio_positions
            SET avg_cost = (
                SELECT pp2.avg_cost FROM portfolio_positions pp2
                WHERE pp2.user_id = portfolio_positions.user_id
                  AND pp2.symbol = portfolio_positions.symbol
                  AND pp2.account_id <> 'MAIN'
                  AND COALESCE(pp2.avg_cost, 0) > 0
                LIMIT 1
            ),
            qty = CASE
                WHEN COALESCE(portfolio_positions.qty, 0) = 0
                THEN (
                    SELECT pp2.qty FROM portfolio_positions pp2
                    WHERE pp2.user_id = portfolio_positions.user_id
                      AND pp2.symbol = portfolio_positions.symbol
                      AND pp2.account_id <> 'MAIN'
                    LIMIT 1
                )
                ELSE portfolio_positions.qty
            END
            WHERE account_id = 'MAIN'
              AND COALESCE(avg_cost, 0) <= 0
              AND EXISTS (
                SELECT 1 FROM portfolio_positions pp2
                WHERE pp2.user_id = portfolio_positions.user_id
                  AND pp2.symbol = portfolio_positions.symbol
                  AND pp2.account_id <> 'MAIN'
                  AND COALESCE(pp2.avg_cost, 0) > 0
              )
        """)

        # Insert non-MAIN rows that don't exist in MAIN yet (change their account_id to MAIN)
        _safe(conn, """
            INSERT OR IGNORE INTO portfolio_positions
                (account_id, symbol, user_id, qty, avg_cost, mkt_price, mkt_value, currency, updated_at, source)
            SELECT
                'MAIN', symbol, user_id, qty, avg_cost, mkt_price, mkt_value, currency, updated_at, source
            FROM portfolio_positions
            WHERE account_id <> 'MAIN'
              AND COALESCE(qty, 0) <> 0
        """)
    else:
        # PostgreSQL: use UPDATE ... FROM for rows that overlap
        _safe(conn, """
            UPDATE portfolio_positions AS main
            SET avg_cost = other.avg_cost,
                qty = CASE WHEN COALESCE(main.qty, 0) = 0 THEN other.qty ELSE main.qty END
            FROM portfolio_positions AS other
            WHERE main.account_id = 'MAIN'
              AND other.account_id <> 'MAIN'
              AND main.user_id = other.user_id
              AND main.symbol = other.symbol
              AND COALESCE(main.avg_cost, 0) <= 0
              AND COALESCE(other.avg_cost, 0) > 0
        """)

        # Insert non-MAIN rows that don't exist in MAIN
        _safe(conn, """
            INSERT INTO portfolio_positions
                (account_id, symbol, user_id, qty, avg_cost, mkt_price, mkt_value, currency, updated_at, source)
            SELECT
                'MAIN', symbol, user_id, qty, avg_cost, mkt_price, mkt_value, currency, updated_at, source
            FROM portfolio_positions
            WHERE account_id <> 'MAIN'
              AND COALESCE(qty, 0) <> 0
              AND NOT EXISTS (
                SELECT 1 FROM portfolio_positions p2
                WHERE p2.account_id = 'MAIN'
                  AND p2.user_id = portfolio_positions.user_id
                  AND p2.symbol = portfolio_positions.symbol
              )
        """)

    # Delete all non-MAIN positions (now merged)
    _safe(conn, "DELETE FROM portfolio_positions WHERE account_id <> 'MAIN'")

    # -----------------------------------------------------------------------
    # 2. portfolio_lots: update account_id to MAIN
    # -----------------------------------------------------------------------
    _safe(conn, "UPDATE portfolio_lots SET account_id = 'MAIN' WHERE account_id <> 'MAIN'")

    # -----------------------------------------------------------------------
    # 3. portfolio_factor_exposure: update account_id to MAIN
    # -----------------------------------------------------------------------
    _safe(conn, "UPDATE portfolio_factor_exposure SET account_id = 'MAIN' WHERE account_id <> 'MAIN'")

    # -----------------------------------------------------------------------
    # 4. performance_attribution: update account_id to MAIN
    # -----------------------------------------------------------------------
    _safe(conn, "UPDATE performance_attribution SET account_id = 'MAIN' WHERE account_id <> 'MAIN'")

    # -----------------------------------------------------------------------
    # 5. broker_connections: update account_id to MAIN
    # -----------------------------------------------------------------------
    _safe(conn, "UPDATE broker_connections SET account_id = 'MAIN' WHERE account_id <> 'MAIN'")
