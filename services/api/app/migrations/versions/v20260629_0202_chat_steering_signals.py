"""chat_steering_signals — mid-stream steering channel (Part A2).

2026-06-29 — Holistic-agentic build. SSE is one-directional: once the agentic
chat loop is streaming, the user can only Stop. This table is the back-channel
that lets the user REDIRECT a running analysis ("pressure-test that instead").

A `POST /advisor/steer/{stream_id}` inserts a row; the agentic loop drains
unprocessed rows for its stream between iterations (soft-steer — absorbed at the
next turn boundary, the in-flight tool is never killed) and appends them as a
user turn. Rows are tiny and short-lived; harmless if they linger.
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
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS chat_steering_signals (
                id                  {pk},
                user_id             TEXT NOT NULL,
                stream_session_id   TEXT NOT NULL,
                signal_type         TEXT NOT NULL DEFAULT 'message',
                signal_text         TEXT,
                data_json           {json_type},
                created_at          {ts_type} DEFAULT {now_expr},
                processed_at        {ts_type}
            )
            """
        )
    )

    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_chat_steering_pending "
        "ON chat_steering_signals(user_id, stream_session_id, processed_at)",
    )
