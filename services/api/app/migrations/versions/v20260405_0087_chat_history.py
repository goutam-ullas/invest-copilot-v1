"""Chat session and message persistence."""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS chat_sessions (
            id          TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL,
            title       TEXT,
            last_message TEXT,
            updated_at  {ts_type} DEFAULT {now_expr},
            created_at  {ts_type} DEFAULT {now_expr}
        )
    """))

    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_chat_sessions_user "
        "ON chat_sessions(user_id)"
    ))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS chat_messages (
            id          TEXT PRIMARY KEY,
            session_id  TEXT NOT NULL,
            user_id     TEXT NOT NULL,
            type        TEXT NOT NULL,
            content     TEXT,
            tool        TEXT,
            tool_id     TEXT,
            result_json {json_type},
            summary     TEXT,
            ts          BIGINT NOT NULL,
            created_at  {ts_type} DEFAULT {now_expr}
        )
    """))

    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_chat_messages_session "
        "ON chat_messages(session_id, ts)"
    ))

    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_chat_messages_user "
        "ON chat_messages(user_id)"
    ))
