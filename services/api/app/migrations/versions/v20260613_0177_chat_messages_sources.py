"""Add sources_json to chat_messages — persists the per-answer evidence trail
(the chat Sources panel) so it survives reload and is auditable. P1.1 of the
chat-citations work. Nullable + additive; existing rows are unaffected."""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    """Run an idempotent DDL statement; swallow "column already exists" etc.
    so a re-run (or a partial prior apply) never fails the migration."""
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    json_type = "TEXT" if is_sqlite else "JSONB"
    _safe(conn, f"ALTER TABLE chat_messages ADD COLUMN sources_json {json_type}")
