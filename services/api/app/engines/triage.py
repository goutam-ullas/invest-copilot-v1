"""One triage surface, two sources.

Two engines were checking whether anything touches this person's money, at
different altitudes, neither aware of the other:

  transition/today.py   PORTFOLIO — policy-band drift, open decisions
  engines/occasions.py  HOLDING   — price moves, earnings

They are complementary in coverage and duplicative in purpose, which is the
worst of both. This merges them into one ranked, capped list of one card type,
without rewriting either: the altitude distinction is real and both are tested.

THE AUDIT PROPERTY, taken from the older engine. An all-clear must name what it
checked. A surface that says "nothing needs you" because it looked at nothing
has told a lie with a reassuring face, and the two are indistinguishable to the
reader. So `checked` travels with the answer, every source declares itself
skipped when it could not run, and `all_clear` is false whenever nothing was
actually examined. The occasions engine shipped without this; it is the reason
this module leads with it.

RANKING IS ACROSS ALTITUDES, not within them. A band breach on 30% of the book
outranks an earnings date on 2%, and the cap is three TOTAL — three per source
is six, which is a feed.

Engine pattern: returns {"ok": bool, ...}, never raises.
"""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)

MAX_CARDS = int(os.getenv("TRIAGE_MAX_CARDS", "3"))

# A portfolio-altitude breach is about the shape of the whole book, so it is
# scored against the exposure it governs rather than a single position's.
_PORTFOLIO_MATERIALITY = 2.0


def _from_occasions(conn, user_id: str) -> tuple[list[dict], dict]:
    """Holding-altitude cards, plus this source's audit entry."""
    try:
        from .occasions import open_for_user
        # No cap here — the merge caps once, across both sources.
        items = open_for_user(conn, user_id, limit=50)
        cards = [{
            "id": f"occasion:{o['id']}",
            "occasion_id": o["id"],
            "altitude": "holding",
            "symbol": o["symbol"],
            "kind": o["kind"],
            "headline": o["headline"],
            "exposure_pct": o.get("exposure_pct"),
            "materiality": o.get("materiality"),
            "detail": o.get("detail"),
        } for o in items]
        return cards, {"name": "holdings", "ran": True,
                       "detail": f"{len(cards)} on your holdings"}
    except Exception as e:
        log.warning("triage: holdings source failed: %s", e)
        return [], {"name": "holdings", "ran": False, "reason": str(e)}


def _from_policy(user_id: str, region: str = "us") -> tuple[list[dict], list[dict]]:
    """Portfolio-altitude cards, plus that engine's own audit entries.

    Its `checked` list is carried through verbatim rather than summarised: it
    already declares which checks ran and which were skipped, and re-describing
    that would be a second, less accurate account of the same thing.
    """
    try:
        from .transition import today as today_engine
        res = today_engine.daily_check(user_id, region=region) or {}
        if not res.get("ok"):
            return [], [{"name": "policy", "ran": False,
                         "reason": res.get("error") or "unavailable"}]
        checked = res.get("checked") or []
        cards = []
        for br in (res.get("breaches") or []):
            sym = br.get("symbol") or br.get("name")
            cards.append({
                "id": f"policy:{br.get('name') or sym}",
                "altitude": "portfolio",
                "symbol": sym,
                "kind": "policy_drift",
                "headline": br.get("detail") or res.get("headline"),
                # The weight the breach governs IS the money at stake.
                "exposure_pct": br.get("current_weight") if isinstance(
                    br.get("current_weight"), (int, float)) else None,
                "materiality": _PORTFOLIO_MATERIALITY,
                "detail": br,
            })
        return cards, checked
    except Exception as e:
        log.warning("triage: policy source failed: %s", e)
        return [], [{"name": "policy", "ran": False, "reason": str(e)}]


def _rank(cards: list[dict]) -> list[dict]:
    def key(c: dict) -> float:
        expo = c.get("exposure_pct")
        # A card whose size is unknown is not a card with no size. Ranking it
        # at zero would bury exactly the checks that could not measure
        # themselves, so it sits mid-table on materiality alone.
        expo = float(expo) if isinstance(expo, (int, float)) else 10.0
        return expo * float(c.get("materiality") or 1.0)
    return sorted(cards, key=key, reverse=True)


def surface(conn, user_id: str, region: str = "us") -> dict:
    """The whole of Today, from both altitudes. Never raises."""
    try:
        holding_cards, holding_check = _from_occasions(conn, user_id)
        policy_cards, policy_checks = _from_policy(user_id, region=region)

        checked = [holding_check] + list(policy_checks)
        ran_any = any(bool(c.get("ran")) for c in checked)
        cards = _rank(holding_cards + policy_cards)[:MAX_CARDS]

        return {
            "ok": True,
            "cards": cards,
            "cap": MAX_CARDS,
            # An all-clear requires that something was actually examined.
            # Without this the quietest possible answer and the most broken one
            # are the same string.
            "all_clear": bool(ran_any and not cards),
            "nothing_examined": not ran_any,
            "checked": checked,
            "held_over": max(0, len(holding_cards) + len(policy_cards) - MAX_CARDS),
        }
    except Exception as e:
        log.warning("triage.surface(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e), "cards": [], "checked": [],
                "all_clear": False, "nothing_examined": True}
