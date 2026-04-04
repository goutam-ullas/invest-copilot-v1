# app/migrations/versions/v20260405_0083_trial_email_tracking.py
"""Add trial_email_sent_at to user_subscriptions for idempotent trial expiry emails."""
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

    _safe(conn, f"ALTER TABLE user_subscriptions ADD COLUMN trial_email_sent_at {ts_type}")
