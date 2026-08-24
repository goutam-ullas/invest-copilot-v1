"""The investment policy statement.

The rebalancing path expires. It is this quarter's execution against
today's lots at today's prices, and next quarter it is wrong. The policy
statement does not expire: what you hold, why, what would take you out of
it, and how you will rebalance when it drifts. It is the document worth
re-reading in two years, or handing to someone who has to make decisions
on your behalf.

It is also the cleanest expression of this product's position. Every line
in it is authored by the user — the mix, the reason, the drift band, the
conditions that would change their mind. What the system contributes is
evidence and arithmetic. A policy statement written *by* an adviser *for*
a client is advice; one a person writes for themselves, with the numbers
checked, is a record.

Versions are kept rather than overwritten. A policy that changed in March
and again in September tells you something about the author that a single
current row cannot, and the whole point of keeping a conviction record is
that it survives the mood that produced it.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from sqlalchemy import text

from ...db import get_engine
from . import plan as plan_engine

log = logging.getLogger(__name__)

ENGINE_VERSION = "transition_ips:v1"

MIN_RATIONALE_CHARS = 12
DEFAULT_DRIFT_BAND_PCT = 5.0
CADENCES = ("quarterly", "semiannual", "annual", "on_drift_only")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _loads(value):
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return None


def draft_ips(user_id: str, plan_id: int) -> dict:
    """What the statement would say, before anything is committed.

    Deliberately a draft rather than a suggestion: it restates what the
    user has already chosen and leaves every field they have not filled in
    empty rather than proposing a value for it.
    """
    loaded = plan_engine.get_plan(user_id, plan_id)
    if not loaded.get("ok"):
        return loaded
    plan = loaded["plan"]
    target = plan.get("target") or {}
    return {
        "ok": True,
        "engine_version": ENGINE_VERSION,
        "plan_id": plan_id,
        "target": target or None,
        "rationale": plan.get("rationale"),
        "drift_band_pct": None,
        "review_cadence": None,
        "sections": [
            {
                "key": "holdings",
                "title": "What I will hold",
                "filled": bool(target.get("weights")),
                "prompt": "The mix, as weights. Chosen in the lab.",
            },
            {
                "key": "why",
                "title": "Why this, and not something else",
                "filled": bool((plan.get("rationale") or "").strip()),
                "prompt": (
                    "The sentence that will still make sense to you in two years, "
                    "when the percentages alone will not."
                ),
            },
            {
                "key": "rebalancing",
                "title": "When I will rebalance",
                "filled": False,
                "prompt": "How far it has to drift, and how often you will look.",
            },
            {
                "key": "revisit",
                "title": "What would change my mind",
                "filled": False,
                "prompt": (
                    "Written now, while none of it is happening — the only time it "
                    "can be written honestly."
                ),
            },
        ],
    }


def commit_ips(
    user_id: str,
    plan_id: int,
    rationale: str,
    drift_band_pct: float | None = None,
    review_cadence: str = "annual",
    revisit: list[str] | None = None,
    evidence: dict | None = None,
) -> dict:
    """Freeze a policy statement. Supersedes the previous version, keeps it."""
    try:
        loaded = plan_engine.get_plan(user_id, plan_id)
        if not loaded.get("ok"):
            return loaded
        plan = loaded["plan"]
        target = plan.get("target")
        if not target or not target.get("weights"):
            return {
                "ok": False, "error": "target_not_set",
                "detail": "A policy statement needs a mix. Choose one in the lab first.",
            }

        cleaned = (rationale or "").strip()
        if len(cleaned) < MIN_RATIONALE_CHARS:
            return {
                "ok": False, "error": "rationale_required",
                "detail": (
                    "A policy with no reason is a number you will not recognise as "
                    "yours. Say what you are trying to achieve."
                ),
            }
        if review_cadence not in CADENCES:
            return {"ok": False, "error": "unknown_cadence", "supported": list(CADENCES)}

        band = DEFAULT_DRIFT_BAND_PCT if drift_band_pct is None else float(drift_band_pct)
        if not (0.5 <= band <= 25.0):
            return {"ok": False, "error": "drift_band_out_of_range", "supported": "0.5 to 25"}

        eng = get_engine()
        with eng.connect() as conn:
            current = conn.execute(
                text(
                    "SELECT COALESCE(MAX(version), 0) FROM transition_ips "
                    "WHERE plan_id = :p AND user_id = :u"
                ),
                {"p": plan_id, "u": user_id},
            ).scalar() or 0
            # Previous versions are superseded, never deleted. A policy that
            # changed twice says something a single current row cannot.
            conn.execute(
                text(
                    "UPDATE transition_ips SET superseded_at = :ts "
                    "WHERE plan_id = :p AND user_id = :u AND superseded_at IS NULL"
                ),
                {"ts": _now(), "p": plan_id, "u": user_id},
            )
            conn.execute(
                text(
                    "INSERT INTO transition_ips (plan_id, user_id, version, target_json, "
                    "evidence_json, rationale, drift_band_pct, review_cadence, "
                    "revisit_json, created_at) "
                    "VALUES (:p, :u, :v, :t, :e, :r, :b, :c, :rv, :ts)"
                ),
                {
                    "p": plan_id, "u": user_id, "v": int(current) + 1,
                    "t": json.dumps(target, sort_keys=True),
                    "e": json.dumps(evidence, sort_keys=True) if evidence else None,
                    "r": cleaned, "b": band, "c": review_cadence,
                    "rv": json.dumps([s.strip() for s in (revisit or []) if s.strip()]),
                    "ts": _now(),
                },
            )
            conn.commit()
        return get_ips(user_id, plan_id)
    except Exception as exc:
        log.exception("commit_ips failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def get_ips(user_id: str, plan_id: int, include_history: bool = True) -> dict:
    """The current statement, and every version it replaced."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, version, target_json, evidence_json, rationale, "
                    "drift_band_pct, review_cadence, revisit_json, superseded_at, created_at "
                    "FROM transition_ips WHERE plan_id = :p AND user_id = :u "
                    "ORDER BY version DESC"
                ),
                {"p": plan_id, "u": user_id},
            ).fetchall()
        if not rows:
            return {"ok": False, "error": "no_ips", "plan_id": plan_id}

        def _shape(row) -> dict:
            m = row._mapping
            return {
                "id": m["id"],
                "version": m["version"],
                "target": _loads(m["target_json"]),
                "evidence": _loads(m["evidence_json"]),
                "rationale": m["rationale"],
                "drift_band_pct": m["drift_band_pct"],
                "review_cadence": m["review_cadence"],
                "revisit": _loads(m["revisit_json"]) or [],
                "superseded_at": str(m["superseded_at"]) if m["superseded_at"] else None,
                "created_at": str(m["created_at"]),
            }

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "plan_id": plan_id,
            "current": _shape(rows[0]),
            "history": [_shape(r) for r in rows[1:]] if include_history else [],
            "note": (
                "Written by you. The system supplied the evidence and checked the "
                "arithmetic; the policy is yours."
            ),
        }
    except Exception as exc:
        log.exception("get_ips failed: %s", exc)
        return {"ok": False, "error": str(exc)}
