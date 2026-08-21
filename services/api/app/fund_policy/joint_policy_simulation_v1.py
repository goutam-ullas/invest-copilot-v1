"""Joint return-inflation simulation with policy-band portfolio mechanics."""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from app.fund_policy.joint_risk_sampling_v1 import sample_joint_rows, stationary_block_indexes
from app.fund_policy.policy_band_simulation_v1 import simulate_policy_band_path


def simulate_joint_policy_paths(
    joint_monthly_rows: Sequence[Sequence[float]],
    annual_sleeve_anchors: Sequence[float],
    annual_inflation_anchor: float,
    target_weights: Sequence[float],
    *,
    paths: int,
    months: int,
    expected_block_length: float,
    seed: int,
    cost_bps_per_unit_turnover: float = 0.0,
) -> dict[str, list[float]]:
    """Sample joint residuals and apply the governed rebalance policy per path."""
    rows = np.asarray(joint_monthly_rows, dtype=float)
    anchors = np.asarray(annual_sleeve_anchors, dtype=float)
    if rows.ndim != 2 or rows.shape[1] != len(anchors) + 1:
        raise ValueError("joint rows must contain sleeve returns followed by inflation")
    if not np.isfinite(rows).all() or not np.isfinite(anchors).all() or not math.isfinite(float(annual_inflation_anchor)):
        raise ValueError("return and inflation values must be finite")
    if np.any(rows <= -1) or np.any(anchors <= -1) or annual_inflation_anchor <= -1:
        raise ValueError("return and inflation values must exceed -100 percent")
    log_rows = np.log1p(rows)
    residuals = log_rows - log_rows.mean(axis=0)
    monthly_anchors = np.log1p(np.append(anchors, annual_inflation_anchor)) / 12
    indexes = stationary_block_indexes(
        len(rows), paths=paths, months=months,
        expected_block_length=expected_block_length, seed=seed,
    )
    sampled = np.expm1(sample_joint_rows(residuals, indexes) + monthly_anchors)
    result = {"nominal_cagr": [], "real_cagr": [], "maximum_drawdown": [], "turnover": []}
    years = months / 12
    for path in sampled:
        portfolio = simulate_policy_band_path(
            path[:, :-1], target_weights,
            cost_bps_per_unit_turnover=cost_bps_per_unit_turnover,
        )
        wealth, peak, drawdown = 1.0, 1.0, 0.0
        for value in portfolio["monthly_returns"]:
            wealth *= 1 + value
            peak = max(peak, wealth)
            drawdown = min(drawdown, wealth / peak - 1)
        inflation_wealth = float(np.prod(1 + path[:, -1]))
        nominal = wealth ** (1 / years) - 1
        inflation = inflation_wealth ** (1 / years) - 1
        result["nominal_cagr"].append(nominal)
        result["real_cagr"].append((1 + nominal) / (1 + inflation) - 1)
        result["maximum_drawdown"].append(drawdown)
        result["turnover"].append(float(portfolio["total_turnover"]))
    return result


__all__ = ("simulate_joint_policy_paths",)
