"""Fix user_id column type mismatch: some tables have uuid, most have text.

JOINs between portfolio_lots (text) and portfolio_positions (uuid) fail with:
  ProgrammingError: operator does not exist: uuid = text

Convert tables without FK constraints from uuid → text.
Tables WITH FK to app_users.id (uuid) are left as-is; queries use ::text casts.
"""
from __future__ import annotations

from sqlalchemy import text


# Tables where user_id is uuid AND has no FK constraint referencing app_users.id
_SAFE_TABLES = [
    "portfolio_positions",
    "portfolio_scores",
    "reallocation_summary",
]


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    if conn.engine.dialect.name == "sqlite":
        return

    for table in _SAFE_TABLES:
        _safe(conn, f"ALTER TABLE {table} ALTER COLUMN user_id TYPE TEXT USING user_id::text")
