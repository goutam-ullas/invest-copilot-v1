"""Adversarial tests for the results-blind PIT walk-forward design."""

from __future__ import annotations

import json

import pytest

from app.fund_policy.pit_walk_forward_design import (
    DEFAULT_DESIGN_PATH,
    training_label_is_mature,
    validate_pit_walk_forward_design,
)


def _design():
    return json.loads(DEFAULT_DESIGN_PATH.read_text(encoding="utf-8"))


def test_repository_design_is_results_blind_and_non_authoritative():
    result = validate_pit_walk_forward_design(_design())
    assert result == {
        "valid": True,
        "core_candidate_factor_count": 9,
        "short_history_factor_count": 2,
        "results_blind": True,
        "calibration_run_authorized": False,
    }


@pytest.mark.parametrize("field,value", [
    ("random_k_fold_permitted", True),
    ("overlapping_outcome_leakage_permitted", True),
    ("maximum_purge_and_embargo_months_before_each_test_start", 6),
    ("normalization", "fit_on_full_sample"),
])
def test_leakage_controls_cannot_be_weakened(field, value):
    payload = _design()
    payload["walk_forward_protocol"][field] = value
    with pytest.raises(ValueError):
        validate_pit_walk_forward_design(payload)


def test_current_fiscal_and_liquidity_cannot_be_promoted():
    payload = _design()
    payload["decision_context"]["current_fiscal_v2_or_liquidity_v1_reclassified_as_calibratable"] = True
    with pytest.raises(ValueError):
        validate_pit_walk_forward_design(payload)


@pytest.mark.parametrize("field", [
    "historical_outcome_inspection_authorized", "calibration_run_authorized",
    "factor_admission_authorized", "capital_deployment_authorized", "orders_authorized",
    "trades_authorized",
])
def test_design_cannot_grant_execution_or_results_authority(field):
    payload = _design()
    payload["authority"][field] = True
    with pytest.raises(ValueError):
        validate_pit_walk_forward_design(payload)


def test_outcomes_must_remain_unopened_for_short_history_redesign():
    payload = _design()
    payload["candidate_redesign_rules_for_short_history_factors"]["outcomes_must_remain_unopened_until_frozen"] = False
    with pytest.raises(ValueError):
        validate_pit_walk_forward_design(payload)


@pytest.mark.parametrize("horizon,latest_mature,first_immature", [
    (3, "2019-09", "2019-10"),
    (6, "2019-06", "2019-07"),
    (12, "2018-12", "2019-01"),
])
def test_training_label_maturity_is_exact_at_each_horizon(horizon, latest_mature, first_immature):
    assert training_label_is_mature(
        episode_start=latest_mature, horizon_months=horizon,
        publication_delay_months=0, training_cutoff="2019-12",
    ) is True
    assert training_label_is_mature(
        episode_start=first_immature, horizon_months=horizon,
        publication_delay_months=0, training_cutoff="2019-12",
    ) is False
    assert training_label_is_mature(
        episode_start=latest_mature, horizon_months=horizon,
        publication_delay_months=1, training_cutoff="2019-12",
    ) is False


@pytest.mark.parametrize("delay", [True, False, 0.5, 1.0, -1])
def test_publication_delay_must_be_a_nonnegative_whole_month_integer(delay):
    with pytest.raises(ValueError, match="horizon or publication delay"):
        training_label_is_mature(
            episode_start="2019-01", horizon_months=3,
            publication_delay_months=delay, training_cutoff="2019-12",
        )


@pytest.mark.parametrize("horizon", [True, 3.0, 6.0, 12.0, 4])
def test_horizon_must_be_an_exact_supported_integer(horizon):
    with pytest.raises(ValueError, match="horizon or publication delay"):
        training_label_is_mature(
            episode_start="2019-01", horizon_months=horizon,
            publication_delay_months=0, training_cutoff="2019-12",
        )


def test_repository_lineage_cannot_be_removed_or_changed():
    payload = _design()
    payload["repository_bindings"]["factor_role_owner_acceptance"]["file_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="frozen results-blind content|repository bindings differ"):
        validate_pit_walk_forward_design(payload)


@pytest.mark.parametrize("field,value", [
    ("minimum_evaluable_outer_folds", 1),
    ("minimum_distinct_oos_episodes_per_scenario_across_outer_folds", 1),
    ("minimum_distinct_final_holdout_episodes_per_scenario", 0),
    ("minimum_effective_oos_episode_count_per_scenario_horizon", 1),
])
def test_scarce_episode_gates_cannot_be_weakened(field, value):
    payload = _design()
    payload["evaluation_contract"]["minimum_evidence_gates"][field] = value
    with pytest.raises(ValueError):
        validate_pit_walk_forward_design(payload)


def test_multiple_testing_family_and_correction_are_frozen():
    payload = _design()
    payload["evaluation_contract"]["multiple_testing_control"]["correction"] = "none"
    with pytest.raises(ValueError):
        validate_pit_walk_forward_design(payload)


@pytest.mark.parametrize("field,value", [
    ("episode_loss", "absolute_error"),
    ("dependence_unit", "monthly_observation"),
    ("effective_sample_estimator", "monthly_row_count"),
    ("p_value_construction", "ordinary_t_test"),
    ("holm_family_membership", "significant_tests_only"),
    ("holm_ordering_and_ties", "implementation_default"),
    ("hypothesis_id_encoding", "unspecified"),
])
def test_primary_statistical_inputs_cannot_be_selected_after_results(field, value):
    payload = _design()
    payload["evaluation_contract"]["multiple_testing_control"][field] = value
    with pytest.raises(ValueError):
        validate_pit_walk_forward_design(payload)
