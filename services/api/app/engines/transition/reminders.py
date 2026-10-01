"""Calm, deduplicated in-app reminders for due portfolio decisions."""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text

from ...db import get_engine
from .. import notifications

log = logging.getLogger(__name__)

_CADENCE_DAYS = {"quarterly": 91, "semiannual": 182, "annual": 365}


def _as_date(value) -> date | None:
    if value is None:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except Exception:
        try:
            return date.fromisoformat(str(value)[:10])
        except Exception:
            return None


def _loads(value) -> dict:
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def enqueue_due_decision_notifications(today: date | None = None) -> dict:
    """Mark scheduled reviews due and create one in-app reminder per cycle."""
    check_date = today or date.today()
    emitted = 0
    skipped = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT id, user_id, plan_id, decision_key, evidence_json,
                       review_cadence, revisited_at, created_at, status
                FROM transition_ips
                WHERE superseded_at IS NULL AND status != 'resolved'
            """)).fetchall()

        for row in rows:
            m = row._mapping
            days = _CADENCE_DAYS.get(str(m["review_cadence"] or "").lower())
            anchor = _as_date(m["revisited_at"]) or _as_date(m["created_at"])
            if not days or not anchor or anchor + timedelta(days=days) > check_date:
                continue
            decision_id = int(m["id"])
            cycle_key = anchor.isoformat()
            with eng.connect() as conn:
                claimed = conn.execute(text("""
                    SELECT id FROM transition_decision_events
                    WHERE decision_id = :decision_id AND event_type = 'due_notified'
                      AND note = :cycle_key LIMIT 1
                """), {"decision_id": decision_id, "cycle_key": cycle_key}).first()
            if claimed:
                skipped += 1
                continue

            evidence = _loads(m["evidence_json"])
            scope = evidence.get("decision_scope") if isinstance(evidence.get("decision_scope"), dict) else {}
            impact = evidence.get("live_decision_impact") if isinstance(evidence.get("live_decision_impact"), dict) else {}
            title = str(scope.get("title") or impact.get("symbol") or "Portfolio decision")
            result = notifications.enqueue(str(m["user_id"]), "decision_due", {
                "headline": f"{title} is ready for review",
                "body": "Its scheduled review date has arrived. Recheck the saved reason, target, route, and conditions before changing anything.",
                "action_hint": "Open decision monitor",
                "decision_id": decision_id,
                "decision_key": m["decision_key"],
                "plan_id": m["plan_id"],
                "symbol": impact.get("symbol"),
            })
            if not result.get("ok"):
                continue
            with eng.connect() as conn:
                conn.execute(text(
                    "UPDATE transition_ips SET status = 'needs_review' "
                    "WHERE id = :decision_id AND user_id = :user_id"
                ), {"decision_id": decision_id, "user_id": m["user_id"]})
                conn.execute(text("""
                    INSERT INTO transition_decision_events
                      (decision_id, user_id, event_type, status, note, metadata_json, created_at)
                    VALUES (:decision_id, :user_id, 'due_notified', 'needs_review',
                            :cycle_key, :metadata, :created_at)
                """), {
                    "decision_id": decision_id,
                    "user_id": m["user_id"],
                    "cycle_key": cycle_key,
                    "metadata": json.dumps({"due_on": str(anchor + timedelta(days=days))}),
                    "created_at": datetime.now(timezone.utc).isoformat(),
                })
                conn.commit()
            emitted += 1
        return {"ok": True, "checked": len(rows), "emitted": emitted, "skipped": skipped}
    except Exception as exc:
        log.exception("decision reminders failed: %s", exc)
        return {"ok": False, "error": str(exc), "emitted": emitted}
