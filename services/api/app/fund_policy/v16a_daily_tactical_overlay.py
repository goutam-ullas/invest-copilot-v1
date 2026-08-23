"""Pure V16A unlevered daily tactical-overlay kernels."""

from __future__ import annotations

import hashlib
import json
import math
import random
from bisect import bisect_right
from collections import defaultdict
from datetime import date
from statistics import mean, stdev
from typing import Sequence


WARMUP = 253
PRIMARY_COST_BPS = 10.0
DOUBLED_COST_BPS = 20.0
RANDOM_SEED = 160122
FREQUENCIES = ("DAILY", "WEEKLY", "MONTHLY")


def align_cash_returns(
    asset_dates: Sequence[date], cash_dates: Sequence[date], cash_levels: Sequence[float], max_age_days: int = 10
) -> list[float]:
    """Align a capitalizing cash level to asset intervals without looking forward."""
    if len(cash_dates) != len(cash_levels) or not cash_dates:
        raise ValueError("cash history lengths differ or are empty")
    if any(cash_dates[index] <= cash_dates[index - 1] for index in range(1, len(cash_dates))):
        raise ValueError("cash dates must be strictly increasing")
    if any(not math.isfinite(value) or value <= 0 for value in cash_levels):
        raise ValueError("cash levels must be finite and positive")

    def lookup(day: date) -> float:
        index = bisect_right(cash_dates, day) - 1
        if index < 0 or (day - cash_dates[index]).days > max_age_days:
            raise ValueError(f"no timely cash level for {day.isoformat()}")
        return cash_levels[index]

    endpoints = [lookup(day) for day in asset_dates]
    return [0.0] + [endpoints[index] / endpoints[index - 1] - 1 for index in range(1, len(endpoints))]


def cumulative_return(values: Sequence[float]) -> float:
    return math.prod(1 + value for value in values) - 1


def stress_metrics(values: Sequence[float], cash_returns: Sequence[float]) -> dict[str, float]:
    result = metrics(values, cash_returns)
    return {
        "cumulative_return": cumulative_return(values),
        "annualized_volatility": result["annualized_volatility"],
        "maximum_drawdown": result["maximum_drawdown"],
        "expected_shortfall_5pct": result["expected_shortfall_5pct"],
    }


def stress_pass(candidate: dict[str, float], buy_hold: dict[str, float]) -> tuple[bool, dict[str, float]]:
    def improvement(candidate_value: float, baseline_value: float) -> float:
        return 0.0 if baseline_value == 0 else 1 - abs(candidate_value) / abs(baseline_value)

    drawdown = improvement(candidate["maximum_drawdown"], buy_hold["maximum_drawdown"])
    expected_shortfall = improvement(
        candidate["expected_shortfall_5pct"], buy_hold["expected_shortfall_5pct"]
    )
    details = {
        "drawdown_improvement": drawdown,
        "expected_shortfall_improvement": expected_shortfall,
        "cumulative_return_shortfall": buy_hold["cumulative_return"] - candidate["cumulative_return"],
    }
    passed = (
        (drawdown >= 0.10 or expected_shortfall >= 0.10)
        and details["cumulative_return_shortfall"] <= 0.05
        and drawdown >= -0.05
        and expected_shortfall >= -0.05
    )
    return passed, details


def annual_log_differences(
    dates: Sequence[date], candidate: Sequence[float], baseline: Sequence[float]
) -> list[float]:
    if not (len(dates) == len(candidate) == len(baseline)):
        raise ValueError("annual inference inputs differ")
    grouped: dict[int, list[float]] = defaultdict(list)
    for day, candidate_return, baseline_return in zip(dates, candidate, baseline, strict=True):
        grouped[day.year].append(math.log1p(candidate_return) - math.log1p(baseline_return))
    return [sum(values) for _, values in sorted(grouped.items()) if len(values) >= 200]


def sign_flip_pvalue(values: Sequence[float], seed: int, trials: int = 50_000) -> float:
    if len(values) < 8 or mean(values) <= 0:
        return 1.0
    rng = random.Random(seed)
    exceed = 1
    observed = mean(values)
    for _ in range(trials):
        draw = mean(value if rng.random() < 0.5 else -value for value in values)
        exceed += draw >= observed
    return exceed / (trials + 1)


def holm_adjust(pvalues: dict[str, float]) -> dict[str, float]:
    ordered = sorted(pvalues, key=pvalues.get)
    adjusted: dict[str, float] = {}
    running = 0.0
    for index, key in enumerate(ordered):
        running = max(running, min(1.0, (len(ordered) - index) * pvalues[key]))
        adjusted[key] = running
    return adjusted


def canonical_sha256(payload: object) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


def validate_panel(
    dates: Sequence[date], prices: Sequence[float], cash_returns: Sequence[float]
) -> None:
    if not (len(dates) == len(prices) == len(cash_returns)):
        raise ValueError("panel lengths differ")
    if len(dates) <= WARMUP:
        raise ValueError("insufficient observations")
    if any(dates[index] <= dates[index - 1] for index in range(1, len(dates))):
        raise ValueError("dates must be strictly increasing")
    if any(not math.isfinite(value) or value <= 0 for value in prices):
        raise ValueError("prices must be finite and positive")
    if any(not math.isfinite(value) or value <= -1 for value in cash_returns):
        raise ValueError("cash returns must be finite and greater than -100 percent")


def daily_hysteresis_signal(prices: Sequence[float]) -> list[int]:
    """State at index i uses only prices through i and applies after index i."""
    state = 0
    output: list[int] = []
    for index, price in enumerate(prices):
        if index < WARMUP - 1:
            output.append(0)
            continue
        momentum = price / prices[index - 252] - 1
        moving_average = mean(prices[index - 199 : index + 1])
        confirmations = int(momentum > 0) + int(price > moving_average)
        if confirmations == 2:
            state = 1
        elif confirmations == 0:
            state = 0
        output.append(state)
    return output


def _decision_day(dates: Sequence[date], index: int, frequency: str) -> bool:
    if frequency == "DAILY":
        return True
    if index == len(dates) - 1:
        return True
    current, following = dates[index], dates[index + 1]
    if frequency == "WEEKLY":
        return current.isocalendar()[:2] != following.isocalendar()[:2]
    if frequency == "MONTHLY":
        return (current.year, current.month) != (following.year, following.month)
    raise ValueError("unsupported frequency")


def sampled_positions(
    dates: Sequence[date], daily_signal: Sequence[int], frequency: str
) -> list[int]:
    if len(dates) != len(daily_signal):
        raise ValueError("signal length differs")
    if frequency not in FREQUENCIES:
        raise ValueError("unsupported frequency")
    positions = [0] * len(dates)
    current = 0
    for return_index in range(1, len(dates)):
        decision_index = return_index - 1
        if _decision_day(dates, decision_index, frequency):
            current = int(daily_signal[decision_index])
        positions[return_index] = current
    return positions


def matched_random_positions(positions: Sequence[int], seed: int = RANDOM_SEED) -> list[int]:
    """Shuffle same-state run lengths while preserving exposure and transitions."""
    if not positions:
        return []
    runs: list[tuple[int, int]] = []
    state, length = int(positions[0]), 1
    for value in positions[1:]:
        value = int(value)
        if value == state:
            length += 1
        else:
            runs.append((state, length))
            state, length = value, 1
    runs.append((state, length))
    lengths = {0: [length for state, length in runs if state == 0],
               1: [length for state, length in runs if state == 1]}
    rng = random.Random(seed)
    rng.shuffle(lengths[0]); rng.shuffle(lengths[1])
    offsets = {0: 0, 1: 0}
    output: list[int] = []
    for state, _ in runs:
        length = lengths[state][offsets[state]]
        offsets[state] += 1
        output.extend([state] * length)
    return output


def strategy_returns(
    prices: Sequence[float],
    cash_returns: Sequence[float],
    positions: Sequence[int],
    cost_bps: float,
) -> tuple[list[float], list[float], list[float]]:
    if not (len(prices) == len(cash_returns) == len(positions)):
        raise ValueError("return input lengths differ")
    returns, costs, asset_returns = [0.0], [0.0], [0.0]
    previous = 0
    for index in range(1, len(prices)):
        asset = prices[index] / prices[index - 1] - 1
        position = int(positions[index])
        cost = abs(position - previous) * cost_bps / 10_000
        returns.append(position * asset + (1 - position) * cash_returns[index] - cost)
        costs.append(cost); asset_returns.append(asset); previous = position
    return returns, costs, asset_returns


def _maximum_drawdown(values: Sequence[float]) -> float:
    wealth = peak = 1.0
    worst = 0.0
    for value in values:
        wealth *= 1 + value
        peak = max(peak, wealth)
        worst = min(worst, wealth / peak - 1)
    return worst


def _longest_underwater(values: Sequence[float]) -> int:
    wealth = peak = 1.0
    current = longest = 0
    for value in values:
        wealth *= 1 + value
        peak = max(peak, wealth)
        current = 0 if wealth >= peak else current + 1
        longest = max(longest, current)
    return longest


def metrics(values: Sequence[float], cash_returns: Sequence[float]) -> dict[str, float]:
    if len(values) != len(cash_returns) or len(values) < 2:
        raise ValueError("metric inputs differ or are too short")
    annual_factor = 252.0
    wealth = math.prod(1 + value for value in values)
    years = len(values) / annual_factor
    volatility = stdev(values) * math.sqrt(annual_factor)
    excess = [value - cash for value, cash in zip(values, cash_returns, strict=True)]
    tail_count = max(1, math.ceil(len(values) * 0.05))
    return {
        "cagr": wealth ** (1 / years) - 1 if wealth > 0 else -1.0,
        "annualized_volatility": volatility,
        "sharpe": mean(excess) / stdev(values) * math.sqrt(annual_factor) if stdev(values) else 0.0,
        "maximum_drawdown": _maximum_drawdown(values),
        "expected_shortfall_5pct": mean(sorted(values)[:tail_count]),
        "longest_underwater_years": _longest_underwater(values) / annual_factor,
    }


def matched_volatility_control(
    asset_returns: Sequence[float], cash_returns: Sequence[float], target_volatility: float
) -> tuple[list[float], float]:
    if len(asset_returns) != len(cash_returns) or len(asset_returns) < 2:
        raise ValueError("matched-volatility inputs differ or are too short")
    cash_mean = mean(cash_returns)
    deltas = [asset - cash for asset, cash in zip(asset_returns, cash_returns, strict=True)]
    delta_mean = mean(deltas)
    denominator = len(deltas) - 1
    variance_cash = sum((value - cash_mean) ** 2 for value in cash_returns) / denominator
    variance_delta = sum((value - delta_mean) ** 2 for value in deltas) / denominator
    covariance = sum(
        (cash - cash_mean) * (delta - delta_mean)
        for cash, delta in zip(cash_returns, deltas, strict=True)
    ) / denominator
    target_variance = (target_volatility ** 2) / 252
    candidates = [0.0, 1.0]
    if variance_delta > 0:
        discriminant = (2 * covariance) ** 2 - 4 * variance_delta * (variance_cash - target_variance)
        if discriminant >= 0:
            root = math.sqrt(discriminant)
            candidates.extend(
                value for value in (
                    (-2 * covariance + root) / (2 * variance_delta),
                    (-2 * covariance - root) / (2 * variance_delta),
                ) if 0 <= value <= 1
            )
    def mismatch(weight: float) -> float:
        variance = variance_cash + 2 * weight * covariance + weight * weight * variance_delta
        return abs(math.sqrt(max(0.0, variance) * 252) - target_volatility)
    weight = min(candidates, key=mismatch)
    return [weight * asset + (1 - weight) * cash
            for asset, cash in zip(asset_returns, cash_returns, strict=True)], weight


def evaluate_frequency(
    dates: Sequence[date],
    prices: Sequence[float],
    cash_returns: Sequence[float],
    frequency: str,
    cost_bps: float = PRIMARY_COST_BPS,
) -> dict[str, object]:
    validate_panel(dates, prices, cash_returns)
    paths = frequency_paths(dates, prices, cash_returns, frequency, cost_bps)
    positions = paths["positions"]
    values = paths["strategy_returns"]
    costs = paths["costs"]
    asset = paths["asset_returns"]
    random_values = paths["random_returns"]
    strategy_metrics = metrics(values[WARMUP:], cash_returns[WARMUP:])
    buy_hold_metrics = metrics(asset[WARMUP:], cash_returns[WARMUP:])
    matched_values, matched_weight = matched_volatility_control(
        asset[WARMUP:], cash_returns[WARMUP:], strategy_metrics["annualized_volatility"]
    )
    transitions = sum(positions[index] != positions[index - 1] for index in range(1, len(positions)))
    years = (len(values) - WARMUP) / 252
    return {
        "frequency": frequency,
        "cost_bps": cost_bps,
        "strategy": strategy_metrics,
        "buy_and_hold": buy_hold_metrics,
        "matched_volatility_static": metrics(matched_values, cash_returns[WARMUP:]),
        "matched_volatility_static_weight": matched_weight,
        "matched_random": metrics(random_values[WARMUP:], cash_returns[WARMUP:]),
        "mean_exposure": mean(positions[WARMUP:]),
        "transition_count": transitions,
        "annual_turnover": transitions / years if years > 0 else 0.0,
        "annualized_modeled_cost": sum(costs[WARMUP:]) / years if years > 0 else 0.0,
    }


def frequency_paths(
    dates: Sequence[date],
    prices: Sequence[float],
    cash_returns: Sequence[float],
    frequency: str,
    cost_bps: float = PRIMARY_COST_BPS,
) -> dict[str, list[float] | list[int]]:
    """Return deterministic paths for preregistered inference and diagnostics."""
    validate_panel(dates, prices, cash_returns)
    signal = daily_hysteresis_signal(prices)
    positions = sampled_positions(dates, signal, frequency)
    values, costs, asset = strategy_returns(prices, cash_returns, positions, cost_bps)
    random_positions = matched_random_positions(positions)
    random_values, _, _ = strategy_returns(prices, cash_returns, random_positions, cost_bps)
    return {
        "positions": positions,
        "strategy_returns": values,
        "costs": costs,
        "asset_returns": asset,
        "random_returns": random_values,
    }
