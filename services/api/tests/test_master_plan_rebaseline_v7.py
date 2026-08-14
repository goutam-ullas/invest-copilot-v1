import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "docs/fund/master-plan-rebaseline-v7-probabilistic-macro-final-2026-08-11.json"


def artifact():
    return json.loads(PATH.read_text())


def test_bindings():
    for binding in artifact()["bindings"].values():
        path = ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_PM01_authority_is_false_dominant_complete_replacement():
    precedence = artifact()["PMO1_authority_precedence"]
    assert precedence["complete_replacement"].startswith("v7_authority_completely_replaces")
    assert precedence["false_dominates"]
    assert precedence["execution_sequence_grants_authority"] is False
    assert precedence["standing_authority_applies_only_when_expressly_true_in_v7"]
    assert precedence["precondition_failure_behavior"].startswith("abstain_and_stop")


def test_debt_limits_are_same_origin_absolute_and_non_cumulative():
    debt = artifact()["debt_bound_replacement"]
    assert debt["reference"] == "same_origin_same_horizon_same_information_set_no_debt_counterfactual"
    assert debt["absolute_probability_difference_max_percentage_points"] == 5
    assert debt["absolute_active_risk_cap_reduction_max_fraction"] == 0.25
    assert debt["non_cumulative_across_releases_origins_horizons_and_decisions"]
    assert debt["every_origin_recomputed_from_no_debt_counterfactual"]
    assert debt["prior_release_effect_may_be_carried_as_additional_shift"] is False
    assert debt["direct_tilt_direction_flip_leverage_or_active_risk_increase"] is False


def test_multiplicity_families_are_separate_and_finite():
    contract = artifact()["multiplicity_replacement"]
    assert contract["phase_A_forecast_family"]["maximum_non_null_candidates"] == 3
    assert contract["phase_A_forecast_family"]["failed_or_unselected_candidates_enter_phase_B"] is False
    assert contract["phase_B_translation_family"]["forecast_model_count"] == 1
    assert contract["phase_B_translation_family"]["maximum_non_null_translation_candidates"] == 4
    assert contract["phase_C_confirmation_family"]["candidate_count"] == 1
    assert contract["phase_C_confirmation_family"]["one_shot"]
    assert contract["phase_C_confirmation_family"]["no_selection_or_retuning"]
    assert contract["maximum_empirically_executed_non_null_candidates"] == 8
    assert contract["candidate_cross_product_of_three_by_four"] is False


def test_order_owner_gate_zero_contributions_and_theme_gate():
    value = artifact()
    order = value["required_order"]
    assert order.index("separate_owner_module_admission") < order.index("phase_A_preregistration_execution_and_forecast_freeze")
    assert order.index("exact_anchor_freeze") < order.index("phase_B_preregistration_execution_and_translation_freeze")
    assert order.index("phase_B_preregistration_execution_and_translation_freeze") < order.index("phase_C_one_shot_confirmation")
    assert all(x == 0 for x in value["zero_contribution_invariants"].values())
    assert all(value["theme_future_gate"].values())


def test_no_downstream_authority():
    value = artifact()
    assert value["current_system_effect"]["PMO1_current_active_weight"] == 0
    assert value["current_system_effect"]["current_deployable_macro_timing"] is False
    for key in ("candidate_or_module_admission", "active_portfolio_weight", "allocation", "deployment", "orders", "trades"):
        assert value["authority"][key] is False
