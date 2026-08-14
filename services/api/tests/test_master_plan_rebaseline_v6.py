import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "docs/fund/master-plan-rebaseline-v6-probabilistic-macro-remediation-2026-08-11.json"


def load():
    return json.loads(PATH.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_bindings_and_canonical_Claude_disposition():
    artifact = load()
    for binding in artifact["bindings"].values():
        path = ROOT / binding["path"]
        assert path.is_file()
        assert sha(path) == binding["sha256"]
    canonical = artifact["theme_and_Claude_contract"]["canonical_source"]
    assert sha(ROOT / canonical["path"]) == canonical["sha256"]


def test_anchor_is_frozen_before_portfolio_evidence_and_changes_invalidate():
    contract = load()["anchor_freeze_contract"]
    assert contract["portfolio_stage_blocked_until_exact_anchor_receipt_exists"]
    assert contract["joint_anchor_overlay_optimization"] is False
    assert "portfolio_outcome_access" in contract["freeze_must_precede"]
    assert contract["anchor_change_consequence"].startswith("invalidate_all")


def test_missingness_is_origin_time_sealed_matched_mask_and_underpowered_abstains():
    contract = load()["missingness_remediation"]
    assert "origin_cutoff" in contract["availability_time"]
    assert "before_any_forecast_or_portfolio_outcome" in contract["mask_sealing"]
    assert contract["subset_specific_parameters_or_selection"] is False
    assert contract["minimum_module_historical_power"] == {
        "outer_folds": 3, "effective_OOS_origins": 20, "effective_OOS_event_origins": 5
    }
    assert "exact_same_origins_availability_masks" in contract["matched_mask_null"]
    assert contract["failure_consequence"] == "abstain_zero_active_weight"


def test_candidate_search_is_finite_and_multiplicity_controlled():
    contract = load()["finite_candidate_and_multiplicity_contract"]
    assert contract["maximum_forecast_model_candidates_excluding_nulls"] == 3
    assert contract["maximum_translation_candidates_per_frozen_forecast_model"] == 4
    assert contract["maximum_total_non_null_portfolio_candidates"] == 12
    assert contract["exact_grid_required_in_preregistration"]
    assert "Holm_Bonferroni" in contract["primary_error_control"]
    assert contract["secondary_metrics_can_select"] is False


def test_forecast_translation_and_final_utility_evidence_are_separated():
    contract = load()["evidence_separation_contract"]
    assert "no_portfolio_returns" in contract["phase_A_forecast_selection"]
    assert "after_phase_A_freeze" in contract["phase_B_translation_selection"]
    assert "untouched" in contract["phase_C_final_utility_test"]
    assert contract["phase_C_reuse"] is False


def test_debt_prior_is_bounded_and_has_nulls():
    contract = load()["debt_prior_remediation"]
    assert contract["maximum_update_cadence"] == "quarterly_and_only_after_a_bound_source_release"
    assert contract["direct_asset_tilt"] is False
    assert contract["direction_flip_authority"] is False
    assert contract["maximum_probability_shift_percentage_points"] == 5
    assert contract["maximum_reduction_of_otherwise_authorized_active_risk_cap_fraction"] == 0.25
    assert contract["may_increase_leverage_or_active_risk_cap"] is False
    assert contract["required_nulls"] == ["constant_debt_prior", "no_debt_risk_cap_adjustment"]


def test_sequence_has_owner_module_gate_and_no_downstream_authority():
    artifact = load()
    sequence = artifact["corrected_execution_sequence"]
    assert sequence.index("PMO1_4_request_separate_owner_admission_for_each_historically_eligible_module") < sequence.index("PMO1_7_run_phase_A_once_and_freeze_one_forecast_model_or_climatology")
    assert artifact["parallelism_and_dependency"]["PMO1_can_delay_static_owner_options"] is False
    assert artifact["current_status"]["PMO1_active_weight"] == "ZERO"
    for key in ("candidate_or_module_admission", "active_portfolio_weight", "allocation", "deployment", "orders", "trades"):
        assert artifact["authority"][key] is False
