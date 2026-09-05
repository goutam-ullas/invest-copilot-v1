"""Pure fixed-target rebalancing policy comparisons."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from statistics import mean, stdev

import numpy as np

from app.fund_policy import canonical_strategic_runtime_v5 as runtime


POLICIES = (
    "annual_plus_band_full",
    "band_only_full",
    "band_only_halfway",
    "band_only_staggered_3m",
    "quarterly_full",
    "buy_and_hold",
)


def _weights(values: Sequence[float]) -> np.ndarray:
    result = np.asarray(values, dtype=np.float64)
    if result.shape != (6,) or not np.isfinite(result).all() or (result < 0).any():
        raise ValueError("weights must contain six finite nonnegative values")
    if not math.isclose(float(result.sum()), 1.0, abs_tol=1e-10):
        raise ValueError("weights must sum to one")
    return result


def band_breached(pretrade: Sequence[float], target: Sequence[float]) -> bool:
    current, anchor = _weights(pretrade), _weights(target)
    drift = np.abs(current - anchor)
    return any(
        distance > 0.02 and (distance / anchor[index] > 0.20 if anchor[index] > 0 else True)
        for index, distance in enumerate(drift)
    )


def hard_breach(pretrade: Sequence[float], target: Sequence[float]) -> bool:
    current, anchor = _weights(pretrade), _weights(target)
    drift = np.abs(current - anchor)
    return any(
        distance > 0.05 or (anchor[index] > 0 and distance / anchor[index] > 0.50)
        for index, distance in enumerate(drift)
    )


def simulate(
    *,
    months: Sequence[str],
    sleeve_returns: Sequence[Sequence[float]],
    cash_returns: Sequence[float],
    target_weights: Sequence[float],
    policy: str,
) -> dict[str, object]:
    if policy not in POLICIES:
        raise ValueError("unknown rebalancing policy")
    if not (len(months) == len(sleeve_returns) == len(cash_returns)) or not months:
        raise ValueError("monthly inputs differ")
    target = _weights(target_weights)
    pretrade = target.copy()
    fund_returns: list[float] = []
    turnovers: list[float] = []
    costs: list[float] = []
    events = 0
    remaining_stagger_steps = 0
    invested_weights: list[list[float]] = []

    for index, (month, raw_returns) in enumerate(zip(months, sleeve_returns, strict=True)):
        returns = np.asarray(raw_returns, dtype=np.float64)
        if returns.shape != (6,) or not np.isfinite(returns).all() or (returns <= -1).any():
            raise ValueError("sleeve returns are invalid")
        posttrade = pretrade.copy()
        if index > 0:
            breach = band_breached(pretrade, target)
            hard = hard_breach(pretrade, target)
            if policy == "annual_plus_band_full" and (month.endswith("-01") or breach):
                posttrade = target.copy()
            elif policy == "band_only_full" and breach:
                posttrade = target.copy()
            elif policy == "band_only_halfway" and breach:
                posttrade = pretrade + 0.5 * (target - pretrade)
            elif policy == "quarterly_full" and month[-2:] in {"01", "04", "07", "10"}:
                posttrade = target.copy()
            elif policy == "band_only_staggered_3m":
                if hard:
                    posttrade = target.copy()
                    remaining_stagger_steps = 0
                else:
                    if breach and remaining_stagger_steps == 0:
                        remaining_stagger_steps = 3
                    if remaining_stagger_steps:
                        posttrade = pretrade + (target - pretrade) / remaining_stagger_steps
                        remaining_stagger_steps -= 1

        turnover = 0.5 * float(np.abs(posttrade - pretrade).sum())
        cost = runtime.trading_cost_fraction(posttrade, pretrade) if turnover else 0.0
        if turnover > 1e-14:
            events += 1
        invested_weights.append([float(value) for value in posttrade])
        gross_factor = float(np.dot(posttrade, 1.0 + returns))
        net_factor = gross_factor - cost
        if net_factor <= 0:
            raise ValueError("portfolio factor is nonpositive")
        fund_returns.append(net_factor - 1.0)
        turnovers.append(turnover)
        costs.append(cost)
        pretrade = posttrade * (1.0 + returns) / gross_factor

    n = len(fund_returns)
    wealth = peak = 1.0
    maximum_drawdown = 0.0
    for value in fund_returns:
        wealth *= 1.0 + value
        peak = max(peak, wealth)
        maximum_drawdown = min(maximum_drawdown, wealth / peak - 1.0)
    years = n / 12.0
    volatility = stdev(fund_returns) * math.sqrt(12.0) if n > 1 else 0.0
    excess = [value - cash for value, cash in zip(fund_returns, cash_returns, strict=True)]
    annual_excess = mean(excess) * 12.0
    return {
        "policy": policy,
        "observations": n,
        "cagr": wealth ** (1.0 / years) - 1.0,
        "annualized_volatility": volatility,
        "cash_excess_sharpe": annual_excess / volatility if volatility else 0.0,
        "maximum_drawdown": maximum_drawdown,
        "annualized_one_way_turnover": sum(turnovers) / years,
        "annualized_trading_cost": sum(costs) / years,
        "rebalance_events": events,
        "average_invested_weights": [float(value) for value in np.asarray(invested_weights).mean(axis=0)],
        "average_equity_weight": float(np.asarray(invested_weights)[:, 0].mean()),
        "terminal_weights": [float(value) for value in pretrade],
        "monthly_returns": fund_returns,
    }


def compare_policies(
    *,
    months: Sequence[str],
    sleeve_returns: Sequence[Sequence[float]],
    cash_returns: Sequence[float],
    points: Mapping[str, Sequence[float]],
) -> dict[str, dict[str, dict[str, object]]]:
    output: dict[str, dict[str, dict[str, object]]] = {}
    for point, weights in points.items():
        output[point] = {}
        for policy in POLICIES:
            output[point][policy] = simulate(
                months=months,
                sleeve_returns=sleeve_returns,
                cash_returns=cash_returns,
                target_weights=weights,
                policy=policy,
            )
    return output
