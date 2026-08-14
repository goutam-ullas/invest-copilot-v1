"""Strict validator for the additive strategic tournament v3 rejection review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy.calendar_fold_contract_v4 import strategic_schedule


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage4-strategic-allocation-tournament-prereg-v3-independent-review-2026-08-07.json"
)
CANONICAL_SHA256 = "7072b110db66dcf708ebcab94eabe51b15e5e7919646bda5f28f10c6c6543140"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage4_strategic_allocation_tournament_prereg_v3_independent_review",
    "review_version": "strategic-allocation-tournament-v3-review:v1",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_strategic_tournament_v3_reviewer",
    "status": "independent_review_complete_v3_rejected_as_preregistration_candidate_for_power_work_and_outcome_access_v4_required",
    "purpose": "record_an_additive_results_blind_adversarial_review_of_strategic_tournament_v3_while_preserving_accepted_fold_v4_date_only_feasibility",
    "additive_review_only": True,
}

EXPECTED_BINDINGS = {
    "strategic_tournament_v3_preregistration": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v3-2026-08-07.json",
        "5b7a3107ef860d66fad6bffdca46462e1a108d0d3c938ee5ae687551190c1a92",
        "reviewed_results_blind_v3_preregistration_exact_bytes",
    ),
    "strategic_tournament_v3_validator": (
        "services/api/app/fund_policy/strategic_tournament_v3.py",
        "2436c7031fa916a3951b89473f0364a8ace41c497b39bcc81e639e75a0a18db2",
        "reviewed_v3_integrity_validator_exact_bytes",
    ),
    "strategic_tournament_v3_tests": (
        "services/api/tests/test_strategic_tournament_v3.py",
        "416880812064b7784f266abc4e3077d878c8b698b062649abfe380e2fe983146",
        "reviewed_v3_validator_tests_exact_bytes",
    ),
    "accepted_calendar_fold_v4_contract": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json",
        "3ca7c93b016470ca47799e8728570ee1cb494fd7869e79e1547856692fa4bf5b",
        "accepted_authoritative_date_only_fold_contract_exact_bytes",
    ),
    "accepted_calendar_fold_v4_implementation": (
        "services/api/app/fund_policy/calendar_fold_contract_v4.py",
        "67e061e158fd6241da955119cf166fb3745007c5e8b5c7e650c23b46d9c56a8a",
        "accepted_authoritative_date_only_fold_implementation_exact_bytes",
    ),
    "accepted_calendar_fold_v4_tests": (
        "services/api/tests/test_calendar_fold_contract_v4.py",
        "a04b1e53d893673d45ad1936b1d77728ab163a1c6b83b939a46672642a30b568",
        "accepted_authoritative_date_only_fold_tests_exact_bytes",
    ),
    "accepted_calendar_fold_v4_independent_review": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v4-independent-review-2026-08-07.json",
        "f5f0bb67fb30c8ed88478ff0db1fb7a9916b9408d6580db6939250d776727f54",
        "independent_acceptance_limited_to_date_only_fold_authority_exact_bytes",
    ),
}

EXPECTED_REVIEW_BOUNDARY = {
    "source_scope": "bound_v3_package_fold_v4_acceptance_and_synthetic_calendar_indices_only",
    "outcome_values_accessed": False,
    "market_observations_accessed": False,
    "account_or_holdings_values_accessed": False,
    "database_rows_accessed": False,
    "provider_endpoints_accessed": False,
    "quarantined_results_accessed": False,
    "calibration_or_backtest_run": False,
    "development_tournament_run": False,
    "holdout_opened": False,
    "parameters_thresholds_or_winners_selected_from_results": False,
    "reviewed_v3_or_fold_v4_files_edited": False,
    "synthetic_schedule_reconstruction_performed": True,
    "in_memory_semantic_mutation_attacks_performed": True,
}

EXPECTED_FOLD_SCOPE = {
    "authoritative_date_only_fold_generation": True,
    "actual_date_eligibility_proven": False,
    "history_ceiling_months": 182,
    "outer_fold_count": 5,
    "outer_validation_return_intervals": [[76, 88], [88, 100], [100, 112], [112, 124], [124, 136]],
    "inner_folds_per_outer_fold": 2,
    "inner_validation_months": 6,
    "champion_freeze_boundary": 146,
    "holdout_return_interval": [146, 182],
    "development_and_holdout_return_cells_disjoint": True,
    "accepted_as_empirical_preregistration": False,
    "accepted_as_outcome_access_authority": False,
}

EXPECTED_FINDINGS = {
    "F01_static_benchmark_constraint_conflict": {
        "severity": "high",
        "cash_100_complies_with_all_portfolio_constraints": False,
        "global_equity_100_complies_with_all_portfolio_constraints": False,
        "equity_nominal_60_40_complies_with_all_portfolio_constraints": False,
        "validator_checks_static_weights_against_portfolio_constraints": False,
        "required_correction": "separate_unconstrained_reporting_benchmarks_from_constrained_competitors_or_freeze_explicit_nonwinner_exemptions_and_fair_accounting",
    },
    "F02_holdout_adaptation_contradiction": {
        "severity": "high",
        "quarterly_past_only_reestimation_declared": True,
        "earlier_holdout_returns_would_change_later_holdout_estimates": True,
        "contract_simultaneously_prohibits_holdout_information_changing_future_weights": True,
        "required_correction": "freeze_either_genuine_past_only_walk_forward_adaptation_or_fully_pre_holdout_determined_weights",
    },
    "F03_final_hyperparameter_selection_undefined": {
        "severity": "high",
        "selected_hyperparameters_from_full_development_declared": True,
        "full_development_inner_fold_calendar_defined": False,
        "outer_fold_hyperparameter_consolidation_rule_defined": False,
        "required_correction": "freeze_an_exact_results_blind_full_development_selection_algorithm_and_date_schedule",
    },
    "F04_within_family_multiplicity": {
        "severity": "high",
        "family_count": 9,
        "non_static_inner_configurations_before_equivalence_deduplication": 291,
        "total_family_members_and_inner_configurations_before_equivalence_deduplication": 297,
        "largest_family_configuration_count": 108,
        "inner_folds_per_outer_fold": 2,
        "inner_validation_months_per_fold": 6,
        "family_level_competition_eliminates_within_family_selection_instability": False,
        "required_correction": "simulate_and_adjust_for_the_complete_adaptive_inner_selection_procedure_and_freeze_equivalence_deduplication",
    },
    "F05_reality_check_or_SPA_under_specified": {
        "severity": "high",
        "method_selected": False,
        "null_recentering_frozen": False,
        "studentization_frozen": False,
        "bootstrap_unit_and_block_length_frozen": False,
        "alpha_and_claim_family_frozen": False,
        "nested_selection_repeated_inside_resamples": False,
        "required_correction": "freeze_one_selection_adjustment_with_complete_null_bootstrap_studentization_nested_refit_alpha_and_small_sample_acceptance_rules",
    },
    "F06_validator_semantic_gaps": {
        "severity": "high",
        "mutated_development_score_accepted_after_rebind": True,
        "mutated_future_data_score_accepted_after_rebind": True,
        "mutated_asymmetric_cost_application_accepted_after_rebind": True,
        "removed_holdout_freeze_list_accepted_after_rebind": True,
        "mutated_static_holdout_rule_accepted_after_rebind": True,
        "removed_stress_feasibility_gates_accepted_after_rebind": True,
        "required_correction": "semantically_validate_every_score_cost_holdout_static_benchmark_stress_and_authority_defining_field_after_legitimate_canonical_rebinding",
    },
    "F07_initialization_and_transition_fairness": {
        "severity": "medium",
        "common_initial_target_explicit_for_dynamic_families": True,
        "same_initial_holdings_explicit_for_static_and_dynamic_families": False,
        "initial_transition_cost_included_in_ranking": False,
        "required_correction": "freeze_common_starting_holdings_and_symmetric_initial_transition_treatment_for_every_competitor_and_reporting_benchmark",
    },
    "F08_solver_reproducibility_incomplete": {
        "severity": "medium",
        "solver_version_projection_and_RNG_declared": True,
        "dependency_lock_complete": False,
        "synthetic_golden_solutions_complete": False,
        "configuration_id_actual_selected_value_semantics_unambiguous": False,
        "required_correction": "complete_dependency_lock_executable_programs_golden_boundary_cases_and_unambiguous_configuration_identity_before_registry_generation",
    },
    "F09_economic_margin_and_power_unresolved": {
        "severity": "medium",
        "positive_certainty_equivalent_margin_frozen": False,
        "confidence_interval_method_frozen": False,
        "small_sample_size_and_power_gate_passed": False,
        "tail_metrics_correctly_descriptive_only": True,
        "required_correction": "freeze_a_positive_economic_margin_joint_uncertainty_method_and_results_blind_small_sample_size_and_power_acceptance_gate",
    },
    "F10_cost_tax_and_FX_limit_deployment_claim": {
        "severity": "medium",
        "provisional_one_way_cost_bps": 30.0,
        "symmetric_provisional_cost_application_declared": True,
        "instrument_specific_cost_table_accepted": False,
        "FX_contract_accepted": False,
        "after_tax_candidate_ranking_authorized": False,
        "may_claim_owner_optimal_after_tax_deployment": False,
        "required_correction": "retain_pre_tax_screen_label_and_bind_instrument_cost_FX_and_owner_tax_decision_contracts_before_any_deployment_claim",
    },
}

EXPECTED_SEVERITY_COUNTS = {"critical": 0, "high": 6, "medium": 4, "low": 0}
EXPECTED_VERDICT = {
    "strategic_tournament_v3_accepted_as_results_blind_preregistration_candidate_for_power_work": False,
    "strategic_tournament_v3_retained_as_results_blind_draft": True,
    "synthetic_method_remediation_may_continue": True,
    "power_simulation_under_current_v3_specification_authorized": False,
    "date_only_fold_v4_acceptance_preserved": True,
    "outcome_access": "rejected",
    "candidate_registry_generation": "rejected",
    "development_tournament": "rejected",
    "holdout_opening": "rejected",
    "winner_selection": "rejected",
    "owner_optimal_deployment_claim": "rejected",
    "successor_required": "strategic_allocation_tournament_prereg_v4",
}
EXPECTED_SUCCESSOR_SEQUENCE = [
    "resolve_static_benchmark_constraint_and_accounting_scope",
    "resolve_holdout_adaptation_semantics",
    "freeze_full_development_hyperparameter_selection",
    "freeze_family_and_within_family_selection_adjustment",
    "harden_semantic_validation",
    "freeze_symmetric_initialization_and_transition_treatment",
    "complete_solver_dependency_and_golden_cases",
    "freeze_results_blind_economic_margin_size_and_power_design",
    "accept_instrument_cost_and_FX_contracts",
    "complete_independent_v4_review_and_owner_acceptance_before_outcome_access",
]
EXPECTED_AUTHORITY = {
    "source_or_outcome_value_access_authorized": False,
    "candidate_registry_generation_authorized": False,
    "power_simulation_under_v3_authorized": False,
    "calibration_or_backtest_authorized": False,
    "development_tournament_authorized": False,
    "holdout_access_authorized": False,
    "family_or_winner_selection_authorized": False,
    "factor_or_model_admission_authorized": False,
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
        raise ValueError(f"strategic tournament v3 review {label} differs")


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("strategic tournament v3 review bindings differ")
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
            raise ValueError("strategic tournament v3 review bound file missing or changed")


def _validate_fold_evidence() -> None:
    schedule = strategic_schedule(
        n_returns=182,
        effective_lookback=60,
        inner_folds=2,
        inner_validation=6,
        outer_folds=5,
        outer_validation=12,
        outer_step=12,
        holdout_return_months=36,
        inner_label_overlap_purge=1,
        inner_publication_gap=1,
        inner_post_validation_embargo=1,
        outer_label_overlap_purge=1,
        outer_publication_gap=1,
        outer_post_validation_embargo=1,
        pre_holdout_seal=0,
    )
    intervals = [fold["outer_validation_return_interval"] for fold in schedule["folds"]]
    if (
        intervals != EXPECTED_FOLD_SCOPE["outer_validation_return_intervals"]
        or schedule["champion_freeze_boundary"] != 146
        or schedule["holdout_return_cell_interval"] != [146, 182]
        or any(len(fold["inner_schedule_recomputed_for_this_outer_fold"]) != 2 for fold in schedule["folds"])
    ):
        raise ValueError("strategic tournament v3 review fold evidence differs")


def validate_strategic_tournament_v3_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT,
    verify_canonical: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise ValueError("strategic tournament v3 review must be an object")
    if verify_canonical and canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("strategic tournament v3 review canonical content differs")
    _require_exact({key: payload.get(key) for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity")
    if set(payload) != set(EXPECTED_IDENTITY) | {
        "bindings", "review_boundary", "accepted_fold_v4_scope", "findings",
        "severity_counts", "verdict", "required_successor_sequence", "preserved_authority",
    }:
        raise ValueError("strategic tournament v3 review top-level schema differs")
    if verify_bound_files:
        _validate_bindings(payload.get("bindings"), repo_root)
    else:
        expected = {
            name: {"path": path, "sha256": sha, "role": role}
            for name, (path, sha, role) in EXPECTED_BINDINGS.items()
        }
        _require_exact(payload.get("bindings"), expected, "bindings")
    _require_exact(payload.get("review_boundary"), EXPECTED_REVIEW_BOUNDARY, "review boundary")
    _require_exact(payload.get("accepted_fold_v4_scope"), EXPECTED_FOLD_SCOPE, "fold scope")
    _require_exact(payload.get("findings"), EXPECTED_FINDINGS, "findings")
    _require_exact(payload.get("severity_counts"), EXPECTED_SEVERITY_COUNTS, "severity counts")
    _require_exact(payload.get("verdict"), EXPECTED_VERDICT, "verdict")
    _require_exact(payload.get("required_successor_sequence"), EXPECTED_SUCCESSOR_SEQUENCE, "successor sequence")
    _require_exact(payload.get("preserved_authority"), EXPECTED_AUTHORITY, "authority")
    _validate_fold_evidence()
    return dict(payload)


def load_and_validate_strategic_tournament_v3_review(
    *, repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    path = repo_root / DEFAULT_PATH.relative_to(REPO_ROOT)
    payload = json.loads(path.read_text(encoding="utf-8"))
    validate_strategic_tournament_v3_review(payload, repo_root=repo_root)
    return {
        "valid": True,
        "verdict": "strategic_tournament_v3_rejected_for_power_work_and_outcome_access",
        "high_findings": 6,
        "medium_findings": 4,
        "five_fold_date_only_feasibility_preserved": True,
        "actual_date_eligibility_proven": False,
        "power_simulation_authorized": False,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


__all__ = [
    "CANONICAL_SHA256", "DEFAULT_PATH", "EXPECTED_AUTHORITY", "EXPECTED_BINDINGS",
    "EXPECTED_FINDINGS", "EXPECTED_FOLD_SCOPE", "EXPECTED_REVIEW_BOUNDARY",
    "EXPECTED_SEVERITY_COUNTS", "EXPECTED_SUCCESSOR_SEQUENCE", "EXPECTED_VERDICT",
    "REPO_ROOT", "canonical_hash", "load_and_validate_strategic_tournament_v3_review",
    "validate_strategic_tournament_v3_review",
]
