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

from .values import HORIZON, _definition_for_driver, fade_path, price_drivers

log = logging.getLogger(__name__)

RANGES = {"pct": (-0.50, 1.50), "ratio": (0.0, 1.0)}
TOL = 0.0025          # relative price tolerance
MAX_ITER = 60


def _price_at(ctx, structure, trend, did, level, unit: str = "pct") -> float | None:
    paths = dict(trend)
    paths[did] = fade_path(level, ctx, unit)
    return price_drivers(ctx, structure, paths)


def _miss(v: float | None, spot: float) -> float | None:
    if v is None or not spot:
        return None
    return abs(float(v) - float(spot)) / float(spot)


def _unstable_solution(level: float, price: float | None, spot: float, lo: float, hi: float, unit: str) -> dict[str, Any]:
    label = f"{level:+.1%}" if unit != "ratio" else f"{level:.1%}"
    price_txt = "-" if price is None else f"{price:.2f}"
    return {
        "value": None,
        "range": [lo, hi],
        "nearest_value": level,
        "nearest_price": price,
        "basis": (
            f"the single-driver solve could not reproduce today's price within tolerance; "
            f"nearest checked value {label} priced at {price_txt} vs {spot:.2f}. "
            "Use the duration/common-growth bar instead of publishing a false point estimate."
        ),
    }


def solve_driver(ctx: dict, structure: dict, trend: dict[str, list[float | None]], driver: dict,
                 spot: float) -> dict[str, Any]:
    did, unit = driver["id"], driver.get("unit") or "pct"
    lo, hi = RANGES.get(unit, RANGES["pct"])
    p_lo, p_hi = _price_at(ctx, structure, trend, did, lo, unit), _price_at(ctx, structure, trend, did, hi, unit)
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
        p = _price_at(ctx, structure, trend, did, mid, unit)
        if p is None:
            return {"value": None, "basis": "the model failed mid-solve"}
        if abs(p - spot) / spot <= TOL:
            return {"value": mid, "price_at": p, "basis": f"solved alone with every other driver at trend; "
                                                           f"{'this first-year rate, fading to the long run as trend does' if unit != 'ratio' else 'held at this level'}; "
                                                           f"the model then prices at {p:.2f} vs {spot:.2f}"}
        if (p < spot) == increasing:
            a = mid
        else:
            b = mid
    mid = (a + b) / 2.0
    p = _price_at(ctx, structure, trend, did, mid, unit)
    if _miss(p, spot) is not None and _miss(p, spot) <= TOL:
        return {"value": mid, "price_at": p, "basis": "bisection reached its iteration limit; value is approximate"}
    return _unstable_solution(mid, p, spot, lo, hi, unit)


def solve_common_delta(ctx: dict, structure: dict, trend: dict[str, list[float | None]], spot: float,
                       growth_ids: list[str]) -> dict[str, Any]:
    """The one-number bar: the same absolute delta added to EVERY priceable
    growth driver's trend path such that the DCF equals spot. A per-driver
    solve loads the whole level gap onto one segment (an iPad line 'needing'
    100% a year); the common delta is the honest aggregate."""
    ids = [d for d in growth_ids if trend.get(d) and all(x is not None for x in trend[d])]
    if not ids:
        return {"value": None, "basis": "no priceable growth driver"}
    def price_at(delta: float) -> float | None:
        paths = dict(trend)
        for d in ids:
            paths[d] = [x + delta for x in trend[d]]
        return price_drivers(ctx, structure, paths)
    lo, hi = -0.40, 0.60
    p_lo, p_hi = price_at(lo), price_at(hi)
    if p_lo is None or p_hi is None or p_lo == p_hi:
        return {"value": None, "basis": "the model could not price the common shift"}
    if not (min(p_lo, p_hi) <= spot <= max(p_lo, p_hi)):
        side = "above" if spot > max(p_lo, p_hi) else "below"
        return {"value": None, "drivers": ids,
                "basis": f"no common shift between {lo:+.0%} and {hi:+.0%} reaches today's price; the price sits {side} "
                         f"what growth alone can explain (model spans {min(p_lo, p_hi):.2f}..{max(p_lo, p_hi):.2f})"}
    increasing = p_hi > p_lo
    a, b = lo, hi
    for _ in range(MAX_ITER):
        mid = (a + b) / 2.0
        p = price_at(mid)
        if p is None:
            break
        if abs(p - spot) / spot <= TOL:
            return {"value": mid, "price_at": p, "drivers": ids,
                    "basis": f"the same {mid:+.1%} added to every priced growth driver's trend path, all years; "
                             f"the model then prices at {p:.2f} vs {spot:.2f}"}
        if (p < spot) == increasing:
            a = mid
        else:
            b = mid
    mid = (a + b) / 2.0
    p = price_at(mid)
    if _miss(p, spot) is not None and _miss(p, spot) <= TOL:
        return {"value": mid, "price_at": p, "drivers": ids, "basis": "bisection reached its iteration limit"}
    out = _unstable_solution(mid, p, spot, lo, hi, "pct")
    out["drivers"] = ids
    return out


def solve_duration(ctx: dict, structure: dict, trend: dict[str, list[float | None]], driver: dict, spot: float,
                   level: float | None) -> dict[str, Any]:
    """The other dimension of what the price needs (register 74): with the line
    HELD at `level` (its last print) for N years and then fading on the base
    rate, the N that reaches today's price. Bisection on N in [0, 10]."""
    from .values import hold_then_fade
    did = driver["id"]
    if level is None:
        return {"years": None, "basis": "no last print to hold"}
    def price_for(years: float) -> float | None:
        paths = dict(trend)
        paths[did] = hold_then_fade(level, years, ctx)
        return price_drivers(ctx, structure, paths)
    p0, p10 = price_for(0.0), price_for(10.0)
    if p0 is None or p10 is None or p0 == p10:
        return {"years": None, "basis": "the model does not respond to holding this line"}
    increasing = p10 > p0
    if (spot < min(p0, p10)) or (spot > max(p0, p10)):
        if spot > max(p0, p10):
            return {"years": None, "basis": f"even {level:+.0%} held for ten years prices the model at {max(p0, p10):.2f}, below today's {spot:.2f}"}
        return {"years": 0.0, "price_at": p0, "basis": f"{level:+.0%} fading from now already prices the model at {p0:.2f}, above today's {spot:.2f}"}
    a, b = 0.0, 10.0
    for _ in range(MAX_ITER):
        mid = (a + b) / 2.0
        p = price_for(mid)
        if p is None:
            return {"years": None, "basis": "the model failed mid-solve"}
        if abs(p - spot) / spot <= TOL:
            return {"years": round(mid, 1), "price_at": p, "level": level,
                    "basis": f"the last print held for {mid:.1f} years, then fading on the base rate; the model then prices at {p:.2f} vs {spot:.2f}"}
        if (p < spot) == increasing:
            a = mid
        else:
            b = mid
    mid = (a + b) / 2.0
    return {"years": round(mid, 1), "price_at": price_for(mid), "level": level, "basis": "bisection reached its iteration limit; value is approximate"}


def _bisect(price_for, lo: float, hi: float, spot: float, digits: int = 4) -> dict[str, Any]:
    """The x in [lo, hi] at which price_for(x) meets the spot; the same tolerance
    and iteration budget as the driver solves. Says when the spot lies outside
    the range the lever can reach."""
    p_lo, p_hi = price_for(lo), price_for(hi)
    if p_lo is None or p_hi is None or p_lo == p_hi:
        return {"value": None, "basis": "the model does not respond to this lever"}
    increasing = p_hi > p_lo
    if spot < min(p_lo, p_hi) or spot > max(p_lo, p_hi):
        edge = lo if (spot < min(p_lo, p_hi)) == increasing else hi
        return {"value": None, "edge": edge, "price_at_edge": min(p_lo, p_hi) if spot < min(p_lo, p_hi) else max(p_lo, p_hi),
                "basis": f"out of range: even {edge:g} prices the model at {(min(p_lo, p_hi) if spot < min(p_lo, p_hi) else max(p_lo, p_hi)):.2f} against today's {spot:.2f}"}
    a, b = lo, hi
    for _ in range(MAX_ITER):
        mid = (a + b) / 2.0
        p = price_for(mid)
        if p is None:
            return {"value": None, "basis": "the model failed mid-solve"}
        if abs(p - spot) / spot <= TOL:
            return {"value": round(mid, digits), "price_at": p, "basis": "solved"}
        if (p < spot) == increasing:
            a = mid
        else:
            b = mid
    mid = (a + b) / 2.0
    return {"value": round(mid, digits), "price_at": price_for(mid), "basis": "bisection reached its iteration limit; value is approximate"}


def solve_levers(ctx: dict, structure: dict, trend: dict[str, list[float | None]], spot: float | None) -> dict[str, Any]:
    """The non-operating levers that could carry today's price with every
    operating line on its trend (register 78, 2026-09-14): the discount rate
    and the terminal exit multiple, each solved alone against the kernel's
    own value. Descriptive: which lever the market uses is not observable
    from the price; these say what each would have to be."""
    out: dict[str, Any] = {}
    if not spot:
        return {"discount_rate": {"value": None, "basis": "no spot price"}, "exit_multiple": {"value": None, "basis": "no spot price"}}
    at_trend = price_drivers(ctx, structure, trend)
    out["at_trend"] = at_trend
    # the discount rate: bisection on the WACC between 3% and 25%
    w0 = ctx.get("wacc")
    r = _bisect(lambda w: price_drivers(ctx, structure, trend, wacc=w), 0.03, 0.25, float(spot), digits=4)
    stamp_w = ((ctx.get("stamp") or {}).get("wacc") or {})
    out["discount_rate"] = {**r, "kernel": w0, "risk_free": stamp_w.get("risk_free"), "erp": stamp_w.get("erp"), "beta": stamp_w.get("beta"),
                           "cost_of_equity": stamp_w.get("cost_of_equity")}
    # the exit multiple: bisection on the EV/EBITDA multiple the projection may take (5x..30x)
    term = ctx.get("terminal") or {}
    kernel_mult = term.get("effective") if term.get("effective") is not None else term.get("multiple")
    m = _bisect(lambda x: price_drivers(ctx, structure, trend, assumptions={"exit_multiple": x}), 5.0, 30.0, float(spot), digits=1)
    out["exit_multiple"] = {**m, "kernel": kernel_mult, "sector": term.get("sector"), "sector_scale": term.get("scale")}
    return out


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
        # The duration: the last print held for N years (growth lines only)
        if (d.get("unit") or "pct") == "pct":
            last = (row.get("reported") or {}).get("value")
            try:
                row["price_implied"]["duration"] = solve_duration(ctx, eff, trend, d, float(spot), (float(last) if last is not None else None))
            except Exception as e:
                row["price_implied"]["duration"] = {"years": None, "basis": f"not solved: {str(e)[:60]}"}
    growth_ids = [d["id"] for d in all_drivers(eff) if (d.get("unit") or "pct") == "pct" and d.get("segment")]
    table["common_growth_delta"] = solve_common_delta(ctx, eff, trend, float(spot), growth_ids)
    for seg_id, c in (table.get("carried") or {}).items():
        carrier = c.get("carrier")
        if not carrier or carrier in table["drivers"]:
            continue
        d = {"id": carrier, "unit": "pct", "kind": "growth"}
        res = solve_driver(ctx, eff, trend, d, float(spot))
        t0 = (trend.get(carrier) or [None])[0]
        seg_label = next((sg.get("label") for sg in (structure.get("segments") or []) if sg.get("id") == seg_id), None) or seg_id.replace("_", " ")
        carrier_driver = {"id": carrier, "label": f"{seg_label} revenue growth", "unit": "pct", "kind": "growth",
                          "segment": seg_id, "history_source": "company_segments"}
        table["drivers"][carrier] = {"label": carrier_driver["label"], "unit": "pct", "kind": "growth",
                                     "segment": seg_id, "history_source": "company_segments", "carrier": True,
                                     "definition": _definition_for_driver(carrier_driver, structure),
                                     "reported": {"value": t0, "basis": c.get("basis")},
                                     "trend": {"path": trend.get(carrier), "basis": c.get("basis")},
                                     "consensus": {"path": [None] * len(trend.get(carrier) or []), "basis": "-"},
                                     "price_implied": res, "evidence_implied": {"lean": None, "basis": "-"},
                                     "user": {"value": None, "basis": "-"}}
        if res.get("value") is not None and t0 is not None:
            variant[carrier] = {"price_implied": res["value"], "trend": t0, "delta": res["value"] - t0}
    return dict(sorted(variant.items(), key=lambda kv: -abs(kv[1]["delta"])))
