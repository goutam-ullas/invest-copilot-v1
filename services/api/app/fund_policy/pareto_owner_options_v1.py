"""Pure results-blind Pareto owner-option construction protocol v1."""

from __future__ import annotations

import math
from typing import Any, Iterable, Mapping


METRIC_ORDER = (
    "after_cost_after_tax_real_return_range",
    "volatility",
    "maximum_drawdown",
    "expected_shortfall",
    "recovery_time",
    "failure_probability",
    "tax",
    "cost",
    "turnover",
    "model_uncertainty",
)

METRIC_RULES = {
    "after_cost_after_tax_real_return_range": ("maximize", "lower", 0.000001, 0.0001),
    "volatility": ("minimize", "upper", 0.000001, 0.0001),
    "maximum_drawdown": ("minimize", "upper", 0.000001, 0.0001),
    "expected_shortfall": ("minimize", "upper", 0.000001, 0.0001),
    "recovery_time": ("minimize", "upper", 0.000001, 0.01),
    "failure_probability": ("minimize", "upper", 0.000001, 0.0001),
    "tax": ("minimize", "upper", 0.000001, 0.0001),
    "cost": ("minimize", "upper", 0.000001, 0.0001),
    "turnover": ("minimize", "upper", 0.000001, 0.0001),
    "model_uncertainty": ("minimize", "upper", 0.000001, 0.0001),
}

CURRENT_TARGET = 0.08
CURRENT_CEILING = 0.10
CEILING_TOLERANCE = 0.000001
WITHIN_CEILING = "within_current_10_percent_ceiling"
AMENDMENT_REQUIRED = "mandate_amendment_required_above_10_percent_ceiling"
ROLE_ORDER = ("lowest_risk", "closest_current_target", "highest_supported_risk")
AUTHORITY = {
    "outcome_access_authorized": False,
    "recommendation_authorized": False,
    "winner_selection_authorized": False,
    "policy_weights_approved": False,
    "instrument_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


def _number(value: Any, location: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{location} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{location} must be finite")
    return number


def _normalize(candidates: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for candidate in candidates:
        if not isinstance(candidate, Mapping) or set(candidate) != {"candidate_id", "metrics"}:
            raise ValueError("each candidate must contain exactly candidate_id and metrics")
        candidate_id = candidate["candidate_id"]
        if (
            not isinstance(candidate_id, str)
            or not candidate_id
            or not candidate_id.isascii()
            or candidate_id in seen
        ):
            raise ValueError("candidate_id must be unique, nonempty, and ASCII")
        seen.add(candidate_id)
        metrics = candidate["metrics"]
        if not isinstance(metrics, Mapping) or set(metrics) != set(METRIC_ORDER):
            raise ValueError(f"{candidate_id} must contain exactly the frozen metrics")
        normalized_metrics: dict[str, dict[str, float]] = {}
        scores: dict[str, float] = {}
        for metric in METRIC_ORDER:
            interval = metrics[metric]
            if not isinstance(interval, Mapping) or set(interval) != {"lower", "upper"}:
                raise ValueError(f"{candidate_id}.{metric} must be a lower/upper interval")
            lower = _number(interval["lower"], f"{candidate_id}.{metric}.lower")
            upper = _number(interval["upper"], f"{candidate_id}.{metric}.upper")
            if lower > upper:
                raise ValueError(f"{candidate_id}.{metric} lower exceeds upper")
            normalized_metrics[metric] = {"lower": lower, "upper": upper}
            scores[metric] = lower if METRIC_RULES[metric][1] == "lower" else upper
        normalized.append(
            {"candidate_id": candidate_id, "metrics": normalized_metrics, "scores": scores}
        )
    return normalized


def _dominates(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    weakly_no_worse = True
    strictly_better = False
    for metric in METRIC_ORDER:
        direction, _, comparison_tolerance, strict_tolerance = METRIC_RULES[metric]
        left_score = left["scores"][metric]
        right_score = right["scores"][metric]
        if direction == "maximize":
            weakly_no_worse &= left_score >= right_score - comparison_tolerance
            strictly_better |= left_score >= right_score + strict_tolerance
        else:
            weakly_no_worse &= left_score <= right_score + comparison_tolerance
            strictly_better |= left_score <= right_score - strict_tolerance
    return weakly_no_worse and strictly_better


def _pick(candidates: list[dict[str, Any]], role: str) -> dict[str, Any] | None:
    if role == "lowest_risk":
        key = lambda item: (item["scores"]["volatility"], item["candidate_id"])
        return min(candidates, key=key)
    if role == "closest_current_target":
        eligible = [
            item
            for item in candidates
            if item["scores"]["volatility"] <= CURRENT_CEILING + CEILING_TOLERANCE
        ]
        if not eligible:
            return None
        key = lambda item: (
            abs(item["scores"]["volatility"] - CURRENT_TARGET),
            item["candidate_id"],
        )
        return min(eligible, key=key)
    if role == "highest_supported_risk":
        key = lambda item: (-item["scores"]["volatility"], item["candidate_id"])
        return min(candidates, key=key)
    raise AssertionError(f"unknown frozen role: {role}")


def build_pareto_owner_options(
    candidates: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """Construct at most three descriptive options from synthetic or sealed metrics."""

    normalized = _normalize(candidates)
    frontier = [
        candidate
        for candidate in normalized
        if not any(
            other is not candidate and _dominates(other, candidate)
            for other in normalized
        )
    ]
    frontier.sort(key=lambda item: item["candidate_id"])

    options: list[dict[str, Any]] = []
    selected: set[str] = set()
    for role in ROLE_ORDER:
        candidate = _pick(frontier, role) if frontier else None
        if candidate is None or candidate["candidate_id"] in selected:
            continue
        selected.add(candidate["candidate_id"])
        volatility = candidate["scores"]["volatility"]
        options.append(
            {
                "option_order": len(options) + 1,
                "role": role,
                "candidate_id": candidate["candidate_id"],
                "mandate_eligibility": (
                    WITHIN_CEILING
                    if volatility <= CURRENT_CEILING + CEILING_TOLERANCE
                    else AMENDMENT_REQUIRED
                ),
                "conservative_metric_values": {
                    metric: candidate["scores"][metric] for metric in METRIC_ORDER
                },
            }
        )

    frontier_ids = {candidate["candidate_id"] for candidate in frontier}
    return {
        "protocol": "stage4_pareto_owner_options_prereg_v1",
        "options": options,
        "pareto_candidate_count": len(frontier),
        "dominated_candidate_ids": sorted(
            candidate["candidate_id"]
            for candidate in normalized
            if candidate["candidate_id"] not in frontier_ids
        ),
        "output_authority": dict(AUTHORITY),
    }
