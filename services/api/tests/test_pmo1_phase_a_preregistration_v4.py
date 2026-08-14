import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "docs/fund/PMO1-phase-A-preregistration-v4-standalone-2026-08-11.json"


def _load():
    return json.loads(PATH.read_bytes())


def test_standalone_precedence_and_bindings():
    item = _load()
    assert "complete_and_standalone" in item["precedence"]
    assert "no_v2_or_v3_statistical_rule_is_inherited" in item["precedence"]
    for binding in item["bindings"].values():
        assert hashlib.sha256((ROOT / binding["path"]).read_bytes()).hexdigest() == binding["sha256"]


def test_scope_and_masks_are_closed():
    item = _load()
    assert item["research_scope"]["admitted_modules"] == ["M_growth_INDPRO", "M_inflation_CPI", "M_real_yield"]
    assert item["research_scope"]["rejected_modules"] == ["M_credit_HYOAS"]
    assert len(item["feature_inputs"]["sealed_masks"]) == 4
    assert item["feature_inputs"]["mask_or_feature_mutation_after_label_access"] is False


def test_outcomes_are_reference_period_and_maturity_bound():
    item = _load()["outcome_contract"]
    assert item["target_reference_period"] == "R_plus_12_calendar_months"
    assert "120_calendar_days" in item["resolution_cutoff"]
    assert item["tie"] == "label_zero"


def test_fold_climatology_is_candidate_independent():
    item = _load()["fold_climatology"]
    assert "independent_of_features_candidates" in item["construction"]
    assert item["frozen_within_fold"] is True
    assert "common_label_resolved_OOS_origins" in item["matched_null"]


def test_solver_uses_raw_internal_and_clipped_export_probability():
    item = _load()["component_models"]
    assert item["feature_conversion"].startswith("float(exact_canonical_ASCII_decimal_string)")
    assert item["solver_probability"].startswith("raw_unclipped")
    assert item["export_probability"].endswith("min(0.99,max(0.01,p))")
    assert "OverflowError_ValueError" in item["stable_sigmoid"]
    assert item["Newton"]["no_line_search_or_damping"] is True


def test_three_global_candidates_never_form_hybrid():
    item = _load()
    assert item["global_candidates"]["candidate_count"] == 3
    selection = item["single_global_selection"]
    assert selection["one_candidate_id_applies_to_all_claims"] is True
    assert selection["per_claim_hybrid"] is False


def test_common_mask_assigns_zero_to_abstention():
    item = _load()["row_and_score_contract"]
    assert "independent_of_candidate_availability" in item["common_claim_score_mask"]
    assert item["ABSTAIN_payload"]["paired_skill"] == "exact_binary64_0.0"
    assert "ABSTAIN_zero" in item["claim_mean_skill"]


def test_status_precedence_and_payloads_are_mutually_exclusive():
    item = _load()["row_and_score_contract"]
    assert item["status_precedence"][0].startswith("if_claim_label_is_unresolved")
    assert item["status_precedence"][1].startswith("else_if_candidate_probability")
    assert item["status_precedence"][2] == "else_PROBABILITY"
    assert item["UNRESOLVED_LABEL_payload"]["paired_skill"] is None
    assert item["PROBABILITY_payload"]["candidate_probability"] == "clipped"


def test_bootstrap_and_holm_are_exact():
    item = _load()["bootstrap_and_multiplicity"]
    assert len(item["cell_order"]) == 12
    assert item["resamples"] == 9999
    assert "without_leading_zero" in item["seed_preimage"]
    assert item["failed_cell_raw_p"] == 1.0


def test_holdout_is_excluded_from_phase_a_and_forward():
    item = _load()["origin_protocol"]
    assert item["protected_feature_mask_value_label_or_outcome_read"] is False
    assert item["protected_origin_forward_refit"] is False
    assert item["forward_origin"] == "strictly_after_2026-07-31_only"


def test_anchor_gate_is_reviewed_and_owner_accepted():
    item = _load()["anchor_gate"]
    assert len(item["required_fields"]) == 8
    assert "P0_P1_P2_P3_all_zero" in item["independent_review"]
    assert item["current_state"] == "PENDING_BLOCKS_OUTCOME_ACCESS"


def test_attempt_id_is_framed_and_sealed_restart_is_explicit():
    item = _load()["one_attempt_state_machine"]
    assert item["attempt_id_preimage"].startswith("canonical_ASCII_JSON_array_plus_LF")
    assert "permitted_any_number" in item["kernel_restart_from_OUTCOMES_SEALED"]
    assert item["second_outcome_acquisition_or_empirical_attempt"] is False


def test_output_boundary_and_terminal_review_are_exact():
    item = _load()["output_contract"]
    assert item["private_directory_mode"] == "0700"
    assert "per_origin_probabilities" in item["public_forbidden"]
    assert item["active_weight"] == 0
    assert item["independent_terminal_review_required_before_any_consumer"] is True


def test_next_gate_and_authority_remain_design_only():
    item = _load()
    assert item["next_gate"]["implementation_may_access_network_database_private_features_or_outcomes"] is False
    assert item["next_gate"]["real_execution_requires_later_exact_owner_authorization"] is True
    authority = item["authority"]
    assert authority["design_construction"] is True
    assert all(not value for key, value in authority.items() if key != "design_construction")
