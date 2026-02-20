from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from sqlalchemy import text

from ...db import get_engine
from ...core.user_scope import normalize_user_id


@lru_cache(maxsize=1)
def ensure_advisor_session_table() -> None:
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS advisor_sessions (
                    session_id TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
        )


def _scoped_session_id(session_id: str, user_id: str | None) -> str:
    return f"{normalize_user_id(user_id)}::{session_id}"


def load_advisor_session(session_id: str | None, user_id: str | None = None) -> tuple[str, dict[str, Any]]:
    ensure_advisor_session_table()
    sid_public = (session_id or "").strip() or uuid.uuid4().hex
    sid = _scoped_session_id(sid_public, user_id)
    engine = get_engine()
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT state_json FROM advisor_sessions WHERE session_id = :sid"),
            {"sid": sid},
        ).mappings().first()
    if not row:
        return sid_public, {}
    try:
        state = json.loads(str(row.get("state_json") or "{}"))
        return sid_public, state if isinstance(state, dict) else {}
    except Exception:
        return sid_public, {}


def save_advisor_session(session_id: str, state: dict[str, Any], user_id: str | None = None) -> None:
    ensure_advisor_session_table()
    engine = get_engine()
    now_iso = datetime.now(timezone.utc).isoformat()
    payload = json.dumps(state or {}, ensure_ascii=True)
    sid = _scoped_session_id(session_id, user_id)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO advisor_sessions(session_id, state_json, updated_at)
                VALUES (:sid, :st, :ts)
                ON CONFLICT(session_id) DO UPDATE SET
                    state_json = excluded.state_json,
                    updated_at = excluded.updated_at
                """
            ),
            {"sid": sid, "st": payload, "ts": now_iso},
        )


def is_followup_question(question: str | None) -> bool:
    q = (question or "").strip().lower()
    if not q:
        return False
    markers = ["why", "how so", "given", "that", "this", "it", "then", "and what about", "follow up", "explain"]
    return any(m in q for m in markers)
