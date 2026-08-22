"""Pure measurements for QV doses applied to strategic frontier points."""

from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import mean, stdev

import numpy as np


PERIODS_PER_YEAR = 4


def compound(returns: Sequence[float]) -> float:
    wealth = 1.0
    for value in returns:
        if not math.isfinite(value) or value <= -1.0:
            raise ValueError("returns must be finite and greater than -100 percent")
        wealth *= 1.0 + value
    return wealth - 1.0


def drawdown_details(returns: Sequence[float]) -> dict[str, float | int | None]:
    wealth = peak = 1.0
    deepest = 0.0
    underwater = longest = 0
    trough_index: int | None = None
    for index, value in enumerate(returns):
        wealth *= 1.0 + value
        if wealth >= peak:
            peak = wealth
            underwater = 0
        else:
            underwater += 1
            longest = max(longest, underwater)
        drawdown = wealth / peak - 1.0
        if drawdown < deepest:
            deepest = drawdown
            trough_index = index
    return {
        "maximum_drawdown": deepest,
        "longest_underwater_quarters": longest,
        "trough_index": trough_index,
        "terminal_underwater_quarters": underwater,
    }


def metrics(returns: Sequence[float], cash: Sequence[float]) -> dict[str, float | int | None]:
    if len(returns) != len(cash) or len(returns) < 8:
        raise ValueError("returns and cash must have the same length and at least eight observations")
    values = np.asarray(returns, dtype=float)
    cash_values = np.asarray(cash, dtype=float)
    if np.any(values <= -1.0) or not np.all(np.isfinite(values)) or not np.all(np.isfinite(cash_values)):
        raise ValueError("invalid metric input")
    years = len(values) / PERIODS_PER_YEAR
    wealth = float(np.prod(1.0 + values))
    volatility = float(np.std(values, ddof=1) * math.sqrt(PERIODS_PER_YEAR))
    downside = values[values < 0]
    downside_deviation = float(np.sqrt(np.mean(np.square(downside))) * math.sqrt(PERIODS_PER_YEAR)) if len(downside) else 0.0
    excess = values - cash_values
    var_95 = float(np.quantile(values, 0.05, method="linear"))
    expected_shortfall = float(np.mean(values[values <= var_95]))
    result: dict[str, float | int | None] = {
        "observations": len(values),
        "years": years,
        "cagr": wealth ** (1.0 / years) - 1.0,
        "annualized_volatility": volatility,
        "cash_sharpe": float(np.mean(excess) / np.std(values, ddof=1) * math.sqrt(PERIODS_PER_YEAR)) if volatility else 0.0,
        "downside_deviation": downside_deviation,
        "quarterly_var_95": var_95,
        "quarterly_expected_shortfall_95": expected_shortfall,
        "worst_quarter": float(np.min(values)),
        "best_quarter": float(np.max(values)),
    }
    result.update(drawdown_details(returns))
    return result


def rolling_windows(returns: Sequence[float], years: int) -> dict[str, float | int | None]:
    width = years * PERIODS_PER_YEAR
    if len(returns) < width:
        return {"window_years": years, "overlapping_count": 0, "effective_nonoverlap_count": 0, "minimum_cagr": None, "median_cagr": None, "maximum_cagr": None, "positive_rate": None}
    values = []
    for start in range(len(returns) - width + 1):
        wealth = 1.0 + compound(returns[start:start + width])
        values.append(wealth ** (1.0 / years) - 1.0)
    return {
        "window_years": years,
        "overlapping_count": len(values),
        "effective_nonoverlap_count": len(returns) // width,
        "minimum_cagr": min(values),
        "median_cagr": float(np.median(values)),
        "maximum_cagr": max(values),
        "positive_rate": sum(value > 0 for value in values) / len(values),
    }


def block_bootstrap_metrics(
    returns: Sequence[float],
    cash: Sequence[float],
    *,
    seed: int,
    replicates: int = 2_000,
    block_length: int = 4,
) -> dict[str, object]:
    if len(returns) != len(cash) or len(returns) < block_length * 2:
        raise ValueError("bootstrap inputs are too short")
    if replicates < 100 or block_length < 1:
        raise ValueError("bootstrap settings are invalid")
    n = len(returns)
    starts = list(range(n - block_length + 1))
    rng = np.random.Generator(np.random.PCG64(seed))
    samples = {"cagr": [], "annualized_volatility": [], "maximum_drawdown": []}
    for _ in range(replicates):
        indices: list[int] = []
        while len(indices) < n:
            start = starts[int(rng.integers(0, len(starts)))]
            indices.extend(range(start, start + block_length))
        indices = indices[:n]
        result = metrics([returns[index] for index in indices], [cash[index] for index in indices])
        for field in samples:
            samples[field].append(float(result[field]))
    return {
        "replicates": replicates,
        "block_length_quarters": block_length,
        "intervals": {
            field: {
                "lower": float(np.quantile(values, 0.025, method="linear")),
                "upper": float(np.quantile(values, 0.975, method="linear")),
            }
            for field, values in samples.items()
        },
    }


def fit_factor_transport(active: Sequence[float], hml: Sequence[float], rmw: Sequence[float]) -> dict[str, float]:
    if not (len(active) == len(hml) == len(rmw)) or len(active) < 20:
        raise ValueError("factor transport requires at least 20 aligned observations")
    y = np.asarray(active, dtype=float)
    x = np.column_stack([np.ones(len(y)), np.asarray(hml, dtype=float), np.asarray(rmw, dtype=float)])
    coefficients, _, _, _ = np.linalg.lstsq(x, y, rcond=None)
    fitted = x @ coefficients
    residual = y - fitted
    total = float(np.sum(np.square(y - np.mean(y))))
    r_squared = 1.0 - float(np.sum(np.square(residual))) / total if total else 0.0
    return {
        "quarterly_intercept": float(coefficients[0]),
        "hml_loading": float(coefficients[1]),
        "rmw_loading": float(coefficients[2]),
        "r_squared": r_squared,
        "annualized_residual_volatility": float(np.std(residual, ddof=1) * math.sqrt(PERIODS_PER_YEAR)),
    }


def apply_active_overlay(base_return: float, equity_weight: float, dose: float, active_return: float) -> float:
    if not 0.0 <= dose <= 1.0 or not 0.0 <= equity_weight <= 1.0:
        raise ValueError("dose and equity weight must be in [0, 1]")
    result = base_return + equity_weight * dose * active_return
    if result <= -1.0 or not math.isfinite(result):
        raise ValueError("overlay produced an invalid return")
    return result


def active_summary(active: Sequence[float]) -> dict[str, float]:
    if len(active) < 8:
        raise ValueError("active summary requires at least eight quarters")
    annualized_mean = mean(active) * PERIODS_PER_YEAR
    annualized_tracking_error = stdev(active) * math.sqrt(PERIODS_PER_YEAR)
    standard_error = stdev(active) / math.sqrt(len(active)) * PERIODS_PER_YEAR
    return {
        "annualized_arithmetic_mean": annualized_mean,
        "annualized_tracking_error": annualized_tracking_error,
        "information_ratio": annualized_mean / annualized_tracking_error if annualized_tracking_error else 0.0,
        "annualized_mean_standard_error": standard_error,
        "normal_95_interval_lower": annualized_mean - 1.96 * standard_error,
        "normal_95_interval_upper": annualized_mean + 1.96 * standard_error,
    }
