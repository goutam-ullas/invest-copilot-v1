"""notifications — in-app notification stream for the Lead Analyst
background-mode UX (Phase C.1, 2026-05-20).

Writes rows to `user_notifications` so a user who navigates away during
a 2–7 minute LA run sees a "Your AAPL analysis is ready" item when they
come back. The frontend polls /notifications periodically and renders
unread items in the TopNav bell.

Phase C.2 will add a fanout worker that reads un-delivered rows and
sends Web Push + email. The schema already supports those channels;
this module only populates `delivered_in_app_at` today.

Public surface (engine pattern — returns `{"ok": bool, ...}` or
`dict | None`, never raises):

- ``enqueue(user_id, kind, payload)`` — write a row + mark
  `delivered_in_app_at` immediately (so the next poll sees it).
- ``list_for_user(user_id, limit=50, only_unread=False)`` — paginated
  list for the bell-icon dropdown.
- ``mark_opened(notif_id, user_id)`` — flip `opened_at` when the user
  clicks/expands.
- ``mark_dismissed(notif_id, user_id)`` — flip `dismissed_at` when
  the user explicitly dismisses.
- ``unread_count(user_id)`` — for the TopNav badge.

Also exposes a thread-local `user_id` context paralleling
analyst_progress.set_current_run_id so the Lead Analyst loop can
emit a completion notification without threading user_id through
every intermediate call.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)


# ── Thread-local user_id context ──────────────────────────────────────
# Set by durable_jobs._target (alongside set_current_run_id) so any
# downstream engine code can emit user-scoped notifications without
# threading user_id through every signature.

_thread_local = threading.local()


def set_current_user_id(user_id: str | None) -> None:
    _thread_local.user_id = user_id


def get_current_user_id() -> str | None:
    return getattr(_thread_local, "user_id", None)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Write side ────────────────────────────────────────────────────────


def enqueue(
    user_id: str | None,
    kind: str,
    payload: dict[str, Any] | None = None,
) -> dict:
    """Persist an in-app notification + mark it delivered immediately.

    Returns ``{"ok": bool, "id": int}`` on success, ``{"ok": True,
    "skipped": True}`` when user_id is missing (defensive — the LA
    failure path can land here without a known user).
    """
    if not user_id:
        return {"ok": True, "skipped": True, "reason": "no_user_id"}
    if not kind:
        return {"ok": False, "error": "kind_required"}
    try:
        eng = get_engine()
        now = _now_iso()
        payload_json = json.dumps(payload or {})
        with eng.connect() as conn:
            result = conn.execute(
                text(
                    """
                    INSERT INTO user_notifications
                        (user_id, kind, payload_json, created_at, delivered_in_app_at)
                    VALUES (:uid, :kind, :payload, :now, :now)
                    RETURNING id
                    """
                ),
                {"uid": user_id, "kind": kind, "payload": payload_json, "now": now},
            )
            row = result.fetchone()
            conn.commit()
        return {"ok": True, "id": row[0] if row else None}
    except Exception as e:
        # SQLite + the "RETURNING" support in older versions is shaky.
        # Fall back to an INSERT-then-SELECT max(id) for SQLite paths.
        try:
            eng = get_engine()
            now = _now_iso()
            payload_json = json.dumps(payload or {})
            with eng.connect() as conn:
                conn.execute(
                    text(
                        """
                        INSERT INTO user_notifications
                            (user_id, kind, payload_json, created_at, delivered_in_app_at)
                        VALUES (:uid, :kind, :payload, :now, :now)
                        """
                    ),
                    {"uid": user_id, "kind": kind, "payload": payload_json, "now": now},
                )
                last_id = conn.execute(
                    text("SELECT MAX(id) FROM user_notifications WHERE user_id = :uid"),
                    {"uid": user_id},
                ).scalar()
                conn.commit()
            return {"ok": True, "id": last_id}
        except Exception as e2:
            log.warning("notifications.enqueue(%s, %s) failed: %s / %s", user_id, kind, e, e2)
            return {"ok": False, "error": str(e2)}


# ── Read side ─────────────────────────────────────────────────────────


def list_for_user(
    user_id: str,
    limit: int = 50,
    only_unread: bool = False,
) -> list[dict]:
    """Return recent notifications for the user, newest first. Excludes
    dismissed rows. When `only_unread` is true, also excludes
    already-opened rows."""
    try:
        eng = get_engine()
        params: dict[str, Any] = {"uid": user_id, "lim": min(max(int(limit), 1), 200)}
        sql = (
            "SELECT id, user_id, kind, payload_json, "
            "created_at, delivered_in_app_at, opened_at, dismissed_at "
            "FROM user_notifications "
            "WHERE user_id = :uid AND dismissed_at IS NULL "
        )
        if only_unread:
            sql += "AND opened_at IS NULL "
        sql += "ORDER BY created_at DESC LIMIT :lim"
        with eng.connect() as conn:
            rows = conn.execute(text(sql), params).fetchall()
        out: list[dict] = []
        for r in rows:
            payload_raw = r[3]
            payload: dict = {}
            if payload_raw:
                try:
                    payload = (
                        json.loads(payload_raw)
                        if isinstance(payload_raw, str)
                        else payload_raw
                    )
                    if not isinstance(payload, dict):
                        payload = {}
                except Exception:
                    payload = {}
            out.append(
                {
                    "id": r[0],
                    "user_id": r[1],
                    "kind": r[2],
                    "payload": payload,
                    "created_at": str(r[4]) if r[4] else None,
                    "delivered_in_app_at": str(r[5]) if r[5] else None,
                    "opened_at": str(r[6]) if r[6] else None,
                    "dismissed_at": str(r[7]) if r[7] else None,
                }
            )
        return out
    except Exception as e:
        log.warning("notifications.list_for_user(%s) failed: %s", user_id, e)
        return []


def unread_count(user_id: str) -> int:
    try:
        eng = get_engine()
        with eng.connect() as conn:
            count = conn.execute(
                text(
                    "SELECT COUNT(*) FROM user_notifications "
                    "WHERE user_id = :uid AND opened_at IS NULL "
                    "AND dismissed_at IS NULL"
                ),
                {"uid": user_id},
            ).scalar()
        return int(count or 0)
    except Exception as e:
        log.warning("notifications.unread_count(%s) failed: %s", user_id, e)
        return 0


def mark_opened(notif_id: int, user_id: str) -> dict:
    """Flip `opened_at` for the notification. User-scoped to prevent
    cross-user reads/writes. Returns `{"ok": bool, "updated": bool}`."""
    try:
        eng = get_engine()
        now = _now_iso()
        with eng.connect() as conn:
            result = conn.execute(
                text(
                    "UPDATE user_notifications SET opened_at = :now "
                    "WHERE id = :nid AND user_id = :uid AND opened_at IS NULL"
                ),
                {"now": now, "nid": int(notif_id), "uid": user_id},
            )
            conn.commit()
        return {"ok": True, "updated": (result.rowcount or 0) > 0}
    except Exception as e:
        log.warning("notifications.mark_opened(%s) failed: %s", notif_id, e)
        return {"ok": False, "error": str(e)}


def mark_dismissed(notif_id: int, user_id: str) -> dict:
    try:
        eng = get_engine()
        now = _now_iso()
        with eng.connect() as conn:
            result = conn.execute(
                text(
                    "UPDATE user_notifications SET dismissed_at = :now "
                    "WHERE id = :nid AND user_id = :uid AND dismissed_at IS NULL"
                ),
                {"now": now, "nid": int(notif_id), "uid": user_id},
            )
            conn.commit()
        return {"ok": True, "updated": (result.rowcount or 0) > 0}
    except Exception as e:
        log.warning("notifications.mark_dismissed(%s) failed: %s", notif_id, e)
        return {"ok": False, "error": str(e)}


# ── Convenience helpers for the LA path ───────────────────────────────


def notify_analyst_run_complete(
    user_id: str | None,
    symbol: str,
    run_id: str | None = None,
    view: str | None = None,
    conviction_score: int | None = None,
) -> dict:
    """Emit the canonical 'analysis ready' notification. Called from
    lead_analyst.run_lead_analyst on terminal success. Payload includes
    just enough for the frontend renderer; verdict-specific framing
    (e.g. "BUY" wording) is intentionally avoided to keep notifications
    information-only, not investment advice."""
    payload = {
        "symbol": (symbol or "").upper(),
        "run_id": run_id,
        # Carry the view label so the in-app toast can show a subtle
        # color hint; the body text stays neutral.
        "view": (view or "").upper() or None,
        "conviction_score": conviction_score,
    }
    return enqueue(user_id, "analyst_run_complete", payload)


def notify_analyst_run_failed(
    user_id: str | None,
    symbol: str,
    run_id: str | None = None,
    reason: str | None = None,
) -> dict:
    payload = {
        "symbol": (symbol or "").upper(),
        "run_id": run_id,
        "reason": (reason or "")[:300] or None,
    }
    return enqueue(user_id, "analyst_run_failed", payload)


# ── Running-analyses view (for the TopNav badge) ──────────────────────


def list_active_runs(user_id: str) -> list[dict]:
    """List in-flight LA runs for the user. Powers the TopNav
    "N analyses running" badge. Reads from analyst_run_progress so the
    same data drives both the per-symbol checklist and the global badge.
    Runs are considered active when status ∈ {queued, running} and
    started_at is within the last 30 minutes (defensive cap so a stuck
    job doesn't pollute the badge forever)."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            # SQLite stores TS as TEXT; compute cutoff in Python.
            from datetime import timedelta
            cutoff = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
            sql = (
                "SELECT run_id, symbol, status, current_stage_index, "
                "current_stage_name, completed_stages_json, "
                "started_at, updated_at "
                "FROM analyst_run_progress "
                "WHERE user_id = :uid "
                "  AND status IN ('queued', 'running') "
                "  AND started_at >= :cutoff "
                "ORDER BY started_at DESC LIMIT 20"
            )
            rows = conn.execute(text(sql), {"uid": user_id, "cutoff": cutoff}).fetchall()
        from .analyst_progress import reconcile_progress as _reconcile
        out: list[dict] = []
        for r in rows:
            # Self-heal: if the verdict already landed, drop the phantom
            # 'running' so the badge doesn't over-count (worker-restart orphans).
            if _reconcile(r[0], r[1], r[2], r[6]) == "complete":
                continue
            completed_raw = r[5]
            completed: list[int] = []
            if completed_raw:
                try:
                    loaded = (
                        json.loads(completed_raw)
                        if isinstance(completed_raw, str)
                        else completed_raw
                    )
                    if isinstance(loaded, list):
                        completed = [int(x) for x in loaded if x is not None]
                except Exception:
                    completed = []
            out.append(
                {
                    "run_id": r[0],
                    "symbol": r[1],
                    "status": r[2],
                    "current_stage_index": r[3],
                    "current_stage_name": r[4],
                    "completed_stage_indices": completed,
                    "started_at": str(r[6]) if r[6] else None,
                    "updated_at": str(r[7]) if r[7] else None,
                }
            )
        return out
    except Exception as e:
        log.warning("notifications.list_active_runs(%s) failed: %s", user_id, e)
        return []
