"""Give saved transition decisions an explicit lifecycle.

`transition_ips` already holds the durable, versioned user-authored record.
These columns make its state queryable without moving the same decision into a
second table: recorded decisions can stay quiet, be reopened, and eventually
be resolved while every earlier version remains intact.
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
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    _safe(conn, "ALTER TABLE transition_ips ADD COLUMN status TEXT NOT NULL DEFAULT 'recorded'")
    _safe(conn, f"ALTER TABLE transition_ips ADD COLUMN revisited_at {ts_type}")
    _safe(conn, "ALTER TABLE transition_ips ADD COLUMN resolved_outcome TEXT")
    _safe(conn, f"ALTER TABLE transition_ips ADD COLUMN resolved_at {ts_type}")
    _safe(conn, "ALTER TABLE transition_ips ADD COLUMN resolution_note TEXT")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_transition_ips_user_status ON transition_ips(user_id, status)")
