"""The same mix, over two horizons that see different things.

The instrument window is a decade of the actual holdings — real funds,
real turnover, real trading cost, eleven asset classes. The century window
is 150 years across sixteen countries and has three legs: equity, long
bond, bill. There is no gold series reaching back to 1870, no commodity
index, and certainly no trend-following fund.

So a mix cannot simply be "toggled" between them. What can honestly be
done is what the fund research itself does: collapse the mix onto the
three-asset proxy and evaluate *that* over the century. The result is a
real measurement of a real approximation, and the approximation is stated
rather than implied:

  * gold, commodities, managed futures and cash all land in the bill leg,
    so a mix that is a third gold reads identically to one that is a third
    cash;
  * every equity flavour — global, US, small cap, emerging — becomes one
    equity leg, so tilts between them vanish entirely.

Both of those erase exactly the distinctions someone came to the lab to
explore, which is why the century view names them at the top rather than
in a footnote. It answers a different question: not "what does my mix do"
but "what has something shaped roughly like this lived through".
"""

from __future__ import annotations

import logging

from ..century import allocation as century_allocation
from .catalog import BY_ID

log = logging.getLogger(__name__)

ENGINE_VERSION = "lab_horizon:v1"

# Lab asset → century proxy leg.
PROXY_LEG = {
    "global_equity": "equity",
    "us_equity": "equity",
    "us_small_cap": "equity",
    "em_equity": "equity",
    "exus_equity": "equity",
    "nominal_bonds": "bond_long",
    "inflation_linked": "bond_long",
    "gold": "bill",
    "commodities": "bill",
    "managed_futures": "bill",
    "cash": "bill",
}

LEG_LABEL = {"equity": "Equity", "bond_long": "Long government bond", "bill": "Bill"}


def to_century_proxy(weights: dict[str, float]) -> dict:
    """Collapse lab weights onto the three legs the century series carries."""
    legs: dict[str, float] = {}
    unmapped: list[str] = []
    for asset, weight in (weights or {}).items():
        leg = PROXY_LEG.get(asset)
        if leg is None:
            unmapped.append(asset)
            continue
        legs[leg] = legs.get(leg, 0.0) + float(weight)
    return {"legs": {k: round(v, 10) for k, v in legs.items() if v > 1e-6}, "unmapped": unmapped}


def _collapsed_detail(weights: dict[str, float]) -> list[dict]:
    """Which distinctions this horizon cannot see, given what is actually held."""
    out = []
    equity_flavours = [
        a for a, w in weights.items()
        if PROXY_LEG.get(a) == "equity" and w > 1e-6
    ]
    if len(equity_flavours) > 1:
        out.append({
            "leg": "equity",
            "collapsed": [BY_ID[a]["label"] for a in equity_flavours if a in BY_ID],
            "note": "These become one equity leg. Any tilt between them disappears here.",
        })
    bill_flavours = [
        a for a, w in weights.items()
        if PROXY_LEG.get(a) == "bill" and w > 1e-6
    ]
    if len(bill_flavours) > 1:
        out.append({
            "leg": "bill",
            "collapsed": [BY_ID[a]["label"] for a in bill_flavours if a in BY_ID],
            "note": (
                "These become one bill leg — no gold, commodity or trend series "
                "reaches back this far. Moving weight between them changes nothing "
                "in these figures, and a great deal in reality."
            ),
        })
    return out


def century_view(
    weights: dict[str, float],
    country: str = "USA",
    basis: str = "real",
) -> dict:
    """The mix's proxy, over 150 years. Always returns {"ok": bool, ...}."""
    try:
        if not weights:
            return {"ok": False, "error": "no_weights"}
        proxy = to_century_proxy(weights)
        if proxy["unmapped"]:
            return {
                "ok": False, "error": "unmapped_assets", "unmapped": proxy["unmapped"],
                "detail": "These have no century equivalent, so the proxy would be wrong.",
            }
        legs = proxy["legs"]
        if not legs:
            return {"ok": False, "error": "all_weights_zero"}

        # The proxy must still be an allocation after collapsing.
        total = sum(legs.values())
        if abs(total - 1.0) > 1e-3:
            return {"ok": False, "error": "proxy_does_not_sum_to_one", "total": round(total, 6)}

        evaluated = century_allocation.evaluate_allocation(legs, country=country, basis=basis)
        if not evaluated.get("ok"):
            return evaluated

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "country": country.upper(),
            "basis": basis,
            "proxy": {LEG_LABEL[k]: round(v, 6) for k, v in legs.items()},
            "collapsed": _collapsed_detail(weights),
            "result": evaluated,
            "what_this_answers": (
                "Not what your mix does — what something shaped roughly like it has "
                "lived through, across monetary regimes nobody trading today has seen."
            ),
        }
    except Exception as exc:
        log.exception("century_view failed: %s", exc)
        return {"ok": False, "error": str(exc)}
