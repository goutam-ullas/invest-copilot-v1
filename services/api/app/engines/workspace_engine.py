# app/engines/workspace_engine.py
"""Research workspaces — named, persistent research projects (M2.2).

A thin container that remembers a research project: its name, the linked chat
session, an optional investigation + thesis symbol, and the pinned whiteboard
artifacts. Lets analysis compound across sessions instead of being ephemeral.

Mirrors investigation_engine conventions: {ok: bool} on writes, dict|None on
reads, never raises to the caller. Env-gated by WORKSPACES_ENABLED (kill-switch;
defaults on — the feature is additive and user-scoped).
"""
from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

WORKSPACES_ENABLED = os.getenv("WORKSPACES_ENABLED", "1").lower() in ("1", "true", "yes")
MAX_PINNED_ARTIFACTS = int(os.getenv("WORKSPACES_MAX_PINS", "3"))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _uuid() -> str:
    return uuid.uuid4().hex


def _dumps(obj: Any) -> str | None:
    if obj is None:
        return None
    try:
        return json.dumps(obj)
    except Exception:
        return None


def _loads(val: Any) -> Any:
    if val is None or isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return None


def _cap_pins(pinned: Any) -> list:
    """Keep only the most recent MAX_PINNED_ARTIFACTS so the JSON can't bloat."""
    if not isinstance(pinned, list):
        return []
    return pinned[:MAX_PINNED_ARTIFACTS]


def _row_to_dict(row) -> dict:
    d = dict(row)
    d["pinned_artifacts"] = _loads(d.pop("pinned_artifacts_json", None)) or []
    d["research_plan"] = _loads(d.pop("research_plan_json", None))
    return d


def create_workspace(
    user_id: str,
    name: str,
    investigation_id: str | None = None,
    thesis_symbol: str | None = None,
    chat_session_id: str | None = None,
    pinned_artifacts: list | None = None,
) -> dict:
    """Create a workspace. Returns {ok: True, workspace_id}."""
    if not WORKSPACES_ENABLED:
        return {"ok": True, "skipped": True, "reason": "workspaces_disabled"}
    nm = (name or "").strip() or "Untitled workspace"
    try:
        wid = _uuid()
        now = _now()
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("""
                INSERT INTO research_workspaces
                    (id, user_id, name, chat_session_id, investigation_id,
                     thesis_symbol, pinned_artifacts_json, status, created_at, updated_at)
                VALUES
                    (:id, :uid, :name, :csid, :inv, :sym, :pins, 'active', :now, :now)
            """), {
                "id": wid, "uid": user_id, "name": nm,
                "csid": chat_session_id, "inv": investigation_id,
                "sym": (thesis_symbol or None),
                "pins": _dumps(_cap_pins(pinned_artifacts)),
                "now": now,
            })
            conn.commit()
        return {"ok": True, "workspace_id": wid}
    except Exception as e:
        log.exception("create_workspace failed: %s", e)
        return {"ok": False, "error": str(e)}


def list_workspaces(user_id: str, limit: int = 50) -> list[dict]:
    """List a user's active workspaces, most-recently-updated first."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT * FROM research_workspaces
                WHERE user_id = :uid AND status = 'active'
                ORDER BY updated_at DESC
                LIMIT :lim
            """), {"uid": user_id, "lim": limit}).mappings().all()
        return [_row_to_dict(r) for r in rows]
    except Exception as e:
        log.warning("list_workspaces(%s) failed: %s", user_id, e)
        return []


def get_workspace(workspace_id: str, user_id: str | None = None) -> dict | None:
    """Return one workspace (optionally ownership-scoped), or None."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            if user_id is not None:
                row = conn.execute(text(
                    "SELECT * FROM research_workspaces WHERE id = :id AND user_id = :uid"
                ), {"id": workspace_id, "uid": user_id}).mappings().first()
            else:
                row = conn.execute(text(
                    "SELECT * FROM research_workspaces WHERE id = :id"
                ), {"id": workspace_id}).mappings().first()
        return _row_to_dict(row) if row else None
    except Exception as e:
        log.warning("get_workspace(%s) failed: %s", workspace_id, e)
        return None


def update_workspace(
    workspace_id: str,
    user_id: str | None = None,
    name: str | None = None,
    pinned_artifacts: list | None = None,
    chat_session_id: str | None = None,
    thesis_symbol: str | None = None,
    investigation_id: str | None = None,
    research_plan: dict | None = None,
) -> dict:
    """Update mutable workspace fields. Only provided fields change."""
    if not WORKSPACES_ENABLED:
        return {"ok": True, "skipped": True, "reason": "workspaces_disabled"}
    sets: list[str] = []
    params: dict[str, Any] = {"id": workspace_id, "now": _now()}
    if name is not None:
        sets.append("name = :name"); params["name"] = name.strip() or "Untitled workspace"
    if pinned_artifacts is not None:
        sets.append("pinned_artifacts_json = :pins"); params["pins"] = _dumps(_cap_pins(pinned_artifacts))
    if research_plan is not None:
        sets.append("research_plan_json = :plan"); params["plan"] = _dumps(research_plan)
    if chat_session_id is not None:
        sets.append("chat_session_id = :csid"); params["csid"] = chat_session_id
    if thesis_symbol is not None:
        sets.append("thesis_symbol = :sym"); params["sym"] = thesis_symbol or None
    if investigation_id is not None:
        sets.append("investigation_id = :inv"); params["inv"] = investigation_id
    if not sets:
        return {"ok": True, "changed": False}
    sets.append("updated_at = :now")
    where = "id = :id" + (" AND user_id = :uid" if user_id is not None else "")
    if user_id is not None:
        params["uid"] = user_id
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text(
                f"UPDATE research_workspaces SET {', '.join(sets)} WHERE {where}"
            ), params)
            conn.commit()
        return {"ok": True, "changed": True}
    except Exception as e:
        log.exception("update_workspace failed: %s", e)
        return {"ok": False, "error": str(e)}


def delete_workspace(workspace_id: str, user_id: str | None = None) -> dict:
    """Soft-delete (status='deleted') so it drops out of the list."""
    if not WORKSPACES_ENABLED:
        return {"ok": True, "skipped": True, "reason": "workspaces_disabled"}
    try:
        eng = get_engine()
        where = "id = :id" + (" AND user_id = :uid" if user_id is not None else "")
        params: dict[str, Any] = {"id": workspace_id, "now": _now()}
        if user_id is not None:
            params["uid"] = user_id
        with eng.connect() as conn:
            conn.execute(text(
                f"UPDATE research_workspaces SET status = 'deleted', updated_at = :now WHERE {where}"
            ), params)
            conn.commit()
        return {"ok": True}
    except Exception as e:
        log.exception("delete_workspace failed: %s", e)
        return {"ok": False, "error": str(e)}
