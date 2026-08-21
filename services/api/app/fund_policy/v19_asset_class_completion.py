"""Pure measurements for the V19 asset-class completion audit."""

from __future__ import annotations

import math
from statistics import mean, stdev
from typing import Mapping, Sequence


def returns(levels: Sequence[float]) -> list[float]:
    if len(levels) < 2 or any(not math.isfinite(x) or x <= 0 for x in levels):
        raise ValueError("positive finite levels required")
    return [levels[i] / levels[i - 1] - 1 for i in range(1, len(levels))]


def eur_returns(usd_levels: Sequence[float], usd_per_eur: Sequence[float]) -> list[float]:
    if len(usd_levels) != len(usd_per_eur):
        raise ValueError("FX and asset levels must align")
    return returns([asset / fx for asset, fx in zip(usd_levels, usd_per_eur, strict=True)])


def max_drawdown(series: Sequence[float]) -> float:
    wealth = peak = 1.0
    worst = 0.0
    for value in series:
        wealth *= 1 + value
        peak = max(peak, wealth)
        worst = min(worst, wealth / peak - 1)
    return worst


def annualized_return(series: Sequence[float]) -> float:
    wealth = math.prod(1 + value for value in series)
    return wealth ** (12 / len(series)) - 1


def metrics(series: Sequence[float]) -> dict[str, float]:
    if len(series) < 24:
        raise ValueError("at least 24 monthly returns required")
    ordered = sorted(series)
    tail = ordered[: max(1, math.ceil(len(ordered) * 0.05))]
    return {
        "annualized_return": annualized_return(series),
        "annualized_volatility": stdev(series) * math.sqrt(12),
        "maximum_drawdown": max_drawdown(series),
        "monthly_expected_shortfall_95": mean(tail),
    }


def ordinary_least_squares(y: Sequence[float], factors: Sequence[Sequence[float]]) -> dict:
    """Return OLS coefficients and residual diagnostics using numpy's stable solver."""
    if not factors or any(len(row) != len(factors[0]) for row in factors):
        raise ValueError("rectangular factor matrix required")
    if len(y) != len(factors) or len(y) < 24:
        raise ValueError("aligned observations required")
    import numpy as np

    matrix = np.asarray([[1.0, *row] for row in factors], dtype=float)
    target = np.asarray(y, dtype=float)
    beta, _, _, _ = np.linalg.lstsq(matrix, target, rcond=None)
    fitted = np.asarray([
        float(beta[0]) + sum(float(coefficient) * float(value) for coefficient, value in zip(beta[1:], row, strict=True))
        for row in factors
    ])
    residual = target - fitted
    total = float(((target - target.mean()) ** 2).sum())
    r_squared = 1 - float((residual ** 2).sum()) / total if total else 1.0
    return {
        "monthly_alpha": float(beta[0]),
        "factor_betas": [float(value) for value in beta[1:]],
        "r_squared": r_squared,
        "residual_annualized_volatility": float(residual.std(ddof=1) * math.sqrt(12)),
    }


def replacement_test(
    parent: Sequence[float], candidate: Sequence[float], context: Mapping[str, Sequence[float]],
    *, dose: float = 0.05, annual_cost_bps: float = 30.0,
) -> dict:
    """Measure a fixed candidate-for-parent replacement without optimizing its dose."""
    if not 0 < dose <= 0.05 or len(parent) != len(candidate):
        raise ValueError("invalid fixed-dose test")
    cost = annual_cost_bps / 10_000 / 12
    incremental = [dose * (new - old) - cost * dose for new, old in zip(candidate, parent, strict=True)]
    midpoint = len(incremental) // 2
    return {
        "dose_of_nav": dose,
        "annual_cost_bps_on_candidate_weight": annual_cost_bps,
        "annualized_incremental_return": mean(incremental) * 12,
        "annualized_incremental_tracking_error": stdev(incremental) * math.sqrt(12),
        "first_half_annualized_incremental_return": mean(incremental[:midpoint]) * 12,
        "second_half_annualized_incremental_return": mean(incremental[midpoint:]) * 12,
        "incremental_maximum_drawdown": max_drawdown(incremental),
        "context_correlations": {
            name: _correlation(candidate, values) for name, values in context.items()
        },
    }


def _correlation(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or len(left) < 2:
        raise ValueError("aligned correlation inputs required")
    l_mu, r_mu = mean(left), mean(right)
    numerator = sum((l - l_mu) * (r - r_mu) for l, r in zip(left, right, strict=True))
    denominator = math.sqrt(sum((l - l_mu) ** 2 for l in left) * sum((r - r_mu) ** 2 for r in right))
    return numerator / denominator if denominator else 0.0


def disposition(regression: Mapping[str, float], replacement: Mapping[str, float]) -> str:
    """Precommitted class screen; passing only permits exact-product follow-up."""
    both_halves = (
        replacement["first_half_annualized_incremental_return"] > 0
        and replacement["second_half_annualized_incremental_return"] > 0
    )
    distinct = regression["r_squared"] <= 0.70 and regression["residual_annualized_volatility"] >= 0.03
    return "SURVIVES_FOR_EXACT_PRODUCT_RESEARCH" if both_halves and distinct else "REJECTED_AS_STRATEGIC_ADDITION"
