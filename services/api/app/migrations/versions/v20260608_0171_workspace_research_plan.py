"""Persist a research plan onto a workspace.

Adds research_plan_json to research_workspaces so an agentic research plan
(screen → allocate → phase) can be saved into a named workspace and survive the
chat session. Additive, best-effort column add (idempotent).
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
    json_type = "TEXT" if is_sqlite else "JSONB"
    _safe(conn, f"ALTER TABLE research_workspaces ADD COLUMN research_plan_json {json_type}")
