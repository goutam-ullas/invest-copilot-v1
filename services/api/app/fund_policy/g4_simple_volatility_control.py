"""Pure one-shot G4 non-directional volatility-control measurement."""

from __future__ import annotations

import math
from statistics import mean, stdev
from typing import Sequence


TARGETS = {"R04": 0.04, "R06": 0.06, "R08": 0.08, "R10": 0.10, "R12": 0.12, "R14": 0.14, "R16": 0.16}
LOOKBACK = 12
MIN_EXPOSURE = 0.50
ONE_WAY_COST = 10 / 10_000


def _drawdown(values: Sequence[float]) -> float:
    wealth = peak = 1.0
    worst = 0.0
    for value in values:
        wealth *= 1 + value; peak = max(peak, wealth); worst = min(worst, wealth / peak - 1)
    return worst


def _cagr(values: Sequence[float]) -> float:
    wealth = math.prod(1 + value for value in values)
    return wealth ** (12 / len(values)) - 1


def _expected_shortfall(values: Sequence[float]) -> float:
    count = max(1, math.ceil(0.05 * len(values)))
    return mean(sorted(values)[:count])


def _metrics(values: Sequence[float]) -> dict[str, float]:
    return {
        "cagr": _cagr(values), "annualized_volatility": stdev(values) * math.sqrt(12),
        "maximum_drawdown": _drawdown(values), "expected_shortfall_5pct": _expected_shortfall(values),
    }


def run(point_id: str, static: Sequence[float], cash: Sequence[float]) -> dict[str, object]:
    if point_id not in TARGETS or len(static) != len(cash) or len(static) < 120:
        raise ValueError("G4 input panel differs")
    exposure, previous = [], 1.0
    controlled, costs = [], []
    for index, (portfolio_return, cash_return) in enumerate(zip(static, cash, strict=True)):
        if index < LOOKBACK:
            current = 1.0
        else:
            realized = stdev(static[index - LOOKBACK:index]) * math.sqrt(12)
            current = max(MIN_EXPOSURE, min(1.0, TARGETS[point_id] / realized)) if realized > 0 else 1.0
        cost = abs(current - previous) * ONE_WAY_COST
        controlled.append(current * portfolio_return + (1 - current) * cash_return - cost)
        costs.append(cost); exposure.append(current); previous = current
    base, overlay = _metrics(static), _metrics(controlled)
    midpoint = len(static) // 2
    half_drawdowns = {
        "first": {"static": _drawdown(static[:midpoint]), "controlled": _drawdown(controlled[:midpoint])},
        "second": {"static": _drawdown(static[midpoint:]), "controlled": _drawdown(controlled[midpoint:])},
    }
    drawdown_improvement = 1 - abs(overlay["maximum_drawdown"]) / abs(base["maximum_drawdown"])
    passed = (
        drawdown_improvement >= 0.10
        and abs(overlay["expected_shortfall_5pct"]) < abs(base["expected_shortfall_5pct"])
        and overlay["cagr"] - base["cagr"] >= -0.005
        and all(abs(item["controlled"]) <= abs(item["static"]) for item in half_drawdowns.values())
    )
    return {
        "point_id": point_id, "static": base, "controlled": overlay,
        "annualized_return_difference": overlay["cagr"] - base["cagr"],
        "relative_drawdown_improvement": drawdown_improvement,
        "annualized_overlay_turnover": mean(abs(exposure[i] - exposure[i - 1]) for i in range(1, len(exposure))) * 12,
        "annualized_overlay_cost": mean(costs) * 12,
        "mean_exposure": mean(exposure), "minimum_exposure": min(exposure),
        "months_below_full_exposure": sum(value < 1 for value in exposure),
        "half_drawdowns": half_drawdowns, "passed": passed,
        "controlled_returns": controlled, "exposures": exposure,
    }
