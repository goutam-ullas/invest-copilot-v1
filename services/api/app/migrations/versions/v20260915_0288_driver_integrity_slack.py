"""Track Slack delivery for owner-only integrity messages."""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    ts_type = "TEXT" if conn.engine.dialect.name == "sqlite" else "TIMESTAMPTZ"
    _safe(conn, f"ALTER TABLE driver_integrity_messages ADD COLUMN notified_slack_at {ts_type}")
