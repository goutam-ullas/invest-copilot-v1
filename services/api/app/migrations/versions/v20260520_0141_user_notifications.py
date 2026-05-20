"""user_notifications — in-app notification stream.

2026-05-20 — Phase C.1 of the deep-research UX rework. The Lead Analyst
loop can take 2–7 minutes; users want to navigate away and come back
to a notification when their analysis finishes. This table is the
single source of truth for that stream.

Records persist until the user dismisses them, so a user who returns
hours later still sees the "Your AAPL analysis is ready" item. The
columns mirror common transactional-notification shapes so the same
table can fan out to email/push channels in Phase C.2 without needing
a schema rev.

- `kind` — short namespaced verb ("analyst_run_complete",
  "analyst_run_failed"). The frontend maps this to a renderer.
- `payload_json` — kind-specific structured data (symbol, run_id,
  verdict_view, error_reason, etc.). Always a JSON object.
- `delivered_*_at` — null until the channel actually fires. C.1 only
  populates `delivered_in_app_at`; C.2 will write the push/email
  timestamps from the fanout worker.
- `opened_at` — set when the user clicks/expands the notification.
  Drives the unread badge.
- `expires_at` — soft expiry for cleanup jobs; not enforced today.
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
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk_inline = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "BIGINT PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS user_notifications (
                id                       {pk_inline},
                user_id                  TEXT NOT NULL,
                kind                     TEXT NOT NULL,
                payload_json             {json_type},
                created_at               {ts_type} DEFAULT {now_expr},
                delivered_in_app_at      {ts_type},
                delivered_push_at        {ts_type},
                delivered_email_at       {ts_type},
                opened_at                {ts_type},
                dismissed_at             {ts_type},
                expires_at               {ts_type}
            )
            """
        )
    )

    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_user_notifications_user "
        "ON user_notifications(user_id, created_at DESC)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_user_notifications_user_unread "
        "ON user_notifications(user_id, opened_at, dismissed_at)",
    )
