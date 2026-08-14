"""Fail-closed validation for the independent PIT v3 power correction."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v3-power-feasibility-independent-review-2026-08-07.json"
CANONICAL_SHA256 = "302e4e9fb6cb13dff75c8d6d1049faad9e34a751e192ce6bac0848840eed43d4"

EXPECTED_BINDINGS = {
    "power_feasibility_precheck": {
        "path": "docs/fund/stage3-pit-v3-power-feasibility-precheck-2026-08-06.json",
        "sha256": "70e79cf724d37963175b0d97b8844b213854ce06b5b535e0ed6749a58ec330d8",
        "role": "reviewed_results_blind_precheck",
    },
    "threshold_loss_budget_proposal": {
        "path": "docs/fund/stage3-pit-v3-threshold-loss-budget-proposal-2026-08-06.json",
        "sha256": "e4cb0b06d103f75b5992ed1477e6b5fbd2acbf3ef1d439d4da14d24c34f555a9",
        "role": "reviewed_results_blind_threshold_candidate",
    },
    "pit_v3_execution_kernel": {
        "path": "services/api/app/fund_policy/pit_v3_execution.py",
        "sha256": "d52c69ab068afa64787d02355ef8e4ad9749a8678b60cfd0ebc351bbae0a9a09",
        "role": "reviewed_clustering_implementation",
    },
    "power_feasibility_tests": {
        "path": "services/api/tests/test_pit_v3_power_feasibility.py",
        "sha256": "33222932b9c8746988f1e3dde5b609fce3a442238ac20bced99108f8fdc2fe8c",
        "role": "reviewed_precheck_tests",
    },
    "threshold_protocol_tests": {
        "path": "services/api/tests/test_pit_v3_threshold_protocol.py",
        "sha256": "bd336e752e357075aadb6b0ae50629e3f5245c38e51e3a7d14eb1b358493efc0",
        "role": "reviewed_threshold_tests",
    },
    "execution_kernel_tests": {
        "path": "services/api/tests/test_pit_v3_execution.py",
        "sha256": "a52e6f13b04e2e1c75b3a6f6e2bdaf48c7c7e5ef9d7eb5fc1abaade116bdd4d6",
        "role": "reviewed_clustering_tests",
    },
}

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_pit_v3_power_feasibility_independent_review",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "status": "independent_review_complete_v3_operational_acceptance_rejected_v4_required",
    "purpose": "correct_the_results_blind_interpretation_of_the_v3_power_feasibility_precheck_and_threshold_protocol_without_accessing_outcomes_or_granting_investment_authority",
    "additive_review_only": True,
}

EXPECTED_REVIEW_BOUNDARY = {
    "source_scope": "bound_artifacts_and_source_code_only",
    "outcome_values_accessed": False,
    "scenario_results_accessed": False,
    "calibration_run": False,
    "database_accessed": False,
    "provider_accessed": False,
    "parameters_selected_from_results": False,
}

EXPECTED_FINDINGS = {
    "cluster_count_interpretation": {
        "precheck_claim": 15,
        "corrected_interpretation": "maximal_nonoverlap_subsample_from_170_rolling_12_month_windows_at_12_month_start_spacing",
        "is_transitive_cluster_output": False,
        "kernel_rule": "transitive_overlap_components_with_half_open_intervals_and_12_month_minimum_start_spacing",
        "continuous_monthly_rolling_sequence_can_collapse_to_one_transitive_cluster": True,
        "half_open_vs_closed_interval_governance_resolved": False,
        "half_open_12_month_spacing_maximum": 15,
        "closed_interval_13_month_spacing_possible_maximum": 14,
        "required_correction": "v4_must_freeze_interval_semantics_and_one_cluster_construction_rule_before_outcome_access",
    },
    "aggregate_count_interpretation": {
        "aggregate_15_is_unconditional": False,
        "aggregate_15_requires": "global_timeline_clustering_before_scenario_partitioning",
        "scenario_specific_clusters_may_overlap_in_calendar_time": True,
        "Holm_permits_dependent_hypotheses": True,
        "required_correction": "v4_must_freeze_global_or_scenario_specific_clustering_and_its_joint_dependence_model",
    },
    "discrete_power_interpretation": {
        "null_win_probability": 0.5,
        "design_alternative_win_probability": 0.7,
        "planning_alpha_per_hypothesis": 0.0125,
        "target_marginal_power": 0.8,
        "first_discrete_crossing_sample_size": 58,
        "first_sample_size_after_which_power_remains_at_or_above_target": 63,
        "sample_sizes_after_58_but_below_target": [59, 60, 62],
        "v3_58_is_valid_as": "first_crossing_for_one_marginal_exact_binomial_test_only",
        "v3_58_is_not_valid_as": "stable_operational_admission_floor",
    },
    "conjunction_power_interpretation": {
        "admission_requires_all_four_hypotheses": True,
        "joint_power_analysis_present": False,
        "approximate_joint_power_if_independent_at_recorded_58_case": 0.4388432450386754,
        "approximation_is_governing_evidence": False,
        "required_correction": "v4_requires_predeclared_joint_power_analysis_under_a_defensible_dependence_structure",
    },
    "economic_effect_interpretation": {
        "design_alternative_win_probability": 0.7,
        "economically_minimum_worthwhile_effect_bound": False,
        "sign_test_uses_improvement_magnitude": False,
        "required_correction": "v4_must_bind_statistical_effect_size_to_economic_materiality_and_downside_harm_limits",
    },
}

EXPECTED_VERDICT = {
    "v3_precheck_operational_acceptance": "rejected",
    "v3_threshold_protocol_operational_acceptance": "rejected",
    "v3_numeric_thresholds_may_authorize_calibration_or_investment": False,
    "v3_descriptive_or_synthetic_research_may_continue": True,
    "v4_results_blind_design_required": True,
    "owner_acceptance_of_v3_threshold_or_precheck_recommended": False,
}

EXPECTED_V4_REQUIREMENTS = [
    "freeze_half_open_or_closed_outcome_interval_semantics",
    "freeze_global_or_scenario_specific_cluster_construction",
    "reconcile_the_cluster_rule_with_the_execution_kernel_and_golden_tests",
    "replace_first_crossing_58_with_a_predeclared_stable_or_other_justified_power_rule",
    "analyze_joint_power_for_the_all_four_conjunction_under_defensible_dependence",
    "bind_the_design_effect_to_minimum_economically_worthwhile_improvement_and_downside_limits",
    "complete_independent_review_before_any_outcome_access_or_owner_acceptance",
]

EXPECTED_GATES = {
    "outcome_access_authorized": False,
    "calibration_authorized": False,
    "final_holdout_access_authorized": False,
    "factor_admission_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload,
        allow_nan=False,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(
            _strict_equal(actual[key], expected[key]) for key in expected
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _strict_equal(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def _require_exact(actual: Any, expected: Any, label: str) -> None:
    if not _strict_equal(actual, expected):
        raise ValueError(f"PIT v3 power review {label} differs")


def _validate_binding_files(bindings: Mapping[str, Any], repo_root: Path) -> None:
    _require_exact(bindings, EXPECTED_BINDINGS, "bindings")
    resolved_root = repo_root.resolve()
    for binding in bindings.values():
        relative = Path(binding["path"])
        candidate = repo_root / relative
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or candidate.is_symlink()
            or resolved_root not in candidate.resolve().parents
            or not candidate.is_file()
            or hashlib.sha256(candidate.read_bytes()).hexdigest() != binding["sha256"]
        ):
            raise ValueError("PIT v3 power review binding is missing or changed")


def validate_pit_v3_power_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    expected_top_level = {
        *EXPECTED_IDENTITY,
        "bindings",
        "review_boundary",
        "findings",
        "verdict",
        "v4_minimum_requirements",
        "preserved_gates",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_top_level:
        raise ValueError("PIT v3 power review fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v3 power review differs from frozen content")

    _require_exact(
        {key: payload.get(key) for key in EXPECTED_IDENTITY},
        EXPECTED_IDENTITY,
        "identity",
    )
    bindings = payload.get("bindings")
    if not isinstance(bindings, Mapping):
        raise ValueError("PIT v3 power review bindings differ")
    _validate_binding_files(bindings, repo_root)
    _require_exact(payload.get("review_boundary"), EXPECTED_REVIEW_BOUNDARY, "review boundary")
    _require_exact(payload.get("findings"), EXPECTED_FINDINGS, "findings")
    _require_exact(payload.get("verdict"), EXPECTED_VERDICT, "verdict")
    _require_exact(payload.get("v4_minimum_requirements"), EXPECTED_V4_REQUIREMENTS, "v4 requirements")
    _require_exact(payload.get("preserved_gates"), EXPECTED_GATES, "preserved gates")

    return {
        "valid": True,
        "v3_operational_acceptance": "rejected",
        "v4_required": True,
        "first_discrete_crossing": 58,
        "stable_floor": 63,
        "outcome_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v3_power_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_pit_v3_power_review(json.loads(path.read_text(encoding="utf-8")))
