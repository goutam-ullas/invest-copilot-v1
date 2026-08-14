from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy.strategic_tournament_v4 import (
    CANONICAL_FILE_SHA256,
    COMPARATOR_IDS,
    FAMILY_IDS,
    ORDERED_SLEEVES,
    PREREGISTRATION_PATH,
    StrategicTournamentV4ValidationError,
    load_canonical_preregistration,
    validate_bound_files,
    validate_fold_v4_schedule,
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


def test_unconstrained_comparators_are_reporting_only_and_cannot_win():
    comparators = _document()["reporting_comparators"]
    assert tuple(comparators["ordered_comparator_ids"]) == COMPARATOR_IDS
    assert comparators["portfolio_constraints_apply"] is False
    assert comparators["may_enter_family_score_or_hyperparameter_selection"] is False
    assert comparators["may_be_selected_as_winner"] is False
    assert comparators["may_be_deployed"] is False
    assert comparators["cost_and_transition_accounting_identical_to_competitors"] is True


def test_seven_deployable_families_have_exactly_45_configurations():
    competition = _document()["deployable_competition"]
    assert tuple(competition["ordered_family_ids"]) == FAMILY_IDS
    assert competition["family_count"] == 7
    assert [item["configuration_count"] for item in competition["family_specifications"]] == [2, 1, 2, 4, 4, 16, 16]
    assert competition["total_configuration_count"] == 45
    assert competition["individual_configurations_are_competitors"] is False


def test_exact_six_sleeves_and_fold_v4_schedule_are_frozen():
    document = _document()
    assert tuple(document["universe"]["ordered_sleeves"]) == ORDERED_SLEEVES
    schedule = validate_fold_v4_schedule(document)
    assert [fold["outer_validation_return_interval"] for fold in schedule["folds"]] == [
        [76, 88], [88, 100], [100, 112], [112, 124], [124, 136]
    ]
    assert schedule["champion_freeze_boundary"] == 146
    assert schedule["holdout_return_cell_interval"] == [146, 182]


def test_full_development_hyperparameter_schedule_and_consolidation_are_exact():
    selection = _document()["inner_and_final_hyperparameter_selection"]
    assert selection["full_development_input_return_interval"] == [0, 146]
    folds = selection["full_development_final_selection_schedule"]
    assert [fold["validation_return_interval"] for fold in folds] == [[134, 140], [140, 146]]
    assert folds[1]["estimation_return_interval"] == [0, 134]
    assert selection["outer_fold_hyperparameter_votes_or_outer_validation_scores_may_select_final_hyperparameters"] is False
    assert selection["manual_consolidation_permitted"] is False


def test_holdout_is_explicit_sequential_past_only_adaptation():
    holdout = _document()["holdout_policy"]
    assert holdout["policy_name"] == "genuine_sequential_walk_forward_adaptation"
    assert holdout["prior_holdout_returns_may_change_later_holdout_weights_after_maturity"] is True
    assert holdout["unmatured_current_or_future_holdout_returns_may_change_weights"] is False
    assert holdout["holdout_scores_or_comparisons_may_change_family_hyperparameters_method_or_gates"] is False
    assert holdout["terminology"] == "adaptation_not_sealed_fixed_weights"
    assert holdout["holdout_access_authorized"] is False


def test_reality_check_is_fully_specified_but_calibration_remains_closed():
    test = _document()["selection_adjusted_reality_check"]
    assert test["method"] == "studentized_family_level_White_Reality_Check_with_circular_stationary_bootstrap"
    assert test["expected_stationary_block_length_months"] == 12
    assert test["replications"] == 10000
    assert test["master_seed"] == 20260808
    assert test["alpha"] == 0.05
    assert "12_divided_by_11" in test["monthly_loss"]
    assert "all_seven_deployable_family_procedures" in test["test_statistic"]
    assert "repeats_every_inner_configuration_selection" in test["nested_replay_rule"]
    assert test["small_sample_size_and_power_simulation_status"].startswith("unresolved_")
    assert _document()["authority"]["power_simulation_authorized"] is False


def test_initialization_transition_costs_and_ranking_costs_are_symmetric():
    path = _document()["common_path_and_cost_accounting"]
    assert path["historical_initial_holdings_in_sleeve_order"] == [0.05, 0.05, 0.5, 0.1, 0.1, 0.2]
    assert path["initialization_scope"] == "every_comparator_every_family_every_configuration_and_every_fold"
    assert path["first_transition_cost"] == "included_in_every_scored_path"
    assert path["comparator_rebalance_rule"].startswith("quarterly_to_its_frozen_unconstrained")
    assert path["competitor_rebalance_rule"].endswith("deployable_portfolio_and_path_constraints")
    assert path["ranking_cost_bps_one_way"] == 30.0
    risk = _document()["cost_tax_fx_and_risk"]
    assert risk["costs_apply_symmetrically_to_comparators_and_competitors"] is True


def test_simulation_economic_date_cost_review_and_owner_gates_are_unresolved():
    assert all(value is False for value in _document()["unresolved_gates"].values())


def test_every_operational_authority_is_closed():
    authority = _document()["authority"]
    assert authority["preregistration_candidate_complete"] is True
    assert all(value is False for key, value in authority.items() if key != "preregistration_candidate_complete")


@pytest.mark.parametrize(
    "mutator",
    [
        lambda d: d.update({"status": "accepted"}),
        lambda d: d.update({"purpose": "run_live_trading"}),
        lambda d: d["reporting_comparators"].update({"may_be_selected_as_winner": True}),
        lambda d: d["reporting_comparators"].update({"cost_and_transition_accounting_identical_to_competitors": False}),
        lambda d: d["deployable_competition"].update({"individual_configurations_are_competitors": True}),
        lambda d: d["deployable_competition"].update({"outer_validation_or_holdout_may_select_hyperparameters": True}),
        lambda d: d["deployable_competition"]["family_specifications"][5]["grid"].update({"risk_aversion": [1, 2, 3, 4]}),
        lambda d: d["portfolio_constraints"].update({"constraint_relaxation_or_manual_repair_permitted": True}),
        lambda d: d["common_path_and_cost_accounting"].update({"first_transition_cost": "excluded"}),
        lambda d: d["common_path_and_cost_accounting"].update({"ranking_cost_bps_one_way": 0.0}),
        lambda d: d["calendar_and_nested_validation"].update({"outer_validation_or_holdout_may_select_hyperparameters": True}),
        lambda d: d["inner_and_final_hyperparameter_selection"].update({"inner_configuration_score": "best_fold"}),
        lambda d: d["inner_and_final_hyperparameter_selection"].update({"manual_consolidation_permitted": True}),
        lambda d: d["family_scoring_and_selection"].update({"development_family_score": "best_outer_fold"}),
        lambda d: d["family_scoring_and_selection"].update({"reporting_comparators_may_affect_rank_or_gate": True}),
        lambda d: d["selection_adjusted_reality_check"].update({"null_recentering": "none"}),
        lambda d: d["selection_adjusted_reality_check"].update({"nested_replay_rule": "reuse_observed_winner"}),
        lambda d: d["selection_adjusted_reality_check"].update({"alpha": 0.5}),
        lambda d: d["holdout_policy"].update({"prior_holdout_returns_may_change_later_holdout_weights_after_maturity": False}),
        lambda d: d["holdout_policy"].update({"unmatured_current_or_future_holdout_returns_may_change_weights": True}),
        lambda d: d["holdout_policy"].update({"holdout_scores_or_comparisons_may_change_family_hyperparameters_method_or_gates": True}),
        lambda d: d["cost_tax_fx_and_risk"].update({"primary_one_way_cost_bps": 15.0}),
        lambda d: d["cost_tax_fx_and_risk"].update({"stress_gates_apply_to_deployable_competitors_only": False}),
        lambda d: d["cost_tax_fx_and_risk"].update({"deterministic_stress_vectors_and_limits": {}}),
        lambda d: d["unresolved_gates"].update({"selection_adjusted_simulation_power_passed": True}),
        lambda d: d["authority"].update({"outcome_access_authorized": True}),
        lambda d: d["authority"].update({"allocation_authorized": True}),
        lambda d: d["authority"].update({"trades_authorized": True}),
    ],
)
def test_authority_defining_mutations_fail_even_after_canonical_rebind(mutator):
    document = copy.deepcopy(_document())
    mutator(document)
    with pytest.raises(StrategicTournamentV4ValidationError):
        validate_preregistration_semantics(document)


def test_binding_registry_role_and_hash_are_exact():
    document = copy.deepcopy(_document())
    document["bindings"]["accepted_calendar_fold_v4_independent_review"]["role"] = "empirical_authority"
    with pytest.raises(StrategicTournamentV4ValidationError, match="binding .* changed"):
        validate_bound_files(document, repo_root=REPO_ROOT)


def test_nonfinite_configuration_fails_closed():
    document = copy.deepcopy(_document())
    document["cost_tax_fx_and_risk"]["primary_one_way_cost_bps"] = float("nan")
    with pytest.raises(StrategicTournamentV4ValidationError, match="non-finite"):
        validate_preregistration_semantics(document)


def test_validator_has_no_execution_registry_selection_allocation_or_order_surface():
    import app.fund_policy.strategic_tournament_v4 as module

    for name in (
        "run_tournament", "generate_registry", "run_power_simulation", "calibrate",
        "select_winner", "allocate", "generate_orders", "trade",
    ):
        assert not hasattr(module, name)
