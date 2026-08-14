from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path

import pytest

from app.fund_policy import pit_v3_ex_ante_classifier as classifier
from app.fund_policy.pit_v3_ex_ante_classifier import (
    CANONICAL_SHA256,
    DEFAULT_PATH,
    EXPECTED_BINDINGS,
    canonical_hash,
    load_and_validate_pit_v3_ex_ante_classifier,
    validate_pit_v3_ex_ante_classifier,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _payload() -> dict:
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def _semantic_mutation(monkeypatch: pytest.MonkeyPatch, mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(classifier, "CANONICAL_SHA256", canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_pit_v3_ex_ante_classifier(payload, verify_bindings=False)


def test_repository_proposal_is_exact_and_valid() -> None:
    payload = _payload()
    assert canonical_hash(payload) == CANONICAL_SHA256
    assert load_and_validate_pit_v3_ex_ante_classifier() == {
        "valid": True,
        "status": "pending_independent_review_and_owner_acceptance",
        "predictors": 4,
        "forecast_classes": 4,
        "abstention_preserved": True,
        "outcome_access_authorized": False,
        "allocation_authorized": False,
    }


def test_all_three_source_bindings_match_exact_repository_bytes() -> None:
    assert _payload()["bindings"] == EXPECTED_BINDINGS
    for binding in EXPECTED_BINDINGS.values():
        path = REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_forecasts_are_distinct_from_ex_post_descriptive_labels() -> None:
    boundary = _payload()["semantic_boundary"]
    assert boundary["ordered_forecast_classes"] == [
        "forecast_goldilocks_at_12_months",
        "forecast_reflation_at_12_months",
        "forecast_stagflation_at_12_months",
        "forecast_recession_disinflation_at_12_months",
    ]
    assert boundary["ordered_ex_post_descriptive_labels"] == [
        "goldilocks", "reflation", "stagflation", "recession_disinflation"
    ]
    assert boundary["forecast_is_realized_label"] is False
    assert boundary["descriptive_label_available_at_episode_start"] is False


def test_information_set_is_episode_start_PIT_and_strictly_four_factor() -> None:
    contract = _payload()["information_set_contract"]
    assert contract["information_cutoff"] == (
        "23:59:59_UTC_on_the_last_calendar_day_strictly_before_episode_start"
    )
    assert contract["ordered_predictor_vector"] == [
        "credit_spreads", "growth", "inflation", "real_yield"
    ]
    assert contract["maximum_release_lag_days"] == 120
    assert contract["same_period_future_release_or_revised_value_permitted"] is False
    assert contract["prospective_diagnostic_or_forward_monitor_factors_permitted"] is False
    assert contract["missing_leg_fallback_imputation_or_carry_forward_permitted"] is False


def test_targets_are_mature_training_only_and_never_live_inputs() -> None:
    target = _payload()["target_contract"]
    assert target["training_target_role_only"] is True
    assert target["horizon_months"] == 12
    assert target["target_or_sleeve_outcome_available_to_live_prediction"] is False
    assert target["sleeve_returns_used_as_classifier_features_or_targets"] is False
    assert target["zero_nonfinite_or_missing_growth_or_inflation_change"] == (
        "target_unavailable_exclude_from_training_and_scoring"
    )


def test_estimation_and_walk_forward_are_training_only() -> None:
    payload = _payload()
    estimation = payload["estimation_contract"]
    assert estimation["lambda_grid_in_order"] == [0.01, 0.1, 1.0, 10.0, 100.0]
    assert estimation["minimum_distinct_mature_training_episodes_per_class"] == 8
    assert estimation["training_only_parameter_estimation"] is True
    assert estimation["full_sample_or_test_block_parameter_estimation_permitted"] is False
    walk = payload["walk_forward_contract"]
    assert walk["training_label_maturity_enforced_before_each_fit"] is True
    assert walk["twelve_month_overlap_purge_enforced"] is True
    assert walk["boundary_episode_excluded_from_estimation_and_scoring"] is True
    assert walk["random_k_fold_or_retrospective_refit_permitted"] is False


def test_abstention_is_explicit_and_cannot_move_capital() -> None:
    abstention = _payload()["abstention_contract"]
    reasons = set(abstention["mandatory_reasons"])
    assert "fewer_than_eight_distinct_mature_training_episodes_in_any_class" in reasons
    assert "largest_class_probability_below_0_50" in reasons
    assert "largest_minus_second_largest_class_probability_below_0_15" in reasons
    assert "standardized_input_absolute_value_exceeds_five_for_any_predictor" in reasons
    assert abstention["class_tie_breaking_permitted"] is False
    assert abstention["abstention_counts_as_prediction_success"] is False
    assert abstention["abstention_can_trigger_allocation_change"] is False


def test_owner_decisions_are_pending_separate_and_non_inferable() -> None:
    decisions = _payload()["owner_decisions_required"]
    current = decisions["current_exact_decision"]
    assert current["selected_option"] is None
    assert current["status"] == "pending"
    assert current["acceptance_may_be_inferred"] is False
    assert [item["status"] for item in decisions["later_separate_decisions"]] == [
        "not_yet_eligible"
    ] * 4
    assert decisions["later_separate_decisions"][-1]["decision_id"] == (
        "authorize_any_factor_admission_allocation_or_capital_use"
    )


def test_no_results_database_provider_or_authority_access() -> None:
    payload = _payload()
    assert not any(payload["results_blind_controls"].values())
    assert payload["authority"]["methodology_proposal_complete"] is True
    assert all(
        value is False
        for key, value in payload["authority"].items()
        if key != "methodology_proposal_complete"
    )
    assert payload["output_contract"][
        "allocation_weight_target_position_order_or_trade_fields_permitted"
    ] is False


@pytest.mark.parametrize(("mutate", "message"), [
    (lambda p: p["semantic_boundary"].__setitem__("forecast_is_realized_label", True), "semantic boundary"),
    (lambda p: p["semantic_boundary"]["ordered_forecast_classes"].__setitem__(0, "goldilocks"), "forecast classes"),
    (lambda p: p["information_set_contract"].__setitem__("maximum_release_lag_days", True), "release lag"),
    (lambda p: p["information_set_contract"].__setitem__("prospective_diagnostic_or_forward_monitor_factors_permitted", True), "information control"),
    (lambda p: p["target_contract"].__setitem__("target_or_sleeve_outcome_available_to_live_prediction", True), "live target access"),
    (lambda p: p["estimation_contract"].__setitem__("lambda_grid_in_order", [1, 10, 100]), "lambda grid"),
    (lambda p: p["estimation_contract"].__setitem__("minimum_distinct_mature_training_episodes_per_class", 8.0), "episode floor"),
    (lambda p: p["walk_forward_contract"].__setitem__("twelve_month_overlap_purge_enforced", False), "walk-forward control"),
    (lambda p: p["abstention_contract"].__setitem__("minimum_largest_probability", 0.0), "probability threshold"),
    (lambda p: p["abstention_contract"].__setitem__("abstention_can_trigger_allocation_change", True), "abstention allocation"),
    (lambda p: p["owner_decisions_required"]["current_exact_decision"].__setitem__("selected_option", "accept_exact_proposal_for_successor_preregistration_development_only"), "current owner decision"),
    (lambda p: p["implementation_gates"].__setitem__("proposal_owner_acceptance_complete", True), "implementation gates"),
    (lambda p: p["results_blind_controls"].__setitem__("database_rows_read", True), "results-blind controls"),
    (lambda p: p["authority"].__setitem__("allocation_authorized", True), "authority"),
])
def test_semantic_rebinding_fails_even_with_recomputed_content_hash(
    monkeypatch: pytest.MonkeyPatch, mutate, message: str
) -> None:
    _semantic_mutation(monkeypatch, mutate, message)


def test_any_unreviewed_content_change_fails() -> None:
    payload = _payload()
    payload["status"] = "accepted"
    with pytest.raises(ValueError, match="frozen content"):
        validate_pit_v3_ex_ante_classifier(payload, verify_bindings=False)


def test_nonfinite_metadata_fails_before_hash_check() -> None:
    payload = _payload()
    payload["abstention_contract"]["minimum_probability_margin"] = math.nan
    with pytest.raises(ValueError, match="non-finite"):
        validate_pit_v3_ex_ante_classifier(payload, verify_bindings=False)


def test_binding_path_escape_or_symlink_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = copy.deepcopy(_payload())
    payload["bindings"]["clean_pit_v3_specification"]["path"] = "../outside.json"
    monkeypatch.setattr(classifier, "CANONICAL_SHA256", canonical_hash(payload))
    monkeypatch.setattr(classifier, "EXPECTED_BINDINGS", payload["bindings"])
    with pytest.raises(ValueError, match="missing or changed"):
        validate_pit_v3_ex_ante_classifier(payload, repo_root=tmp_path)
