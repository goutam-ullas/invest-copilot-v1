"""Pure exact-product outcome measurements for the frozen QV ETF baskets."""

from __future__ import annotations

import math
import random
from statistics import mean, stdev
from typing import Mapping, Sequence

from app.fund_policy.d5_qv_custom_us_shadow import DOSES, POINT_EQUITY


def eur_levels(usd: Mapping[str, float], usd_per_eur: Mapping[str, float]) -> dict[str, float]:
    return {
        day: value / usd_per_eur[day]
        for day, value in usd.items()
        if day in usd_per_eur and value > 0 and usd_per_eur[day] > 0
    }


def monthly_returns(levels: Mapping[str, Mapping[str, float]]) -> dict[str, list[float] | list[str]]:
    common = set.intersection(*(set(values) for values in levels.values()))
    month_ends: dict[str, str] = {}
    for day in sorted(common):
        month_ends[day[:7]] = day
    dates = [month_ends[key] for key in sorted(month_ends)]
    if len(dates) < 37:
        raise ValueError("at least thirty-six monthly return observations are required")
    result: dict[str, list[float] | list[str]] = {"dates": dates[1:]}
    for name, values in levels.items():
        result[name] = [values[end] / values[start] - 1 for start, end in zip(dates, dates[1:])]
    return result


def _drawdown(returns: Sequence[float]) -> float:
    wealth = peak = 1.0
    worst = 0.0
    for value in returns:
        wealth *= 1 + value
        peak = max(peak, wealth)
        worst = min(worst, wealth / peak - 1)
    return worst


def _compound(values: Sequence[float]) -> float:
    wealth = 1.0
    for value in values:
        wealth *= 1 + value
    return wealth - 1


def _bootstrap_active_interval(active: Sequence[float], seed: int = 20260818) -> list[float]:
    rng = random.Random(seed)
    n, block = len(active), min(12, len(active))
    estimates = []
    for _ in range(2000):
        sample = []
        while len(sample) < n:
            start = rng.randrange(n)
            sample.extend(active[(start + offset) % n] for offset in range(block))
        estimates.append(mean(sample[:n]) * 12)
    estimates.sort()
    return [estimates[49], estimates[1949]]


def measure_pair(
    dates: Sequence[str], left: Sequence[float], right: Sequence[float], benchmark: Sequence[float],
) -> dict[str, object]:
    if not (len(dates) == len(left) == len(right) == len(benchmark)):
        raise ValueError("aligned return lengths differ")
    candidate = [0.5 * a + 0.5 * b for a, b in zip(left, right, strict=True)]
    active = [value - base for value, base in zip(candidate, benchmark, strict=True)]
    annual_active = mean(active) * 12
    tracking_error = stdev(active) * math.sqrt(12)
    rolling_12 = [
        _compound(candidate[index - 12:index]) - _compound(benchmark[index - 12:index])
        for index in range(12, len(active) + 1)
    ]
    midpoint = len(active) // 2
    regimes = {}
    for name, start, end in (
        ("covid_shock", "2020-02", "2020-04"),
        ("inflation_repricing_2022", "2022-01", "2022-11"),
        ("post_2022", "2023-01", "2026-09"),
    ):
        indexes = [i for i, day in enumerate(dates) if start <= day[:7] < end]
        regimes[name] = {
            "candidate_return": _compound([candidate[i] for i in indexes]),
            "spyi_return": _compound([benchmark[i] for i in indexes]),
        } if indexes else None
    return {
        "first_month": dates[0][:7], "last_month": dates[-1][:7],
        "monthly_observations": len(active),
        "effective_nonoverlapping_3y_windows": len(active) // 36,
        "effective_nonoverlapping_10y_windows": len(active) // 120,
        "candidate_cagr": (1 + _compound(candidate)) ** (12 / len(candidate)) - 1,
        "spyi_cagr": (1 + _compound(benchmark)) ** (12 / len(benchmark)) - 1,
        "annualized_active_return": annual_active,
        "annualized_active_return_block_bootstrap_95_interval": _bootstrap_active_interval(active),
        "annualized_tracking_error": tracking_error,
        "information_ratio": annual_active / tracking_error if tracking_error else None,
        "candidate_annualized_volatility": stdev(candidate) * math.sqrt(12),
        "spyi_annualized_volatility": stdev(benchmark) * math.sqrt(12),
        "candidate_max_drawdown": _drawdown(candidate), "spyi_max_drawdown": _drawdown(benchmark),
        "worst_rolling_12m_active_return": min(rolling_12),
        "positive_active_month_rate": sum(value > 0 for value in active) / len(active),
        "first_half_annualized_active_return": mean(active[:midpoint]) * 12,
        "second_half_annualized_active_return": mean(active[midpoint:]) * 12,
        "regimes": regimes,
        "active_series": active,
    }


def frontier_doses(active: Sequence[float]) -> list[dict[str, float | str | int]]:
    rows = []
    for point, equity_weight in POINT_EQUITY.items():
        for dose in DOSES:
            scale = equity_weight * dose / 10_000
            scaled = [value * scale for value in active]
            rows.append({
                "point_id": point, "dose_bps_of_equity": dose,
                "satellite_nav_weight": scale,
                "annualized_active_return_contribution": mean(scaled) * 12,
                "annualized_tracking_error_contribution": stdev(scaled) * math.sqrt(12),
                "maximum_active_drawdown_contribution": _drawdown(scaled),
            })
    return rows
