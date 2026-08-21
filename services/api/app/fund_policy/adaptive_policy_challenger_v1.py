"""Pure mechanics for the bounded V14 adaptive-policy challenger."""

from __future__ import annotations

import math
from typing import Mapping, Sequence

import numpy as np


def normalize_shadow(weights: Mapping[str, float]) -> np.ndarray:
    values = np.array([
        float(weights["global_equity"]),
        float(weights["nominal_bonds"]) + float(weights["inflation_linked_bonds"]),
        float(weights["cash"]),
    ])
    if not np.isfinite(values).all() or (values < 0).any() or values.sum() <= 0:
        raise ValueError("shadow weights are invalid")
    return values / values.sum()


def geometric(values: Sequence[float]) -> float:
    array = np.asarray(values, dtype=float)
    if not len(array) or not np.isfinite(array).all() or (array <= -1).any():
        raise ValueError("returns are invalid")
    return float(np.exp(np.log1p(array).mean()) - 1)


def one_way_turnover(left: np.ndarray, right: np.ndarray) -> float:
    if left.shape != right.shape or not np.isclose(left.sum(), 1) or not np.isclose(right.sum(), 1):
        raise ValueError("weight vectors are invalid")
    return float(np.abs(left - right).sum() / 2)


def path_cagr(asset_paths: np.ndarray, weights: np.ndarray, cost: float = 0.0) -> np.ndarray:
    if asset_paths.ndim != 3 or asset_paths.shape[2] != len(weights):
        raise ValueError("asset path shape differs")
    if cost < 0 or cost >= 1:
        raise ValueError("cost is invalid")
    portfolio = asset_paths @ weights
    if (portfolio <= -1).any():
        raise ValueError("portfolio path is invalid")
    years = asset_paths.shape[1]
    return ((1 - cost) * np.prod(1 + portfolio, axis=1)) ** (1 / years) - 1


def candidate_signal(regret_samples: np.ndarray, *, minimum_mean: float = .005, minimum_ratio: float = .15) -> bool:
    samples = np.asarray(regret_samples, dtype=float)
    if not len(samples) or not np.isfinite(samples).all():
        raise ValueError("regret samples are invalid")
    mean = float(samples.mean())
    standard_deviation = float(samples.std(ddof=1)) if len(samples) > 1 else 0.0
    return mean >= minimum_mean and standard_deviation > 0 and mean / standard_deviation >= minimum_ratio


def crps(samples: Sequence[float], observed: float) -> float:
    values = np.sort(np.asarray(samples, dtype=float))
    if not len(values) or not np.isfinite(values).all() or not math.isfinite(float(observed)):
        raise ValueError("CRPS inputs are invalid")
    n = len(values)
    spread = np.sum((2 * np.arange(1, n + 1) - n - 1) * values) / (n * n)
    return float(np.mean(np.abs(values - observed)) - spread)


def summarize_active(records: Sequence[Mapping[str, float | int | str | bool]]) -> dict[str, float | int | None]:
    active = [row for row in records if bool(row["acted"])]
    if not active:
        return {"action_count": 0, "mean_regret": None, "median_regret": None, "p10_regret": None, "worst_regret": None, "positive_rate": None, "mean_crps": None, "mean_zero_crps": None, "coverage_90": None}
    regrets = np.asarray([float(row["actual_regret"]) for row in active])
    return {
        "action_count": len(active),
        "mean_regret": float(regrets.mean()),
        "median_regret": float(np.median(regrets)),
        "p10_regret": float(np.quantile(regrets, .10)),
        "worst_regret": float(regrets.min()),
        "positive_rate": float((regrets > 0).mean()),
        "mean_crps": float(np.mean([float(row["crps"]) for row in active])),
        "mean_zero_crps": float(np.mean([abs(float(row["actual_regret"])) for row in active])),
        "coverage_90": float(np.mean([bool(row["covered_90"]) for row in active])),
    }


__all__ = (
    "candidate_signal", "crps", "geometric", "normalize_shadow",
    "one_way_turnover", "path_cagr", "summarize_active",
)
