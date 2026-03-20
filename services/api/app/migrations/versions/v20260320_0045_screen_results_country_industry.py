"""Add country and industry columns to screen_results for geography/theme exposure."""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE screen_results ADD COLUMN country TEXT")
    _safe(conn, "ALTER TABLE screen_results ADD COLUMN industry TEXT")
