"""Pure expanding-window scorer for Program A's quarterly market-state test."""

from __future__ import annotations

from dataclasses import dataclass
from math import erf, exp, isfinite, pi, sqrt
from typing import Iterable

import numpy as np


RIDGE_LAMBDA = 10.0
SIGMA_FLOOR = 0.01
CANDIDATE_WEIGHT = 0.50
EXPECTED_ERAS = {
    "aggregate_reconstruction_including_splice_boundary",
    "published_bgs_tri",
}


@dataclass(frozen=True)
class ForecastRow:
    origin: str
    era: str
    carry_features: tuple[float, ...]
    candidate_features: tuple[float, ...]
    outcomes: tuple[float, ...]


def gaussian_crps(*, outcome: float, mean: float, sigma: float) -> float:
    if not all(isfinite(value) for value in (outcome, mean, sigma)) or sigma <= 0:
        raise ValueError("CRPS inputs must be finite with positive sigma")
    z = (outcome - mean) / sigma
    phi = exp(-0.5 * z * z) / sqrt(2.0 * pi)
    cdf = 0.5 * (1.0 + erf(z / sqrt(2.0)))
    return sigma * (z * (2.0 * cdf - 1.0) + 2.0 * phi - 1.0 / sqrt(pi))


def _standardize(
    training: np.ndarray, observation: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    means = training.mean(axis=0)
    scales = training.std(axis=0, ddof=0)
    safe = np.where(scales > 0, scales, 1.0)
    standardized = (training - means) / safe
    observed = (observation - means) / safe
    standardized[:, scales == 0] = 0.0
    observed[scales == 0] = 0.0
    return standardized, observed


def ridge_prediction(
    training_features: Iterable[Iterable[float]],
    training_targets: Iterable[float],
    observation: Iterable[float],
    *,
    penalty: float = RIDGE_LAMBDA,
) -> float:
    x = np.asarray(tuple(tuple(row) for row in training_features), dtype=float)
    y = np.asarray(tuple(training_targets), dtype=float)
    observed = np.asarray(tuple(observation), dtype=float)
    if x.ndim != 2 or len(x) != len(y) or x.shape[1] != len(observed) or len(x) < 2:
        raise ValueError("ridge inputs have incompatible geometry")
    if penalty < 0 or not np.isfinite(x).all() or not np.isfinite(y).all() or not np.isfinite(observed).all():
        raise ValueError("ridge inputs must be finite with non-negative penalty")
    standardized, observed_standardized = _standardize(x, observed)
    design = np.column_stack((np.ones(len(x)), standardized))
    observed_design = np.concatenate(([1.0], observed_standardized))
    gram = design.T @ design / len(x)
    regularizer = np.diag([0.0] + [penalty] * x.shape[1])
    coefficients = np.linalg.solve(gram + regularizer, design.T @ y / len(x))
    return float(observed_design @ coefficients)


def paired_t(values: Iterable[float]) -> float:
    array = np.asarray(tuple(values), dtype=float)
    if len(array) < 2 or not np.isfinite(array).all():
        raise ValueError("paired statistic requires finite observations")
    standard_deviation = array.std(ddof=1)
    if standard_deviation == 0:
        return float("inf") if array.mean() > 0 else 0.0
    return float(array.mean() / (standard_deviation / sqrt(len(array))))


def evaluate_expanding(
    rows: list[ForecastRow],
    *,
    evaluation_start: int,
    excluded_origins: set[str],
    critical_value: float,
    minimum_training: int = 12,
) -> dict[str, object]:
    if not 0 < evaluation_start < len(rows):
        raise ValueError("invalid evaluation boundary")
    scored: list[dict[str, object]] = []
    for index in range(evaluation_start, len(rows)):
        row = rows[index]
        if row.origin in excluded_origins:
            continue
        training = [prior for prior in rows[:index] if prior.origin not in excluded_origins]
        if len(training) < minimum_training:
            raise ValueError("insufficient complete training history")
        sleeve_scores = []
        for sleeve in range(len(row.outcomes)):
            targets = [prior.outcomes[sleeve] for prior in training]
            carry_mean = ridge_prediction(
                [prior.carry_features for prior in training], targets, row.carry_features
            )
            candidate_raw = ridge_prediction(
                [prior.candidate_features for prior in training], targets, row.candidate_features
            )
            candidate_mean = CANDIDATE_WEIGHT * candidate_raw + (1.0 - CANDIDATE_WEIGHT) * carry_mean
            climatology_mean = float(np.mean(targets))
            sigma = max(float(np.std(targets, ddof=1)), SIGMA_FLOOR)
            outcome = row.outcomes[sleeve]
            sleeve_scores.append(
                {
                    "carry": gaussian_crps(outcome=outcome, mean=carry_mean, sigma=sigma),
                    "candidate": gaussian_crps(outcome=outcome, mean=candidate_mean, sigma=sigma),
                    "climatology": gaussian_crps(outcome=outcome, mean=climatology_mean, sigma=sigma),
                    "carry_mean": carry_mean,
                    "candidate_mean": candidate_mean,
                    "climatology_mean": climatology_mean,
                    "sigma": sigma,
                    "outcome": outcome,
                }
            )
        difference = float(np.mean([item["carry"] - item["candidate"] for item in sleeve_scores]))
        scored.append(
            {
                "origin": row.origin,
                "era": row.era,
                "training_rows": len(training),
                "difference": difference,
                "sleeves": sleeve_scores,
            }
        )
    differences = [float(row["difference"]) for row in scored]
    if not differences:
        raise ValueError("no evaluation rows were scored")
    candidate_crps = float(np.mean([s["candidate"] for row in scored for s in row["sleeves"]]))
    carry_crps = float(np.mean([s["carry"] for row in scored for s in row["sleeves"]]))
    climatology_crps = float(np.mean([s["climatology"] for row in scored for s in row["sleeves"]]))
    era_means = {
        era: float(np.mean([row["difference"] for row in scored if row["era"] == era]))
        for era in sorted({str(row["era"]) for row in scored})
    }
    statistic = paired_t(differences)
    guards = {
        "critical_value": statistic > critical_value,
        "climatology": candidate_crps < climatology_crps,
        "each_era_positive": set(era_means) == EXPECTED_ERAS and all(
            value > 0 for value in era_means.values()
        ),
    }
    return {
        "scored": scored,
        "summary": {
            "evaluation_rows": len(scored),
            "mean_difference": float(np.mean(differences)),
            "sample_standard_deviation_difference": float(np.std(differences, ddof=1)),
            "paired_t": statistic,
            "critical_value": critical_value,
            "mean_crps": {
                "candidate": candidate_crps,
                "carry": carry_crps,
                "climatology": climatology_crps,
            },
            "era_mean_difference": era_means,
            "guards": guards,
            "passed": all(guards.values()),
        },
    }


__all__ = (
    "ForecastRow",
    "evaluate_expanding",
    "gaussian_crps",
    "paired_t",
    "ridge_prediction",
)
