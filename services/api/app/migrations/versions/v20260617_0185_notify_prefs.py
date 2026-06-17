"""User notification preferences — cadence + depth.

The calm middle-ground per the trust-based engagement model: `notify_cadence`
governs the EMAIL summary frequency ('daily' | 'weekly' | 'off'); `notify_depth`
its verbosity ('concise' | 'detailed'). The in-app bell (rare material-event
alerts) stays always-on but capped in engagement_notifier — not user-tunable
upward. Supersedes the never-exposed `digest_opt_in` (kept for back-compat;
existing opt-outs are migrated to cadence='off').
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
    false_val = "0" if is_sqlite else "FALSE"

    _safe(conn, "ALTER TABLE app_users ADD COLUMN notify_cadence TEXT DEFAULT 'weekly'")
    _safe(conn, "ALTER TABLE app_users ADD COLUMN notify_depth TEXT DEFAULT 'concise'")

    # Preserve existing email opt-outs: a user who turned digest_opt_in off
    # should map to cadence='off' so they keep getting no email.
    _safe(conn, f"UPDATE app_users SET notify_cadence = 'off' WHERE digest_opt_in = {false_val}")
