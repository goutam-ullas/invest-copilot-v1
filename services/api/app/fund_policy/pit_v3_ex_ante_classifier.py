"""Exact, results-blind validator for the PIT v3 ex-ante classifier proposal."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v3-ex-ante-classifier-proposal-2026-08-06.json"
CANONICAL_SHA256 = "ef348c52eb16859ce9f98793af7c3f5dd8a1e644e339271fd4d74af003eac983"

EXPECTED_BINDINGS = {
    "clean_pit_v3_specification": {
        "path": "docs/fund/stage3-pit-calibration-methodology-prereg-v3-2026-08-06.json",
        "sha256": "f07cd96ad9f7cfeafd5a66c73e145137a32f2e9cf0e2a2b0214849f07ec76bc8",
        "role": "normative_results_blind_successor_specification_candidate",
    },
    "clean_pit_v3_specification_review": {
        "path": "docs/fund/stage3-pit-preregistration-v3-specification-independent-review-2026-08-06.json",
        "sha256": "a24933e5e4dd3338c26a94c91a54441dbfe7ef8b09ba8b011e0527eec2f52ad8",
        "role": "normative_clean_independent_review",
    },
    "successor_factor_binding_v3": {
        "path": "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-successor-v3.json",
        "sha256": "ab1c46afea5ed2be5b4aa3db8e30e7264fe7509d07a2bc734c8e60d1f03db640",
        "role": "normative_predictor_source_transformation_and_known_by_contract",
    },
}

TOP_LEVEL_KEYS = {
    "schema_version", "artifact", "proposal_version", "as_of_date", "owner_profile_id",
    "status", "purpose", "bindings", "semantic_boundary", "information_set_contract",
    "target_contract", "estimation_contract", "walk_forward_contract", "abstention_contract",
    "output_contract", "owner_decisions_required", "implementation_gates",
    "results_blind_controls", "authority",
}

FORECAST_CLASSES = [
    "forecast_goldilocks_at_12_months",
    "forecast_reflation_at_12_months",
    "forecast_stagflation_at_12_months",
    "forecast_recession_disinflation_at_12_months",
]
EX_POST_LABELS = ["goldilocks", "reflation", "stagflation", "recession_disinflation"]
PREDICTORS = ["credit_spreads", "growth", "inflation", "real_yield"]

ZERO_AUTHORITY = {
    "methodology_proposal_complete": True,
    "classifier_specification_frozen": False,
    "outcome_value_access_authorized": False,
    "calibration_authorized": False,
    "live_prediction_authorized": False,
    "scenario_admission_authorized": False,
    "factor_admission_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(
            _strict_equal(actual[key], value) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _strict_equal(item, value) for item, value in zip(actual, expected)
        )
    return actual == expected


def _require(actual: Any, expected: Any, label: str) -> None:
    if not _strict_equal(actual, expected):
        raise ValueError(f"ex-ante classifier {label} differs")


def _reject_non_finite(value: Any) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("ex-ante classifier non-finite metadata is prohibited")
    if isinstance(value, Mapping):
        for nested in value.values():
            _reject_non_finite(nested)
    elif isinstance(value, list):
        for nested in value:
            _reject_non_finite(nested)


def _verify_binding(repo_root: Path, name: str, binding: Mapping[str, Any]) -> None:
    relative = Path(binding["path"])
    path = repo_root / relative
    resolved_root = repo_root.resolve()
    resolved_path = path.resolve()
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or path.is_symlink()
        or resolved_root not in resolved_path.parents
        or not path.is_file()
        or hashlib.sha256(path.read_bytes()).hexdigest() != binding["sha256"]
    ):
        raise ValueError(f"ex-ante classifier binding {name} is missing or changed")


def validate_pit_v3_ex_ante_classifier(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT, verify_bindings: bool = True
) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise TypeError("ex-ante classifier proposal must be a mapping")
    _reject_non_finite(payload)
    if set(payload) != TOP_LEVEL_KEYS:
        raise ValueError("ex-ante classifier fields differ from the exact contract")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("ex-ante classifier proposal differs from frozen content")

    _require({key: payload[key] for key in (
        "schema_version", "artifact", "proposal_version", "as_of_date", "owner_profile_id",
        "status", "purpose",
    )}, {
        "schema_version": "1.0",
        "artifact": "stage3_pit_v3_ex_ante_classifier_proposal",
        "proposal_version": "stage3-pit-v3-ex-ante-classifier:v1",
        "as_of_date": "2026-08-06",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "results_blind_proposal_pending_independent_review_and_owner_acceptance",
        "purpose": "specify_an_episode_start_information_classifier_for_successor_preregistration_development_without_accessing_results_or_granting_prediction_admission_or_allocation_authority",
    }, "identity")

    _require(payload["bindings"], EXPECTED_BINDINGS, "bindings")
    if verify_bindings:
        for name, binding in EXPECTED_BINDINGS.items():
            _verify_binding(repo_root, name, binding)

    semantic = payload["semantic_boundary"]
    _require(semantic["ordered_forecast_classes"], FORECAST_CLASSES, "forecast classes")
    _require(semantic["ordered_ex_post_descriptive_labels"], EX_POST_LABELS, "ex-post labels")
    for field in (
        "forecast_is_realized_label", "forecast_is_current_macro_state_fact",
        "descriptive_label_available_at_episode_start", "label_name_reuse_without_forecast_prefix_permitted",
        "eight_named_scenario_registry_replaced_or_expanded",
    ):
        _require(semantic[field], False, f"semantic boundary {field}")

    information = payload["information_set_contract"]
    _require(information["ordered_predictor_vector"], PREDICTORS, "predictor order")
    _require(information["maximum_release_lag_days"], 120, "release lag")
    for field in (
        "source_transform_unit_and_known_by_override_permitted",
        "same_period_future_release_or_revised_value_permitted",
        "prospective_diagnostic_or_forward_monitor_factors_permitted",
        "ten_year_yield_as_separate_predictor_permitted",
        "missing_leg_fallback_imputation_or_carry_forward_permitted",
    ):
        _require(information[field], False, f"information control {field}")

    target = payload["target_contract"]
    _require(target["training_target_role_only"], True, "target role")
    _require(target["horizon_months"], 12, "target horizon")
    _require(
        [item["forecast_class"] for item in target["class_mapping"]],
        FORECAST_CLASSES,
        "target forecast mapping",
    )
    _require(
        [item["mature_training_label"] for item in target["class_mapping"]],
        EX_POST_LABELS,
        "target label mapping",
    )
    _require(target["target_or_sleeve_outcome_available_to_live_prediction"], False, "live target access")
    _require(target["sleeve_returns_used_as_classifier_features_or_targets"], False, "sleeve use")

    estimation = payload["estimation_contract"]
    _require(estimation["lambda_grid_in_order"], [0.01, 0.1, 1.0, 10.0, 100.0], "lambda grid")
    _require(estimation["minimum_distinct_mature_training_episodes_per_class"], 8, "episode floor")
    _require(estimation["all_four_classes_required"], True, "class requirement")
    _require(estimation["training_only_parameter_estimation"], True, "training-only estimation")
    _require(estimation["full_sample_or_test_block_parameter_estimation_permitted"], False, "test estimation")
    _require(estimation["manual_parameter_override_after_results_permitted"], False, "manual override")

    walk = payload["walk_forward_contract"]
    _require(walk["initial_training_minimum_months"], 120, "initial training months")
    _require(walk["outer_test_block_months"], 24, "test block months")
    for field in (
        "inherit_bound_v3_split_and_leakage_contract_without_override",
        "training_label_maturity_enforced_before_each_fit", "twelve_month_overlap_purge_enforced",
        "boundary_episode_excluded_from_estimation_and_scoring", "whole_contiguous_episode_grouping",
    ):
        _require(walk[field], True, f"walk-forward control {field}")
    _require(walk["random_k_fold_or_retrospective_refit_permitted"], False, "retrospective fitting")

    abstention = payload["abstention_contract"]
    _require(abstention["minimum_largest_probability"], 0.5, "probability threshold")
    _require(abstention["minimum_probability_margin"], 0.15, "margin threshold")
    _require(abstention["threshold_equality_passes"], True, "threshold equality")
    _require(abstention["class_tie_breaking_permitted"], False, "class tie")
    _require(abstention["missingness_imputation_class_bridging_or_threshold_relaxation_permitted"], False, "abstention bypass")
    _require(abstention["abstention_counts_as_prediction_success"], False, "abstention success")
    _require(abstention["abstention_can_trigger_allocation_change"], False, "abstention allocation")

    output = payload["output_contract"]
    _require(output["allocation_weight_target_position_order_or_trade_fields_permitted"], False, "output authority")
    _require(output["forecast_display_without_ex_ante_and_research_only_qualification_permitted"], False, "display qualification")
    _require(output["live_prediction_publication_authorized"], False, "publication authority")

    decisions = payload["owner_decisions_required"]
    current = decisions["current_exact_decision"]
    _require(current, {
        "decision_id": "accept_ex_ante_classifier_v1_for_successor_preregistration_development_only",
        "options": [
            "accept_exact_proposal_for_successor_preregistration_development_only",
            "reject_and_require_new_version",
        ],
        "selected_option": None,
        "status": "pending",
        "acceptance_may_be_inferred": False,
    }, "current owner decision")
    _require(
        [item["decision_id"] for item in decisions["later_separate_decisions"]],
        [
            "freeze_conforming_classifier_implementation_for_results_blind_research_execution",
            "authorize_outcome_access_and_walk_forward_scoring",
            "admit_or_reject_classifier_for_live_prediction",
            "authorize_any_factor_admission_allocation_or_capital_use",
        ],
        "later owner decisions",
    )
    _require([item["status"] for item in decisions["later_separate_decisions"]], ["not_yet_eligible"] * 4, "later decision status")

    _require(payload["implementation_gates"], {
        "proposal_independent_review_complete": False,
        "proposal_owner_acceptance_complete": False,
        "conforming_classifier_implementation_complete": False,
        "synthetic_golden_tests_complete": False,
        "implementation_independent_review_complete": False,
        "classifier_frozen_in_successor_preregistration": False,
        "outcome_access_gate_complete": False,
    }, "implementation gates")
    _require(payload["results_blind_controls"], {
        "outcome_values_accessed": False,
        "scenario_results_accessed": False,
        "private_holdings_accessed": False,
        "database_rows_read": False,
        "database_rows_written": False,
        "provider_calls_made": False,
        "calibration_run": False,
        "classifier_fit_run": False,
        "parameters_selected_from_results": False,
    }, "results-blind controls")
    _require(payload["authority"], ZERO_AUTHORITY, "authority")
    return {
        "valid": True,
        "status": "pending_independent_review_and_owner_acceptance",
        "predictors": 4,
        "forecast_classes": 4,
        "abstention_preserved": True,
        "outcome_access_authorized": False,
        "allocation_authorized": False,
    }


def load_and_validate_pit_v3_ex_ante_classifier(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_pit_v3_ex_ante_classifier(json.loads(path.read_text(encoding="utf-8")))
