"""Fail-closed validator for the strategic tournament v2 independent review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = (
    REPO_ROOT
    / "docs/fund/stage4-strategic-allocation-tournament-prereg-v2-independent-review-2026-08-07.json"
)
CANONICAL_SHA256 = "5b4aeb6257e36d77333db969d3a67c90070a42aee515794b6991fc7aec00a2de"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage4_strategic_allocation_tournament_prereg_v2_independent_review",
    "review_version": "strategic-allocation-tournament-v2-review:v1",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "status": "independent_review_complete_v2_rejected_for_owner_acceptance_and_outcome_access_v3_required",
    "purpose": "record_an_additive_results_blind_adversarial_review_of_strategic_tournament_v2_and_require_a_feasible_family_level_v3_before_outcome_access",
    "additive_review_only": True,
}

EXPECTED_BINDINGS = {
    "strategic_tournament_v2_preregistration": {
        "path": "docs/fund/stage4-strategic-allocation-tournament-prereg-v2-2026-08-07.json",
        "sha256": "c880f8e08b0f6be7a9ffd171652f9b8ac18d62f60e7324fb0bd800a682e0ff6e",
        "role": "reviewed_results_blind_v2_preregistration",
    },
    "strategic_tournament_v2_validator": {
        "path": "services/api/app/fund_policy/strategic_tournament_v2.py",
        "sha256": "7dd12c7d0419f7049e553530079ca07bebc42932205a280e001a5fbb49646889",
        "role": "reviewed_v2_integrity_validator_without_execution_surface",
    },
    "strategic_tournament_v2_tests": {
        "path": "services/api/tests/test_strategic_tournament_v2.py",
        "sha256": "1a0ab6d12bbedc258f099712208614b452d1646103ab5e734237d9c7355867f7",
        "role": "reviewed_v2_validator_tests_not_executor_feasibility_tests",
    },
    "outcome_source_manifest": {
        "path": "docs/fund/stage3-existing-outcome-source-manifest-2026-08-06.json",
        "sha256": "18ea77633ddff8d2a6f8e0ea42ed0b4401900e8632b18b26c916ca6a141e55e9",
        "role": "reviewed_source_dates_and_metadata_only_no_outcome_values",
    },
    "outcome_reconciliation_methodology": {
        "path": "docs/fund/stage3-outcome-reconciliation-methodology-2026-08-06.json",
        "sha256": "d359d731b2feef0c5e227fde55da291eab6b47c6f0f945aaf7c8d918f5bae0ea",
        "role": "reviewed_exact_common_month_and_EUR_outcome_methodology",
    },
    "outcome_fx_policy_proposal": {
        "path": "docs/fund/stage3-outcome-FX-policy-proposal-2026-08-06.json",
        "sha256": "baeee2a212ddb12effd749e80d8a3d0a7b3222bd99b4c962c4f0c4ab90c710a5",
        "role": "reviewed_pending_fixed_reference_FX_policy",
    },
    "owner_measurement_policy": {
        "path": "services/api/config/fund_measurement/pilot_project_owner_personal_fund.json",
        "sha256": "192b79a6764de90a68d0875b8556fce8bc52cf5462ca827b4d81731a07059109",
        "role": "reviewed_owner_objective_cost_tax_and_currency_metadata",
    },
    "dutch_tax_research_acceptance": {
        "path": "docs/fund/stage2-dutch-tax-measurement-owner-acceptance-2026-08-06.json",
        "sha256": "5d8cf0ec415b89b62dbba36d628ec9cdd75906be2bb9e5959c3326397d74cdf4",
        "role": "reviewed_provisional_tax_sensitivity_acceptance_not_after_tax_ranking_authority",
    },
}

EXPECTED_REVIEW_BOUNDARY = {
    "source_scope": "bound_preregistration_code_tests_and_metadata_artifacts_only",
    "outcome_values_accessed": False,
    "issuer_observation_files_opened": False,
    "normalized_price_or_NAV_files_opened": False,
    "quarantined_results_opened": False,
    "database_rows_accessed": False,
    "provider_calls_performed": False,
    "calibration_run": False,
    "development_tournament_run": False,
    "holdout_opened": False,
    "parameters_or_thresholds_selected_from_results": False,
    "reviewed_files_edited": False,
}

EXPECTED_VERDICT = {
    "v2_owner_acceptance": "rejected",
    "v2_outcome_access": "rejected",
    "v2_candidate_registry_generation": "rejected",
    "v2_development_tournament": "rejected",
    "v2_holdout_opening": "rejected",
    "v2_winner_selection": "rejected",
    "v2_descriptive_or_synthetic_method_research_may_continue": True,
    "date_only_preflight_required": True,
    "family_level_strategic_tournament_v3_required": True,
}

EXPECTED_V3_REQUIREMENTS = [
    "complete_a_results_blind_date_only_common_anchor_and_FX_eligibility_preflight",
    "materialize_and_hash_fold_boundaries_that_are_feasible_for_every_retained_lookback",
    "make_algorithm_families_the_outer_competition_units_and_select_hyperparameters_only_inside_training",
    "deduplicate_behaviorally_equivalent_candidate_rules_before_outcome_access",
    "bind_selection_adjusted_uncertainty_and_a_positive_minimum_economic_certainty_equivalent_margin",
    "freeze_final_hyperparameter_selection_and_holdout_weight_update_semantics",
    "freeze_historical_initialization_transition_cost_and_solver_failure_paths",
    "bind_exact_optimizer_programs_solver_versions_projection_rules_bootstrap_algorithms_and_golden_tests",
    "use_the_30_bps_provisional_ranking_cost_until_instrument_specific_cost_evidence_is_bound",
    "label_selection_as_pre_tax_research_until_specialist_supported_after_tax_ranking_is_authorized",
    "bind_uncertainty_aware_tail_metrics_and_identical_static_dynamic_benchmark_accounting",
    "complete_independent_review_and_owner_acceptance_of_v3_before_any_outcome_access",
]

EXPECTED_AUTHORITIES = {
    "owner_acceptance_authorized": False,
    "outcome_access_authorized": False,
    "candidate_registry_generation_authorized": False,
    "calibration_authorized": False,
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
        raise ValueError(f"strategic tournament v2 review {label} differs")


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
            raise ValueError("strategic tournament v2 review binding is missing or changed")


def _validate_findings(findings: Any) -> None:
    if not isinstance(findings, Mapping) or set(findings) != {
        "fold_feasibility",
        "current_history",
        "candidate_multiplicity",
        "holdout_updating",
        "path_dependence",
        "solver_reproducibility",
        "cost_realism",
        "tax_objective_alignment",
        "tail_and_benchmark_inference",
    }:
        raise ValueError("strategic tournament v2 review findings differ")

    fold = findings["fold_feasibility"]
    if not isinstance(fold, Mapping):
        raise ValueError("strategic tournament v2 review fold finding differs")
    required_fold = {
        "severity": "critical",
        "minimum_complete_common_months": 180,
        "final_holdout_months": 36,
        "development_months_at_minimum": 144,
        "outer_initial_training_months": 84,
        "outer_validation_months": 12,
        "outer_step_months": 12,
        "minimum_outer_folds": 5,
        "inner_initial_training_months": 60,
        "inner_validation_months": 12,
        "minimum_inner_folds": 2,
        "maximum_candidate_lookback_months": 84,
        "first_outer_training_window_supports_two_inner_folds_for_84_month_lookback": False,
        "current_v2_fold_design_feasible_for_every_candidate_at_180_months": False,
        "minimum_complete_months_before_additional_purge_or_embargo_consumption_for_84_month_lookback_design": 204,
        "purge_and_embargo_boundary_consumption_defined": False,
        "required_correction": "v3_must_prove_date_level_fold_feasibility_for_every_candidate_before_outcome_access",
    }
    _require_exact(fold, required_fold, "fold finding")

    history = findings["current_history"]
    required_history = {
        "severity": "critical",
        "latest_incepting_sleeve": "global_equity",
        "latest_incepting_sleeve_first_date": "2011-05-16",
        "frozen_latest_eligible_month_end": "2026-07-31",
        "maximum_potential_monthly_return_windows_before_common_date_and_FX_exclusions": 182,
        "maximum_windows_that_may_be_lost_while_retaining_v2_180_month_minimum": 2,
        "exact_common_anchor_and_FX_exclusions_resolved": False,
        "sufficient_current_history_demonstrated": False,
        "date_only_preflight_required": True,
        "required_correction": "materialize_and_hash_eligible_monthly_anchors_exclusions_and_fold_boundaries_without_reading_levels_or_returns",
    }
    _require_exact(history, required_history, "history finding")

    multiplicity = findings["candidate_multiplicity"]
    required_multiplicity = {
        "severity": "critical",
        "static_candidates": 6,
        "risk_only_dynamic_candidates": 40,
        "return_aware_dynamic_candidates": 324,
        "total_candidates": 370,
        "minimum_outer_fold_scores": 5,
        "one_champion_and_one_holdout_corrects_development_selection_bias": False,
        "selection_adjusted_inference_present": False,
        "behaviorally_duplicate_or_equivalent_candidates_collapsed": False,
        "minimum_economic_certainty_equivalent_margin_bound": False,
        "required_correction": "v3_must_compete_at_the_family_level_select_hyperparameters_only_inside_training_deduplicate_equivalent_rules_and_bind_selection_adjusted_uncertainty",
    }
    _require_exact(multiplicity, required_multiplicity, "multiplicity finding")

    expected_remaining = {
        "holdout_updating": {
            "severity": "high",
            "without_refitting_distinguishes_hyperparameter_selection_from_scheduled_weight_reestimation": False,
            "final_hyperparameter_freeze_rule_defined": False,
            "ordinary_quarterly_holdout_weight_updates_defined": False,
            "single_open_ledger_is_sufficient_without_update_semantics": False,
            "required_correction": "v3_must_freeze_family_and_hyperparameter_selection_while_permitting_only_predeclared_training_only_weight_updates_at_each_holdout_rebalance",
        },
        "path_dependence": {
            "severity": "high",
            "historical_initial_weight_rule_independent_of_current_owner_portfolio": False,
            "turnover_and_single_sleeve_change_constraints_are_path_dependent": True,
            "solver_abstention_return_path_defined": False,
            "using_current_owner_weights_to_initialize_historical_simulation_permitted": False,
            "required_correction": "v3_must_freeze_a_common_historical_initialization_transition_cost_treatment_and_failure_path_for_all_candidates",
        },
        "solver_reproducibility": {
            "severity": "high",
            "exact_solver_and_version_bound": False,
            "exact_family_programs_bound": False,
            "projection_objective_and_norm_bound": False,
            "bootstrap_RNG_and_boundary_algorithm_bound": False,
            "synthetic_golden_optimizer_tests_present": False,
            "required_correction": "v3_must_bind_exact_programs_solver_versions_initialization_projection_bootstrap_and_golden_solutions",
        },
        "cost_realism": {
            "severity": "high",
            "primary_ranking_cost_bps": 15.0,
            "unresolved_component_fallback_cost_bps": 30.0,
            "ranking_basis_is_unambiguous_while_cost_components_are_unresolved": False,
            "instrument_order_size_and_listing_specific_costs_bound": False,
            "static_and_dynamic_cost_symmetry_proven": False,
            "required_correction": "v3_must_use_30_bps_as_the_provisional_ranking_basis_until_a_bound_instrument_specific_cost_model_and_cost_symmetry_tests_exist",
        },
        "tax_objective_alignment": {
            "severity": "high",
            "owner_measurement_objective": "after_cost_after_tax_real_geometric_return",
            "v2_primary_ranking_basis": "pre_tax_after_cost_EUR_real_returns",
            "after_tax_candidate_ranking_authorized": False,
            "tax_specialist_confirmation_present": False,
            "v2_may_be_described_as_optimal_owner_deployment": False,
            "required_correction": "v3_must_remain_a_pre_tax_research_screen_until_tax_specialist_confirmation_and_owner_level_tax_reserve_and_withholding_treatment_are_bound",
        },
        "tail_and_benchmark_inference": {
            "severity": "medium",
            "holdout_months": 36,
            "approximate_observations_in_monthly_5_percent_expected_shortfall_tail": 2,
            "tail_gate_uncertainty_bound": False,
            "holdout_certainty_equivalent_minimum_excess": 0.0,
            "positive_economic_margin_and_confidence_bound": False,
            "benchmark_cost_rebalance_and_gate_symmetry_proven": False,
            "required_correction": "v3_must_bind_uncertainty_aware_tail_reporting_a_positive_economic_margin_and_identical_benchmark_accounting",
        },
    }
    for key, expected in expected_remaining.items():
        _require_exact(findings[key], expected, f"{key} finding")


def validate_strategic_tournament_v2_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    expected_top_level = {
        *EXPECTED_IDENTITY,
        "bindings",
        "review_boundary",
        "findings",
        "verdict",
        "v3_minimum_requirements",
        "preserved_authorities",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_top_level:
        raise ValueError("strategic tournament v2 review fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("strategic tournament v2 review differs from frozen content")

    _require_exact(
        {key: payload.get(key) for key in EXPECTED_IDENTITY},
        EXPECTED_IDENTITY,
        "identity",
    )
    bindings = payload.get("bindings")
    if not isinstance(bindings, Mapping):
        raise ValueError("strategic tournament v2 review bindings differ")
    _validate_binding_files(bindings, repo_root)
    _require_exact(payload.get("review_boundary"), EXPECTED_REVIEW_BOUNDARY, "review boundary")
    _validate_findings(payload.get("findings"))
    _require_exact(payload.get("verdict"), EXPECTED_VERDICT, "verdict")
    _require_exact(payload.get("v3_minimum_requirements"), EXPECTED_V3_REQUIREMENTS, "v3 requirements")
    _require_exact(payload.get("preserved_authorities"), EXPECTED_AUTHORITIES, "authorities")

    return {
        "valid": True,
        "v2_owner_acceptance": "rejected",
        "v2_outcome_access": "rejected",
        "date_only_preflight_required": True,
        "family_level_v3_required": True,
        "outcome_values_accessed": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_strategic_tournament_v2_review(
    path: Path = DEFAULT_PATH,
) -> dict[str, Any]:
    return validate_strategic_tournament_v2_review(
        json.loads(path.read_text(encoding="utf-8"))
    )


__all__ = [
    "CANONICAL_SHA256",
    "DEFAULT_PATH",
    "EXPECTED_AUTHORITIES",
    "EXPECTED_BINDINGS",
    "canonical_hash",
    "load_and_validate_strategic_tournament_v2_review",
    "validate_strategic_tournament_v2_review",
]
