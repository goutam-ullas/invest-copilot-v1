"""Pure policy-band portfolio path mechanics for research simulations."""

from __future__ import annotations

import math
from typing import Sequence


def simulate_policy_band_path(
    sleeve_return_path: Sequence[Sequence[float]],
    target_weights: Sequence[float],
    *,
    absolute_drift: float = 0.02,
    relative_drift: float = 0.20,
    annual_months: int = 12,
    cost_bps_per_unit_turnover: float = 0.0,
) -> dict[str, object]:
    """Apply annual or dual-threshold drift rebalancing to one monthly path."""
    target = [float(value) for value in target_weights]
    if not target or any(value < 0 for value in target):
        raise ValueError("target weights must be nonnegative")
    if not math.isclose(math.fsum(target), 1.0, rel_tol=0, abs_tol=1e-12):
        raise ValueError("target weights must sum to one")
    if annual_months <= 0 or absolute_drift < 0 or relative_drift < 0 or cost_bps_per_unit_turnover < 0:
        raise ValueError("policy parameters are invalid")

    weights = target.copy()
    monthly_returns: list[float] = []
    rebalance_months: list[int] = []
    turnover = 0.0
    for month, sleeve_returns in enumerate(sleeve_return_path):
        values = [float(value) for value in sleeve_returns]
        if len(values) != len(target) or any(not math.isfinite(value) or value <= -1 for value in values):
            raise ValueError("sleeve return row is invalid")
        scheduled = month > 0 and month % annual_months == 0
        drifted = any(
            abs(current - desired) > absolute_drift
            and (abs(current - desired) / desired if desired > 0 else math.inf) > relative_drift
            for current, desired in zip(weights, target, strict=True)
        )
        cost = 0.0
        if scheduled or drifted:
            traded = 0.5 * math.fsum(abs(current - desired) for current, desired in zip(weights, target, strict=True))
            turnover += traded
            cost = traded * cost_bps_per_unit_turnover / 10_000
            weights = target.copy()
            rebalance_months.append(month + 1)

        gross = math.fsum(weight * value for weight, value in zip(weights, values, strict=True))
        net = (1 - cost) * (1 + gross) - 1
        monthly_returns.append(net)
        post_values = [weight * (1 + value) for weight, value in zip(weights, values, strict=True)]
        total = math.fsum(post_values)
        weights = [value / total for value in post_values]

    return {
        "monthly_returns": monthly_returns,
        "rebalance_months": rebalance_months,
        "total_turnover": turnover,
        "ending_weights": weights,
    }


__all__ = ("simulate_policy_band_path",)
