"""Pure validation for the V11 transition-aware T0 research contract."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "services/api/config/fund_research/transition_aware_allocation_t0_v1.json"
STATE_IDS = (
    "growth_rising__inflation_falling",
    "growth_rising__inflation_rising",
    "growth_falling__inflation_rising",
    "growth_falling__inflation_falling",
)
CLAIM_IDS = ("current_state", "transition_hazard_6m", "successor_state_given_transition", "portfolio_value")
FRONTIER_POINTS = ("R04", "R06", "R08", "R10", "R12", "R14", "R16")
SLEEVES = ("global_equity", "nominal_bonds", "inflation_linked_bonds", "gold", "broad_commodities", "cash")
STATE_TILTS = {
    "growth_rising__inflation_falling": (0.03, 0.02, -0.01, -0.01, -0.01, -0.02),
    "growth_rising__inflation_rising": (0.02, -0.03, 0.01, 0.01, 0.01, -0.02),
    "growth_falling__inflation_rising": (-0.03, -0.02, 0.015, 0.02, 0.015, 0.0),
    "growth_falling__inflation_falling": (-0.03, 0.03, 0.0, 0.0, -0.02, 0.02),
}
AUTHORITY = {
    "contract_design": True,
    "synthetic_validation": True,
    "point_in_time_inventory": False,
    "historical_outcome_access": False,
    "historical_execution": False,
    "prospective_forecast_issuance": False,
    "portfolio_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}
CONTRACT_CANONICAL_SHA256 = "d34f81a62a03450bf1ceb6967ef62d82fbc3a41eae064d19d70ce92aeec207ed"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _project_box_sum(
    values: Sequence[float],
    lower: Sequence[float],
    upper: Sequence[float],
    target_sum: float,
) -> tuple[float, ...]:
    """Unique Euclidean projection onto box bounds with a fixed sum."""
    _require(len(values) == len(lower) == len(upper) > 0, "projection width differs")
    _require(all(_finite_number(value) for value in (*values, *lower, *upper, target_sum)), "projection values must be finite")
    _require(all(low <= high for low, high in zip(lower, upper, strict=True)), "projection bounds differ")
    _require(sum(lower) <= target_sum <= sum(upper), "projection target is infeasible")
    low_lambda = min(value - high for value, high in zip(values, upper, strict=True))
    high_lambda = max(value - low for value, low in zip(values, lower, strict=True))
    for _ in range(200):
        midpoint = (low_lambda + high_lambda) / 2.0
        projected_sum = sum(
            min(high, max(low, value - midpoint))
            for value, low, high in zip(values, lower, upper, strict=True)
        )
        if projected_sum > target_sum:
            low_lambda = midpoint
        else:
            high_lambda = midpoint
    shift = (low_lambda + high_lambda) / 2.0
    return tuple(
        min(high, max(low, value - shift))
        for value, low, high in zip(values, lower, upper, strict=True)
    )


def project_overlay_target(
    anchor: Sequence[float], raw_overlay: Sequence[float], *, maximum_l1: float = 0.10
) -> tuple[float, ...]:
    """Apply the frozen long-only, fully funded overlay feasibility rule."""
    _require(_finite_number(maximum_l1) and 0.0 <= maximum_l1 <= 2.0, "maximum L1 bound differs")
    _require(len(anchor) == len(raw_overlay) == len(SLEEVES), "overlay width differs")
    _require(abs(sum(anchor) - 1.0) <= 1e-12, "anchor must be fully funded")
    _require(abs(sum(raw_overlay)) <= 1e-12, "raw overlay must sum to zero")
    _require(all(0.0 <= value <= 1.0 for value in anchor), "anchor must be long only")
    desired = tuple(weight + tilt for weight, tilt in zip(anchor, raw_overlay, strict=True))
    projected = _project_box_sum(desired, (0.0,) * len(anchor), (1.0,) * len(anchor), 1.0)
    overlay = tuple(weight - base for weight, base in zip(projected, anchor, strict=True))
    l1 = sum(abs(value) for value in overlay)
    scale = min(1.0, maximum_l1 / l1) if l1 > 0 else 1.0
    return tuple(base + scale * tilt for base, tilt in zip(anchor, overlay, strict=True))


def apply_monthly_step(
    current: Sequence[float], target: Sequence[float], *, sleeve_cap: float = 0.02
) -> tuple[float, ...]:
    """Move toward a feasible target without breaking funding or long-only bounds."""
    _require(_finite_number(sleeve_cap) and 0.0 <= sleeve_cap <= 1.0, "sleeve cap differs")
    _require(len(current) == len(target) == len(SLEEVES), "monthly step width differs")
    _require(abs(sum(current) - 1.0) <= 1e-12, "current weights must be fully funded")
    _require(abs(sum(target) - 1.0) <= 1e-12, "target weights must be fully funded")
    _require(all(0.0 <= value <= 1.0 for value in (*current, *target)), "monthly weights must be long only")
    desired_step = tuple(goal - weight for weight, goal in zip(current, target, strict=True))
    largest_move = max(abs(value) for value in desired_step)
    scale = min(1.0, sleeve_cap / largest_move) if largest_move > 0 else 1.0
    return tuple(weight + scale * change for weight, change in zip(current, desired_step, strict=True))


def validate_contract(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Fail closed when a T0 boundary or frozen research choice changes."""
    required = {
        "schema_version", "program_id", "owner_profile_id", "policy_currency", "status", "frequency",
        "state_contract", "transition_contract", "issuance_contract", "claims", "feature_admission",
        "model_contract", "portfolio_mapping", "inference_and_power", "stop_rules", "external_validity", "authority",
    }
    _require(set(payload) == required, "T0 top-level schema differs")
    identity = (
        payload["schema_version"], payload["program_id"], payload["owner_profile_id"],
        payload["policy_currency"], payload["status"], payload["frequency"],
    )
    _require(identity == (
        "1.0", "transition_aware_allocation_v1", "pilot_project_owner_personal_fund", "EUR",
        "T0_FROZEN_PENDING_INDEPENDENT_SUBSTANTIVE_REVIEW", "monthly",
    ), "T0 identity differs")
    _require(payload["authority"] == AUTHORITY, "T0 authority differs")

    state = payload["state_contract"]
    _require(tuple(state["state_order"]) == STATE_IDS, "state partition differs")
    _require(state["mece"] is True, "state partition must be MECE")
    _require(state["zero_and_equality_rule"] == "falling", "state equality rule differs")
    _require(state["state_resolution_lag_calendar_months"] == 3, "state resolution differs")

    transition = payload["transition_contract"]
    _require(transition["hazard_horizon_observation_months"] == 6, "transition horizon differs")
    _require(transition["persistence_observation_months"] == 3, "transition persistence differs")
    _require(transition["fixed_resolution_cutoff"] == "final_calendar_day_of_month_11_after_origin_UTC", "transition resolution differs")
    _require(transition["training_eligibility"] == "origin_strictly_precedes_refit_origin_and_fixed_resolution_cutoff_is_no_later_than_refit_information_cutoff", "training chronology differs")
    _require(transition["overlapping_d6_narratives_are_state_partition"] is False, "D6 narratives cannot become probabilities")

    issuance = payload["issuance_contract"]
    _require(issuance["business_day_calendar"] == "Monday_through_Friday_weekdays_with_no_holiday_exclusions", "issuance calendar differs")
    _require(issuance["later_published_information_permitted"] is False, "later information forbidden")

    claims = payload["claims"]
    _require(tuple(item["claim_id"] for item in claims) == CLAIM_IDS, "claim family differs")
    _require(tuple(item["classes"] for item in claims) == (4, 2, 3, 0), "claim classes differ")
    _require(all(item["null"] for item in claims), "every claim requires a null")

    features = payload["feature_admission"]
    _require(features["minimum_resolved_monthly_origins"] == 120, "minimum history differs")
    _require(features["selection_may_use_outcomes"] is False, "outcome-selected features forbidden")
    _require(features["all_features_require_point_in_time_lineage"] is True, "PIT lineage required")
    _require(features["final_vintage_substitution_permitted"] is False, "final-vintage substitution forbidden")
    _require(features["missing_data_rule"] == "complete_case_per_claim_with_identical_candidate_and_null_mask_no_imputation", "missing-data rule differs")
    feature_ids = [item["feature_id"] for item in features["ordered_candidates"]]
    _require(len(feature_ids) == len(set(feature_ids)) == 11, "feature registry differs")

    model = payload["model_contract"]
    _require(model["family"] == "expanding_window_ridge_logistic", "model family differs")
    _require(
        model["transition_model"] == "one_pooled_binary_logistic_with_origin_state_one_hot_producing_four_conditional_hazards",
        "transition model differs",
    )
    _require(
        model["successor_model"]
        == "one_pooled_four_destination_multinomial_with_origin_state_one_hot_then_same_state_mask_and_three_class_renormalization",
        "successor model differs",
    )
    _require(model["slope_penalty_lambda"] == 10.0, "model penalty differs")
    _require(model["hyperparameter_search_permitted"] is False, "hyperparameter search forbidden")
    _require(model["post_outcome_feature_or_state_change_permitted"] is False, "post-outcome rescue forbidden")
    _require(model["llm_probability_setting_permitted"] is False, "LLM probability setting forbidden")
    _require(model["solver"] == "deterministic_damped_Newton_with_fixed_backtracking", "solver differs")
    _require(model["initialization"] == "intercepts_at_smoothed_climatology_and_all_slopes_zero", "solver initialization differs")
    _require((model["convergence_tolerance"], model["maximum_iterations"]) == (1e-10, 100), "solver stopping rule differs")
    _require((model["backtracking_multiplier"], model["armijo_constant"]) == (0.5, 0.0001), "solver backtracking differs")
    _require(model["solver_failure"] == "claim_abstains_no_fallback_or_retry", "solver failure rule differs")
    _require(model["multinomial_identification"] == "last_class_intercept_and_slopes_fixed_to_zero", "multinomial identification differs")
    _require(model["loss_normalization"] == "arithmetic_mean_per_resolved_scored_origin", "loss normalization differs")
    _require(model["objective"] == "mean_negative_log_likelihood_plus_lambda_over_2_times_sum_of_squared_slope_coefficients", "model objective differs")
    _require(model["probability_clipping_order"] == "clip_each_probability_to_0_02_then_renormalize_multiclass_vectors_to_sum_one", "probability clipping differs")
    _require(model["null_smoothing"] == "Jeffreys_half_count_per_class_then_normalize_on_identical_training_mask", "null smoothing differs")
    _require(model["zero_variance_feature"] == "standardized_column_set_to_zero_for_that_refit", "zero-variance rule differs")
    _require(model["single_class_training_window"] == "candidate_equals_exact_climatology_for_that_origin", "single-class rule differs")
    _require(model["transition_pooling"] == "one_pooled_binary_model_with_origin_state_one_hot_scored_only_at_eventually_resolved_origin_state", "transition pooling differs")
    _require((model["minimum_successor_training_rows"], model["minimum_successor_rows_per_origin_state"], model["minimum_successor_rows_per_destination_state"]) == (60, 8, 8), "successor estimability differs")

    mapping = payload["portfolio_mapping"]
    _require(tuple(mapping["frontier_points"]) == FRONTIER_POINTS, "frontier set differs")
    binding = mapping["frontier_composition_binding"]
    _require(binding == {
        "path": "services/api/app/fund_policy/v6_frontier_decision_kit.py",
        "sha256": "2a3b8798d7a0cae5594f1fc2ccc4cb408ebe445fcc92e363157c1ecda7f82eeb",
    }, "frontier composition binding differs")
    bound_path = REPO_ROOT / binding["path"]
    _require(hashlib.sha256(bound_path.read_bytes()).hexdigest() == binding["sha256"], "frontier composition source differs")
    recurrence_binding = mapping["static_recurrence_binding"]
    _require(recurrence_binding == {
        "path": "services/api/app/fund_policy/v6_modern_seven_point.py",
        "sha256": "281a9753c155cb129c12995fc0bff8fd11ddac57e97bfaa52aa1f706f21205d9",
    }, "static recurrence binding differs")
    recurrence_path = REPO_ROOT / recurrence_binding["path"]
    _require(hashlib.sha256(recurrence_path.read_bytes()).hexdigest() == recurrence_binding["sha256"], "static recurrence source differs")
    _require(tuple(mapping["sleeve_order"]) == SLEEVES, "sleeve order differs")
    _require(set(mapping["state_tilts"]) == set(STATE_IDS), "state tilt set differs")
    for state_id, tilt in mapping["state_tilts"].items():
        _require(len(tilt) == len(SLEEVES), "state tilt width differs")
        _require(all(_finite_number(value) for value in tilt), "state tilts must be finite numbers")
        _require(abs(sum(tilt)) <= 1e-12, "state tilt must be fully funded")
        _require(sum(abs(value) for value in tilt) <= 0.10 + 1e-12, "state tilt exceeds deviation bound")
        _require(tuple(tilt) == STATE_TILTS[state_id], "frozen state tilt differs")
    _require(
        mapping["expected_destination_probability"]
        == "for_each_destination_j_sum_over_origin_i_current_probability_i_times_open_paren_one_minus_hazard_i_times_indicator_i_equals_j_plus_hazard_i_times_successor_probability_j_given_i_close_paren_with_successor_diagonal_zero",
        "expected-destination propagation differs",
    )
    _require(mapping["maximum_total_absolute_deviation"] == 0.10, "overlay deviation differs")
    _require(mapping["maximum_single_sleeve_monthly_change"] == 0.02, "monthly step differs")
    _require(mapping["maximum_expected_volatility_change"] == 0.01, "risk-change boundary differs")
    _require(
        mapping["feasibility_projection"]
        == "unique_Euclidean_projection_of_anchor_plus_raw_overlay_onto_long_only_unit_simplex_then_if_needed_scale_projected_overlay_toward_anchor_to_total_absolute_deviation_0_10",
        "feasibility projection differs",
    )
    _require(
        mapping["monthly_step_projection"]
        == "move_from_current_paper_weights_toward_feasible_target_by_largest_common_scalar_alpha_in_0_to_1_that_keeps_every_sleeve_change_at_or_below_0_02",
        "monthly step projection differs",
    )
    _require(mapping["long_only"] is True and mapping["fully_funded"] is True, "funding constraints differ")
    _require(mapping["same_rule_all_frontier_points"] is True, "point-specific rule selection forbidden")
    _require(mapping["probability_gap_measure"] == "total_variation_distance_between_candidate_and_null_first_persistent_successor_destination_distributions", "probability gap differs")
    _require(mapping["same_direction_rule"] == "per_sleeve_sign_of_feasible_target_minus_anchor_must_match_for_two_consecutive_valid_issuances_zero_has_no_direction", "persistence direction differs")
    _require(mapping["initial_paper_weights"] == "applicable_static_anchor", "initial paper weights differ")
    _require(mapping["volatility_estimator"] == "trailing_60_complete_months_sample_covariance_of_same_EUR_sleeve_total_returns_ending_before_issue_times_12", "volatility estimator differs")
    _require(mapping["volatility_comparison"] == "absolute_value_of_sqrt_12_times_post_step_transpose_covariance_post_step_minus_sqrt_12_times_same_date_static_transpose_covariance_same_date_static_in_annualized_decimal_volatility", "volatility comparison differs")
    _require(mapping["volatility_gate_failure"] == "ABSTAIN_RISK_COORDINATE_MISMATCH_AND_MOVE_TOWARD_ANCHOR", "volatility gate action differs")
    _require(mapping["portfolio_scoring_requires_D3_D7_cost_conventions"] is True, "D3/D7 cost dependency differs")
    _require(mapping["comparator_rebalancing"] == "January_plus_drift_band_recurrence_from_v6_frontier_decision_kit_rebalance_when_any_absolute_drift_exceeds_0_02_and_relative_drift_exceeds_0_20_zero_target_any_positive_drift_triggers", "comparator recurrence differs")
    _require(mapping["cost_convention"] == "both_overlay_and_static_comparator_charge_same_issue_date_D3_spread_commission_market_impact_FX_and_turnover_formulas_fund_fees_already_in_total_returns_not_rededucted_missing_full_D3_package_makes_portfolio_score_unavailable", "cost convention differs")
    _require(mapping["costs_required"] == ["spread", "commission", "market_impact", "fx", "turnover"], "deducted costs differ")
    _require(mapping["return_cost_timing"] == "rebalance_and_deduct_cost_at_issue_timestamp_then_measure_total_return_from_issue_close_to_next_issue_close_static_and_overlay_use_same_marks", "return and cost timing differs")

    power = payload["inference_and_power"]
    _require(power["forecast_confirmatory_family_size"] == 3, "confirmatory family differs")
    _require(power["family_wise_alpha"] == 0.05, "family-wise alpha differs")
    _require(power["forecast_bonferroni_two_sided_per_claim_alpha"] == 0.05 / 3, "forecast multiplicity differs")
    _require(power["portfolio_family_gate"] == "opens_only_if_all_three_forecast_claims_pass_then_Holm_controls_seven_frontier_points_at_0_05", "portfolio gate differs")
    _require(power["bootstrap_interval"] == "percentile_interval_from_sorted_uncentered_bootstrap_statistic_at_family_specific_two_sided_quantiles", "bootstrap interval differs")
    _require(power["bootstrap_two_sided_p_value"] == "one_plus_count_absolute_centered_bootstrap_statistic_greater_than_or_equal_absolute_observed_statistic_divided_by_10001_centered_bootstrap_statistic_equals_resampled_mean_minus_observed_mean", "bootstrap p-value differs")
    _require(power["forecast_multiplicity_decision"] == "raw_two_sided_p_value_times_3_capped_at_1_below_0_05_and_percentile_lower_bound_at_0_05_divided_by_6_strictly_above_zero", "forecast decision arithmetic differs")
    _require(power["portfolio_Holm_decision"] == "sort_seven_raw_two_sided_p_values_ascending_ties_by_frontier_order_rank_k_passes_only_if_every_rank_1_through_k_is_at_most_0_05_divided_by_8_minus_rank", "Holm decision arithmetic differs")
    _require(power["critical_z_values"] == {
        "forecast_each": 2.39397979981851,
        "portfolio_Holm_by_rank_1_to_7": [
            2.6901095271588664, 2.6382572734767513, 2.5758293035489,
            2.4977054744123737, 2.39397979981851, 2.2414027276049464,
            1.9599639845400534,
        ],
    }, "critical values differ")
    _require(power["current_and_hazard_confidence_intervals"] == "10000_iid_bootstrap_draws_of_nonoverlapping_JanJun_and_JulDec_calendar_block_mean_paired_losses_seed_20260816_block_eligible_only_with_at_least_3_scored_origins", "forecast interval differs")
    _require(power["successor_confidence_intervals"] == "10000_stratified_bootstrap_draws_of_distinct_persistent_transition_episodes_by_resolved_origin_state_seed_20260816_one_score_per_episode_from_latest_valid_issue_before_episode_start", "successor interval differs")
    _require(power["portfolio_confidence_intervals"] == "10000_iid_bootstrap_draws_of_nonoverlapping_JanDec_calendar_block_mean_paired_returns_seed_20260816_block_eligible_only_with_at_least_6_scored_months", "portfolio interval differs")
    _require(power["missing_block_rule"] == "ineligible_block_is_reported_and_excluded_candidate_and_null_always_share_identical_rows_no_gap_compression", "missing-block rule differs")
    _require(power["harm_vetoes"] == {
        "annualized_monthly_expected_shortfall_95_maximum_worsening": 0.02,
        "any_D6_12_month_named_stress_maximum_loss_worsening": 0.02,
        "annualized_expected_volatility_maximum_change": 0.01,
    }, "harm vetoes differ")
    _require(power["target_power"] == 0.80, "power target differs")
    _require(power["historical_role"] == "one_shot_falsification_only", "historical role differs")
    _require(power["prospective_admission_requires_achieved_power"] is True, "prospective power gate required")
    _require(power["overlapping_months_may_be_reported_as_independent"] is False, "overlapping samples are not independent")

    stops = payload["stop_rules"]
    _require(stops["parameter_or_feature_rescue"] is False, "parameter rescue forbidden")
    _require(stops["d6_narrative_probability_averaging"] is False, "D6 probability averaging forbidden")
    _require(stops["automatic_bound_increase"] is False, "automatic bound increase forbidden")
    _require(stops["bookkeeping_review_failures_before_process_escalation"] == 2, "governance stop differs")

    external = payload["external_validity"]
    _require(external["v1_hypothesis"] == "US_macro_state_and_global_market_prices_can_condition_EUR_returns_of_a_global_six_sleeve_portfolio", "external-validity hypothesis differs")
    _require(external["diagnostics_are_confirmatory_features"] is False, "geographic diagnostics cannot become features")
    _require(external["diagnostics_may_select_or_rescue_model"] is False, "geographic diagnostics cannot rescue model")

    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    _require(hashlib.sha256(canonical).hexdigest() == CONTRACT_CANONICAL_SHA256, "canonical T0 contract differs")

    return {
        "valid": True,
        "state_count": len(STATE_IDS),
        "claim_count": len(CLAIM_IDS),
        "feature_candidate_count": len(feature_ids),
        "frontier_point_count": len(FRONTIER_POINTS),
        "historical_outcome_access": False,
        "allocation": False,
        "trades": False,
    }


def load_and_validate(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="ascii"))
    _require(isinstance(payload, dict), "T0 JSON object required")
    return validate_contract(payload)


__all__ = [
    "DEFAULT_PATH",
    "CONTRACT_CANONICAL_SHA256",
    "apply_monthly_step",
    "load_and_validate",
    "project_overlay_target",
    "validate_contract",
]
