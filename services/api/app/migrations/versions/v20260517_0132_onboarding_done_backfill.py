"""Backfill `app_users.onboarding_done = TRUE` for all rows.

2026-05-17 — the four-step onboarding wizard is retired. New users
land directly on the home page with the auto-loaded sample portfolio
and a single welcome card. Returning users who got partway through the
old wizard (and have `onboarding_done = FALSE`) should not be sent
back to the deleted `/onboarding` route — backfill them to TRUE.

Idempotent: re-running does nothing.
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
    true_val = "1" if is_sqlite else "TRUE"
    false_val = "0" if is_sqlite else "FALSE"

    # Mark every existing user as onboarded.
    _safe(
        conn,
        f"UPDATE app_users SET onboarding_done = {true_val} "
        f"WHERE onboarding_done = {false_val} OR onboarding_done IS NULL",
    )
