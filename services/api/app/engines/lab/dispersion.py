"""How wide the range is — not where the middle lands.

This is codex's method, applied to a user-defined mix. The parameters are
taken from `f8-unconditional-forward-simulation-v1` rather than chosen
fresh, because the research already settled how to do this defensibly and
a product that quietly picked different ones would be claiming more than
its own evidence supports.

    block_length_months: 12          shared_cross_sleeve_blocks: true
    paths_per_case: 10000            structural_cases_have_probabilities: false
    historical_return_level_removed: true

Two of those lines carry the argument.

**The historical return level is removed.** Each asset's mean is subtracted
before resampling, so what comes back is dispersion around whatever return
level the *user* supplies — not a forecast of the level itself. Leaving the
mean in would make this a claim that the next decade resembles the last
one, which is exactly the claim nobody can support.

**Blocks are shared across assets.** A month drawn for equities is the same
month drawn for bonds and gold, so the joint behaviour survives resampling.
Drawing each asset independently would diversify away correlations that
hold precisely when they matter, and produce a comfortable distribution
that no portfolio has ever experienced.

Twelve-month blocks preserve within-year autocorrelation — momentum,
mean-reversion, the way a crash and its rebound belong together — which
month-by-month resampling destroys.

What this still cannot do, and says so: it can only resample regimes the
record contains. A decade of instrument history has one crash and one
inflation shock in it, so the bootstrap will keep drawing those and will
never draw a lost decade. That is a property of the input, not a bug in
the method, and it is the reason the century horizon exists alongside.
"""

from __future__ import annotations

import logging
import math
import random

from sqlalchemy import text

from ...db import get_engine
from .backtest import CASH_ASSET, MONTHS_PER_YEAR, list_assets

log = logging.getLogger(__name__)

ENGINE_VERSION = "lab_dispersion:v1"

# Taken from the research rather than chosen here.
BLOCK_LENGTH_MONTHS = 12
DEFAULT_PATHS = 2000          # the research runs 10,000 offline; this is interactive
MAX_PATHS = 10000
DEFAULT_HORIZON_YEARS = 10
MAX_HORIZON_YEARS = 30

# Below this the resampling pool is too small to be resampling rather than
# repetition — a bootstrap over two blocks is two answers with noise on top.
MIN_MONTHS_TO_BOOTSTRAP = 60

PERCENTILES = (0.05, 0.25, 0.50, 0.75, 0.95)

CANNOT_DRAW = (
    "A bootstrap can only resample regimes the record contains. This one is "
    "drawn from the instrument history, which holds a single crash and a single "
    "inflation shock — so it will keep drawing those and will never draw a lost "
    "decade, a banking failure or a sovereign default. Those live in the century "
    "horizon, not here."
)

REFUSALS = (
    "This is dispersion, not a forecast. The historical return level is removed "
    "before resampling, so the spread is around the return you assumed — the "
    "engine has no view on where the middle lands.",
    "No probability is attached to any path or band. A percentile here describes "
    "the resampled distribution, not the likelihood of anything happening.",
)


def _series(asset_ids: list[str]) -> dict[str, dict[str, float]]:
    if not asset_ids:
        return {}
    eng = get_engine()
    placeholders = ", ".join(f":a{i}" for i in range(len(asset_ids)))
    params = {f"a{i}": a for i, a in enumerate(asset_ids)}
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT asset_id, month, total_return FROM lab_asset_return_monthly "
                f"WHERE asset_id IN ({placeholders}) ORDER BY month"
            ),
            params,
        ).fetchall()
    out: dict[str, dict[str, float]] = {}
    for r in rows:
        m = r._mapping
        out.setdefault(m["asset_id"], {})[m["month"]] = float(m["total_return"])
    return out


def _percentile(sorted_values: list[float], q: float) -> float:
    if not sorted_values:
        return float("nan")
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    low, high = math.floor(pos), math.ceil(pos)
    if low == high:
        return sorted_values[int(pos)]
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (pos - low)


def run_dispersion(
    weights: dict[str, float],
    assumed_annual_return: float,
    horizon_years: int = DEFAULT_HORIZON_YEARS,
    paths: int = DEFAULT_PATHS,
    seed: int = 20260824,
) -> dict:
    """The spread of outcomes around an assumed return. Never raises.

    `assumed_annual_return` is the caller's. The engine contributes only the
    shape around it.
    """
    try:
        catalogue = {a["asset_id"]: a for a in list_assets()}
        if not catalogue:
            return {"ok": False, "error": "no_assets_ingested"}

        held = {a: float(w) for a, w in (weights or {}).items() if float(w) > 1e-6}
        if not held:
            return {"ok": False, "error": "no_weights"}
        unknown = [a for a in held if a not in catalogue]
        if unknown:
            return {"ok": False, "error": "unknown_asset", "unknown": unknown}
        if abs(sum(held.values()) - 1.0) > 1e-3:
            return {"ok": False, "error": "weights_do_not_sum_to_one", "total": round(sum(held.values()), 6)}
        if not (0 < horizon_years <= MAX_HORIZON_YEARS):
            return {"ok": False, "error": "horizon_out_of_range", "supported": f"1 to {MAX_HORIZON_YEARS}"}
        paths = max(200, min(int(paths), MAX_PATHS))

        series = _series(sorted(set(held) | {CASH_ASSET}))
        missing = [a for a in held if not series.get(a)]
        if missing:
            return {"ok": False, "error": "series_unavailable", "missing": missing}

        common = set(series[list(held)[0]])
        for asset in list(held)[1:]:
            common &= set(series[asset])
        months = sorted(common)
        if len(months) < MIN_MONTHS_TO_BOOTSTRAP:
            return {
                "ok": False, "error": "history_too_short_to_bootstrap",
                "detail": (
                    f"{len(months)} overlapping months. Below {MIN_MONTHS_TO_BOOTSTRAP} "
                    "this is repetition with noise rather than resampling."
                ),
                "months": len(months),
            }

        # The portfolio's own monthly path, then the level removed. Subtracting
        # the mean is what turns this from a forecast into a dispersion.
        path = [sum(held[a] * series[a][m] for a in held) for m in months]
        mean = sum(path) / len(path)
        demeaned = [r - mean for r in path]

        # Shared blocks: one index draw serves every asset, because the
        # portfolio path was built jointly before demeaning.
        blocks = [
            demeaned[i:i + BLOCK_LENGTH_MONTHS]
            for i in range(len(demeaned) - BLOCK_LENGTH_MONTHS + 1)
        ]
        if not blocks:
            return {"ok": False, "error": "no_blocks"}

        monthly_assumed = (1.0 + assumed_annual_return) ** (1.0 / MONTHS_PER_YEAR) - 1.0
        total_months = horizon_years * MONTHS_PER_YEAR
        rng = random.Random(seed)

        terminals: list[float] = []
        worst_drawdowns: list[float] = []
        for _ in range(paths):
            wealth, peak, trough = 1.0, 1.0, 0.0
            drawn = 0
            while drawn < total_months:
                block = blocks[rng.randrange(len(blocks))]
                for deviation in block:
                    if drawn >= total_months:
                        break
                    wealth *= (1.0 + monthly_assumed + deviation)
                    peak = max(peak, wealth)
                    trough = min(trough, wealth / peak - 1.0)
                    drawn += 1
            terminals.append(wealth)
            worst_drawdowns.append(trough)

        terminals.sort()
        worst_drawdowns.sort()
        annualised = sorted(t ** (1.0 / horizon_years) - 1.0 for t in terminals)

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "assumed_annual_return": assumed_annual_return,
            "horizon_years": horizon_years,
            "paths": paths,
            "method": {
                "block_length_months": BLOCK_LENGTH_MONTHS,
                "shared_cross_sleeve_blocks": True,
                "historical_return_level_removed": True,
                "structural_cases_have_probabilities": False,
                "resampled_from": {
                    "first_month": months[0], "last_month": months[-1],
                    "months": len(months), "blocks": len(blocks),
                },
            },
            "terminal_multiple": {
                f"p{int(q * 100):02d}": round(_percentile(terminals, q), 4)
                for q in PERCENTILES
            },
            "annualised": {
                f"p{int(q * 100):02d}": round(_percentile(annualised, q), 6)
                for q in PERCENTILES
            },
            "worst_drawdown": {
                f"p{int(q * 100):02d}": round(_percentile(worst_drawdowns, q), 6)
                for q in PERCENTILES
            },
            "share_below_start": round(
                sum(1 for t in terminals if t < 1.0) / len(terminals), 6
            ),
            "is_forecast": False,
            "cannot_draw": CANNOT_DRAW,
            "refusals": list(REFUSALS),
        }
    except Exception as exc:
        log.exception("run_dispersion failed: %s", exc)
        return {"ok": False, "error": str(exc)}
