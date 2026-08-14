import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "docs/fund/PMO1-phase-A-preregistration-v3-remediation-2026-08-11.json"


def _load():
    return json.loads(PATH.read_bytes())


def test_all_bindings_are_exact():
    for binding in _load()["bindings"].values():
        assert hashlib.sha256((ROOT / binding["path"]).read_bytes()).hexdigest() == binding["sha256"]


def test_v3_precedence_replaces_every_failed_area():
    item = _load()["composite_precedence"]
    assert item["unknown_or_ambiguous_conflict"].startswith("fail_design_validation")
    assert len(item["replaced_v2_sections"]) == 9


def test_exactly_three_global_candidates_and_one_global_selection():
    item = _load()["global_candidate_governance_replacement"]
    assert item["candidate_count"] == 3
    assert item["per_claim_candidate_selection"] is False
    assert item["hybrid_composite"] is False
    assert "same_single_selected_candidate_id" in item["selected_candidate_application"]
    assert "four_fixed_claim_order" in item["global_candidate_score"]


def test_climatology_is_fold_frozen_and_candidate_independent():
    item = _load()["noncircular_climatology_replacement"]
    assert item["fold_frozen"] is True
    assert item["feature_or_candidate_dependent_training_mask"] is False
    assert len(item["construction_order"]) == 7
    assert "identical_OOS_rows" in item["matched_mask_meaning"]


def test_binary64_newton_boundaries_are_exact():
    item = _load()["binary64_execution_replacement"]
    newton = item["Newton_Raphson"]
    assert newton["iteration_indices"] == "1_through_100_inclusive"
    assert "including_on_iteration_100" in newton["convergence"]
    assert newton["line_search_or_damping"] is False
    assert item["serialization"] == "finite_binary64_rendered_by_format(value,'.17g')_ASCII"


def test_bootstrap_preimage_and_comparison_are_frozen():
    item = _load()["bootstrap_replacement"]
    assert "without_leading_zero" in item["seed_preimage"]
    assert "%n" in item["start"]
    assert "greater_than_or_equal" in item["raw_p"]


def test_holdout_cannot_enter_phase_a_or_forward_refit():
    item = _load()["holdout_and_forward_replacement"]
    assert item["protected_feature_values_labels_outcomes_and_masks_read_in_phase_A"] is False
    assert item["protected_origins_enter_forward_refit"] is False
    assert "separate_results_blind_exact_hash_owner_authorization" in item["unsealing"]


def test_output_rows_preserve_abstentions_without_cardinality_drift():
    item = _load()["historical_output_cardinality_replacement"]
    assert item["row_status"] == ["PROBABILITY", "ABSTAIN", "UNRESOLVED_LABEL"]
    assert item["abstention_changes_cardinality"] is False
    assert item["selected_forecast_rows"].startswith("exactly_4_claims_times_72")


def test_anchor_requires_clean_review_and_owner_acceptance():
    item = _load()["anchor_gate_replacement"]
    assert item["required_before_outcome_access"] is True
    assert len(item["exact_anchor_artifact_must_bind"]) == 8
    assert "P0_P1_P2_P3_all_zero" in item["independent_review"]
    assert item["current_state"].endswith("OUTCOME_ACCESS_BLOCKED")


def test_one_attempt_state_machine_forbids_post_access_patch_or_retry():
    item = _load()["one_attempt_execution_replacement"]
    assert item["second_attempt"] is False
    assert item["same_attempt_recomputation_after_sealed_snapshot"] is False
    assert "no_patch_no_retry" in item["implementation_or_contract_defect_after_OUTCOME_SNAPSHOT_PENDING"]
    assert item["partial_snapshot_crash"].startswith("publish_FAILED_AFTER_ACCESS")


def test_next_gate_is_synthetic_only_and_real_execution_stays_closed():
    item = _load()["implementation_gate_replacement"]
    assert item["implementation_network_database_private_feature_or_outcome_access"] is False
    assert item["real_execution_requires_later_exact_owner_authorization"] is True
    assert len(item["required_synthetic_fixtures"]) == 18
    authority = _load()["authority"]
    assert authority["design_construction"] is True
    assert all(not value for key, value in authority.items() if key != "design_construction")
