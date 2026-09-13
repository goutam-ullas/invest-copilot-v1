# app/migrations/versions/v20260913_0285_read_audit_critic.py
"""The read critic's findings, stored beside the day's audit for the version."""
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
    json_type = "TEXT" if is_sqlite else "JSONB"
    _safe(conn, f"ALTER TABLE driver_read_audits ADD COLUMN critic_json {json_type}")
    _safe(conn, f"ALTER TABLE driver_read_audits ADD COLUMN critic_at {ts_type}")
