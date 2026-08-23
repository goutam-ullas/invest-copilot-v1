"""Pure calculations for the frozen V15 proxy frontier-shift test."""

from __future__ import annotations

import math
from typing import Mapping, Sequence

import numpy as np


WEIGHT_LADDER = (0.05, 0.10, 0.20, 0.35, 0.50)


def substitute_weights(
    base: Mapping[str, float], *, candidate: str, funding_sleeve: str, candidate_weight: float
) -> dict[str, float]:
    if candidate in base or funding_sleeve not in base:
        raise ValueError("candidate or funding sleeve is invalid")
    if candidate_weight not in WEIGHT_LADDER or candidate_weight > float(base[funding_sleeve]) + 1e-12:
        raise ValueError("candidate weight is outside the frozen funded ladder")
    result = {key: float(value) for key, value in base.items()}
    result[funding_sleeve] -= candidate_weight
    result[candidate] = candidate_weight
    if min(result.values()) < -1e-12 or not math.isclose(sum(result.values()), 1.0, abs_tol=1e-12):
        raise ValueError("substitution produced invalid weights")
    return result


def portfolio_returns(weights: Mapping[str, float], returns: Mapping[str, Sequence[float]]) -> np.ndarray:
    if set(weights) != set(returns):
        raise ValueError("weight and return sleeves differ")
    arrays = {key: np.asarray(value, dtype=float) for key, value in returns.items()}
    lengths = {len(value) for value in arrays.values()}
    if len(lengths) != 1 or not lengths or next(iter(lengths)) < 2:
        raise ValueError("return arrays differ or are too short")
    output = sum(float(weights[key]) * arrays[key] for key in weights)
    if not np.all(np.isfinite(output)):
        raise ValueError("portfolio return is nonfinite")
    return output


def annualized_volatility(returns: Sequence[float]) -> float:
    values = np.asarray(returns, dtype=float)
    return float(np.std(values, ddof=1) * math.sqrt(12.0))


def performance_metrics(returns: Sequence[float]) -> dict[str, float | int]:
    values = np.asarray(returns, dtype=float)
    if len(values) < 2 or not np.all(np.isfinite(values)) or np.any(values <= -1.0):
        raise ValueError("metric returns are invalid")
    wealth = np.cumprod(1.0 + values)
    peaks = np.maximum.accumulate(np.concatenate(([1.0], wealth)))
    drawdowns = np.concatenate(([1.0], wealth)) / peaks - 1.0
    tail_count = max(1, math.ceil(len(values) * 0.05))
    return {
        "observations": len(values),
        "annualized_geometric_return": float(wealth[-1] ** (12.0 / len(values)) - 1.0),
        "annualized_volatility": annualized_volatility(values),
        "maximum_drawdown": float(np.min(drawdowns)),
        "monthly_expected_shortfall_5pct": float(np.mean(np.sort(values)[:tail_count])),
        "worst_month": float(np.min(values)),
        "cumulative_return": float(wealth[-1] - 1.0),
    }


def match_risk_with_cash(
    raw_weights: Mapping[str, float],
    returns: Mapping[str, Sequence[float]],
    target_volatility: float,
    *,
    tolerance: float = 0.0025,
) -> dict[str, object]:
    if "cash" not in raw_weights or target_volatility < 0:
        raise ValueError("cash or target volatility is invalid")
    noncash = 1.0 - float(raw_weights["cash"])
    if noncash <= 0:
        raise ValueError("raw portfolio contains no risk assets")
    maximum = 1.0 / noncash
    upper_tick = int(math.floor(maximum * 1000.0 + 1e-12))
    best = None
    for tick in range(upper_tick + 1):
        multiplier = tick / 1000.0
        weights = {
            key: (1.0 - multiplier * noncash if key == "cash" else multiplier * float(value))
            for key, value in raw_weights.items()
        }
        values = portfolio_returns(weights, returns)
        volatility = annualized_volatility(values)
        turnover = 0.5 * sum(abs(weights[key] - float(raw_weights[key])) for key in weights)
        item = (abs(volatility - target_volatility), turnover, tick, weights, values, volatility)
        if best is None or item[:3] < best[:3]:
            best = item
    assert best is not None
    difference, turnover, tick, weights, values, volatility = best
    return {
        "status": "MATCHED_RISK" if difference <= tolerance else "UNAVAILABLE_NOT_MATCHED_RISK",
        "multiplier": tick / 1000.0,
        "weights": weights,
        "returns": values,
        "annualized_volatility": volatility,
        "volatility_difference": difference,
        "turnover_from_raw": turnover,
    }


def disposition(base: Mapping[str, float], matched: Mapping[str, float], *, matched_status: str) -> str:
    if matched_status != "MATCHED_RISK":
        return "UNAVAILABLE_NOT_MATCHED_RISK"
    return_gain = float(matched["annualized_geometric_return"]) - float(base["annualized_geometric_return"])
    drawdown_gain = float(matched["maximum_drawdown"]) - float(base["maximum_drawdown"])
    tail_gain = float(matched["monthly_expected_shortfall_5pct"]) - float(base["monthly_expected_shortfall_5pct"])
    if return_gain >= 0.0025 and drawdown_gain >= -0.02 and tail_gain >= -0.0025:
        return "ADVANCE_EXACT_PRODUCT_DILIGENCE"
    if drawdown_gain >= 0.03 or tail_gain >= 0.005:
        return "ADVANCE_DEFENSIVE_ROLE_ONLY"
    return "NO_PROXY_FRONTIER_IMPROVEMENT"


__all__ = (
    "WEIGHT_LADDER",
    "annualized_volatility",
    "disposition",
    "match_risk_with_cash",
    "performance_metrics",
    "portfolio_returns",
    "substitute_weights",
)
