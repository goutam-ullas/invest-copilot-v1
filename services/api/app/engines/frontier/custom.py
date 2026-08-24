"""Evaluating a mix the research never ran.

The frontier ships seven points. A person looking at them will immediately
want to know what happens between and around them — more gold, no
commodities, a bit less equity than R10 but not as little as R08. Refusing
that question would make the evidence layer a brochure.

What makes answering it rigorous rather than invented is a property of the
research itself: the six sleeves collapse onto the three-asset century
proxy **exactly**, at every published point. Equity is equity; nominal and
inflation-linked bonds are the bond leg; gold, commodities and cash are the
bill leg. Verified to floating-point at all seven. So an arbitrary mix can
be put through the same collapse and evaluated on the same century series,
and the number that comes back is the same kind of number the published
points carry — not an interpolation between them.

What cannot be done, and is refused rather than faked:

**The modern layer does not extend.** Those figures come from running the
actual sleeve instruments with real turnover and trading cost, at the seven
points that were actually run. A custom mix has no such run. Interpolating
between two neighbours would produce a number with no measurement behind
it, sitting in a column beside numbers that have one.

**The proxy is a proxy.** It carries no gold and no commodity series,
because none reaches back that far. A mix that is a third gold evaluates
identically to one that is a third cash, and the output says so rather than
letting a reader assume the century layer can see a distinction it cannot.
"""

from __future__ import annotations

import logging

from ..century import allocation as century_allocation
from . import spine as frontier_spine

log = logging.getLogger(__name__)

ENGINE_VERSION = "frontier_custom:v1"

# The collapse, verified exact against every published point.
PROXY_MAP: dict[str, tuple[str, ...]] = {
    "equity": ("global_equity",),
    "bond": ("nominal_bonds", "inflation_linked_bonds"),
    "bill": ("gold", "broad_commodities", "cash"),
}

WEIGHT_TOLERANCE = 1e-6

# Sleeves the century proxy cannot tell apart, named so the reader is not left
# to infer it from a footnote.
PROXY_BLIND_SPOT = (
    "In the century layer, gold, commodities and cash are one leg — no gold or "
    "commodity series reaches back to 1870. Moving weight between those three "
    "changes nothing in these figures. It changes a great deal in reality."
)


def validate_sleeves(sleeves: dict[str, float]) -> dict:
    """Weights must be a real allocation, not something to be normalised."""
    if not sleeves:
        return {"ok": False, "error": "no_sleeves"}
    unknown = [k for k in sleeves if k not in frontier_spine.SLEEVES]
    if unknown:
        return {
            "ok": False, "error": "unknown_sleeve", "unknown": unknown,
            "supported": list(frontier_spine.SLEEVES),
        }
    if any(w < 0 for w in sleeves.values()):
        return {"ok": False, "error": "negative_weight"}
    total = sum(sleeves.values())
    if abs(total - 1.0) > 1e-3:
        return {"ok": False, "error": "weights_do_not_sum_to_one", "total": round(total, 6)}
    return {"ok": True}


def to_deep_proxy(sleeves: dict[str, float]) -> dict[str, float]:
    """Collapse six sleeves onto the three the century series actually has."""
    return {
        leg: round(sum(float(sleeves.get(sleeve, 0.0)) for sleeve in members), 10)
        for leg, members in PROXY_MAP.items()
    }


def nearest_points(sleeves: dict[str, float]) -> list[dict]:
    """The published points this mix sits between, by equity share.

    Offered so a custom mix can be read against measured ones rather than in
    isolation — and so the modern figures it cannot have are at least visible
    on either side of it.
    """
    spine = frontier_spine.get_spine()
    if not spine.get("ok"):
        return []
    equity = float(sleeves.get("global_equity", 0.0))
    ordered = sorted(spine["points"], key=lambda p: abs(p["equity_share"] - equity))
    return ordered[:2]


def evaluate_custom(
    sleeves: dict[str, float],
    country: str = "USA",
    basis: str = "real",
    label: str = "Your mix",
) -> dict:
    """Century-scale outcomes for a mix nobody ran. Never raises."""
    try:
        check = validate_sleeves(sleeves)
        if not check["ok"]:
            return check

        proxy = to_deep_proxy(sleeves)
        legs = {k: v for k, v in proxy.items() if v > WEIGHT_TOLERANCE}
        if not legs:
            return {"ok": False, "error": "all_weights_zero"}

        # `evaluate_allocation` speaks the century vocabulary, which is the
        # proxy's vocabulary by construction.
        mapped = {
            "equity": "equity", "bond": "bond_long", "bill": "bill",
        }
        evaluated = century_allocation.evaluate_allocation(
            {mapped[k]: v for k, v in legs.items()}, country=country, basis=basis
        )
        if not evaluated.get("ok"):
            return evaluated

        neighbours = nearest_points(sleeves)
        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "label": label,
            "sleeves": {k: round(float(v), 6) for k, v in sleeves.items() if v > WEIGHT_TOLERANCE},
            "equity_share": round(float(sleeves.get("global_equity", 0.0)), 6),
            "deep_proxy": proxy,
            "deep_history": evaluated,
            "modern": None,
            "modern_absence_reason": (
                "The modern layer is measured by running the actual sleeve "
                "instruments, at the seven points that were run. This mix was not "
                "one of them, and interpolating between its neighbours would put a "
                "number with no measurement behind it beside numbers that have one."
            ),
            "nearest_points": [
                {
                    "point": p["point"],
                    "equity_share": p["equity_share"],
                    "modern": p["modern"],
                    "deep_history": p["deep_history"],
                }
                for p in neighbours
            ],
            "proxy_note": PROXY_BLIND_SPOT,
        }
    except Exception as exc:
        log.exception("evaluate_custom failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def frontier_scatter(country: str = "USA", basis: str = "real") -> dict:
    """Every published point as a risk/return coordinate, both layers.

    The two layers are returned as separate coordinate sets rather than one
    merged series, because they are measured over different periods on
    different instruments and plotting them on shared axes would assert a
    comparability that does not exist.
    """
    try:
        spine = frontier_spine.get_spine()
        if not spine.get("ok"):
            return spine

        modern, deep = [], []
        for point in spine["points"]:
            m = point.get("modern") or {}
            if m.get("volatility") is not None and m.get("annualised_return") is not None:
                modern.append({
                    "point": point["point"],
                    "volatility": m["volatility"],
                    "annualised_return": m["annualised_return"],
                    "max_drawdown": m.get("max_drawdown"),
                    "equity_share": point["equity_share"],
                })
            proxy = point.get("deep_proxy")
            if proxy:
                evaluated = century_allocation.evaluate_allocation(
                    {"equity": proxy["equity"], "bond_long": proxy["bond"], "bill": proxy["bill"]},
                    country=country, basis=basis,
                )
                if evaluated.get("ok"):
                    deep.append({
                        "point": point["point"],
                        "volatility": evaluated["volatility"],
                        "annualised_return": evaluated["annualised_return"],
                        "max_drawdown": evaluated["drawdown"]["max_drawdown"],
                        "equity_share": point["equity_share"],
                    })

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "country": country.upper(),
            "basis": basis,
            "modern": modern,
            "deep": deep,
            "axes": {
                "x": "volatility", "y": "annualised_return",
                "note": (
                    "Two separate coordinate sets. The modern points are measured "
                    "on the sleeve instruments; the century points on a three-asset "
                    "proxy over 150 years. Plotting them on one pair of axes would "
                    "assert a comparability that is not there."
                ),
            },
        }
    except Exception as exc:
        log.exception("frontier_scatter failed: %s", exc)
        return {"ok": False, "error": str(exc)}
