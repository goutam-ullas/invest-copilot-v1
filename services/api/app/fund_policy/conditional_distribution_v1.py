"""Pure partially pooled univariate distribution helpers for F8.4."""

from __future__ import annotations

import math
from statistics import NormalDist
from typing import Sequence


def compound_returns(values: Sequence[float]) -> float:
    if not values:
        raise ValueError("returns are empty")
    wealth = 1.0
    for value in values:
        value = float(value)
        if not math.isfinite(value) or value <= -1:
            raise ValueError("return is invalid")
        wealth *= 1 + value
    return wealth - 1


def sample_moments(values: Sequence[float]) -> tuple[float, float]:
    if len(values) < 2:
        raise ValueError("at least two values are required")
    numbers = [float(value) for value in values]
    if not all(math.isfinite(value) for value in numbers):
        raise ValueError("values must be finite")
    mean = math.fsum(numbers) / len(numbers)
    variance = math.fsum((value - mean) ** 2 for value in numbers) / (len(numbers) - 1)
    return mean, variance


def partially_pooled_moments(
    unconditional_values: Sequence[float],
    state_values: Sequence[float],
    *,
    prior_strength: float = 12.0,
) -> tuple[float, float, float]:
    unconditional_mean, unconditional_variance = sample_moments(unconditional_values)
    if len(state_values) < 2:
        return unconditional_mean, unconditional_variance, 0.0
    state_mean, state_variance = sample_moments(state_values)
    weight = len(state_values) / (len(state_values) + float(prior_strength))
    mean = weight * state_mean + (1 - weight) * unconditional_mean
    variance = (
        weight * (state_variance + (state_mean - mean) ** 2)
        + (1 - weight) * (unconditional_variance + (unconditional_mean - mean) ** 2)
    )
    return mean, variance, weight


def gaussian_metrics(value: float, mean: float, variance: float) -> dict[str, float | bool]:
    value, mean, variance = float(value), float(mean), float(variance)
    if not all(math.isfinite(item) for item in (value, mean, variance)) or variance <= 0:
        raise ValueError("Gaussian inputs are invalid")
    standard_deviation = math.sqrt(variance)
    distribution = NormalDist(mean, standard_deviation)
    lower_10 = distribution.inv_cdf(0.1)
    lower_80 = distribution.inv_cdf(0.1)
    upper_80 = distribution.inv_cdf(0.9)
    return {
        "negative_log_likelihood": 0.5 * (math.log(2 * math.pi * variance) + (value - mean) ** 2 / variance),
        "inside_80": lower_80 <= value <= upper_80,
        "below_10": value < lower_10,
    }


__all__ = ("compound_returns", "gaussian_metrics", "partially_pooled_moments", "sample_moments")
