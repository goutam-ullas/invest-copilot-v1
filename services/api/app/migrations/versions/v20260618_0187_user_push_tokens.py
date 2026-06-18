"""Device push tokens for the (dark) push-notification fanout.

Web (VAPID/web-push) + mobile (Expo) device tokens, so the engagement-notifier
loop can fan material-event notifications out to a phone/browser. Ships behind
PUSH_FANOUT_ENABLED=0 (no live sends until creds + the flag are set), so this
table just stores registrations until then.
"""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS user_push_tokens (
          id           INTEGER PRIMARY KEY {pk},
          user_id      TEXT NOT NULL,
          platform     TEXT NOT NULL,          -- 'web' | 'expo'
          token        TEXT NOT NULL,
          created_at   {ts_type} DEFAULT {now_expr},
          last_seen_at {ts_type} DEFAULT {now_expr},
          revoked_at   {ts_type}
        )
    """))

    # One registration per (user, token); re-register just refreshes last_seen.
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_user_push_tokens_user_token "
        "ON user_push_tokens(user_id, token)"
    ))
