"""Retire automated portfolio brief emails.

The delivery channel is disabled in code and removed from the scheduler. This
migration also clears persisted daily/weekly choices so the database reflects
the product behavior and a future sender cannot silently inherit old consent.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    conn.execute(text("UPDATE app_users SET notify_cadence = 'off'"))
    if conn.engine.dialect.name != "sqlite":
        conn.execute(text(
            "ALTER TABLE app_users ALTER COLUMN notify_cadence SET DEFAULT 'off'"
        ))
