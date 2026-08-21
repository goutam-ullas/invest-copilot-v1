"""Pure portfolio mechanics for the V20 global-equity architecture tournament."""

from __future__ import annotations

import math
import random
from statistics import mean, stdev
from typing import Mapping, Sequence


def architecture_grid() -> list[dict[str, float | str]]:
    rows = []
    for us in range(40, 71, 5):
        for em in range(5, 21, 5):
            for small in range(0, 16, 5):
                developed_ex_us = 100 - us - em - small
                if developed_ex_us < 10:
                    continue
                rows.append({
                    "architecture_id": f"US{us:02d}_DX{developed_ex_us:02d}_EM{em:02d}_SC{small:02d}",
                    "US_LARGE": us / 100, "DEVELOPED_EX_US": developed_ex_us / 100,
                    "EMERGING": em / 100, "US_SMALL": small / 100,
                })
    return rows


def annual_rebalanced_returns(
    months: Sequence[str], component_returns: Mapping[str, Sequence[float]],
    target: Mapping[str, float], *, trading_cost_bps: float = 10.0,
) -> tuple[list[float], float]:
    if set(component_returns) != set(target) or not months:
        raise ValueError("component and target identities must align")
    if abs(sum(target.values()) - 1) > 1e-10:
        raise ValueError("target must sum to one")
    if any(len(values) != len(months) for values in component_returns.values()):
        raise ValueError("monthly series must align")
    weights = dict(target)
    output, total_turnover = [], 0.0
    previous_year = months[0][:4]
    for index, month in enumerate(months):
        cost = 0.0
        if month[:4] != previous_year:
            turnover = 0.5 * sum(abs(target[name] - weights[name]) for name in target)
            total_turnover += turnover
            cost = turnover * trading_cost_bps / 10_000
            weights = dict(target)
            previous_year = month[:4]
        gross = sum(weights[name] * component_returns[name][index] for name in target)
        output.append(gross - cost)
        ending = {name: weights[name] * (1 + component_returns[name][index]) for name in target}
        denominator = sum(ending.values())
        weights = {name: value / denominator for name, value in ending.items()}
    return output, total_turnover / max(1, len(set(month[:4] for month in months)) - 1)


def _compound(values: Sequence[float]) -> float:
    return math.prod(1 + value for value in values) - 1


def _drawdown(values: Sequence[float]) -> float:
    wealth = peak = 1.0
    worst = 0.0
    for value in values:
        wealth *= 1 + value
        peak = max(peak, wealth)
        worst = min(worst, wealth / peak - 1)
    return worst


def _bootstrap(active: Sequence[float], seed: int) -> list[float]:
    rng = random.Random(seed)
    block, count = min(12, len(active)), len(active)
    estimates = []
    for _ in range(2000):
        sample = []
        while len(sample) < count:
            start = rng.randrange(count)
            sample.extend(active[(start + offset) % count] for offset in range(block))
        estimates.append(mean(sample[:count]) * 12)
    estimates.sort()
    return [estimates[49], estimates[1949]]


def measure(
    candidate: Sequence[float], benchmark: Sequence[float], *, seed: int = 20260819,
) -> dict[str, float | int | list[float] | bool]:
    if len(candidate) != len(benchmark) or len(candidate) < 60:
        raise ValueError("at least sixty aligned monthly returns required")
    active = [left - right for left, right in zip(candidate, benchmark, strict=True)]
    midpoint = len(active) // 2
    candidate_cagr = (1 + _compound(candidate)) ** (12 / len(candidate)) - 1
    benchmark_cagr = (1 + _compound(benchmark)) ** (12 / len(benchmark)) - 1
    interval = _bootstrap(active, seed)
    candidate_vol = stdev(candidate) * math.sqrt(12)
    benchmark_vol = stdev(benchmark) * math.sqrt(12)
    candidate_dd, benchmark_dd = _drawdown(candidate), _drawdown(benchmark)
    rolling = [_compound(candidate[index - 36:index]) for index in range(36, len(candidate) + 1)]
    result = {
        "observations": len(candidate), "candidate_cagr": candidate_cagr,
        "benchmark_cagr": benchmark_cagr, "annualized_active_return": mean(active) * 12,
        "active_return_block_bootstrap_95_interval": interval,
        "annualized_tracking_error": stdev(active) * math.sqrt(12),
        "candidate_volatility": candidate_vol, "benchmark_volatility": benchmark_vol,
        "candidate_max_drawdown": candidate_dd, "benchmark_max_drawdown": benchmark_dd,
        "worst_rolling_3y_return": min(rolling),
        "first_half_annualized_active_return": mean(active[:midpoint]) * 12,
        "second_half_annualized_active_return": mean(active[midpoint:]) * 12,
    }
    result["robust_challenger"] = bool(
        candidate_cagr > benchmark_cagr
        and result["first_half_annualized_active_return"] > 0
        and result["second_half_annualized_active_return"] > 0
        and candidate_vol <= benchmark_vol + 0.01
        and candidate_dd >= benchmark_dd - 0.02
        and interval[0] >= -0.01
    )
    return result


def pareto_ids(rows: Sequence[Mapping[str, float | str | bool]]) -> list[str]:
    """Return architectures not dominated on CAGR, volatility, and drawdown."""
    result = []
    for row in rows:
        dominated = False
        for other in rows:
            if other is row:
                continue
            no_worse = (
                float(other["candidate_cagr"]) >= float(row["candidate_cagr"])
                and float(other["candidate_volatility"]) <= float(row["candidate_volatility"])
                and float(other["candidate_max_drawdown"]) >= float(row["candidate_max_drawdown"])
            )
            strictly_better = (
                float(other["candidate_cagr"]) > float(row["candidate_cagr"])
                or float(other["candidate_volatility"]) < float(row["candidate_volatility"])
                or float(other["candidate_max_drawdown"]) > float(row["candidate_max_drawdown"])
            )
            if no_worse and strictly_better:
                dominated = True
                break
        if not dominated:
            result.append(str(row["architecture_id"]))
    return sorted(result)
