"""Pure measurements for long-history China equity research."""

from __future__ import annotations

import math
import random
from typing import Any, Mapping, Sequence


AUTHORITY = {key: False for key in ("selection", "allocation", "deployment", "orders", "trades")}


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def fixed_china_equity_returns(
    china_returns: Sequence[float],
    ex_china_returns: Sequence[float],
    target_china_weight: float,
) -> list[float]:
    target = _finite(target_china_weight, "target China weight")
    if not 0 <= target <= 1:
        raise ValueError("target China weight must lie in [0, 1]")
    if len(china_returns) != len(ex_china_returns):
        raise ValueError("China and ex-China return lengths differ")
    return [
        target * _finite(china, "China return")
        + (1 - target) * _finite(ex_china, "ex-China return")
        for china, ex_china in zip(china_returns, ex_china_returns)
    ]


def portfolio_returns(
    equity_returns: Sequence[float],
    other_sleeves: Mapping[str, Sequence[float]],
    weights: Mapping[str, float],
) -> list[float]:
    if set(other_sleeves) != set(weights) - {"global_equity"}:
        raise ValueError("sleeves and weights differ")
    if abs(sum(float(value) for value in weights.values()) - 1) > 1e-8:
        raise ValueError("weights must sum to one")
    lengths = {len(equity_returns)} | {len(values) for values in other_sleeves.values()}
    if len(lengths) != 1:
        raise ValueError("portfolio series lengths differ")
    return [
        weights["global_equity"] * _finite(equity_returns[index], "equity return")
        + sum(weights[name] * _finite(values[index], f"{name} return") for name, values in other_sleeves.items())
        for index in range(len(equity_returns))
    ]


def rolling_compound(returns: Sequence[float], months: int) -> list[float]:
    values = [_finite(value, "return") for value in returns]
    if months <= 0:
        raise ValueError("months must be positive")
    if len(values) < months:
        return []
    output = []
    for start in range(len(values) - months + 1):
        wealth = 1.0
        for value in values[start:start + months]:
            if value <= -1:
                raise ValueError("return must exceed -100%")
            wealth *= 1 + value
        output.append(wealth - 1)
    return output


def performance_metrics(
    returns: Sequence[float],
    cash_returns: Sequence[float] | None = None,
    inflation_returns: Sequence[float] | None = None,
) -> dict[str, Any]:
    values = [_finite(value, "return") for value in returns]
    if len(values) < 24:
        raise ValueError("at least 24 monthly returns are required")
    wealth = 1.0
    peak = 1.0
    drawdowns = []
    underwater = 0
    longest_underwater = 0
    for value in values:
        if value <= -1:
            raise ValueError("return must exceed -100%")
        wealth *= 1 + value
        peak = max(peak, wealth)
        drawdown = wealth / peak - 1
        drawdowns.append(drawdown)
        if drawdown < -1e-12:
            underwater += 1
            longest_underwater = max(longest_underwater, underwater)
        else:
            underwater = 0
    years = len(values) / 12
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    volatility = math.sqrt(variance * 12)
    downside = [min(value, 0.0) for value in values]
    downside_deviation = math.sqrt(sum(value * value for value in downside) / len(values) * 12)
    if cash_returns is None:
        sharpe = mean * 12 / volatility if volatility else 0.0
        sharpe_label = "return_to_volatility_no_cash_history"
    else:
        cash = [_finite(value, "cash return") for value in cash_returns]
        if len(cash) != len(values):
            raise ValueError("cash return length differs")
        excess = sum(value - risk_free for value, risk_free in zip(values, cash)) / len(values)
        sharpe = excess * 12 / volatility if volatility else 0.0
        sharpe_label = "sharpe_vs_eur_cash"
    sorted_values = sorted(values)
    tail_count = max(1, math.ceil(0.05 * len(sorted_values)))
    result: dict[str, Any] = {
        "observations": len(values),
        "years": years,
        "cagr": wealth ** (1 / years) - 1,
        "annualized_volatility": volatility,
        "return_to_risk": sharpe,
        "return_to_risk_convention": sharpe_label,
        "maximum_drawdown": min(drawdowns),
        "downside_deviation": downside_deviation,
        "monthly_expected_shortfall_95": sum(sorted_values[:tail_count]) / tail_count,
        "longest_underwater_months": longest_underwater,
        "rolling_outcomes": {},
    }
    for years_window in (1, 3, 5, 10):
        outcomes = rolling_compound(values, years_window * 12)
        result["rolling_outcomes"][f"{years_window}y"] = {
            "overlapping_windows": len(outcomes),
            "approximate_independent_windows": len(values) // (years_window * 12),
            "worst_cumulative_return": min(outcomes) if outcomes else None,
            "median_cumulative_return": sorted(outcomes)[len(outcomes) // 2] if outcomes else None,
        }
    if inflation_returns is not None:
        inflation = [_finite(value, "inflation return") for value in inflation_returns]
        if len(inflation) != len(values):
            raise ValueError("inflation return length differs")
        real = [(1 + value) / (1 + cpi) - 1 for value, cpi in zip(values, inflation)]
        result["real_rolling_outcomes"] = {}
        for years_window in (5, 10):
            outcomes = rolling_compound(real, years_window * 12)
            result["real_rolling_outcomes"][f"{years_window}y"] = {
                "overlapping_windows": len(outcomes),
                "approximate_independent_windows": len(values) // (years_window * 12),
                "worst_cumulative_return": min(outcomes) if outcomes else None,
                "median_cumulative_return": sorted(outcomes)[len(outcomes) // 2] if outcomes else None,
            }
    return result


def block_bootstrap_annualized_mean_difference(
    candidate_returns: Sequence[float],
    control_returns: Sequence[float],
    *,
    block_months: int = 12,
    resamples: int = 1999,
    seed: int = 0,
) -> dict[str, float | int]:
    candidate = [_finite(value, "candidate return") for value in candidate_returns]
    control = [_finite(value, "control return") for value in control_returns]
    if len(candidate) != len(control) or len(candidate) < block_months * 2:
        raise ValueError("paired bootstrap requires equal histories of at least two blocks")
    if block_months <= 0 or resamples < 99:
        raise ValueError("invalid bootstrap configuration")
    differences = [left - right for left, right in zip(candidate, control)]
    randomizer = random.Random(seed)
    estimates = []
    for _ in range(resamples):
        sampled = []
        while len(sampled) < len(differences):
            start = randomizer.randrange(len(differences))
            sampled.extend(differences[(start + offset) % len(differences)] for offset in range(block_months))
        estimates.append(sum(sampled[:len(differences)]) / len(differences) * 12)
    estimates.sort()

    def quantile(probability: float) -> float:
        index = round((len(estimates) - 1) * probability)
        return estimates[index]

    return {
        "block_months": block_months,
        "resamples": resamples,
        "observed_annualized_arithmetic_difference": sum(differences) / len(differences) * 12,
        "p05": quantile(0.05),
        "median": quantile(0.50),
        "p95": quantile(0.95),
    }
