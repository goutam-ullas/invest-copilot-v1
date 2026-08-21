"""Pure F8.3 regime labels and probability baselines."""

from __future__ import annotations

import math
import random
from typing import Mapping, Sequence

from app.fund_policy.forward_regime_foundation_v1 import (
    CORE_STATES,
    LIQUIDITY_STATES,
    POLICY_STATES,
)


REQUIRED_SCORES = (
    "short_growth_score",
    "inflation_gap_score",
    "inflation_trend_score",
    "persistent_growth_score",
)


def _finite(value: float, name: str) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    return value


def classify_core_state(scores: Mapping[str, float]) -> str:
    """Apply the exact ordered, exhaustive F8.3 core-state rules."""
    if tuple(scores) != REQUIRED_SCORES:
        raise ValueError("score set or order differs")
    growth, inflation_gap, inflation_trend, persistent_growth = (
        _finite(scores[name], name) for name in REQUIRED_SCORES
    )
    if growth <= -0.5:
        if inflation_gap >= 0.5 or (inflation_gap > 0 and inflation_trend >= 0.5):
            return "stagflation"
        return "deflationary_contraction"
    if persistent_growth <= -0.5 and growth < 0.5:
        return "prolonged_low_real_growth"
    if growth >= 0.5:
        if inflation_gap >= 0.5 or inflation_trend >= 0.5:
            return "inflationary_growth"
        return "productivity_disinflationary_growth"
    return "ordinary_normalization"


def jeffreys_climatology(
    labels: Sequence[str], categories: Sequence[str], *, alpha: float = 0.5
) -> dict[str, float]:
    """Return smoothed expanding frequencies in the declared category order."""
    if not categories or len(set(categories)) != len(categories):
        raise ValueError("categories differ")
    alpha = _finite(alpha, "alpha")
    if alpha <= 0:
        raise ValueError("alpha must be positive")
    unknown = set(labels) - set(categories)
    if unknown:
        raise ValueError("unknown label")
    denominator = len(labels) + alpha * len(categories)
    return {
        category: (sum(label == category for label in labels) + alpha) / denominator
        for category in categories
    }


def transition_matrix(
    labels: Sequence[str], categories: Sequence[str], *, alpha: float = 0.5
) -> dict[str, dict[str, float]]:
    """Build a Jeffreys-smoothed one-step transition matrix."""
    if len(labels) < 2:
        raise ValueError("at least two labels are required")
    if set(labels) - set(categories):
        raise ValueError("unknown label")
    alpha = _finite(alpha, "alpha")
    if alpha <= 0:
        raise ValueError("alpha must be positive")
    counts = {
        source: {target: 0 for target in categories} for source in categories
    }
    for source, target in zip(labels[:-1], labels[1:], strict=True):
        counts[source][target] += 1
    matrix = {}
    for source in categories:
        denominator = sum(counts[source].values()) + alpha * len(categories)
        matrix[source] = {
            target: (counts[source][target] + alpha) / denominator
            for target in categories
        }
    return matrix


def dirichlet_marginal_intervals(
    counts: Mapping[str, int],
    categories: Sequence[str],
    *,
    alpha: float = 0.5,
    draws: int = 20_000,
    seed: int = 8_202_026,
) -> dict[str, dict[str, float]]:
    """Return deterministic 90% marginal intervals for a smoothed multinomial."""
    if tuple(counts) != tuple(categories):
        raise ValueError("count order differs")
    if draws < 100:
        raise ValueError("draw count is too small")
    if alpha <= 0 or any(type(counts[category]) is not int or counts[category] < 0 for category in categories):
        raise ValueError("counts or alpha are invalid")
    rng = random.Random(seed)
    samples = {category: [] for category in categories}
    shapes = [counts[category] + alpha for category in categories]
    for _ in range(draws):
        values = [rng.gammavariate(shape, 1.0) for shape in shapes]
        total = math.fsum(values)
        for category, value in zip(categories, values, strict=True):
            samples[category].append(value / total)
    result = {}
    for category in categories:
        ordered = sorted(samples[category])
        result[category] = {
            "lower_90": ordered[int(.05 * (draws - 1))],
            "upper_90": ordered[int(.95 * (draws - 1))],
        }
    return result


def persistence_forecast(
    latest_state: str, matrix: Mapping[str, Mapping[str, float]]
) -> dict[str, float]:
    if latest_state not in matrix:
        raise ValueError("latest state is absent")
    probabilities = dict(matrix[latest_state])
    validate_probabilities(probabilities)
    return probabilities


def validate_probabilities(probabilities: Mapping[str, float]) -> None:
    if not probabilities:
        raise ValueError("probabilities are empty")
    values = [_finite(value, f"probability:{key}") for key, value in probabilities.items()]
    if any(value <= 0 or value >= 1 for value in values):
        raise ValueError("probabilities must be strictly between zero and one")
    if not math.isclose(math.fsum(values), 1.0, rel_tol=0, abs_tol=1e-12):
        raise ValueError("probabilities must sum to one")


def multiclass_log_loss(probabilities: Mapping[str, float], outcome: str) -> float:
    validate_probabilities(probabilities)
    if outcome not in probabilities:
        raise ValueError("outcome is absent")
    return -math.log(probabilities[outcome])


def multiclass_brier_loss(probabilities: Mapping[str, float], outcome: str) -> float:
    validate_probabilities(probabilities)
    if outcome not in probabilities:
        raise ValueError("outcome is absent")
    return math.fsum(
        (probability - float(category == outcome)) ** 2
        for category, probability in probabilities.items()
    )


def walk_forward_null_forecasts(
    labels: Sequence[str],
    categories: Sequence[str],
    *,
    minimum_training_transitions: int = 60,
) -> list[dict[str, object]]:
    """Issue expanding null forecasts without looking at the successor label."""
    if minimum_training_transitions < 1:
        raise ValueError("minimum_training_transitions must be positive")
    if len(labels) <= minimum_training_transitions + 1:
        raise ValueError("insufficient labels for walk-forward evaluation")
    if set(labels) - set(categories):
        raise ValueError("unknown label")

    rows: list[dict[str, object]] = []
    cumulative_log_loss = {"climatology": 0.0, "persistence": 0.0}
    for target_index in range(minimum_training_transitions + 1, len(labels)):
        training_labels = labels[:target_index]
        climatology = jeffreys_climatology(training_labels, categories)
        persistence = persistence_forecast(
            training_labels[-1], transition_matrix(training_labels, categories)
        )
        selected = min(
            cumulative_log_loss,
            key=lambda name: (cumulative_log_loss[name], name),
        )
        outcome = labels[target_index]
        forecasts = {"climatology": climatology, "persistence": persistence}
        losses = {
            name: {
                "log_loss": multiclass_log_loss(probabilities, outcome),
                "brier_loss": multiclass_brier_loss(probabilities, outcome),
            }
            for name, probabilities in forecasts.items()
        }
        rows.append(
            {
                "target_index": target_index,
                "outcome": outcome,
                "latest_training_state": training_labels[-1],
                "selected_best_null": selected,
                "forecasts": forecasts,
                "losses": losses,
            }
        )
        for name in cumulative_log_loss:
            cumulative_log_loss[name] += losses[name]["log_loss"]
    return rows


def analogue_successor_forecast(
    training_scores: Sequence[Mapping[str, float]],
    successor_labels: Sequence[str],
    current_scores: Mapping[str, float],
    categories: Sequence[str],
    *,
    neighbor_count: int = 12,
    alpha: float = 0.5,
) -> dict[str, float]:
    """Forecast from the successor states of the nearest prior score vectors."""
    if len(training_scores) != len(successor_labels):
        raise ValueError("training scores and successors differ")
    if len(training_scores) < neighbor_count or neighbor_count < 1:
        raise ValueError("insufficient analogue history")
    if set(successor_labels) - set(categories):
        raise ValueError("unknown label")
    current = tuple(_finite(current_scores[name], name) for name in REQUIRED_SCORES)
    distances = []
    for index, scores in enumerate(training_scores):
        vector = tuple(_finite(scores[name], name) for name in REQUIRED_SCORES)
        distance = math.fsum((left - right) ** 2 for left, right in zip(vector, current))
        distances.append((distance, index))
    nearest = sorted(distances)[:neighbor_count]
    labels = [successor_labels[index] for _, index in nearest]
    return jeffreys_climatology(labels, categories, alpha=alpha)


def joint_probabilities(
    core: Mapping[str, float],
    liquidity: Mapping[str, float] | None,
    policy: Mapping[str, float] | None,
) -> dict[str, float]:
    """Create full joint probabilities only when both overlays are measured."""
    if liquidity is None or policy is None:
        raise ValueError("full joint probabilities unavailable without both overlays")
    if tuple(core) != CORE_STATES:
        raise ValueError("core probability order differs")
    if tuple(liquidity) != LIQUIDITY_STATES:
        raise ValueError("liquidity probability order differs")
    if tuple(policy) != POLICY_STATES:
        raise ValueError("policy probability order differs")
    validate_probabilities(core)
    validate_probabilities(liquidity)
    validate_probabilities(policy)
    joint = {
        f"{core_state}__liquidity_{liquidity_state}__policy_{policy_state}": (
            core_probability * liquidity[liquidity_state] * policy[policy_state]
        )
        for core_state, core_probability in core.items()
        for liquidity_state in LIQUIDITY_STATES
        for policy_state in POLICY_STATES
    }
    validate_probabilities(joint)
    return joint


__all__ = (
    "REQUIRED_SCORES", "analogue_successor_forecast", "classify_core_state", "jeffreys_climatology",
    "dirichlet_marginal_intervals", "joint_probabilities", "multiclass_brier_loss", "multiclass_log_loss",
    "persistence_forecast", "transition_matrix", "validate_probabilities",
    "walk_forward_null_forecasts",
)
