"""The mirror — what you decided, and how it went.

The customer asked for "an honest and objective bookkeeper of their own
investment decisions", which is an unusually precise request and one nobody
serves. A broker shows returns, not judgement. An adviser will never show you
that their last three calls were wrong. This is the only station that
compounds, and the only one a competitor cannot clone by copying a screen.

It is also the easiest place in the product to do real harm, because the
obvious implementation is a percentage:

    You have been right 100% of the time.

off three decisions, two of which have not resolved. That is precisely the
overconfidence this product exists to work against — and it would be *worse*
than showing nothing, because it carries Dawo's authority. So the governing
property here is:

    **A rate is refused below the sample that could support one.**

Under the floor this returns counts and nothing else: how many decisions, how
many resolved, how many are due to be revisited. Counts are honest at n=3.
Rates are not, and no amount of caveat text repairs a number somebody has
already read.

The second property is that a decision the user has not revisited is not a
wrong one. Unresolved is its own state and is never folded into a denominator
— counting open positions as misses would make the record lie in the
flattering direction for anyone who simply stopped looking.
"""

from __future__ import annotations

import logging
import json
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text

from ...db import get_engine

log = logging.getLogger(__name__)

ENGINE_VERSION = "transition_mirror:v1"

# Below this many *resolved* decisions, no rate is computed. Ten is not a
# statistically satisfying number — it is the point at which a fraction stops
# being actively misleading, which is a different and lower bar.
MIN_RESOLVED_FOR_RATE = 10

# Outcomes that count as the belief having held. Anything else resolved counts
# against; anything unresolved counts as neither.
_HELD = {"correct", "held", "confirmed", "right"}
_BROKE = {"incorrect", "broken", "wrong", "refuted"}


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _parse(value) -> date | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.fromisoformat(str(value)[:10]).date()
    except Exception:
        return None


def _scheduled_review(base: date | None, cadence: str | None) -> date | None:
    if base is None:
        return None
    days = {
        "quarterly": 91,
        "semiannual": 182,
        "annual": 365,
    }.get(str(cadence or "").strip().lower())
    return base + timedelta(days=days) if days else None


def _loads(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except Exception:
            return None
    return value


def decision_record(user_id: str, region: str = "us", limit: int = 200) -> dict:
    """Every decision this user authored, with what became of it. Never raises."""
    try:
        if not user_id:
            return {"ok": False, "error": "no_user"}
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT id, symbol, stance, stance_action, conviction, reason,
                       revisit_condition, revisit_by, resolved_outcome,
                       resolved_at, created_at
                FROM examined_conviction
                WHERE user_id = :u
                ORDER BY created_at DESC, id DESC
                LIMIT :lim
            """), {"u": user_id, "lim": max(1, min(int(limit or 200), 500))}).fetchall()
            try:
                policy_rows = conn.execute(text("""
                    SELECT id, plan_id, rationale, revisit_json, target_json,
                           evidence_json, drift_band_pct, single_name_limit_pct,
                           review_cadence, status, revisited_at, resolved_outcome,
                           resolved_at, resolution_note, created_at, decision_key
                    FROM transition_ips
                    WHERE user_id = :u AND superseded_at IS NULL
                    ORDER BY created_at DESC, id DESC
                    LIMIT :lim
                """), {"u": user_id, "lim": max(1, min(int(limit or 200), 500))}).fetchall()
            except Exception:
                conn.rollback()
                policy_rows = []
            event_rows = []
            if policy_rows:
                try:
                    event_rows = conn.execute(text("""
                        SELECT decision_id, event_type, status, outcome, note,
                               metadata_json, created_at
                        FROM transition_decision_events
                        WHERE user_id = :u
                        ORDER BY created_at DESC, id DESC
                    """), {"u": user_id}).fetchall()
                except Exception:
                    conn.rollback()
                    event_rows = []

        events_by_decision: dict[int, list[dict]] = {}
        for event_row in event_rows:
            event = event_row._mapping
            events_by_decision.setdefault(int(event["decision_id"]), []).append({
                "type": event["event_type"],
                "status": event["status"],
                "outcome": event["outcome"],
                "note": event["note"],
                "metadata": _loads(event["metadata_json"]) or {},
                "at": str(event["created_at"]) if event["created_at"] else None,
            })

        today = _today()
        decisions = []
        for row in rows:
            m = row._mapping
            outcome = (m["resolved_outcome"] or "").strip().lower() or None
            due_on = _parse(m["revisit_by"])
            decisions.append({
                "id": m["id"],
                "symbol": m["symbol"],
                "stance": m["stance"],
                "action": m["stance_action"],
                "conviction": m["conviction"],
                "reason": m["reason"],
                "revisit_condition": m["revisit_condition"],
                "revisit_by": str(due_on) if due_on else None,
                "resolved_outcome": outcome,
                "resolved_at": str(m["resolved_at"])[:10] if m["resolved_at"] else None,
                "decided_on": str(m["created_at"])[:10] if m["created_at"] else None,
                "state": (
                    "resolved" if outcome
                    else "due" if due_on and due_on <= today
                    else "open"
                ),
                "record_status": "resolved" if outcome else "needs_review" if due_on and due_on <= today else "quiet",
            })

        # A saved Plan policy is a decision too. Route-input drafts are omitted:
        # Watch begins only once the user has written a reason and at least one
        # revisit condition.
        for row in policy_rows:
            m = row._mapping
            status = str(m.get("status") or "recorded")
            outcome = str(m.get("resolved_outcome") or "").strip().lower() or None
            revisit = _loads(m["revisit_json"])
            revisit_lines = [str(line).strip() for line in revisit if str(line).strip()] if isinstance(revisit, list) else []
            if not revisit_lines or str(m["rationale"] or "").strip() == "Target selected for route pricing.":
                continue
            target = _loads(m["target_json"]) or {}
            evidence = _loads(m["evidence_json"]) or {}
            impact = evidence.get("live_decision_impact") or {}
            last_review = _parse(m.get("revisited_at")) or _parse(m.get("created_at"))
            revisit_by = _scheduled_review(last_review, m.get("review_cadence"))
            symbol = str(impact.get("symbol") or "PORTFOLIO").upper()
            change = impact.get("change_weight")
            action = "policy"
            if isinstance(change, (int, float)):
                action = "trim" if change < -0.0005 else "add" if change > 0.0005 else "hold"
            decisions.append({
                "id": f"policy-{m['id']}",
                "record_id": m["id"],
                "plan_id": m["plan_id"],
                "decision_key": m.get("decision_key") or "portfolio",
                "decision_kind": "portfolio_policy",
                "symbol": symbol,
                "stance": "recorded",
                "action": action,
                "conviction": None,
                "reason": m["rationale"],
                "revisit_condition": "; ".join(revisit_lines),
                "revisit_conditions": revisit_lines,
                "revisit_by": str(revisit_by) if revisit_by else None,
                "resolved_outcome": outcome,
                "resolved_at": str(m["resolved_at"])[:10] if m.get("resolved_at") else None,
                "decided_on": str(m["created_at"])[:10] if m["created_at"] else None,
                "state": "resolved" if status == "resolved" else "due" if status == "needs_review" or (revisit_by and revisit_by <= today) else "open",
                "record_status": "needs_review" if status != "resolved" and revisit_by and revisit_by <= today else status,
                "revisited_at": str(m["revisited_at"])[:10] if m.get("revisited_at") else None,
                "resolution_note": m.get("resolution_note"),
                "target": target,
                "evidence": evidence,
                "drift_band_pct": m["drift_band_pct"],
                "single_name_limit_pct": m["single_name_limit_pct"],
                "review_cadence": m["review_cadence"],
                "events": events_by_decision.get(int(m["id"]), []),
            })

        decisions.sort(key=lambda item: item.get("decided_on") or "", reverse=True)

        resolved = [d for d in decisions if d["state"] == "resolved"]
        due = [d for d in decisions if d["state"] == "due"]
        held = [d for d in resolved if d["resolved_outcome"] in _HELD]
        broke = [d for d in resolved if d["resolved_outcome"] in _BROKE]
        rated = held + broke

        # A rate needs a sample. Under the floor this reports counts and says
        # what would be needed, rather than dividing three by four and calling
        # it a track record.
        enough = len(rated) >= MIN_RESOLVED_FOR_RATE
        track = {
            "resolved": len(resolved),
            "rated": len(rated),
            "held": len(held),
            "broke": len(broke),
            "minimum_for_a_rate": MIN_RESOLVED_FOR_RATE,
            "enough_to_rate": enough,
            "held_rate": (
                round(len(held) / len(rated), 4)
                if enough and rated else None
            ),
            "note": (
                "Enough resolved decisions to show a rate."
                if enough else
                f"{len(rated)} decision"
                f"{'' if len(rated) == 1 else 's'} resolved as confirmed or refuted so far. A hit rate "
                f"needs {MIN_RESOLVED_FOR_RATE} before it says anything about you "
                "rather than about luck."
            ),
        }

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "total": len(decisions),
            "open": len([d for d in decisions if d["state"] == "open"]),
            "due": len(due),
            "decisions": decisions,
            "due_now": due,
            "track_record": track,
            "basis": (
                "Your own decisions, in your own words. An unresolved one counts "
                "as neither right nor wrong — it counts as unresolved."
            ),
            "empty_note": (
                None if decisions else
                "Nothing recorded yet. Once you write down what you think about "
                "something you hold, this becomes the only place that tells you "
                "honestly whether your judgement has been any good."
            ),
        }
    except Exception as exc:
        log.exception("decision_record failed: %s", exc)
        return {"ok": False, "error": str(exc)}
