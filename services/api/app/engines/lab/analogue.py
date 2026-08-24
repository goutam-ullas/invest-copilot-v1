"""Finding the stretches that matched a condition, and what happened in them.

"Show me every ten-year stretch where inflation ran above five percent" is
a different question from "what do you think inflation will be", and it is
one the record can actually answer. This measures rather than models: it
locates the periods in the century data that met a stated condition and
reports what a mix did across each.

Two honesty properties do the work.

**The matches are listed, not just summarised.** A median across four
overlapping stretches from the same decade is one observation wearing a
statistic's clothes, so the periods themselves come back and the count is
prominent. Someone looking at "three matches, all inside the 1970s" knows
what they are holding.

**Overlap is reported.** Rolling windows over a century produce many
overlapping matches, and treating them as independent draws overstates the
evidence. The distinct non-overlapping episodes are counted separately.
"""

from __future__ import annotations

import logging

from ..century import returns as century_returns
from .horizon import PROXY_SERIES, WEIGHT_TOLERANCE

log = logging.getLogger(__name__)

ENGINE_VERSION = "lab_analogue:v1"

MAX_WINDOW_YEARS = 40
MIN_WINDOW_YEARS = 1

CONDITIONS = [
    {
        "key": "high_inflation",
        "label": "Inflation above 5% a year",
        "field": "inflation", "operator": ">=", "threshold": 0.05,
    },
    {
        "key": "deflation",
        "label": "Falling prices",
        "field": "inflation", "operator": "<=", "threshold": 0.0,
    },
    {
        "key": "very_high_inflation",
        "label": "Inflation above 10% a year",
        "field": "inflation", "operator": ">=", "threshold": 0.10,
    },
    {
        "key": "equity_bear",
        "label": "Equities fell over the stretch",
        "field": "equity", "operator": "<=", "threshold": 0.0,
    },
]


def _condition_series(field: str, country: str) -> dict[int, float]:
    if field == "inflation":
        return century_returns.get_series(country, "inflation", "nominal")
    if field == "equity":
        return century_returns.get_series("GLB", "equity", "real")
    return {}


def find_analogues(
    weights: dict[str, float],
    field: str = "inflation",
    operator: str = ">=",
    threshold: float = 0.05,
    window_years: int = 10,
    country: str = "USA",
    basis: str = "real",
) -> dict:
    """Every window of `window_years` where the condition held on average.

    Always returns {"ok": bool, ...}; never raises.
    """
    try:
        from ..century import allocation as century_allocation

        if operator not in (">=", "<="):
            return {"ok": False, "error": "unknown_operator", "supported": [">=", "<="]}
        if not (MIN_WINDOW_YEARS <= window_years <= MAX_WINDOW_YEARS):
            return {"ok": False, "error": "window_out_of_range", "supported": f"{MIN_WINDOW_YEARS} to {MAX_WINDOW_YEARS}"}

        held = {a: float(w) for a, w in (weights or {}).items() if float(w) > WEIGHT_TOLERANCE}
        if not held:
            return {"ok": False, "error": "no_weights"}
        unmapped = [a for a in held if a not in PROXY_SERIES]
        if unmapped:
            return {"ok": False, "error": "unmapped_assets", "unmapped": unmapped}

        # The mix's century path, on the same footing as the century horizon.
        series: dict[tuple[str, str], dict[int, float]] = {}
        for asset in held:
            scope, leg = PROXY_SERIES[asset]
            key = (scope or country.upper(), leg)
            if key not in series:
                series[key] = century_returns.get_series(key[0], key[1], basis)
        if any(not v for v in series.values()):
            return {"ok": False, "error": "series_unavailable"}

        common: set[int] | None = None
        for values in series.values():
            common = set(values) if common is None else common & set(values)

        condition = _condition_series(field, country.upper())
        if not condition:
            return {"ok": False, "error": "condition_series_unavailable", "field": field}
        years = sorted((common or set()) & set(condition))
        if len(years) < window_years:
            return {"ok": False, "error": "record_shorter_than_window", "years": len(years)}

        mix_return = {
            y: sum(
                held[a] * series[(PROXY_SERIES[a][0] or country.upper(), PROXY_SERIES[a][1])][y]
                for a in held
            )
            for y in years
        }

        matches = []
        for start in range(len(years) - window_years + 1):
            span = years[start:start + window_years]
            # Only contiguous windows: a spliced stretch describes no period.
            if span[-1] - span[0] != window_years - 1:
                continue
            average = sum(condition[y] for y in span) / window_years
            met = average >= threshold if operator == ">=" else average <= threshold
            if not met:
                continue
            growth = 1.0
            for y in span:
                growth *= (1.0 + mix_return[y])
            matches.append({
                "first_year": span[0],
                "last_year": span[-1],
                "condition_average": round(average, 6),
                "total_return": round(growth - 1.0, 6),
                "annualised": round(growth ** (1.0 / window_years) - 1.0, 6),
            })

        # Overlapping windows are not independent draws. Count the distinct
        # episodes so a statistic built on four views of one decade cannot pass
        # for four observations.
        episodes = 0
        last_end = None
        for match in matches:
            if last_end is None or match["first_year"] > last_end:
                episodes += 1
                last_end = match["last_year"]
            else:
                # Overlapping windows belong to the same episode, and the span
                # has to grow with them. Fixing it at the first window's end
                # started a new episode as soon as the chain walked past it —
                # counting one inflationary decade as two, which overstates the
                # evidence in exactly the direction this count exists to guard.
                last_end = max(last_end, match["last_year"])

        returns = sorted(m["annualised"] for m in matches)
        summary = None
        if returns:
            summary = {
                "worst_annualised": returns[0],
                "median_annualised": returns[len(returns) // 2],
                "best_annualised": returns[-1],
                "share_negative": round(sum(1 for r in returns if r < 0) / len(returns), 6),
            }

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "condition": {
                "field": field, "operator": operator, "threshold": threshold,
                "window_years": window_years, "country": country.upper(),
            },
            "searched": {"first_year": years[0], "last_year": years[-1], "years": len(years)},
            "matches": matches,
            "match_count": len(matches),
            "distinct_episodes": episodes,
            "summary": summary,
            "independence_note": (
                f"{len(matches)} overlapping windows covering {episodes} distinct "
                "episode(s). Overlapping stretches are not independent draws — a "
                "median across four views of one decade is one observation."
                if matches else
                "No stretch in the record met this condition."
            ),
            "what_this_is": (
                "Measured, not modelled. These are the periods that actually met the "
                "condition and what the mix would have done across them."
            ),
        }
    except Exception as exc:
        log.exception("find_analogues failed: %s", exc)
        return {"ok": False, "error": str(exc)}
