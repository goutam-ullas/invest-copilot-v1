"""Pure, results-blind execution primitives for the Stage 3 PIT v3 design.

This module contains no data loaders, persistence, portfolio construction, or
trading entry points. Callers must separately satisfy the governed preregistration
gates before supplying empirical outcome values.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from math import comb
from typing import Any, Mapping, Sequence


METHODOLOGY_VERSION = "stage3-pit-v3-execution-kernel:1.0"
PREDICTOR_ORDER = ("credit_spreads", "growth", "inflation", "real_yield")
LOSS_ORDER = (
    "broad_commodities",
    "cash",
    "global_equity",
    "gold",
    "inflation_linked_bonds",
    "nominal_government_bonds",
)
SCENARIO_ORDER = ("goldilocks", "reflation", "stagflation", "recession_disinflation")
HORIZON_MONTHS = 12


def _month_index(period: str) -> int:
    if not isinstance(period, str) or len(period) != 7 or period[4] != "-":
        raise ValueError("period must be canonical YYYY-MM")
    try:
        year, month = (int(part) for part in period.split("-"))
    except ValueError as exc:
        raise ValueError("period must be canonical YYYY-MM") from exc
    if year < 1 or not 1 <= month <= 12 or f"{year:04d}-{month:02d}" != period:
        raise ValueError("period must be canonical YYYY-MM")
    return year * 12 + month - 1


def _period(month_index: int) -> str:
    year, zero_based_month = divmod(month_index, 12)
    return f"{year:04d}-{zero_based_month + 1:02d}"


def _timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("available_at and cutoff must be canonical UTC timestamps")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise ValueError("available_at and cutoff must be canonical UTC timestamps") from exc
    if parsed.tzinfo != timezone.utc or parsed.isoformat().replace("+00:00", "Z") != value:
        raise ValueError("available_at and cutoff must be canonical UTC timestamps")
    return parsed


def _finite_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be a finite number")
    return result


def reconstruct_as_known(
    revisions: Sequence[Mapping[str, Any]], *, cutoff: str
) -> list[dict[str, Any]]:
    """Select the latest revision available by a historical decision cutoff."""
    cutoff_at = _timestamp(cutoff)
    expected = {"series_id", "observation_period", "available_at", "revision_id", "value"}
    candidates: dict[tuple[str, str], list[tuple[datetime, str, float]]] = {}
    seen: set[tuple[str, str, str, str]] = set()
    for row in revisions:
        if not isinstance(row, Mapping) or set(row) != expected:
            raise ValueError("revision row schema differs")
        series_id = row["series_id"]
        revision_id = row["revision_id"]
        if not isinstance(series_id, str) or not series_id or not isinstance(revision_id, str) or not revision_id:
            raise ValueError("series_id and revision_id must be non-empty strings")
        period = row["observation_period"]
        _month_index(period)
        available_at = _timestamp(row["available_at"])
        value = _finite_number(row["value"], "revision value")
        identity = (series_id, period, row["available_at"], revision_id)
        if identity in seen:
            raise ValueError("duplicate revision identity")
        seen.add(identity)
        if available_at <= cutoff_at:
            candidates.setdefault((series_id, period), []).append((available_at, revision_id, value))

    selected: list[dict[str, Any]] = []
    for (series_id, period), rows in sorted(candidates.items()):
        latest_at = max(row[0] for row in rows)
        latest = [row for row in rows if row[0] == latest_at]
        if len(latest) != 1:
            raise ValueError("ambiguous revisions share the latest available_at")
        available_at, revision_id, value = latest[0]
        selected.append({
            "series_id": series_id,
            "observation_period": period,
            "available_at": available_at.isoformat().replace("+00:00", "Z"),
            "revision_id": revision_id,
            "value": value,
        })
    return selected


def build_outer_fold_plan(
    calendar_months: Sequence[str],
    episodes: Sequence[Mapping[str, Any]],
    *,
    initial_training_months: int = 120,
    test_block_months: int = 24,
    final_holdout_months: int = 24,
) -> dict[str, Any]:
    """Build deterministic development folds and isolate the final holdout."""
    for name, value in (("initial_training_months", initial_training_months), ("test_block_months", test_block_months), ("final_holdout_months", final_holdout_months)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a positive integer")
    indices = [_month_index(month) for month in calendar_months]
    if len(indices) != len(set(indices)) or indices != sorted(indices) or any(b - a != 1 for a, b in zip(indices, indices[1:])):
        raise ValueError("calendar_months must be unique consecutive months")
    if len(indices) < initial_training_months + test_block_months + final_holdout_months:
        raise ValueError("insufficient calendar for training, a test block, and holdout")

    normalized_episodes = []
    expected = {"episode_id", "scenario_id", "start_period", "end_period", "outcome_end_period", "label_available_period"}
    seen_ids: set[str] = set()
    for episode in episodes:
        if not isinstance(episode, Mapping) or set(episode) != expected:
            raise ValueError("episode schema differs")
        episode_id = episode["episode_id"]
        if not isinstance(episode_id, str) or not episode_id or episode_id in seen_ids:
            raise ValueError("episode_id must be a unique non-empty string")
        seen_ids.add(episode_id)
        if episode["scenario_id"] not in SCENARIO_ORDER:
            raise ValueError("scenario_id is outside the v3 primary family")
        start = _month_index(episode["start_period"])
        end = _month_index(episode["end_period"])
        outcome_end = _month_index(episode["outcome_end_period"])
        label_available = _month_index(episode["label_available_period"])
        if not start <= end <= outcome_end or outcome_end - start != HORIZON_MONTHS or label_available < outcome_end:
            raise ValueError("episode timing violates the 12-month maturity contract")
        normalized_episodes.append({**episode, "_start": start, "_end": end, "_outcome_end": outcome_end, "_label_available": label_available})
    normalized_episodes.sort(key=lambda row: (row["_start"], row["episode_id"]))

    holdout_start_position = len(indices) - final_holdout_months
    holdout_start = indices[holdout_start_position]
    holdout_end = indices[-1]
    folds = []
    test_start_position = initial_training_months
    while test_start_position + test_block_months <= holdout_start_position:
        test_start = indices[test_start_position]
        test_end = indices[test_start_position + test_block_months - 1]
        training_cutoff = test_start - 1
        training_ids = [row["episode_id"] for row in normalized_episodes if row["_start"] <= training_cutoff and row["_end"] <= training_cutoff and row["_outcome_end"] <= training_cutoff and row["_label_available"] <= training_cutoff]
        test_ids = [
            row["episode_id"]
            for row in normalized_episodes
            if test_start <= row["_start"] <= test_end
            and row["_end"] <= test_end
            and row["_outcome_end"] < holdout_start
            and row["_label_available"] < holdout_start
        ]
        folds.append({
            "fold_number": len(folds) + 1,
            "training_start_period": calendar_months[0],
            "training_cutoff_period": _period(training_cutoff),
            "test_start_period": _period(test_start),
            "test_end_period": _period(test_end),
            "training_episode_ids": training_ids,
            "test_episode_ids": test_ids,
        })
        test_start_position += test_block_months
    holdout_ids = [
        row["episode_id"]
        for row in normalized_episodes
        if holdout_start <= row["_start"] <= holdout_end
        and row["_end"] <= holdout_end
        and row["_outcome_end"] <= holdout_end
        and row["_label_available"] <= holdout_end
    ]
    incomplete_holdout_ids = [
        row["episode_id"]
        for row in normalized_episodes
        if holdout_start <= row["_start"] <= holdout_end
        and row["episode_id"] not in holdout_ids
    ]
    return {
        "methodology_version": METHODOLOGY_VERSION,
        "folds": folds,
        "final_holdout": {
            "start_period": _period(holdout_start),
            "end_period": _period(holdout_end),
            "complete_episode_ids": holdout_ids,
            "incomplete_episode_ids": incomplete_holdout_ids,
            "opened": False,
        },
        "controls": {"outcome_values_accessed": False, "final_holdout_scored": False, "allocation_authorized": False, "trades_authorized": False},
    }


def fit_training_statistics(rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, float]]:
    """Fit ordered six-sleeve means and sample scales on training rows only."""
    if len(rows) < 2:
        raise ValueError("at least two training rows are required")
    columns = {name: [] for name in LOSS_ORDER}
    for row in rows:
        if not isinstance(row, Mapping) or tuple(row.keys()) != LOSS_ORDER:
            raise ValueError("training outcome row must use the exact ordered loss vector")
        for name in LOSS_ORDER:
            columns[name].append(_finite_number(row[name], f"training outcome {name}"))
    result = {}
    for name, values in columns.items():
        mean = math.fsum(values) / len(values)
        variance = math.fsum((value - mean) ** 2 for value in values) / (len(values) - 1)
        scale = math.sqrt(variance)
        if not math.isfinite(scale) or scale <= 0:
            raise ValueError(f"training scale is zero or non-finite for {name}")
        result[name] = {"mean": mean, "sample_scale_ddof_1": scale}
    return result


def standardized_six_sleeve_loss(
    realized: Mapping[str, Any], prediction: Mapping[str, Any], training_statistics: Mapping[str, Mapping[str, Any]]
) -> float:
    if tuple(realized.keys()) != LOSS_ORDER or tuple(prediction.keys()) != LOSS_ORDER or tuple(training_statistics.keys()) != LOSS_ORDER:
        raise ValueError("loss inputs must use the exact ordered loss vector")
    terms = []
    for name in LOSS_ORDER:
        actual = _finite_number(realized[name], f"realized {name}")
        predicted = _finite_number(prediction[name], f"prediction {name}")
        stat = training_statistics[name]
        if not isinstance(stat, Mapping) or set(stat) != {"mean", "sample_scale_ddof_1"}:
            raise ValueError("training statistic schema differs")
        scale = _finite_number(stat["sample_scale_ddof_1"], f"scale {name}")
        if scale <= 0:
            raise ValueError("training scales must be positive")
        terms.append(((actual - predicted) / scale) ** 2)
    loss = math.fsum(terms) / len(LOSS_ORDER)
    if not math.isfinite(loss):
        raise ValueError("loss must be finite")
    return loss


def cluster_loss_differentials(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Reduce dependence-connected episodes to one mean differential per cluster."""
    expected = {"episode_id", "start_period", "outcome_end_period", "loss_differential"}
    normalized = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, Mapping) or set(row) != expected:
            raise ValueError("loss differential row schema differs")
        episode_id = row["episode_id"]
        if not isinstance(episode_id, str) or not episode_id or episode_id in seen:
            raise ValueError("episode_id must be unique")
        seen.add(episode_id)
        start = _month_index(row["start_period"])
        end = _month_index(row["outcome_end_period"])
        if end - start != HORIZON_MONTHS:
            raise ValueError("loss differential must use a 12-month outcome interval")
        normalized.append((start, end, episode_id, _finite_number(row["loss_differential"], "loss differential")))
    normalized.sort()
    clusters: list[list[tuple[int, int, str, float]]] = []
    for row in normalized:
        if not clusters:
            clusters.append([row])
            continue
        previous_cluster = clusters[-1]
        cluster_max_end = max(item[1] for item in previous_cluster)
        cluster_last_start = max(item[0] for item in previous_cluster)
        # Outcome intervals are half-open [start, end): starts exactly 12 months
        # apart do not overlap and may form separate dependence clusters.
        if row[0] < cluster_max_end or row[0] - cluster_last_start < HORIZON_MONTHS:
            previous_cluster.append(row)
        else:
            clusters.append([row])
    return [{
        "cluster_number": index + 1,
        "episode_ids": [row[2] for row in cluster],
        "mean_loss_differential": math.fsum(row[3] for row in cluster) / len(cluster),
    } for index, cluster in enumerate(clusters)]


def exact_one_sided_sign_test(cluster_differentials: Sequence[Any]) -> dict[str, Any]:
    values = [_finite_number(value, "cluster differential") for value in cluster_differentials]
    non_tied = [value for value in values if value != 0.0]
    positives = sum(value > 0 for value in non_tied)
    n = len(non_tied)
    if n < 5:
        return {"total_clusters": len(values), "effective_non_tied_clusters": n, "positive_clusters": positives, "raw_p_value": 1.0, "abstain": True}
    p_value = math.fsum(comb(n, count) for count in range(positives, n + 1)) * (0.5 ** n)
    return {"total_clusters": len(values), "effective_non_tied_clusters": n, "positive_clusters": positives, "raw_p_value": p_value, "abstain": False}


def holm_bonferroni(raw_p_values: Mapping[str, Any], *, alpha: float = 0.05) -> list[dict[str, Any]]:
    if isinstance(alpha, bool) or not isinstance(alpha, (int, float)) or not 0 < float(alpha) < 1:
        raise ValueError("alpha must be strictly between zero and one")
    expected_ids = tuple(f"training_mean|{scenario}|12" for scenario in SCENARIO_ORDER)
    if set(raw_p_values) != set(expected_ids):
        raise ValueError("raw p-values must contain the exact four primary hypotheses")
    ordered = []
    for hypothesis_id, raw in raw_p_values.items():
        p_value = _finite_number(raw, "raw p-value")
        if not 0 <= p_value <= 1:
            raise ValueError("raw p-values must be in [0, 1]")
        ordered.append((p_value, hypothesis_id))
    ordered.sort(key=lambda item: (item[0], item[1]))
    stopped = False
    running_adjusted = 0.0
    results = []
    family_size = len(ordered)
    for index, (p_value, hypothesis_id) in enumerate(ordered, start=1):
        threshold = float(alpha) / (family_size - index + 1)
        reject = not stopped and p_value <= threshold
        if not reject:
            stopped = True
        running_adjusted = max(running_adjusted, min(1.0, p_value * (family_size - index + 1)))
        results.append({"hypothesis_id": hypothesis_id, "raw_p_value": p_value, "holm_threshold": threshold, "holm_adjusted_p_value": running_adjusted, "reject": reject})
    return results


def evaluate_evidence_gate(
    *, outer_fold_count: int, training_episode_count: int, oos_episode_count: int,
    final_holdout_episode_count: int, effective_oos_cluster_count: int,
    aggregate_effective_oos_cluster_count: int,
) -> dict[str, Any]:
    supplied = {
        "outer_fold_count": outer_fold_count,
        "training_episode_count": training_episode_count,
        "oos_episode_count": oos_episode_count,
        "final_holdout_episode_count": final_holdout_episode_count,
        "effective_oos_cluster_count": effective_oos_cluster_count,
        "aggregate_effective_oos_cluster_count": aggregate_effective_oos_cluster_count,
    }
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in supplied.values()):
        raise ValueError("evidence counts must be non-negative integers")
    minimums = {
        "outer_fold_count": 3,
        "training_episode_count": 8,
        "oos_episode_count": 5,
        "final_holdout_episode_count": 2,
        "effective_oos_cluster_count": 5,
        "aggregate_effective_oos_cluster_count": 20,
    }
    failures = [name for name in minimums if supplied[name] < minimums[name]]
    return {"passed": not failures, "failures": failures, "disposition": "eligible_for_statistical_review_only" if not failures else "abstain", "admission_authorized": False, "allocation_authorized": False}
