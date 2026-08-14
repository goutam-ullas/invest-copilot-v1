from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy.strategic_tournament_v3 import (
    CANONICAL_FILE_SHA256,
    FAMILY_IDS,
    ORDERED_SLEEVES,
    PREREGISTRATION_PATH,
    StrategicTournamentV3ValidationError,
    load_canonical_preregistration,
    validate_bound_files,
    validate_fold_v4_envelope,
    validate_preregistration,
    validate_preregistration_semantics,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _document() -> dict:
    return load_canonical_preregistration(repo_root=REPO_ROOT)


def test_canonical_hash_full_validation_and_bindings():
    path = REPO_ROOT / PREREGISTRATION_PATH
    assert hashlib.sha256(path.read_bytes()).hexdigest() == CANONICAL_FILE_SHA256
    assert validate_preregistration(repo_root=REPO_ROOT) == json.loads(path.read_text())
    validate_bound_files(_document(), repo_root=REPO_ROOT)


def test_family_is_the_only_competition_unit_and_hyperparameters_are_nested():
    competition = _document()["competition_contract"]
    assert competition["competition_unit"] == "algorithm_family"
    assert tuple(competition["ordered_family_ids"]) == FAMILY_IDS
    assert competition["family_count"] == 9
    assert competition["individual_hyperparameter_configurations_are_competitors"] is False
    assert competition["hyperparameters_selected_entirely_inside_each_outer_training_fold"] is True
    assert competition["outer_validation_or_holdout_information_may_select_hyperparameters"] is False
    assert tuple(item["family_id"] for item in competition["family_specifications"]) == FAMILY_IDS
    assert competition["family_specifications"][0]["inner_grid"]["member_id"] == list(
        competition["static_policy_member_weights_in_sleeve_order"]
    )
    assert all(sum(weights) == pytest.approx(1.0) for weights in competition["static_policy_member_weights_in_sleeve_order"].values())


def test_exact_six_sleeves_and_60_month_maximum_are_frozen():
    document = _document()
    assert tuple(document["universe"]["ordered_sleeves"]) == ORDERED_SLEEVES
    assert document["hyperparameter_contract"]["lookback_months_grid"] == [36, 60]
    assert document["hyperparameter_contract"]["maximum_lookback_months"] == 60
    assert 84 not in document["hyperparameter_contract"]["lookback_months_grid"]


def test_fold_v4_N182_envelope_supports_five_outer_folds():
    validate_fold_v4_envelope(_document())
    calendar = _document()["calendar_and_nested_validation"]
    assert calendar["outer_folds"] == 5
    assert calendar["inner_validation_months"] == 6
    assert calendar["final_holdout_return_months"] == 36


def test_solver_projection_rng_and_initialization_are_deterministic_and_separate():
    document = _document()
    solver = document["estimator_and_solver_contract"]
    assert solver["convex_solver"]["required_exact_version"] == "0.11.1"
    assert solver["convex_solver"]["thread_count"] == 1
    assert solver["projection"]["objective"].startswith("unique_Euclidean_projection")
    assert solver["rng"]["generator"] == "numpy.random.Generator_PCG64DXSM"
    assert solver["rng"]["master_seed"] == 20260807
    path = document["portfolio_and_path_contract"]
    assert path["historical_initial_target_in_order"] == [0.05, 0.05, 0.5, 0.1, 0.1, 0.2]
    assert "independent_of_current_owner_account" in path["historical_initialization_rule"]
    assert path["current_owner_account_transition"].startswith("separate_post_research")


def test_holdout_reestimates_weights_past_only_without_method_changes():
    holdout = _document()["holdout_operations"]
    assert holdout["dynamic_re_estimation"].startswith("at_each_quarterly_holdout_rebalance")
    assert "no_change_to_family_grid" in holdout["not_refit_meaning"]
    assert holdout["holdout_information_may_change_future_weights"] is False
    assert holdout["repeated_holdout_comparisons_permitted"] is False
    assert holdout["holdout_access_authorized"] is False


def test_unresolved_inference_margin_cost_tax_and_tail_controls_fail_closed():
    document = _document()
    scoring = document["family_level_scoring_and_selection"]
    assert scoring["selection_adjustment"]["method_selected"] is False
    assert scoring["selection_adjustment"]["passing_required_before_outcome_access"] is True
    assert scoring["positive_economic_margin"]["threshold_frozen"] is False
    assert scoring["winner_selection_authorized"] is False
    costs = document["cost_tax_fx_contract"]
    assert costs["primary_one_way_cost_bps"] == 30.0
    assert costs["ranking_basis"] == "pre_tax_net_of_provisional_implementation_costs"
    assert costs["after_tax_candidate_ranking_permitted"] is False
    risk = document["risk_and_diagnostic_reporting"]
    assert risk["tail_metric_status"] == "descriptive_only_for_36_month_holdout_not_pass_fail_evidence"
    assert risk["tail_metric_thresholds_may_select_or_reject_family"] is False


def test_every_operational_authority_is_closed():
    authority = _document()["authority"]
    assert authority["preregistration_candidate_complete"] is True
    assert all(value is False for key, value in authority.items() if key != "preregistration_candidate_complete")


@pytest.mark.parametrize(
    "mutator",
    [
        lambda d: d.update({"status": "accepted"}),
        lambda d: d["universe"]["ordered_sleeves"].reverse(),
        lambda d: d["competition_contract"].update({"competition_unit": "configuration"}),
        lambda d: d["competition_contract"].update({"individual_hyperparameter_configurations_are_competitors": True}),
        lambda d: d["competition_contract"].update({"outer_validation_or_holdout_information_may_select_hyperparameters": True}),
        lambda d: d["competition_contract"]["family_specifications"][2]["inner_grid"].update({"lookback_months": [84]}),
        lambda d: d["competition_contract"]["static_policy_member_weights_in_sleeve_order"].update({"cash_100": [1, 0, 0, 0, 0, 0]}),
        lambda d: d["hyperparameter_contract"].update({"lookback_months_grid": [36, 60, 84]}),
        lambda d: d["hyperparameter_contract"].update({"manual_selection_permitted": True}),
        lambda d: d["estimator_and_solver_contract"]["convex_solver"].update({"thread_count": 8}),
        lambda d: d["estimator_and_solver_contract"]["projection"].update({"post_projection_renormalization_permitted": True}),
        lambda d: d["portfolio_and_path_contract"].update({"historical_initial_target_in_order": [1, 0, 0, 0, 0, 0]}),
        lambda d: d["calendar_and_nested_validation"].update({"outer_folds": 4}),
        lambda d: d["calendar_and_nested_validation"].update({"outer_validation_data_may_enter_inner_selection": True}),
        lambda d: d["family_level_scoring_and_selection"]["selection_adjustment"].update({"method_selected": True}),
        lambda d: d["family_level_scoring_and_selection"]["positive_economic_margin"].update({"threshold_frozen": True}),
        lambda d: d["cost_tax_fx_contract"].update({"primary_one_way_cost_bps": 15.0}),
        lambda d: d["cost_tax_fx_contract"].update({"after_tax_candidate_ranking_permitted": True}),
        lambda d: d["holdout_operations"].update({"holdout_information_may_change_future_weights": True}),
        lambda d: d["risk_and_diagnostic_reporting"].update({"tail_metric_thresholds_may_select_or_reject_family": True}),
        lambda d: d["regime_timing_separation"].update({"deployable_regime_timing_weight": 0.01}),
        lambda d: d["completion_gates"].update({"small_sample_size_and_power_gate_passed": True}),
        lambda d: d["authority"].update({"outcome_access_authorized": True}),
    ],
)
def test_authority_defining_semantic_mutations_fail_after_rebind(mutator):
    document = copy.deepcopy(_document())
    mutator(document)
    with pytest.raises(StrategicTournamentV3ValidationError):
        validate_preregistration_semantics(document)


def test_binding_registry_role_and_hash_are_exact():
    document = copy.deepcopy(_document())
    document["bindings"]["accepted_calendar_fold_v4_contract"]["role"] = "empirical_authority"
    with pytest.raises(StrategicTournamentV3ValidationError, match="binding .* changed"):
        validate_bound_files(document, repo_root=REPO_ROOT)


def test_nonfinite_configuration_fails_closed():
    document = copy.deepcopy(_document())
    document["cost_tax_fx_contract"]["primary_one_way_cost_bps"] = float("nan")
    with pytest.raises(StrategicTournamentV3ValidationError, match="non-finite"):
        validate_preregistration_semantics(document)


def test_validator_has_no_execution_registry_selection_or_order_surface():
    import app.fund_policy.strategic_tournament_v3 as module

    for name in ("run_tournament", "generate_registry", "calibrate", "select_winner", "allocate", "generate_orders", "trade"):
        assert not hasattr(module, name)
