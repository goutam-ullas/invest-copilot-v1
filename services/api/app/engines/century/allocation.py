"""What an allocation would have done, across a century of it.

This is the evidence layer. The user names a mix; this computes what that
mix experienced, and it never says whether the mix is good.

That restraint is structural rather than stylistic. Ranking allocations, or
marking one as best, or proposing one at all, is a personal recommendation
in every jurisdiction this product serves. So `compare_allocations` returns
its inputs in the order it received them, carries no score, and has no
concept of a winner. A caller that wants to sort them has to decide what
"better" means, which is exactly the decision the product refuses to make
on the user's behalf.

Three measurement choices worth stating.

**Rolling windows, not one number.** A single 1870-2020 CAGR describes an
investor who does not exist. The distribution across every window of a
given length describes the range of investors who did, and the share of
those windows that lost money is the closest honest answer to "how likely
is this to hurt".

**Annual granularity means drawdowns are understated.** A year-end series
cannot see an intra-year trough, so every drawdown here is a lower bound.
Said plainly in the output rather than left as a footnote, because a
drawdown number that looks precise and is systematically shallow is worse
than one labelled as approximate.

**Extreme-inflation years are disclosed, not dropped.** Weimar Germany's
1923 real return is close to total loss and it is not an error. Dropping
it would be survivorship bias applied to the single most instructive year
in the sample; leaving it silent would let it dominate an average without
the reader knowing. So it stays in and is named.
"""

from __future__ import annotations

import logging
import math

from . import returns as century_returns

log = logging.getLogger(__name__)

ENGINE_VERSION = "century_allocation:v1"

ROLLING_HORIZONS = (5, 10, 20, 30)
# A real return past this magnitude is a monetary collapse, not a market move.
EXTREME_YEAR_THRESHOLD = 0.60
WEIGHT_TOLERANCE = 1e-6


def _validate_weights(weights: dict[str, float]) -> dict:
    if not weights:
        return {"ok": False, "error": "no_weights"}
    unknown = [k for k in weights if k not in century_returns.INVESTABLE_CLASSES]
    if unknown:
        return {
            "ok": False, "error": "unknown_asset_class", "unknown": unknown,
            "supported": list(century_returns.INVESTABLE_CLASSES),
        }
    if any(w < 0 for w in weights.values()):
        return {"ok": False, "error": "negative_weight"}
    total = sum(weights.values())
    if abs(total - 1.0) > 1e-3:
        return {"ok": False, "error": "weights_do_not_sum_to_one", "total": round(total, 6)}
    return {"ok": True}


def _percentile(sorted_values: list[float], q: float) -> float:
    """Linear-interpolated percentile. `sorted_values` must be sorted."""
    if not sorted_values:
        return float("nan")
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return sorted_values[int(pos)]
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (pos - low)


def _drawdown(annual: list[tuple[int, float]]) -> dict:
    """Deepest peak-to-trough on the year-end wealth path, and its recovery."""
    wealth = 1.0
    peak = 1.0
    peak_year = annual[0][0] - 1 if annual else None
    worst = {"depth": 0.0, "peak_year": None, "trough_year": None, "trough_wealth": None}
    path: list[tuple[int, float]] = []

    for year, ret in annual:
        wealth *= (1.0 + ret)
        path.append((year, wealth))
        if wealth > peak:
            peak = wealth
            peak_year = year
        else:
            depth = wealth / peak - 1.0
            if depth < worst["depth"]:
                worst = {
                    "depth": depth, "peak_year": peak_year,
                    "trough_year": year, "trough_wealth": wealth,
                    "peak_wealth": peak,
                }

    recovery_year = None
    if worst["trough_year"] is not None:
        target = worst["peak_wealth"]
        for year, value in path:
            if year > worst["trough_year"] and value >= target:
                recovery_year = year
                break

    return {
        "max_drawdown": round(worst["depth"], 6),
        "peak_year": worst["peak_year"],
        "trough_year": worst["trough_year"],
        "recovery_year": recovery_year,
        "years_to_recover": (
            recovery_year - worst["peak_year"]
            if recovery_year is not None and worst["peak_year"] is not None else None
        ),
        "recovered": recovery_year is not None,
    }


def _rolling(annual: list[tuple[int, float]], horizon: int) -> dict | None:
    """Annualised outcome of every contiguous window of `horizon` years."""
    if len(annual) < horizon:
        return None
    outcomes: list[dict] = []
    for start in range(len(annual) - horizon + 1):
        window = annual[start:start + horizon]
        # Only contiguous windows: a spliced window describes no investor.
        if window[-1][0] - window[0][0] != horizon - 1:
            continue
        growth = 1.0
        for _, ret in window:
            growth *= (1.0 + ret)
        if growth <= 0:
            annualised = -1.0
        else:
            annualised = growth ** (1.0 / horizon) - 1.0
        outcomes.append({
            "start_year": window[0][0], "end_year": window[-1][0],
            "annualised": annualised, "growth": growth,
        })
    if not outcomes:
        return None

    values = sorted(o["annualised"] for o in outcomes)
    losses = [o for o in outcomes if o["growth"] < 1.0]
    worst = min(outcomes, key=lambda o: o["annualised"])
    best = max(outcomes, key=lambda o: o["annualised"])
    return {
        "horizon_years": horizon,
        "windows": len(outcomes),
        "worst_annualised": round(values[0], 6),
        "p25_annualised": round(_percentile(values, 0.25), 6),
        "median_annualised": round(_percentile(values, 0.50), 6),
        "p75_annualised": round(_percentile(values, 0.75), 6),
        "best_annualised": round(values[-1], 6),
        "windows_ending_below_start": len(losses),
        "share_ending_below_start": round(len(losses) / len(outcomes), 6),
        "worst_window": {"start_year": worst["start_year"], "end_year": worst["end_year"]},
        "best_window": {"start_year": best["start_year"], "end_year": best["end_year"]},
    }


def evaluate_allocation(
    weights: dict[str, float],
    country: str = "USA",
    basis: str = "real",
    year_min: int | None = None,
    year_max: int | None = None,
) -> dict:
    """Century-scale consequences of holding `weights`, rebalanced annually.

    Always returns {"ok": bool, ...}; never raises.
    """
    try:
        check = _validate_weights(weights)
        if not check["ok"]:
            return check
        if basis not in century_returns.BASES:
            return {"ok": False, "error": "unknown_basis", "supported": list(century_returns.BASES)}

        held = [ac for ac, w in weights.items() if w > WEIGHT_TOLERANCE]
        if not held:
            return {"ok": False, "error": "all_weights_zero"}

        cov = century_returns.coverage(country, held, basis=basis)
        if not cov.get("ok"):
            return cov

        series = {ac: century_returns.get_series(country, ac, basis) for ac in held}
        years = [
            y for y in cov["years"]
            if (year_min is None or y >= year_min) and (year_max is None or y <= year_max)
        ]
        if len(years) < 2:
            return {"ok": False, "error": "insufficient_years", "observations": len(years)}

        annual = [
            (y, sum(weights[ac] * series[ac][y] for ac in held))
            for y in years
        ]

        stats = evaluate_from_path(annual, basis=basis)
        if not stats.get("ok"):
            return stats
        return {
            **stats,
            "country": country.upper(),
            "weights": {k: round(v, 6) for k, v in weights.items() if v > WEIGHT_TOLERANCE},
            "rebalancing": "annual",
            "period": {**stats["period"], "gaps": cov.get("gaps", [])},
        }
    except Exception as exc:
        log.exception("evaluate_allocation failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def evaluate_from_path(annual: list[tuple[int, float]], basis: str = "real") -> dict:
    """The statistics, given a year-by-year return path.

    Split out from `evaluate_allocation` because the lab's century view builds
    its path from several differently-scoped series — global commodities, a
    regional equity blend, one country's bonds — and duplicating this
    arithmetic in a second place is how two views of the same portfolio start
    disagreeing.
    """
    try:
        if len(annual) < 2:
            return {"ok": False, "error": "insufficient_years", "observations": len(annual)}
        years = [y for y, _ in annual]
        rets = [r for _, r in annual]
        n = len(rets)
        growth = 1.0
        for r in rets:
            growth *= (1.0 + r)
        cagr = growth ** (1.0 / n) - 1.0 if growth > 0 else -1.0
        mean = sum(rets) / n
        variance = sum((r - mean) ** 2 for r in rets) / (n - 1)
        volatility = math.sqrt(variance)

        worst_year = min(annual, key=lambda t: t[1])
        best_year = max(annual, key=lambda t: t[1])

        rolling = [w for w in (_rolling(annual, h) for h in ROLLING_HORIZONS) if w]

        extreme = [
            {"year": y, "return": round(r, 6)}
            for y, r in annual if abs(r) >= EXTREME_YEAR_THRESHOLD
        ]

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "basis": basis,
            "period": {
                "year_min": years[0], "year_max": years[-1], "observations": n,
            },
            "annualised_return": round(cagr, 6),
            "arithmetic_mean": round(mean, 6),
            "volatility": round(volatility, 6),
            "worst_year": {"year": worst_year[0], "return": round(worst_year[1], 6)},
            "best_year": {"year": best_year[0], "return": round(best_year[1], 6)},
            "drawdown": _drawdown(annual),
            "rolling": rolling,
            "extreme_years": extreme,
            "measurement_notes": [
                "Returns are annual. Drawdowns measured on year-end values are a "
                "lower bound: an intra-year trough is not visible at this frequency.",
                "Rebalanced to the stated weights once a year, with no transaction "
                "cost, tax or fee deducted. Any real implementation subtracts from "
                "these figures rather than adding to them.",
                "Past outcomes describe what happened to this mix in this country. "
                "They are not a forecast.",
            ],
        }
    except Exception as exc:
        log.exception("evaluate_from_path failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def compare_allocations(
    candidates: list[dict],
    country: str = "USA",
    basis: str = "real",
    year_min: int | None = None,
    year_max: int | None = None,
) -> dict:
    """Evaluate several mixes over one common period. Never ranks them.

    Each candidate is {"label": str, "weights": {...}}. The results come back
    in the order supplied, with no score and no ordering key, because the
    product does not hold a view on which mix a person should own.
    """
    try:
        if not candidates:
            return {"ok": False, "error": "no_candidates"}
        if len(candidates) > 8:
            return {"ok": False, "error": "too_many_candidates", "limit": 8}

        evaluated = []
        for index, candidate in enumerate(candidates):
            weights = candidate.get("weights") or {}
            result = evaluate_allocation(
                weights, country=country, basis=basis,
                year_min=year_min, year_max=year_max,
            )
            evaluated.append({
                "label": candidate.get("label") or f"Mix {index + 1}",
                "position": index,
                "result": result,
            })

        # A comparison across different periods is not a comparison. Where the
        # candidates cover different spans, say so rather than aligning them
        # silently.
        spans = {
            (e["result"]["period"]["year_min"], e["result"]["period"]["year_max"])
            for e in evaluated if e["result"].get("ok")
        }
        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "country": country.upper(),
            "basis": basis,
            "comparisons": evaluated,
            "common_period": len(spans) == 1,
            "periods_differ_note": (
                None if len(spans) <= 1 else
                "These mixes cover different year ranges because their underlying "
                "series start at different dates. The figures are not directly "
                "comparable until the range is narrowed to the overlap."
            ),
            "ranking": None,
            "ranking_note": (
                "Deliberately unranked. Which of these is preferable depends on "
                "what you are willing to live through, which is yours to decide."
            ),
        }
    except Exception as exc:
        log.exception("compare_allocations failed: %s", exc)
        return {"ok": False, "error": str(exc)}
