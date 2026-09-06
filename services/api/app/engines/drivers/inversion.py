"""Per-driver inversion: what must this one driver do, the others at trend,
for the DCF to equal today's price? (driver-model plan, Phase 3)

Underdetermined jointly, well-posed one at a time. Each driver is held at a
constant level across the horizon and solved by bisection; "no value in the
plausible range makes this price work" is a finding, returned in words, never
a clamp. The plausible range is the driver's unit: a growth rate in
[-50%, +150%], a ratio in [0, 1].
"""
from __future__ import annotations

import logging
from typing import Any

from .values import HORIZON, price_drivers

log = logging.getLogger(__name__)

RANGES = {"pct": (-0.50, 1.50), "ratio": (0.0, 1.0)}
TOL = 0.0025          # relative price tolerance
MAX_ITER = 60


def _price_at(ctx, structure, trend, did, level) -> float | None:
    paths = dict(trend)
    paths[did] = [level] * HORIZON
    return price_drivers(ctx, structure, paths)


def solve_driver(ctx: dict, structure: dict, trend: dict[str, list[float | None]], driver: dict,
                 spot: float) -> dict[str, Any]:
    did, unit = driver["id"], driver.get("unit") or "pct"
    lo, hi = RANGES.get(unit, RANGES["pct"])
    p_lo, p_hi = _price_at(ctx, structure, trend, did, lo), _price_at(ctx, structure, trend, did, hi)
    if p_lo is None or p_hi is None:
        return {"value": None, "basis": "the model could not price this driver"}
    if p_lo == p_hi:
        return {"value": None, "basis": "the price does not respond to this driver (it acts through nothing the model prices)"}
    increasing = p_hi > p_lo
    if (spot < min(p_lo, p_hi)) or (spot > max(p_lo, p_hi)):
        side = "above" if spot > max(p_lo, p_hi) else "below"
        return {"value": None, "range": [lo, hi],
                "basis": f"no value between {lo:+.0%} and {hi:+.0%} makes the model price reach today's price; "
                         f"the price sits {side} what this driver alone can explain "
                         f"(model spans {min(p_lo, p_hi):.2f}..{max(p_lo, p_hi):.2f} vs {spot:.2f})"}
    a, b = lo, hi
    for _ in range(MAX_ITER):
        mid = (a + b) / 2.0
        p = _price_at(ctx, structure, trend, did, mid)
        if p is None:
            return {"value": None, "basis": "the model failed mid-solve"}
        if abs(p - spot) / spot <= TOL:
            return {"value": mid, "price_at": p, "basis": f"solved alone with every other driver at trend; "
                                                           f"held at this level for the horizon; the model then prices at {p:.2f} vs {spot:.2f}"}
        if (p < spot) == increasing:
            a = mid
        else:
            b = mid
    mid = (a + b) / 2.0
    return {"value": mid, "price_at": _price_at(ctx, structure, trend, did, mid),
            "basis": "bisection reached its iteration limit; value is approximate"}


def solve_all(ctx: dict, structure: dict, table: dict) -> dict[str, dict]:
    """Fill table['drivers'][*]['price_implied'] and return the variant
    perception: per driver, price-implied minus trend start, ranked."""
    from .model import all_drivers
    spot = ctx.get("spot")
    if not spot:
        for row in table["drivers"].values():
            row["price_implied"] = {"value": None, "basis": "no spot price"}
        return {}
    trend = table["trend_paths"]
    eff = table.get("effective_structure") or structure
    variant: dict[str, dict] = {}
    for d in all_drivers(structure):
        row = table["drivers"][d["id"]]
        if row["trend"].get("unpriceable"):
            row["price_implied"] = {"value": None, "basis": "unpriceable until observed: " + row["trend"]["basis"]}
            continue
        res = solve_driver(ctx, eff, trend, d, float(spot))
        row["price_implied"] = res
        t0 = (trend.get(d["id"]) or [None])[0]
        if res.get("value") is not None and t0 is not None:
            variant[d["id"]] = {"price_implied": res["value"], "trend": t0, "delta": res["value"] - t0}
    for seg_id, c in (table.get("carried") or {}).items():
        carrier = c.get("carrier")
        if not carrier or carrier in table["drivers"]:
            continue
        d = {"id": carrier, "unit": "pct", "kind": "growth"}
        res = solve_driver(ctx, eff, trend, d, float(spot))
        t0 = (trend.get(carrier) or [None])[0]
        table["drivers"][carrier] = {"label": f"{seg_id} revenue growth (carrier)", "unit": "pct", "kind": "growth",
                                     "segment": seg_id, "history_source": "company_segments", "carrier": True,
                                     "reported": {"value": t0, "basis": c.get("basis")},
                                     "trend": {"path": trend.get(carrier), "basis": c.get("basis")},
                                     "consensus": {"path": [None] * len(trend.get(carrier) or []), "basis": "-"},
                                     "price_implied": res, "evidence_implied": {"lean": None, "basis": "-"},
                                     "user": {"value": None, "basis": "-"}}
        if res.get("value") is not None and t0 is not None:
            variant[carrier] = {"price_implied": res["value"], "trend": t0, "delta": res["value"] - t0}
    return dict(sorted(variant.items(), key=lambda kv: -abs(kv[1]["delta"])))
