"""Add state and income_bracket columns to tax_config for auto-fill."""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE tax_config ADD COLUMN state TEXT")
    _safe(conn, "ALTER TABLE tax_config ADD COLUMN income_bracket TEXT DEFAULT 'medium'")
