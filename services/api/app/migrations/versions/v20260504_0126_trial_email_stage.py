# app/migrations/versions/v20260504_0126_trial_email_stage.py
"""Track which trial-warning stage was last sent (7d / 3d / 1d / expired)
so the 7/3/1/0 cadence is idempotent — each stage fires at most once."""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE user_subscriptions ADD COLUMN trial_email_last_stage TEXT")
    _safe(conn, "ALTER TABLE app_users ADD COLUMN onboarding_reminder_sent_at TEXT")
