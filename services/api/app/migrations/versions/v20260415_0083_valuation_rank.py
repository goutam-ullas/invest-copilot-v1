from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    """Add valuation_rank column to analyst_research and analyst_rankings."""
    _safe(conn, "ALTER TABLE analyst_research ADD COLUMN valuation_rank INTEGER")
    _safe(conn, "ALTER TABLE analyst_rankings ADD COLUMN valuation_rank INTEGER")
