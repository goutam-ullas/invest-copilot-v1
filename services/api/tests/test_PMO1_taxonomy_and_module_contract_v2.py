import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "docs/fund/PMO1-taxonomy-and-module-contract-v2-remediation-2026-08-11.json"


def value():
    return json.loads(PATH.read_text())


def test_bindings():
    for binding in value()["bindings"].values():
        path = ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_exact_family_null_and_candidates():
    artifact = value()
    family = artifact["initial_confirmatory_family"]
    classification = artifact["candidate_classification_replacement"]
    assert family == {
        "horizon_months": 12,
        "claims": ["growth_lower", "inflation_higher", "credit_wider", "real_yield_higher"],
        "secondary_horizons": "not_in_v2_and_require_a_new_results_blind_family",
        "contraction_claim": "not_in_v2_Claude_machinery_only_no_numerical_climatology_reuse",
        "hypothesis_count": 12,
        "family_error_control": "single_Holm_Bonferroni_FWER_0_05_family_over_three_models_times_four_claims_including_failed_and_degenerate_tests",
    }
    assert classification["sole_null"].startswith("matched_mask_expanding_climatology")
    assert classification["Claude_numerical_probability_reuse"] is False
    assert len(classification["non_null_models"]) == 3
    assert classification["maximum_non_null_models_global_not_per_claim"] == 3
    assert classification["single_module_and_equal_weight_models_are_nulls"] is False


def test_outcomes_are_exact_and_frozen_before_features():
    artifact = value()
    outcomes = artifact["exact_outcome_manifest"]
    assert set(outcomes) == {"common", "growth_lower", "inflation_higher", "credit_wider", "real_yield_higher"}
    assert outcomes["common"]["tie_rule"] == "strict_inequality_only_ties_are_label_zero"
    assert outcomes["common"]["revision_after_resolution_cutoff"] == "ignored_forever_for_that_claim"
    assert outcomes["real_yield_higher"]["one_leg_fallback"] is False
    boundary = artifact["feature_construction_boundary"]
    assert boundary["exact_outcome_manifest_frozen_by_this_v2_before_feature_value_access"]
    assert boundary["forecast_labels_during_feature_construction"] is False
    assert boundary["feature_distribution_may_change_outcome_definition"] is False


def test_power_sequence_is_not_circular():
    sequence = value()["power_sequence_replacement"]
    assert sequence["stage_0_mask_only_before_owner_module_admission"]["outcomes_accessed"] is False
    assert sequence["stage_0_mask_only_before_owner_module_admission"]["minimum_effective_OOS_origins"] == 20
    stage_1 = sequence["stage_1_label_sufficiency_inside_authorized_phase_A"]
    assert stage_1["label_access"] == "forecast_outcomes_only_no_portfolio_returns"
    assert stage_1["minimum_effective_label_one_origins"] == 5
    assert stage_1["minimum_effective_label_zero_origins"] == 5
    assert stage_1["checked_before_model_fit_or_score"]


def test_marginals_missingness_current_status_and_authority():
    artifact = value()
    assert artifact["marginal_semantics_replacement"] == "claims_are_separately_scored_marginals_with_dependence_unspecified_and_no_joint_probability_inference"
    rules = {item["model_id"]: item["rule"] for item in artifact["candidate_classification_replacement"]["non_null_models"]}
    assert "replacing_each_missing_slot" in rules["C2_fixed_linear_pool"]
    assert "identity_likelihood_one" in rules["C3_log_opinion_pool"]
    assert artifact["current_disposition"]["modules_passing_stage_0"] == []
    assert artifact["current_disposition"]["active_weight"] == 0
    for key in ("forecast_label_access", "portfolio_outcome_access", "module_or_candidate_admission", "portfolio_translation", "allocation", "deployment", "orders", "trades"):
        assert artifact["authority"][key] is False
