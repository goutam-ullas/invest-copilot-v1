"""Research workspaces — named, persistent research projects (M2.2).

A thin container that links a chat session + an investigation + a thesis symbol
and remembers the pinned whiteboard artifacts, so research compounds across
sessions instead of being ephemeral. Full panel-state serialization and
thesis-version diffing are deferred (Phase-N).
"""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS research_workspaces (
          id                    TEXT PRIMARY KEY,
          user_id               TEXT NOT NULL,
          name                  TEXT NOT NULL,
          chat_session_id       TEXT,
          investigation_id      TEXT,
          thesis_symbol         TEXT,
          pinned_artifacts_json {json_type},
          status                TEXT NOT NULL DEFAULT 'active',
          created_at            {ts_type} DEFAULT {now_expr},
          updated_at            {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_research_workspaces_user "
            "ON research_workspaces(user_id, status, updated_at)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_research_workspaces_user "
            "ON research_workspaces(user_id, status, updated_at DESC)"
        ))
