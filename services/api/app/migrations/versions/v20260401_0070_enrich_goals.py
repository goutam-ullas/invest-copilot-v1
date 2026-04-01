"""Add risk_tolerance, status, and notes to user_goals for goal-aware analysis."""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE user_goals ADD COLUMN risk_tolerance TEXT DEFAULT 'moderate'")
    _safe(conn, "ALTER TABLE user_goals ADD COLUMN status TEXT DEFAULT 'active'")
    _safe(conn, "ALTER TABLE user_goals ADD COLUMN notes TEXT")
