import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "docs/fund/PMO1-taxonomy-and-module-contract-v1-2026-08-11.json"


def artifact():
    return json.loads(PATH.read_text())


def test_bindings():
    for binding in artifact()["bindings"].values():
        path = ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_axes_are_probabilistic_marginals_not_regime_calls():
    rules = artifact()["claim_axis_rules"]
    assert rules["axes_are_independent_marginal_claims_not_a_forced_joint_regime"]
    assert rules["joint_probabilities_may_be_inferred_from_marginals"] is False
    assert rules["hard_threshold_state_switch"] is False
    assert rules["portfolio_translation_from_any_single_axis_before_phase_B"] is False


def test_every_module_starts_zero_and_underpowered_modules_cannot_condition_history():
    value = artifact()
    assert all(module["current_weight"] == 0 for module in value["module_registry"])
    assert value["module_contract"]["minimum_historical_power"] == {
        "outer_folds": 3, "effective_OOS_origins": 20, "effective_OOS_event_origins": 5
    }
    assert value["module_contract"]["underpowered_role"].startswith("write_once_forward_claims")
    assert value["module_contract"]["all_modules_missing"] == "climatology_probability_and_zero_active_tilt"


def test_current_roles_preserve_known_evidence_limits():
    modules = {module["module_id"]: module for module in artifact()["module_registry"]}
    assert modules["M_growth_INDPRO"]["current_historical_origins"] == 0
    assert modules["M_inflation_CPI"]["current_historical_origins"] == 0
    assert modules["M_credit_HYOAS"]["current_historical_origins"] == 5
    assert modules["M_real_yield"]["current_historical_origins"] == 3
    assert "prospective" in modules["M_market_confirmation"]["role"]
    assert modules["M_theme_branches"]["role"] == "monitor_and_stress_transmission_only"


def test_combination_and_live_authority_remain_closed():
    value = artifact()
    assert value["combination_boundary"]["not_authorized_by_this_artifact"]
    assert value["combination_boundary"]["subset_specific_refit_or_best_subset_search"] is False
    assert value["combination_boundary"]["portfolio_returns_may_select_forecast_model"] is False
    assert all(x is False for x in value["no_results_controls"].values() if isinstance(x, bool))
    for key in ("historical_module_use", "forecast_execution", "portfolio_translation", "module_or_candidate_admission", "allocation", "deployment", "orders", "trades"):
        assert value["authority"][key] is False
