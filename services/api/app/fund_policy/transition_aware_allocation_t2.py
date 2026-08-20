"""Pure deterministic T2 probability models, scoring, and inference."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

import numpy as np


LAMBDA = 10.0
TOLERANCE = 1e-10
MAX_ITERATIONS = 100
BACKTRACK = 0.5
ARMIJO = 0.0001
FLOOR = 0.02
STATE_COUNT = 4
BOOTSTRAP_DRAWS = 10_000
BOOTSTRAP_SEED = 20_260_816
CRITICAL_Z = 2.39397979981851


class T2Error(ValueError):
    pass


@dataclass(frozen=True)
class Standardizer:
    mean: np.ndarray
    scale: np.ndarray

    def apply(self, values: np.ndarray) -> np.ndarray:
        return (values - self.mean) / self.scale


@dataclass(frozen=True)
class FittedModel:
    kind: str
    coefficients: np.ndarray
    standardizer: Standardizer
    classes: int


def standardizer(values: np.ndarray) -> Standardizer:
    if values.ndim != 2 or values.shape[0] == 0:
        raise T2Error("training matrix must be nonempty and two-dimensional")
    mean = values.mean(axis=0)
    scale = values.std(axis=0, ddof=0)
    scale = np.where(scale == 0.0, 1.0, scale)
    return Standardizer(mean=mean, scale=scale)


def _clip_multiclass(probabilities: np.ndarray) -> np.ndarray:
    clipped = np.clip(probabilities, FLOOR, 1.0 - FLOOR)
    return clipped / clipped.sum(axis=-1, keepdims=True)


def _softmax_reference(linear: np.ndarray) -> np.ndarray:
    augmented = np.concatenate([linear, np.zeros((linear.shape[0], 1))], axis=1)
    maximum = augmented.max(axis=1, keepdims=True)
    exponentials = np.exp(augmented - maximum)
    return exponentials / exponentials.sum(axis=1, keepdims=True)


def _multinomial_objective_gradient_hessian(
    theta: np.ndarray, design: np.ndarray, labels: np.ndarray, classes: int,
) -> tuple[float, np.ndarray, np.ndarray]:
    rows, columns = design.shape
    active = classes - 1
    with np.errstate(over="ignore", divide="ignore", invalid="ignore", under="ignore"):
        beta = theta.reshape(active, columns)
        probabilities = _softmax_reference(design @ beta.T)
        loss = -float(np.log(probabilities[np.arange(rows), labels]).mean())
        penalty_mask = np.ones_like(beta)
        penalty_mask[:, 0] = 0.0
        loss += LAMBDA / 2.0 * float(np.sum((beta * penalty_mask) ** 2))
        targets = np.eye(classes)[labels][:, :active]
        gradient_matrix = ((probabilities[:, :active] - targets).T @ design) / rows
        gradient_matrix += LAMBDA * beta * penalty_mask
        hessian = np.zeros((active * columns, active * columns))
        for left in range(active):
            for right in range(active):
                weights = probabilities[:, left] * ((1.0 if left == right else 0.0) - probabilities[:, right])
                block = (design.T * weights) @ design / rows
                if left == right:
                    block += LAMBDA * np.diag(np.r_[0.0, np.ones(columns - 1)])
                hessian[left * columns:(left + 1) * columns, right * columns:(right + 1) * columns] = block
    return loss, gradient_matrix.reshape(-1), hessian


def _binary_objective_gradient_hessian(
    theta: np.ndarray, design: np.ndarray, labels: np.ndarray,
) -> tuple[float, np.ndarray, np.ndarray]:
    with np.errstate(over="ignore", divide="ignore", invalid="ignore", under="ignore"):
        linear = design @ theta
        probabilities = np.where(linear >= 0, 1.0 / (1.0 + np.exp(-linear)), np.exp(linear) / (1.0 + np.exp(linear)))
        probabilities = np.clip(probabilities, 1e-15, 1.0 - 1e-15)
        mask = np.r_[0.0, np.ones(design.shape[1] - 1)]
        loss = -float(np.mean(labels * np.log(probabilities) + (1 - labels) * np.log(1 - probabilities)))
        loss += LAMBDA / 2.0 * float(np.sum((theta * mask) ** 2))
        gradient = design.T @ (probabilities - labels) / len(labels) + LAMBDA * theta * mask
        weights = probabilities * (1.0 - probabilities)
        hessian = (design.T * weights) @ design / len(labels) + LAMBDA * np.diag(mask)
    return loss, gradient, hessian


def _newton(objective, initial: np.ndarray) -> np.ndarray:
    theta = initial.copy()
    for _ in range(MAX_ITERATIONS):
        value, gradient, hessian = objective(theta)
        if not np.isfinite(value) or not np.all(np.isfinite(gradient)) or not np.all(np.isfinite(hessian)):
            raise T2Error("nonfinite solver state")
        if float(np.max(np.abs(gradient))) <= TOLERANCE:
            return theta
        try:
            direction = np.linalg.solve(hessian, gradient)
        except np.linalg.LinAlgError as exc:
            raise T2Error("singular Newton system") from exc
        directional = float(gradient @ direction)
        step = 1.0
        accepted = False
        while step >= 2.0 ** -60:
            candidate = theta - step * direction
            candidate_value = objective(candidate)[0]
            if math.isfinite(candidate_value) and candidate_value <= value - ARMIJO * step * directional:
                theta = candidate
                accepted = True
                break
            step *= BACKTRACK
        if not accepted:
            raise T2Error("Newton backtracking failed")
    raise T2Error("Newton convergence failed")


def fit_multinomial(features: Sequence[Sequence[float]], labels: Sequence[int], classes: int = 4) -> FittedModel:
    x = np.asarray(features, dtype=float)
    y = np.asarray(labels, dtype=int)
    if len(x) != len(y) or len(x) == 0 or np.any(y < 0) or np.any(y >= classes):
        raise T2Error("invalid multinomial training rows")
    transform = standardizer(x)
    standardized = transform.apply(x)
    design = np.column_stack([np.ones(len(x)), standardized])
    counts = np.bincount(y, minlength=classes).astype(float) + 0.5
    climatology = counts / counts.sum()
    initial = np.zeros((classes - 1, design.shape[1]))
    initial[:, 0] = np.log(climatology[:-1] / climatology[-1])
    objective = lambda theta: _multinomial_objective_gradient_hessian(theta, design, y, classes)
    coefficients = _newton(objective, initial.reshape(-1)).reshape(classes - 1, design.shape[1])
    return FittedModel("multinomial", coefficients, transform, classes)


def fit_binary(features: Sequence[Sequence[float]], labels: Sequence[int]) -> FittedModel:
    x = np.asarray(features, dtype=float)
    y = np.asarray(labels, dtype=float)
    if len(x) != len(y) or len(x) == 0 or np.any((y != 0) & (y != 1)):
        raise T2Error("invalid binary training rows")
    transform = standardizer(x)
    design = np.column_stack([np.ones(len(x)), transform.apply(x)])
    probability = (float(y.sum()) + 0.5) / (len(y) + 1.0)
    initial = np.zeros(design.shape[1])
    initial[0] = math.log(probability / (1.0 - probability))
    objective = lambda theta: _binary_objective_gradient_hessian(theta, design, y)
    coefficients = _newton(objective, initial)
    return FittedModel("binary", coefficients, transform, 2)


def predict(model: FittedModel, features: Sequence[float]) -> np.ndarray:
    row = np.asarray(features, dtype=float).reshape(1, -1)
    design = np.column_stack([np.ones(1), model.standardizer.apply(row)])
    if model.kind == "binary":
        linear = float((design @ model.coefficients).item())
        probability = 1.0 / (1.0 + math.exp(-linear)) if linear >= 0 else math.exp(linear) / (1.0 + math.exp(linear))
        probability = min(1.0 - FLOOR, max(FLOOR, probability))
        return np.array([1.0 - probability, probability])
    return _clip_multiclass(_softmax_reference(design @ model.coefficients.T))[0]


def climatology(labels: Sequence[int], classes: int) -> np.ndarray:
    counts = np.bincount(np.asarray(labels, dtype=int), minlength=classes).astype(float) + 0.5
    return _clip_multiclass((counts / counts.sum()).reshape(1, -1))[0]


def conditional_climatology(labels: Sequence[int], *, classes: int, excluded: int | None = None) -> np.ndarray:
    counts = np.bincount(np.asarray(labels, dtype=int), minlength=classes).astype(float) + 0.5
    if excluded is not None:
        counts[excluded] = 0.0
        eligible = [index for index in range(classes) if index != excluded]
        probabilities = counts[eligible] / counts[eligible].sum()
        probabilities = _clip_multiclass(probabilities.reshape(1, -1))[0]
        result = np.zeros(classes)
        result[eligible] = probabilities
        return result
    return _clip_multiclass((counts / counts.sum()).reshape(1, -1))[0]


def log_loss(probabilities: Sequence[float], label: int) -> float:
    probability = float(probabilities[label])
    if not 0.0 < probability <= 1.0:
        raise T2Error("invalid scored probability")
    return -math.log(probability)


def brier(probabilities: Sequence[float], label: int) -> float:
    values = np.asarray(probabilities, dtype=float)
    if len(values) == 2:
        return float((values[1] - label) ** 2)
    target = np.zeros(len(values))
    target[label] = 1.0
    return float(np.sum((values - target) ** 2))


def mask_successor(probabilities: Sequence[float], origin_state: int) -> np.ndarray:
    result = np.asarray(probabilities, dtype=float).copy()
    result[origin_state] = 0.0
    if result.sum() <= 0.0:
        raise T2Error("successor mask has no probability")
    return result / result.sum()


def half_year_units(
    score_rows: Iterable[dict[str, Any]], evaluation_months: Iterable[str],
) -> tuple[list[float], list[dict[str, Any]]]:
    groups: dict[str, list[float]] = defaultdict(list)
    for month_text in evaluation_months:
        year, month = (int(part) for part in month_text.split("-"))
        groups[f"{year:04d}-H{1 if month <= 6 else 2}"]
    for row in score_rows:
        year, month = (int(part) for part in row["origin_month"].split("-"))
        groups[f"{year:04d}-H{1 if month <= 6 else 2}"].append(float(row["paired_skill"]))
    eligible = [float(np.mean(values)) for key, values in sorted(groups.items()) if len(values) >= 3]
    missing = [
        {"block": key, "scored_origins": len(values)}
        for key, values in sorted(groups.items()) if len(values) < 3
    ]
    return eligible, missing


def bootstrap_summary(units: Sequence[float], *, observed_mean: float, seed_offset: int = 0) -> dict[str, Any]:
    values = np.asarray(units, dtype=float)
    if len(values) == 0:
        return {"status": "INSUFFICIENT_EFFECTIVE_SAMPLE", "effective_n": 0}
    rng = np.random.default_rng(BOOTSTRAP_SEED + seed_offset)
    indices = rng.integers(0, len(values), size=(BOOTSTRAP_DRAWS, len(values)))
    draws = values[indices].mean(axis=1)
    alpha = 0.05 / 3.0
    lower, upper = np.quantile(draws, [alpha / 2.0, 1.0 - alpha / 2.0])
    centered = draws - observed_mean
    raw_p = (1 + int(np.sum(np.abs(centered) >= abs(observed_mean)))) / (BOOTSTRAP_DRAWS + 1)
    standard_deviation: float | str = float(values.std(ddof=1)) if len(values) > 1 else "UNDEFINED"
    return {
        "status": "AVAILABLE", "effective_n": len(values),
        "lower_bound": float(lower), "upper_bound": float(upper),
        "raw_two_sided_p": raw_p, "bonferroni_p": min(1.0, raw_p * 3.0),
        "unit_standard_deviation": standard_deviation,
    }


def stratified_successor_bootstrap(score_rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    groups: dict[int, list[float]] = defaultdict(list)
    for row in score_rows:
        groups[int(row["origin_state_index"])].append(float(row["paired_skill"]))
    if set(groups) != set(range(STATE_COUNT)):
        return {"status": "INSUFFICIENT_EFFECTIVE_SAMPLE", "effective_n": len(score_rows)}
    rng = np.random.default_rng(BOOTSTRAP_SEED + 2)
    draws = np.zeros(BOOTSTRAP_DRAWS)
    total = 0
    for state in range(STATE_COUNT):
        values = np.asarray(groups[state], dtype=float)
        indices = rng.integers(0, len(values), size=(BOOTSTRAP_DRAWS, len(values)))
        draws += values[indices].sum(axis=1)
        total += len(values)
    draws /= total
    observed = float(np.mean([row["paired_skill"] for row in score_rows]))
    alpha = 0.05 / 3.0
    lower, upper = np.quantile(draws, [alpha / 2.0, 1.0 - alpha / 2.0])
    centered = draws - observed
    raw_p = (1 + int(np.sum(np.abs(centered) >= abs(observed)))) / (BOOTSTRAP_DRAWS + 1)
    return {
        "status": "AVAILABLE", "effective_n": total,
        "lower_bound": float(lower), "upper_bound": float(upper),
        "raw_two_sided_p": raw_p, "bonferroni_p": min(1.0, raw_p * 3.0),
        "unit_standard_deviation": float(np.std([row["paired_skill"] for row in score_rows], ddof=1)),
        "strata_counts": {str(state): len(groups[state]) for state in range(STATE_COUNT)},
    }


def achieved_power(effective_n: int, unit_sd: float, minimum_effect: float) -> float | str:
    if effective_n <= 0 or not math.isfinite(unit_sd) or unit_sd == 0.0:
        return "UNDEFINED"
    argument = CRITICAL_Z - math.sqrt(effective_n) * minimum_effect / unit_sd
    return 1.0 - 0.5 * (1.0 + math.erf(argument / math.sqrt(2.0)))
