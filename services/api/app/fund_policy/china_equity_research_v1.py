"""Pure calculations for China country and frontier research."""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence


AUTHORITY = {key: False for key in ("selection", "allocation", "deployment", "orders", "trades")}
FOCUS_POINTS = ("R08", "R10", "R12", "R14")
TARGET_CHINA_WEIGHTS = (0.0, 0.025, 0.05, 0.10, 0.15, 0.20)


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def tilt_dose_for_target(embedded_china_weight: float, target_china_weight: float) -> float:
    embedded = _finite(embedded_china_weight, "embedded China weight")
    target = _finite(target_china_weight, "target China weight")
    if not 0 <= embedded < 1 or not 0 <= target <= 1:
        raise ValueError("China weights are outside the feasible range")
    return (target - embedded) / (1 - embedded)


def portfolio_metrics(returns: Sequence[float], cash_returns: Sequence[float] | None = None) -> dict[str, float]:
    values = [_finite(value, "return") for value in returns]
    if len(values) < 24:
        raise ValueError("at least 24 monthly returns are required")
    wealth = 1.0
    peak = 1.0
    maximum_drawdown = 0.0
    for value in values:
        if value <= -1:
            raise ValueError("return must exceed -100%")
        wealth *= 1 + value
        peak = max(peak, wealth)
        maximum_drawdown = min(maximum_drawdown, wealth / peak - 1)
    years = len(values) / 12
    cagr = wealth ** (1 / years) - 1
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    volatility = math.sqrt(variance * 12)
    if cash_returns is None:
        excess = mean
    else:
        cash = [_finite(value, "cash return") for value in cash_returns]
        if len(cash) != len(values):
            raise ValueError("cash return length differs")
        excess = sum(value - risk_free for value, risk_free in zip(values, cash)) / len(values)
    sharpe = excess * 12 / volatility if volatility else 0.0
    return {
        "observations": len(values),
        "cagr": cagr,
        "annualized_volatility": volatility,
        "sharpe_vs_eur_cash": sharpe,
        "maximum_drawdown": maximum_drawdown,
        "cumulative_return": wealth - 1,
    }


def build_frontier_cell(
    base_sleeve_returns: Mapping[str, Sequence[float]],
    weights: Mapping[str, float],
    china_returns: Sequence[float],
    embedded_china_weight: float,
    target_china_weight: float,
) -> tuple[list[float], list[float], float]:
    sleeves = (
        "global_equity", "nominal_bonds", "inflation_linked_bonds",
        "gold", "broad_commodities", "cash",
    )
    if set(base_sleeve_returns) != set(sleeves) or set(weights) != set(sleeves):
        raise ValueError("frontier sleeves differ")
    lengths = {len(base_sleeve_returns[name]) for name in sleeves} | {len(china_returns)}
    if len(lengths) != 1:
        raise ValueError("frontier series lengths differ")
    dose = tilt_dose_for_target(embedded_china_weight, target_china_weight)
    base = []
    candidate = []
    for index in range(next(iter(lengths))):
        base_equity = _finite(base_sleeve_returns["global_equity"][index], "global equity return")
        candidate_equity = (1 - dose) * base_equity + dose * _finite(china_returns[index], "China return")
        base.append(sum(weights[name] * base_sleeve_returns[name][index] for name in sleeves))
        candidate.append(
            weights["global_equity"] * candidate_equity
            + sum(weights[name] * base_sleeve_returns[name][index] for name in sleeves if name != "global_equity")
        )
    return base, candidate, dose
