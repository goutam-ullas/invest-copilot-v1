"""Conservative six-metric owner-option research from the canonical ledger."""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence


METRICS = (
    "pre_tax_nominal_geometric_return", "annualized_volatility",
    "maximum_drawdown_magnitude", "expected_shortfall_5pct",
    "annualized_turnover", "annualized_trading_cost",
)
MAXIMIZE = {"pre_tax_nominal_geometric_return"}
COMPARISON_TOLERANCE = 1e-6
STRICT_TOLERANCE = 1e-4
TARGET_VOLATILITY = 0.08
CEILING_VOLATILITY = 0.10


class StrategicOwnerOptionsError(ValueError):
    pass


def summarize_candidate(candidate_id: str, variant_metrics: Sequence[Mapping[str, float]]) -> dict[str, Any]:
    if not candidate_id or len(variant_metrics) != 135:
        raise StrategicOwnerOptionsError("candidate evidence is incomplete")
    intervals = {}
    for metric in METRICS:
        values = [row.get(metric) for row in variant_metrics]
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) for value in values):
            raise StrategicOwnerOptionsError("candidate metric differs")
        intervals[metric] = {"lower": min(values), "upper": max(values)}
    scores = {
        metric: intervals[metric]["lower" if metric in MAXIMIZE else "upper"]
        for metric in METRICS
    }
    return {"candidate_id": candidate_id, "intervals": intervals, "conservative_scores": scores}


def dominates(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    weak = True
    strict = False
    for metric in METRICS:
        lvalue = left["conservative_scores"][metric]
        rvalue = right["conservative_scores"][metric]
        if metric in MAXIMIZE:
            weak &= lvalue >= rvalue - COMPARISON_TOLERANCE
            strict |= lvalue >= rvalue + STRICT_TOLERANCE
        else:
            weak &= lvalue <= rvalue + COMPARISON_TOLERANCE
            strict |= lvalue <= rvalue - STRICT_TOLERANCE
    return weak and strict


def build_options(candidates: Sequence[Mapping[str, Any]], ineligible: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    if not candidates:
        raise StrategicOwnerOptionsError("eligible candidate universe is empty")
    identities = [row["candidate_id"] for row in candidates]
    if len(set(identities)) != len(identities):
        raise StrategicOwnerOptionsError("candidate identity is duplicated")
    frontier = sorted(
        [row for row in candidates if not any(other is not row and dominates(other, row) for other in candidates)],
        key=lambda row: row["candidate_id"],
    )
    roles = []
    selected = set()
    selectors = (
        ("lowest_risk", lambda: min(frontier, key=lambda row: (row["conservative_scores"]["annualized_volatility"], row["candidate_id"]))),
        ("closest_current_target", lambda: min(
            [row for row in frontier if row["conservative_scores"]["annualized_volatility"] <= CEILING_VOLATILITY + COMPARISON_TOLERANCE],
            key=lambda row: (abs(row["conservative_scores"]["annualized_volatility"] - TARGET_VOLATILITY), row["candidate_id"]),
        )),
        ("highest_observed_frontier_volatility", lambda: min(frontier, key=lambda row: (-row["conservative_scores"]["annualized_volatility"], row["candidate_id"]))),
    )
    for role, selector in selectors:
        try:
            row = selector()
        except ValueError:
            continue
        if row["candidate_id"] in selected:
            continue
        selected.add(row["candidate_id"])
        volatility = row["conservative_scores"]["annualized_volatility"]
        roles.append({
            "role": role,
            "candidate_id": row["candidate_id"],
            "mandate_bucket": "within_current_ceiling" if volatility <= CEILING_VOLATILITY + COMPARISON_TOLERANCE else "mandate_amendment_required",
            "conservative_scores": row["conservative_scores"],
        })
    labelled_candidates = []
    for row in candidates:
        volatility = row["conservative_scores"]["annualized_volatility"]
        labelled_candidates.append({
            **row,
            "mandate_bucket": "within_current_ceiling" if volatility <= CEILING_VOLATILITY + COMPARISON_TOLERANCE else "mandate_amendment_required",
        })
    return {
        "schema_version": "1.0", "status": "research_only",
        "eligible_candidate_count": len(candidates), "ineligible_candidates": list(ineligible),
        "pareto_candidate_ids": [row["candidate_id"] for row in frontier],
        "role_options": roles, "candidate_summaries": labelled_candidates,
        "limitations": [
            "nominal_pre_tax_only", "no_real_return", "no_tax",
            "no_recovery_or_failure_probability", "no_instrument_or_transition_evidence",
            "EUR_FX_sufficiency_unresolved", "inflation_and_cash_hurdles_unresolved",
            "sampling_and_model_uncertainty_unresolved", "variant_probabilities_unknown",
            "named_stress_behavior_unresolved", "five_unadmitted_active_candidates_excluded",
        ],
        "portfolio_authority": "none",
    }
