"""Fail-closed validation for the results-blind PIT walk-forward design."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_DESIGN_PATH = REPO_ROOT / "docs/fund/stage3-pit-walk-forward-oos-design-2026-08-06.json"
DESIGN_CANONICAL_SHA256 = "e45f5ed7c536bf141e8c75f3dc0c87fe2e478525eb0ea31f08f2cd9490c42e11"
REPOSITORY_BINDINGS = {
    "factor_role_owner_acceptance": {
        "path": "docs/fund/stage3-factor-role-disposition-owner-acceptance-2026-08-06.json",
        "file_sha256": "4c6a354a4b9acb57089093423fb53b3050e9c0ca94c0073dda7a11dce0f4ef75",
    },
    "current_factor_binding_status_v2": {
        "path": "docs/fund/stage3-pit-factor-binding-status-v2-2026-08-06.json",
        "file_sha256": "627072e75fdc0cbe9856577889066716b9ad9343ab883e04203fad8eb889e95a",
    },
    "current_preregistration_v2": {
        "path": "docs/fund/stage3-pit-calibration-methodology-prereg-v2-2026-08-06.json",
        "file_sha256": "3a22e9c97a10a196b6afb358a0aefe84004c5b7c892d5bc4cc2504f83f85af1c",
    },
    "provisional_proxy_status": {
        "path": "docs/fund/stage3-proxy-provisional-acceptance-status-2026-08-06.json",
        "file_sha256": "cfc18f0f7a9db1572d1d98d9c541d2fc11578ad90666fdcde6bf11ef91dbda89",
    },
    "first_independent_review": {
        "path": "docs/fund/stage3-factor-role-and-pit-oos-independent-review-2026-08-06.json",
        "file_sha256": "0c37c6adfaa13efdaa74fb8439b0b0afa60260cecedee37e935c95a44ecff794",
    },
    "second_independent_review": {
        "path": "docs/fund/stage3-factor-role-and-pit-oos-independent-review-v2-2026-08-06.json",
        "file_sha256": "2ada54bfe2461ef413941af148ea05263d55379ccd4e1e28ea99eff85c8c0249",
    },
    "third_independent_review": {
        "path": "docs/fund/stage3-factor-role-and-pit-oos-independent-review-v3-2026-08-06.json",
        "file_sha256": "74745056c56ee11864b8310ac2b832cadee3a8c8bd911775ff6c8391b428150e",
    },
}
CORE_FACTORS = [
    "credit_spreads", "energy_commodities", "global_equity", "growth", "inflation",
    "real_yield", "technology_equity", "technology_relative_equity", "ten_year_yield",
]


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")).hexdigest()


def _month_index(value: str) -> int:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value):
        raise ValueError("month must use YYYY-MM")
    year, month = map(int, value.split("-"))
    return year * 12 + month - 1


def training_label_is_mature(
    *, episode_start: str, horizon_months: int, publication_delay_months: int, training_cutoff: str
) -> bool:
    if (
        type(horizon_months) is not int
        or horizon_months not in {3, 6, 12}
        or type(publication_delay_months) is not int
        or publication_delay_months < 0
    ):
        raise ValueError("horizon or publication delay is outside the frozen contract")
    label_available = _month_index(episode_start) + horizon_months + publication_delay_months
    return label_available <= _month_index(training_cutoff)


def validate_repository_bindings(*, repo_root: Path = REPO_ROOT) -> None:
    for name, binding in REPOSITORY_BINDINGS.items():
        path = repo_root / binding["path"]
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != binding["file_sha256"]:
            raise ValueError(f"walk-forward repository binding is missing or changed: {name}")


def validate_pit_walk_forward_design(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT, verify_repository_artifacts: bool = True
) -> dict[str, Any]:
    expected_fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose",
        "repository_bindings", "decision_context", "testable_now_after_required_lineage_bindings",
        "not_strictly_testable_under_current_contract", "walk_forward_protocol",
        "candidate_redesign_rules_for_short_history_factors", "evaluation_contract",
        "required_sequence", "no_results_controls", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("walk-forward design fields differ from the exact contract")
    if canonical_hash(payload) != DESIGN_CANONICAL_SHA256:
        raise ValueError("walk-forward design differs from frozen results-blind content")
    if payload["repository_bindings"] != REPOSITORY_BINDINGS:
        raise ValueError("walk-forward repository bindings differ")
    if verify_repository_artifacts:
        validate_repository_bindings(repo_root=repo_root)
    if payload["status"] != "results_blind_successor_design_input_independent_review_pending":
        raise ValueError("walk-forward design status differs")
    context = payload["decision_context"]
    if context["current_fiscal_v2_or_liquidity_v1_reclassified_as_calibratable"] is not False:
        raise ValueError("current short-history contracts cannot be promoted")
    if context["current_preregistration_v2_mutated"] is not False:
        raise ValueError("current preregistration cannot be mutated")
    eligible = payload["testable_now_after_required_lineage_bindings"]
    if eligible["deployable_core_candidate_factors"] != CORE_FACTORS:
        raise ValueError("core candidate roster differs")
    blocked = payload["not_strictly_testable_under_current_contract"]
    if set(blocked) != {"fiscal_stress_v2", "market_liquidity_v1"} or any(
        "paper" not in blocked[key]["current_role"] and "forward" not in blocked[key]["current_role"]
        for key in blocked
    ):
        raise ValueError("short-history factor disposition differs")
    protocol = payload["walk_forward_protocol"]
    if (
        protocol["split_method"] != "expanding_window_nested_walk_forward"
        or protocol["random_k_fold_permitted"] is not False
        or protocol["parameter_estimation"] != "training_window_only_and_frozen_before_each_test_block"
        or protocol["normalization"] != "fit_on_training_window_only_then_apply_unchanged_to_test_block"
        or protocol["maximum_outcome_horizon_months"] != 12
        or protocol["maximum_purge_and_embargo_months_before_each_test_start"] != 12
        or protocol["overlapping_outcome_leakage_permitted"] is not False
        or protocol["training_start_latest_offset_months_before_training_cutoff_by_horizon"]
        != {"3": 3, "6": 6, "12": 12}
        or "outcome_end_plus_bound_publication_delay" not in protocol["training_label_maturity"]
    ):
        raise ValueError("walk-forward leakage controls differ")
    redesign = payload["candidate_redesign_rules_for_short_history_factors"]
    if (
        redesign["new_version_required"] is not True
        or redesign["outcomes_must_remain_unopened_until_frozen"] is not True
        or redesign["second_120_month_burn_in_required"] is not False
        or redesign["shorter_window_selection_from_results_permitted"] is not False
    ):
        raise ValueError("short-history redesign controls differ")
    no_results = payload["no_results_controls"]
    if any(value is not False for value in no_results.values()):
        raise ValueError("walk-forward design must remain results blind")
    authority = payload["authority"]
    if authority["methodology_development_authorized"] is not True or any(
        authority[key] is not False for key in authority if key != "methodology_development_authorized"
    ):
        raise ValueError("walk-forward design authority exceeds methodology development")
    evidence = payload["evaluation_contract"]["minimum_evidence_gates"]
    if (
        evidence["minimum_evaluable_outer_folds"] != 3
        or evidence["minimum_distinct_oos_episodes_per_scenario_across_outer_folds"] != 5
        or evidence["minimum_distinct_final_holdout_episodes_per_scenario"] != 2
        or evidence["minimum_effective_oos_episode_count_per_scenario_horizon"] != 5
        or evidence["minimum_aggregate_effective_oos_episode_count"] != 20
        or set(evidence["minimum_distinct_training_episodes_per_scenario"].values()) != {5, 8}
    ):
        raise ValueError("minimum evidence gates differ")
    multiplicity = payload["evaluation_contract"]["multiple_testing_control"]
    if multiplicity != {
        "primary_hypothesis_family": "all_predeclared_candidate_model_by_scenario_by_horizon_comparisons_against_the_unconditional_training_mean_benchmark",
        "governed_outcome_dimensions": "all_exact_successor_core_factor_dimensions_with_complete_pit_and_outcome_lineage_no_marginal_recombination",
        "candidate_prediction": "training_only_arithmetic_mean_outcome_vector_for_the_named_scenario_and_horizon",
        "benchmark_prediction": "training_only_arithmetic_mean_outcome_vector_across_all_eligible_training_episodes_for_the_same_horizon_without_scenario_conditioning",
        "training_scale": "dimensionwise_training_only_sample_standard_deviation_ddof_1_from_all_eligible_training_episodes_for_the_horizon",
        "zero_nonfinite_or_missing_scale": "scenario_horizon_abstains",
        "episode_loss": "for_dimension_j_compute_((realized_change_j_minus_predicted_change_j)_divided_by_frozen_training_scale_j)_squared_then_take_the_arithmetic_mean_across_all_governed_dimensions",
        "loss_differential": "benchmark_episode_loss_minus_candidate_episode_loss_positive_values_favor_candidate",
        "hypothesis_direction": {
            "null": "probability_that_cluster_loss_differential_is_positive_less_than_or_equal_to_0_5",
            "alternative": "probability_that_cluster_loss_differential_is_positive_greater_than_0_5",
        },
        "dependence_unit": "episode_cluster_defined_as_the_transitive_closure_of_whole_episodes_whose_outcome_intervals_overlap_or_whose_start_months_are_fewer_than_12_months_apart",
        "within_cluster_reduction": "arithmetic_mean_of_episode_loss_differentials_one_value_per_cluster",
        "effective_sample_estimator": "count_of_distinct_nonoverlapping_episode_clusters_with_complete_governed_outcomes_and_nonzero_finite_cluster_loss_differential",
        "test_statistic": "count_of_effective_episode_clusters_with_strictly_positive_cluster_loss_differential",
        "zero_differential_treatment": "exclude_from_sign_test_effective_sample_but_retain_in_reported_total_cluster_count",
        "degenerate_statistic_rule": "fewer_than_5_effective_non_tied_clusters_causes_abstention_and_primary_p_value_one",
        "p_value_construction": "exact_one_sided_binomial_sign_test_with_null_success_probability_0_5_no_simulation_or_asymptotic_approximation",
        "p_value_formula": "sum_from_r_equal_k_to_n_of_binomial_coefficient_n_choose_r_times_0_5_to_the_n_where_k_is_positive_cluster_count_and_n_is_effective_non_tied_cluster_count",
        "correction": "holm_bonferroni_family_wise_error_rate",
        "alpha": 0.05,
        "holm_family_membership": "every_predeclared_candidate_model_by_scenario_by_horizon_primary_hypothesis_including_failed_or_degenerate_tests_with_p_value_one",
        "holm_ordering_and_ties": "sort_by_raw_p_value_ascending_then_by_ascii_hypothesis_id_ascending_apply_alpha_divided_by_m_minus_i_plus_1_for_one_based_i_stop_at_first_failure_and_do_not_reject_that_or_any_later_hypothesis",
        "hypothesis_id_encoding": "ascii_candidate_model_id_pipe_scenario_id_pipe_decimal_horizon_months_with_pipe_forbidden_inside_component_ids",
        "admission_statistical_gate": "holm_adjusted_p_value_less_than_or_equal_to_0_05_and_positive_mean_cluster_loss_differential",
        "secondary_metrics_can_authorize_admission": False,
        "post_results_family_redefinition_permitted": False,
    }:
        raise ValueError("multiple-testing contract differs")
    return {
        "valid": True,
        "core_candidate_factor_count": len(CORE_FACTORS),
        "short_history_factor_count": 2,
        "results_blind": True,
        "calibration_run_authorized": False,
    }


def load_and_validate_pit_walk_forward_design(path: Path = DEFAULT_DESIGN_PATH) -> dict[str, Any]:
    return validate_pit_walk_forward_design(json.loads(path.read_text(encoding="utf-8")))
