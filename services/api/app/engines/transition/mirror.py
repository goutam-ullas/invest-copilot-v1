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
from datetime import date, datetime, timezone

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
            })

        resolved = [d for d in decisions if d["state"] == "resolved"]
        due = [d for d in decisions if d["state"] == "due"]
        held = [d for d in resolved if d["resolved_outcome"] in _HELD]
        broke = [d for d in resolved if d["resolved_outcome"] in _BROKE]

        # A rate needs a sample. Under the floor this reports counts and says
        # what would be needed, rather than dividing three by four and calling
        # it a track record.
        enough = len(resolved) >= MIN_RESOLVED_FOR_RATE
        track = {
            "resolved": len(resolved),
            "held": len(held),
            "broke": len(broke),
            "minimum_for_a_rate": MIN_RESOLVED_FOR_RATE,
            "enough_to_rate": enough,
            "held_rate": (
                round(len(held) / len(resolved), 4)
                if enough and resolved else None
            ),
            "note": (
                "Enough resolved decisions to show a rate."
                if enough else
                f"{len(resolved)} decision"
                f"{'' if len(resolved) == 1 else 's'} resolved so far. A hit rate "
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
