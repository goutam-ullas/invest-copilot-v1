"""Fail-closed validator for the results-blind PIT v3 power feasibility precheck."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v3-power-feasibility-precheck-2026-08-06.json"
CANONICAL_SHA256 = "dfc9a0503765e24769530e333f471346bd70ef297b910b7b665ce7de36f5fb42"
EXPECTED_BINDINGS = {
    "market_lineage_inventory": {"path": "docs/fund/stage3-existing-market-lineage-inventory-2026-08-06.json", "sha256": "b74cff54242412463e2ed49833159f8f06323bdf6a28e314e603da461b3efc34"},
    "market_lineage_review": {"path": "docs/fund/stage3-existing-market-lineage-inventory-independent-review-2026-08-06.json", "sha256": "48b74befd368c4b74ab12ee6aeb5568bad1109fcb7c66ae8f98005a28c7c28f9"},
    "threshold_candidate": {"path": "docs/fund/stage3-pit-v3-threshold-loss-budget-proposal-2026-08-06.json", "sha256": "e4cb0b06d103f75b5992ed1477e6b5fbd2acbf3ef1d439d4da14d24c34f555a9"},
    "pit_v3_specification": {"path": "docs/fund/stage3-pit-calibration-methodology-prereg-v3-2026-08-06.json", "sha256": "f07cd96ad9f7cfeafd5a66c73e145137a32f2e9cf0e2a2b0214849f07ec76bc8"},
    "pit_v3_specification_review": {"path": "docs/fund/stage3-pit-preregistration-v3-specification-independent-review-2026-08-06.json", "sha256": "a24933e5e4dd3338c26a94c91a54441dbfe7ef8b09ba8b011e0527eec2f52ad8"},
}


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()


def theoretical_cluster_upper_bound(window_count: int, spacing_months: int) -> int:
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 1 for value in (window_count, spacing_months)):
        raise ValueError("window_count and spacing_months must be positive integers")
    return math.ceil(window_count / spacing_months)


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(_strict_equal(actual[key], expected[key]) for key in expected)
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(_strict_equal(left, right) for left, right in zip(actual, expected))
    return actual == expected


def validate_power_feasibility(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_top_level = {"schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose", "bindings", "results_blind_inputs", "frozen_power_requirements", "structural_upper_bounds", "conclusion", "non_data_mined_paths", "next_governance_effect"}
    if not isinstance(payload, Mapping) or set(payload) != expected_top_level:
        raise ValueError("power feasibility fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("power feasibility precheck differs from frozen content")
    expected_identity = {
        "schema_version": "1.0", "artifact": "stage3_pit_v3_power_feasibility_precheck",
        "as_of_date": "2026-08-06", "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "results_blind_structural_infeasibility_found_independent_review_pending",
        "purpose": "determine_whether_the_numeric_power_candidate_can_ever_pass_with_the_sealed_common_history_before_owner_acceptance_or_outcome_access",
    }
    if not _strict_equal({key: payload.get(key) for key in expected_identity}, expected_identity):
        raise ValueError("power feasibility identity differs")
    bindings = payload.get("bindings")
    if not _strict_equal(bindings, EXPECTED_BINDINGS):
        raise ValueError("power feasibility bindings differ")
    for binding in bindings.values():
        if not isinstance(binding, Mapping) or set(binding) != {"path", "sha256"}:
            raise ValueError("power feasibility binding schema differs")
        relative = Path(binding["path"])
        path = repo_root / relative
        if relative.is_absolute() or ".." in relative.parts or path.is_symlink() or repo_root.resolve() not in path.resolve().parents or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("power feasibility binding is missing or changed")
    inputs = payload.get("results_blind_inputs")
    requirements = payload.get("frozen_power_requirements")
    bounds = payload.get("structural_upper_bounds")
    if not _strict_equal(inputs, {"aligned_candidate_first_month": "2011-06", "aligned_candidate_last_month": "2026-07", "aligned_month_count": 182, "overlapping_12_month_window_count": 170, "cluster_start_minimum_spacing_months": 12, "scenario_labels_or_outcome_values_read": False}):
        raise ValueError("power feasibility inputs differ")
    if not _strict_equal(requirements, {"primary_hypothesis_count": 4, "effective_non_tied_clusters_required_per_hypothesis": 58, "aggregate_effective_non_tied_clusters_required": 232, "design_alternative_win_probability": 0.7, "target_power": 0.8, "familywise_alpha": 0.05}):
        raise ValueError("power feasibility requirements differ")
    upper = theoretical_cluster_upper_bound(170, 12)
    if not _strict_equal(bounds, {"formula": "ceiling_of_170_over_12", "maximum_temporally_independent_clusters_across_entire_timeline": upper, "optimistic_maximum_for_any_one_scenario_if_every_cluster_had_that_label": upper, "maximum_aggregate_across_four_mutually_exclusive_scenario_labels": upper, "per_hypothesis_shortfall_at_least": 58 - upper, "aggregate_shortfall_at_least": 232 - upper, "ties_missingness_folds_and_class_partitioning_can_only_reduce_counts": True}):
        raise ValueError("power feasibility upper bounds differ")
    conclusion = payload.get("conclusion")
    if not _strict_equal(conclusion, {"current_four_scenario_power_protocol_feasible": False, "failure_depends_on_observed_returns_or_scenario_performance": False, "failure_is_structural_before_outcome_access": True, "owner_acceptance_as_an_operational_calibration_gate_recommended_now": False, "historical_scenario_engine_can_support_deployable_weight_under_current_contract": False, "current_permitted_role": "descriptive_research_and_prospective_paper_diagnostic_only"}):
        raise ValueError("power feasibility conclusion differs")
    if not _strict_equal(payload.get("non_data_mined_paths"), [
        {"path_id": "strategic_allocation_first", "disposition": "recommended", "description": "base_capital_deployment_on_robust_asset_class_risk_return_liquidity_cost_and_tax_evidence_without_requiring_regime_timing_to_pass"},
        {"path_id": "cross_country_or_long_history_panel", "disposition": "research_new_preregistration_only", "description": "assess_transferable_macro_and_asset_outcome_panels_with_country_crisis_and_currency_clusters_kept_intact"},
        {"path_id": "prospective_classifier", "disposition": "paper_only", "description": "accrue_genuinely_forward_predictions_without_backfilling_or_calling_them_a_track_record"},
        {"path_id": "weaken_thresholds_after_seeing_results", "disposition": "prohibited", "description": "do_not_reselect_effect_size_power_alpha_horizon_or_cluster_rule_from_observed_results"},
    ]):
        raise ValueError("power feasibility paths differ")
    governance = payload.get("next_governance_effect")
    if not _strict_equal(governance, {"threshold_candidate_rejected": False, "threshold_candidate_accepted": False, "independent_feasibility_review_required": True, "owner_decision_required_after_review": "retain_as_an_explicit_abstention_standard_or_commission_a_new_results_blind_feasible_research_design", "outcome_access_authorized": False, "calibration_authorized": False, "allocation_authorized": False, "orders_authorized": False, "trades_authorized": False}):
        raise ValueError("power feasibility governance differs")
    return {"valid": True, "structurally_feasible": False, "maximum_clusters": 15, "required_per_hypothesis": 58, "required_aggregate": 232, "outcome_access_authorized": False}


def load_and_validate_power_feasibility(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_power_feasibility(json.loads(path.read_text(encoding="utf-8")))
