# app/migrations/versions/v20260504_0127_email_optout.py
"""Add email_optout flag to app_users for CAN-SPAM unsubscribe handling.

Pre-beta legal review B2 — every transactional email now carries a
List-Unsubscribe header + visible link; flipping this column blocks
all future non-essential sends to that user.
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    default = "0" if is_sqlite else "FALSE"
    _safe(conn, f"ALTER TABLE app_users ADD COLUMN email_optout {bool_type} NOT NULL DEFAULT {default}")
    _safe(conn, f"ALTER TABLE app_users ADD COLUMN email_optout_at {ts_type}")
