"""Fail-closed validation for the results-blind PIT v3 specification candidate."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-calibration-methodology-prereg-v3-2026-08-06.json"
CANONICAL_SHA256 = "910e74dfec66ffeac6204de440fe0538877a086d2e2dcba0d4c96ff29722f339"

EXPECTED_BINDINGS = {
    "successor_factor_binding_v3": ("services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-successor-v3.json", "ab1c46afea5ed2be5b4aa3db8e30e7264fe7509d07a2bc734c8e60d1f03db640", "normative_input_contract"),
    "successor_binding_clean_review": ("docs/fund/stage3-successor-factor-binding-v3-independent-review-2026-08-06.json", "5483712f4bad44b696b41820c58c01b46dd61ab84c420d04d02c21deaf053df7", "normative_review_evidence"),
    "proxy_owner_acceptance": ("docs/fund/stage3-final-proxy-reassessment-owner-acceptance-2026-08-06.json", "d568c567994bc727526baf1fe4f359c95ba50c610f6da44e6fdd43491c04f95a", "normative_owner_decision"),
    "proxy_acceptance_clean_review": ("docs/fund/stage3-final-proxy-reassessment-acceptance-independent-review-2026-08-06.json", "8d1e83324c911a12e807933d7e0ed6c1141b7a2315bfa697ca352e71c7fb808b", "normative_review_evidence"),
    "walk_forward_design": ("docs/fund/stage3-pit-walk-forward-oos-design-2026-08-06.json", "9b9bd02235e8b3b8a520da466a485bf45cb7942d967edb32fd74b735ec643af4", "normative_design_with_explicit_v3_clarifications"),
    "outcome_methodology": ("docs/fund/stage3-outcome-reconciliation-methodology-2026-08-06.json", "d359d731b2feef0c5e227fde55da291eab6b47c6f0f945aaf7c8d918f5bae0ea", "normative_outcome_contract"),
    "outcome_methodology_clean_review": ("docs/fund/stage3-outcome-source-and-methodology-independent-review-2026-08-06.json", "4065e7f2a6b83d7e5616118084ee0e919c50881a06e6669dc226f4043fd6d610", "normative_review_evidence"),
    "scenario_registry": ("services/api/config/fund_scenarios/pilot_project_owner_personal_fund.json", "543a0e72a0744c1e73ea2827b3d7c5ecc4c2db05a13bfb435499ae787951b378", "normative_12_month_label_registry"),
    "factor_operator_code": ("services/api/app/fund_policy/pit_calibration_methodology.py", "d435fc5ae5f4eec01b1259578bd6dce34c0cd4417d2e12e9d0ebaff5c16cd2be", "legacy_nonconforming_reference_only"),
    "joint_calibration_code": ("services/api/app/fund_policy/historical_scenario_calibration.py", "217f61fc6ad4a891556da3c9a3da53e8a0b799e9733fcca0638cbffa3a205607", "legacy_nonconforming_reference_only"),
    "scenario_mapping_code": ("services/api/app/fund_policy/named_scenario_mapping.py", "fce82928097bd9fd4677ebf439d4067eb5efc7df8e7fcc5743540ab09535769a", "legacy_nonconforming_reference_only"),
    "scenario_registry_code": ("services/api/app/fund_policy/scenario_foundation.py", "2a99ab771ccaf20e581126084308fe38cd68d5fdaeef2a8426b47936fff49154", "legacy_nonconforming_reference_only"),
}

EXPECTED_TOP_LEVEL = {
    "schema_version", "artifact", "methodology_version", "as_of_date", "owner_profile_id",
    "status", "purpose", "supersedes_without_mutating", "bindings", "walk_forward_contract",
    "factor_contract", "scenario_contract", "outcome_contract", "implementation_contract",
    "threshold_and_loss_budget_contract", "ordering_clarification", "execution_gate",
    "results_blind_controls", "authority",
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        if set(actual) != set(expected):
            return False
        return all(_strict_equal(actual[key], expected[key]) for key in expected)
    if isinstance(expected, list):
        if len(actual) != len(expected):
            return False
        return all(_strict_equal(actual_item, expected_item) for actual_item, expected_item in zip(actual, expected))
    return actual == expected


def _require_exact(actual: Any, expected: Any, label: str) -> None:
    if not _strict_equal(actual, expected):
        raise ValueError(f"PIT preregistration {label} differs")


def validate_pit_preregistration_v3(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or set(payload) != EXPECTED_TOP_LEVEL:
        raise ValueError("PIT preregistration v3 fields differ from the exact contract")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT preregistration v3 differs from frozen content")
    _require_exact({key: payload[key] for key in (
        "schema_version", "artifact", "methodology_version", "as_of_date", "owner_profile_id",
        "status", "purpose", "supersedes_without_mutating",
    )}, {
        "schema_version": "1.1",
        "artifact": "stage3_pit_calibration_methodology_prereg_v3",
        "methodology_version": "stage3-pit-preregistration:v3",
        "as_of_date": "2026-08-06",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "results_blind_specification_candidate_withheld_pending_conforming_implementation_ex_ante_classifier_FX_and_threshold_protocol",
        "purpose": "freeze_a_results_blind_specification_for_the_reduced_successor_PIT_walk_forward_research_test_without_authorizing_execution",
        "supersedes_without_mutating": "docs/fund/stage3-pit-calibration-methodology-prereg-v2-2026-08-06.json",
    }, "identity contract")

    bindings = payload["bindings"]
    if set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("PIT preregistration binding set differs")
    for name, (expected_path, expected_sha, expected_role) in EXPECTED_BINDINGS.items():
        binding = bindings[name]
        _require_exact(binding, {"path": expected_path, "sha256": expected_sha, "role": expected_role}, f"binding {name}")
        relative = Path(expected_path)
        path = repo_root / relative
        if (relative.is_absolute() or ".." in relative.parts or path.is_symlink()
                or repo_root.resolve() not in path.resolve().parents or not path.is_file()
                or _sha(path) != expected_sha):
            raise ValueError(f"PIT preregistration binding {name} is missing or changed")

    _require_exact(payload["walk_forward_contract"], {
        "bound_design_applies_except_for_explicit_v3_clarifications": True,
        "split_method": "expanding_window_nested_walk_forward",
        "initial_training_minimum_months": 120,
        "test_block_months": 24,
        "primary_outcome_horizons_months": [12],
        "three_and_six_month_horizons_status": "excluded_from_v3_primary_family_because_the_bound_scenario_registry_defines_12_month_labels",
        "training_only_normalization": True,
        "whole_episode_grouping": True,
        "overlapping_outcome_leakage_permitted": False,
        "purge_rule": "remove_every_training_episode_whose_12_month_outcome_window_overlaps_the_test_block_or_final_holdout",
        "final_holdout": "most_recent_complete_24_month_block_untouched_until_model_threshold_and_admission_gates_are_frozen",
        "primary_hypothesis_family": ["goldilocks_at_12_months", "reflation_at_12_months", "stagflation_at_12_months", "recession_disinflation_at_12_months"],
        "primary_hypothesis_family_size": 4,
        "multiple_testing": "exact_clustered_one_sided_binomial_sign_test_then_Holm_Bonferroni_across_exactly_the_four_ordered_primary_hypotheses_at_FWER_0_05",
        "underpowered_or_failed_result": "abstain",
    }, "walk-forward contract")
    _require_exact(payload["factor_contract"], {
        "ordered_predictor_vector": ["credit_spreads", "growth", "inflation", "real_yield"],
        "credit_source": "BAMLH0A0HYM2",
        "all_sources_transformations_horizon_operators_and_known_by_rules": "exactly_inherit_bound_successor_factor_binding_v3_without_override",
        "known_by_reconstruction_required": True,
        "factor_admission_at_freeze": False,
        "silent_factor_addition_removal_reordering_or_substitution_permitted": False,
    }, "factor contract")
    _require_exact(payload["scenario_contract"], {
        "ordered_scenario_horizon_pairs": [
            {"scenario_id": "goldilocks", "horizon_months": 12},
            {"scenario_id": "reflation", "horizon_months": 12},
            {"scenario_id": "stagflation", "horizon_months": 12},
            {"scenario_id": "recession_disinflation", "horizon_months": 12},
        ],
        "classification_semantics": "ex_post_12_month_macro_path_label_for_descriptive_conditional_distribution_research_only",
        "label_information_available_at_episode_start": False,
        "live_prediction_or_allocation_use_authorized": False,
        "separately_frozen_ex_ante_classifier_bound": False,
        "mandatory_abstentions": ["fiscal_bond_selloff", "technology_drawdown", "energy_shock", "liquidity_crisis"],
        "abstention_reasons": "exactly_inherit_bound_successor_factor_binding_v3_dependency_graph",
        "silent_scenario_reactivation_or_duplicate_permitted": False,
    }, "scenario contract")
    _require_exact(payload["outcome_contract"], {
        "ordered_loss_vector": ["broad_commodities", "cash", "global_equity", "gold", "inflation_linked_bonds", "nominal_government_bonds"],
        "predictor_dimensions_are_not_loss_dimensions": True,
        "reporting_currency": "EUR",
        "role": "six_dimension_final_corrected_realized_evaluation_targets_only",
        "monthly_alignment": "exact_common_prior_and_current_anchor_dates_as_bound_in_the_outcome_methodology",
        "dimensionwise_loss": "predeclared_economic_loss_on_each_of_the_six_ordered_sleeve_returns_with_training_only_scale_estimation_then_predeclared_aggregate",
        "value_access_at_specification_stage": False,
        "same_timestamp_FX_alignment_resolved": False,
        "USD_outcome_access_before_FX_resolution": False,
        "prior_machine_processed_package_eligible": False,
    }, "outcome contract")
    _require_exact(payload["implementation_contract"], {
        "conforming_v3_execution_code_bound": False,
        "legacy_bound_code_executable_for_v3": False,
        "required_capabilities": ["known_by_reconstruction", "nested_expanding_walk_forward", "12_month_maturity_purge", "final_holdout_isolation", "training_only_normalization", "whole_episode_clustering", "six_dimension_loss", "exact_clustered_binomial_sign_test", "deterministic_Holm_Bonferroni", "power_and_abstention_gates"],
        "synthetic_golden_test_suite_complete": False,
        "independent_code_review_complete": False,
        "implementation_binding_requires_new_results_blind_artifact": True,
    }, "implementation contract")
    _require_exact(payload["threshold_and_loss_budget_contract"], {
        "protocol_complete": False,
        "numeric_admission_thresholds_defined": False,
        "historical_or_development_window_can_pass": False,
        "required_before_outcome_access": True,
        "required_outputs": ["power_analysis", "minimum_effective_sample_size", "six_dimension_economic_loss_budget_and_aggregate", "equivalence_or_confidence_interval_rule", "exact_four_hypothesis_multiple_testing_policy", "independent_review", "owner_acceptance"],
    }, "threshold contract")
    _require_exact(payload["ordering_clarification"], {
        "source_bytes_and_outcome_methodology_sealed": True,
        "outcome_value_lineage_complete": False,
        "proxy_reassessment_and_successor_specification_may_precede_FX_resolution": True,
        "outcome_value_access_calibration_and_admission_may_precede_FX_resolution": False,
    }, "ordering clarification")

    _require_exact(payload["execution_gate"], {
        "independent_specification_v3_review_complete": False,
        "owner_specification_v3_acceptance_complete": False,
        "conforming_v3_implementation_bound": False,
        "synthetic_golden_tests_complete": False,
        "independent_implementation_review_complete": False,
        "separate_ex_ante_classifier_contract_complete": False,
        "same_timestamp_FX_or_fixed_reference_policy_complete": False,
        "threshold_and_loss_budget_protocol_complete": False,
        "outcome_access_gate_complete": False,
        "all_required_before_value_processing": True,
    }, "execution gates")
    _require_exact(payload["results_blind_controls"], {
        "outcome_values_accessed": False,
        "scenario_results_accessed": False,
        "calibration_run": False,
        "parameters_selected": False,
        "database_rows_read": False,
        "database_rows_written": False,
        "prior_quarantined_package_consumed": False,
    }, "results-blind controls")
    _require_exact(payload["authority"], {
        "preregistration_v3_specification_candidate_complete": True,
        "preregistration_v3_executable_or_frozen": False,
        "outcome_value_access_authorized": False,
        "calibration_authorized": False,
        "live_scenario_prediction_authorized": False,
        "factor_admission_authorized": False,
        "allocation_authorized": False,
        "capital_deployment_authorized": False,
        "orders_authorized": False,
        "trades_authorized": False,
    }, "authority")
    return {"valid": True, "status": "withheld", "predictors": 4, "loss_dimensions": 6, "primary_hypotheses": 4, "outcome_access_authorized": False, "calibration_authorized": False}


def load_and_validate_pit_preregistration_v3(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_pit_preregistration_v3(json.loads(path.read_text(encoding="utf-8")))
