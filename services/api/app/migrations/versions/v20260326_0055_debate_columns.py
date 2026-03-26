"""Add debate columns to analyst_rankings: probability_bull, primary_risk, key_disagreements."""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE analyst_rankings ADD COLUMN probability_bull REAL")
    _safe(conn, "ALTER TABLE analyst_rankings ADD COLUMN primary_risk TEXT")
    _safe(conn, "ALTER TABLE analyst_rankings ADD COLUMN key_disagreements TEXT")
