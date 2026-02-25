# app/migrations/versions/v20260225_0023_portfolio_positions_source_col.py
"""
Migration 0023: Add missing columns to portfolio_positions.

portfolio_positions was created before the migration system, so
CREATE TABLE IF NOT EXISTS in 0020 silently skipped it.  Add any
columns that 0020 declared but the live table may lack.
"""
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text("SAVEPOINT _sp"))
        conn.execute(text(sql))
        conn.execute(text("RELEASE SAVEPOINT _sp"))
    except Exception:
        try:
            conn.execute(text("ROLLBACK TO SAVEPOINT _sp"))
        except Exception:
            pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE portfolio_positions ADD COLUMN IF NOT EXISTS source TEXT")
    _safe(conn, "ALTER TABLE portfolio_positions ADD COLUMN IF NOT EXISTS user_id TEXT")
    _safe(conn, "ALTER TABLE portfolio_positions ADD COLUMN IF NOT EXISTS mkt_value DOUBLE PRECISION")
    _safe(conn, "ALTER TABLE portfolio_positions ADD COLUMN IF NOT EXISTS currency TEXT DEFAULT 'USD'")
