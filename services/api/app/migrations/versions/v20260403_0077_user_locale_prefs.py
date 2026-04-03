from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE app_users ADD COLUMN country_code TEXT DEFAULT 'US'")
    _safe(conn, "ALTER TABLE app_users ADD COLUMN display_currency TEXT DEFAULT 'USD'")
    _safe(conn, "ALTER TABLE app_users ADD COLUMN locale TEXT DEFAULT 'en-US'")
