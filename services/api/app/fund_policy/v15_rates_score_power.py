"""Results-blind power calculations for paired proper-score differences."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import sqrt
from typing import Iterable

import numpy as np


@dataclass(frozen=True)
class PowerCurve:
    independent_blocks: int
    alpha: float
    trials: int
    distribution: str
    critical_value: float
    power_by_standardized_effect: dict[str, float]
    mde_80: float
    monte_carlo_standard_error_max: float


def _month_index(value: str) -> int:
    parsed = date.fromisoformat(f"{value}-01")
    return parsed.year * 12 + parsed.month - 1


def _month_label(index: int) -> str:
    year, month0 = divmod(index, 12)
    return f"{year:04d}-{month0 + 1:02d}"


def evaluation_origins(
    *,
    first_feature_origin: str,
    last_outcome_month: str,
    resolved_training_labels: int = 60,
    horizon_months: int = 12,
    spacing_months: int = 12,
) -> list[str]:
    if min(resolved_training_labels, horizon_months, spacing_months) < 1:
        raise ValueError("evaluation geometry must be positive")
    first = _month_index(first_feature_origin) + resolved_training_labels + horizon_months
    last = _month_index(last_outcome_month) - horizon_months
    if last < first:
        return []
    return [_month_label(index) for index in range(first, last + 1, spacing_months)]


def _innovations(
    *, blocks: int, trials: int, seed: int, distribution: str
) -> np.ndarray:
    if blocks < 3 or trials < 1_000:
        raise ValueError("power simulation is undersized")
    rng = np.random.default_rng(seed)
    if distribution == "normal":
        return rng.standard_normal((trials, blocks))
    if distribution == "student_t3":
        return rng.standard_t(3, size=(trials, blocks)) / sqrt(3.0)
    if distribution == "negative_contamination":
        contaminated = rng.random((trials, blocks)) < 0.10
        values = rng.normal(0.0, 0.5, size=(trials, blocks))
        values[contaminated] = rng.normal(-3.0, 1.0, size=int(contaminated.sum()))
        return (values + 0.3) / sqrt(1.135)
    if distribution in {"ar1_rho_0_5", "ar1_rho_0_75"}:
        rho = 0.5 if distribution == "ar1_rho_0_5" else 0.75
        innovations = rng.standard_normal((trials, blocks))
        values = np.empty_like(innovations)
        values[:, 0] = innovations[:, 0]
        scale = sqrt(1.0 - rho**2)
        for index in range(1, blocks):
            values[:, index] = rho * values[:, index - 1] + scale * innovations[:, index]
        return values
    raise ValueError("unsupported innovation distribution")


def _paired_t_statistics(values: np.ndarray) -> np.ndarray:
    denominator = values.std(axis=1, ddof=1) / sqrt(values.shape[1])
    return np.divide(
        values.mean(axis=1),
        denominator,
        out=np.zeros(values.shape[0]),
        where=denominator > 0,
    )


def _critical_and_power(
    noise: np.ndarray, *, alpha: float, standardized_effect: float
) -> tuple[float, float]:
    critical = float(np.quantile(_paired_t_statistics(noise), 1.0 - alpha))
    power = float(
        np.mean(_paired_t_statistics(noise + standardized_effect) > critical)
    )
    return critical, power


def estimate_power_curve(
    *,
    blocks: int,
    standardized_effects: Iterable[float],
    alpha: float = 0.10,
    trials: int = 200_000,
    seed: int = 20260821,
    distribution: str = "normal",
) -> PowerCurve:
    if not 0 < alpha < 0.5:
        raise ValueError("alpha must be one-sided and between zero and one-half")
    effects = tuple(float(value) for value in standardized_effects)
    if not effects or any(value < 0 for value in effects):
        raise ValueError("standardized effects must be non-negative")
    noise = _innovations(
        blocks=blocks, trials=trials, seed=seed, distribution=distribution
    )
    critical = float(np.quantile(_paired_t_statistics(noise), 1.0 - alpha))

    def power(effect: float) -> float:
        return float(np.mean(_paired_t_statistics(noise + effect) > critical))

    curve = {f"{effect:.2f}": power(effect) for effect in effects}
    low, high = 0.0, 3.0
    for _ in range(24):
        midpoint = (low + high) / 2.0
        if power(midpoint) >= 0.80:
            high = midpoint
        else:
            low = midpoint
    return PowerCurve(
        independent_blocks=blocks,
        alpha=alpha,
        trials=trials,
        distribution=distribution,
        critical_value=critical,
        power_by_standardized_effect=curve,
        mde_80=high,
        monte_carlo_standard_error_max=sqrt(0.25 / trials),
    )


def block_count_power_grid(
    *,
    block_counts: Iterable[int],
    standardized_effects: Iterable[float],
    alpha: float = 0.10,
    trials: int = 80_000,
    seed: int = 20260821,
    distribution: str = "normal",
) -> dict[str, dict[str, object]]:
    effects = tuple(float(value) for value in standardized_effects)
    output: dict[str, dict[str, object]] = {}
    for blocks in block_counts:
        curve = estimate_power_curve(
            blocks=int(blocks),
            standardized_effects=effects,
            alpha=alpha,
            trials=trials,
            seed=seed + int(blocks),
            distribution=distribution,
        )
        output[str(blocks)] = {
            "power_by_standardized_effect": curve.power_by_standardized_effect,
            "monte_carlo_standard_error_max": curve.monte_carlo_standard_error_max,
            "seed": seed + int(blocks),
        }
    return output


def power_disposition(*, moderate_power: float, large_edge_power: float) -> str:
    if not 0.0 <= moderate_power <= large_edge_power <= 1.0:
        raise ValueError("power values are invalid or non-monotone")
    if moderate_power >= 0.80:
        return "MODERATE_EDGE_TEST_FEASIBLE_ONLY_UNDER_FROZEN_SENSITIVITIES"
    if large_edge_power >= 0.80:
        return "MODERATE_EDGE_UNDERPOWERED_LARGE_EDGE_FEASIBLE_ONLY_UNDER_FROZEN_SENSITIVITIES"
    return "HISTORICAL_V3_1_UNDERPOWERED_PROSPECTIVE_ONLY"


__all__ = (
    "PowerCurve",
    "block_count_power_grid",
    "estimate_power_curve",
    "evaluation_origins",
    "power_disposition",
)
