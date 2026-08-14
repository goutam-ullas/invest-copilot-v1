"""Strict validator for the additive strategic selection-power framework review."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage4-strategic-selection-power-framework-independent-review-2026-08-08.json"
)
CANONICAL_SHA256 = "a861773479995223618a5a9b050b811aea0c4841e6d1e260537cb4a0570bae56"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage4_strategic_selection_power_framework_independent_review",
    "review_version": "strategic-selection-power-framework-review:v1",
    "as_of_date": "2026-08-08",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_strategic_selection_power_reviewer",
    "status": "independent_review_complete_framework_rejected_for_calibration_and_power_conclusions_narrow_utilities_only_accepted",
    "purpose": "record_additive_results_blind_adversarial_review_of_the_selection_power_framework_against_exact_tournament_v4",
    "additive_review_only": True,
}

EXPECTED_BINDINGS = {
    "power_framework_contract": (
        "docs/fund/stage4-strategic-selection-power-framework-2026-08-08.json",
        "510ef2ab3a01e55e22f80b32b80a90558e1c46efdd412c5bf6e93725b4649b7b",
        "reviewed_results_blind_power_framework_contract_exact_bytes",
    ),
    "power_framework_implementation": (
        "services/api/app/fund_policy/strategic_selection_power.py",
        "214eca1152d027ce74c099bc2f1f3c4f576c8607fcc5c044c3b3b4f869ba0f4a",
        "reviewed_power_framework_implementation_exact_bytes",
    ),
    "power_framework_tests": (
        "services/api/tests/test_strategic_selection_power.py",
        "8cbc8d25937bda4954ef9f65dc0efbc7732705928a47bea2d0869096600b37c4",
        "reviewed_power_framework_tests_exact_bytes",
    ),
    "strategic_tournament_v4_contract": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v4-2026-08-08.json",
        "30a96d91d0c72642bf72366f45067ee444dd677ce5a04fbf50615567e939d56f",
        "comparison_tournament_v4_contract_exact_bytes",
    ),
    "strategic_tournament_v4_validator": (
        "services/api/app/fund_policy/strategic_tournament_v4.py",
        "9039df0a102feada5e3d34ec8a42fd43528d36c57f7b90ab3833a1a379cdfcae",
        "comparison_tournament_v4_validator_exact_bytes",
    ),
    "strategic_tournament_v4_tests": (
        "services/api/tests/test_strategic_tournament_v4.py",
        "7c6f5e01ad29d7af648c8687de1adb1e84a6d597282faff19dd757d510dad4e3",
        "comparison_tournament_v4_tests_exact_bytes",
    ),
}

EXPECTED_REVIEW_BOUNDARY = {
    "source_scope": "exact_bound_power_framework_and_tournament_v4_packages_plus_synthetic_in_memory_attacks_only",
    "real_outcomes_accessed": False,
    "market_or_provider_values_accessed": False,
    "account_or_holdings_values_accessed": False,
    "database_rows_accessed": False,
    "quarantined_results_accessed": False,
    "empirical_calibration_run": False,
    "development_tournament_run": False,
    "holdout_opened": False,
    "reviewed_package_files_edited": False,
    "synthetic_numerical_attacks_performed": True,
    "semantic_rebind_mutation_attacks_performed": True,
}

EXPECTED_FINDINGS = {
    "F01_incomplete_tournament_v4_replay": {
        "severity": "high",
        "precomputed_static_rectangular_candidate_cube_only": True,
        "seven_unequal_family_grids_reproduced": False,
        "rolling_estimation_projection_drift_rebalance_cost_and_failure_steps_reproduced": False,
        "required_correction": "implement_one_conforming_executor_that_replays_all_seven_v4_family_procedures_45_configurations_path_constraints_costs_and_failures_inside_every_simulation_and_bootstrap_replication",
    },
    "F02_RC_and_SPA_studentization_mismatch": {
        "severity": "high",
        "White_RC_declared_studentized": True,
        "White_RC_implemented_studentized": False,
        "White_RC_implemented_statistic": "sqrt_n_times_max_mean_without_variance_division",
        "SPA_declared_stationary_bootstrap_or_HAC_variance": True,
        "SPA_implemented_with_plain_sample_standard_deviation": True,
        "required_correction": "implement_the_exact_v4_bootstrap_standard_deviation_studentization_and_a_separately_correct_SPA_sensitivity_with_golden_formula_tests",
    },
    "F03_CE_loss_unit_mismatch": {
        "severity": "high",
        "v4_requires_within_each_outer_fold_mean_and_variance": True,
        "framework_uses_full_concatenated_selected_path_mean": True,
        "numerical_attack_found_different_loss_and_CE_values": True,
        "required_correction": "construct_monthly_loss_inside_each_exact_12_month_outer_fold_before_chronological_concatenation_and_test_identity_to_each_fold_CE",
    },
    "F04_fixed_policy_procedure_removed_or_collapsed": {
        "severity": "high",
        "v4_test_includes_all_seven_family_procedures": True,
        "implemented_max_statistic_excludes_family_zero": True,
        "null_recentering_overwrites_all_benchmark_family_configurations_with_configuration_zero": True,
        "required_correction": "retain_the_two_member_fixed_policy_selection_procedure_and_compare_it_with_all_other_family_procedures_against_the_exact_diversified_growth_reference",
    },
    "F05_null_recenter_uses_unrestricted_full_path": {
        "severity": "high",
        "development_interval_argument_present": False,
        "holdout_only_mutation_changed_recentered_development_values": True,
        "maximum_observed_synthetic_attack_change": 0.07310694601812896,
        "required_correction": "derive_null_recentering_only_from_authorized_development_differentials_inside_each_complete_replay_and prove_holdout_mutation_invariance",
    },
    "F06_alternative_DGP_does_not_define_power_event": {
        "severity": "high",
        "alternative_generator_adds_sleeve_level_mean_shifts": True,
        "predeclared_advantaged_v4_family_by_DGP": False,
        "input_annual_CE_margin_guarantees_net_family_CE_margin_after_costs": False,
        "required_correction": "define_each_alternative_by_the_advantaged_complete_family_procedure_and_calibrate_its_realized_net_CE_effect_after_estimation_constraints_turnover_and_costs",
    },
    "F07_semantic_validator_allows_method_weakening": {
        "severity": "high",
        "White_studentization_disable_accepted_after_rebind": True,
        "SPA_variance_replacement_accepted_after_rebind": True,
        "DGP_feature_erasure_accepted_after_rebind": True,
        "size_and_power_event_weakening_accepted_after_rebind": True,
        "CE_loss_replacement_accepted_after_rebind": True,
        "required_correction": "strictly_validate_every_DGP_formula_selection_adjustment_loss_seed_gate_margin_leakage_and_authority_semantic_independently_of_the_canonical_hash",
    },
    "F08_simulation_and_economic_gate_orchestration_incomplete": {
        "severity": "medium",
        "per_DGP_10000_replication_orchestrator_present": False,
        "common_random_number_stream_hierarchy_enforced": False,
        "simultaneous_percentile_t_interval_present": False,
        "advantaged_family_and_net_margin_event_evaluated": False,
        "deterministic_failed_replication_ledger_present": False,
        "required_correction": "add_results_blind_end_to_end_orchestration_with_frozen_streams_per_DGP_gates_simultaneous_intervals_net_margin_checks_and_fail_closed_replication_accounting",
    },
}

EXPECTED_SEVERITY_COUNTS = {"critical": 0, "high": 7, "medium": 1, "low": 0}
EXPECTED_UTILITY_ACCEPTANCE = {
    "accepted_scope_only": [
        "deterministic_PCG64DXSM_random_number_generation",
        "circular_stationary_bootstrap_index_generation",
        "Wilson_95_percent_binomial_interval_calculation",
    ],
    "accepted_as_integrated_calibration_methodology": False,
    "accepted_as_power_methodology": False,
    "accepted_as_empirical_research_authority": False,
}
EXPECTED_REJECTED_SCOPE = [
    "candidate_return_cube_as_tournament_v4_replay",
    "nested_selected_paths_as_complete_v4_selection_replay",
    "family_performance_differentials_as_v4_fold_loss",
    "ce_null_recenter_as_authorized_null_construction",
    "White_Reality_Check_implementation",
    "Hansen_SPA_implementation",
    "alternative_DGP_power_claims",
    "economic_margin_or_confidence_interval_claims",
    "size_or_power_gate_conclusions",
]
EXPECTED_VERDICT = {
    "framework_accepted_for_calibration": False,
    "framework_accepted_for_power_conclusions": False,
    "framework_retained_as_results_blind_synthetic_scaffold": True,
    "narrow_deterministic_utilities_accepted": True,
    "full_conforming_tournament_v4_executor_required": True,
    "outcome_access": "rejected",
    "candidate_registry_generation": "rejected",
    "development_tournament": "rejected",
    "holdout_opening": "rejected",
    "winner_selection": "rejected",
    "allocation_or_deployment": "rejected",
}
EXPECTED_SUCCESSOR_SEQUENCE = [
    "implement_exact_ragged_seven_family_45_configuration_tournament_v4_executor",
    "reproduce_estimation_projection_drift_rebalance_cost_failure_and_fold_loss_steps",
    "implement_exact_studentized_White_RC_and_separate_valid_SPA_sensitivity",
    "repair_fixed_policy_reference_and_development_only_null_recentering",
    "define_advantaged_family_net_CE_alternative_DGPs",
    "implement_seeded_per_DGP_simulation_and_simultaneous_interval_orchestration",
    "harden_all_method_semantics_against_canonical_rebinding",
    "obtain_independent_review_before_any_calibration_or_power_gate_execution",
]
EXPECTED_AUTHORITY = {
    "narrow_synthetic_utility_execution_authorized": True,
    "full_tournament_replay_authorized": False,
    "synthetic_calibration_authorized": False,
    "power_conclusion_authorized": False,
    "real_data_or_outcome_access_authorized": False,
    "empirical_calibration_authorized": False,
    "candidate_registry_generation_authorized": False,
    "development_tournament_authorized": False,
    "holdout_access_authorized": False,
    "winner_selection_authorized": False,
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
            _strict_equal(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def _require_exact(actual: Any, expected: Any, label: str) -> None:
    if not _strict_equal(actual, expected):
        raise ValueError(f"strategic selection-power review {label} differs")


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("strategic selection-power review bindings differ")
    root = repo_root.resolve()
    for name, (expected_path, expected_sha, expected_role) in EXPECTED_BINDINGS.items():
        expected = {"path": expected_path, "sha256": expected_sha, "role": expected_role}
        _require_exact(bindings[name], expected, f"binding {name}")
        relative = Path(expected_path)
        path = repo_root / relative
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or path.is_symlink()
            or root not in path.resolve().parents
            or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha
        ):
            raise ValueError(f"strategic selection-power review bound file {name} missing or changed")


def validate_strategic_selection_power_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> None:
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("strategic selection-power review canonical content differs")
    for value in payload.values():
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("strategic selection-power review contains non-finite value")
    identity = {key: payload.get(key) for key in EXPECTED_IDENTITY}
    _require_exact(identity, EXPECTED_IDENTITY, "identity")
    _validate_bindings(payload.get("bindings"), repo_root)
    _require_exact(payload.get("review_boundary"), EXPECTED_REVIEW_BOUNDARY, "review boundary")
    _require_exact(payload.get("findings"), EXPECTED_FINDINGS, "findings")
    _require_exact(payload.get("severity_counts"), EXPECTED_SEVERITY_COUNTS, "severity counts")
    _require_exact(
        payload.get("narrow_utility_acceptance"), EXPECTED_UTILITY_ACCEPTANCE, "utility acceptance"
    )
    _require_exact(payload.get("rejected_methodology_scope"), EXPECTED_REJECTED_SCOPE, "rejected scope")
    _require_exact(payload.get("verdict"), EXPECTED_VERDICT, "verdict")
    _require_exact(
        payload.get("required_successor_sequence"), EXPECTED_SUCCESSOR_SEQUENCE, "successor sequence"
    )
    _require_exact(payload.get("authority"), EXPECTED_AUTHORITY, "authority")
    expected_top_level = set(EXPECTED_IDENTITY) | {
        "bindings",
        "review_boundary",
        "findings",
        "severity_counts",
        "narrow_utility_acceptance",
        "rejected_methodology_scope",
        "verdict",
        "required_successor_sequence",
        "authority",
    }
    if set(payload) != expected_top_level:
        raise ValueError("strategic selection-power review top-level schema differs")


def load_and_validate_strategic_selection_power_review(
    *, path: Path = DEFAULT_PATH, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        raise ValueError("strategic selection-power review artifact missing or invalid")
    payload = json.loads(path.read_text(encoding="ascii"))
    validate_strategic_selection_power_review(payload, repo_root=repo_root)
    return {
        "valid": True,
        "verdict": "rejected_for_calibration_and_power_conclusions",
        "high_findings": 7,
        "medium_findings": 1,
        "accepted_utility_count": 3,
        "synthetic_calibration_authorized": False,
        "power_conclusion_authorized": False,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }
