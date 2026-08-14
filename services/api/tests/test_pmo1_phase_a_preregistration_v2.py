import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "docs/fund/PMO1-phase-A-preregistration-v2-2026-08-11.json"


def _load():
    return json.loads(PATH.read_bytes())


def test_bindings_and_admitted_scope_are_exact():
    item = _load()
    for binding in item["bindings"].values():
        path = ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]
    assert item["admitted_scope"]["modules"] == [
        "M_growth_INDPRO", "M_inflation_CPI", "M_real_yield",
    ]
    assert item["admitted_scope"]["rejected_modules"] == ["M_credit_HYOAS"]
    assert item["admitted_scope"]["credit_module_values_consumed"] is False


def test_partition_is_fixed_and_holdout_is_unused():
    item = _load()["origin_partition"]
    assert [fold["origin_count"] for fold in item["outer_folds"]] == [24, 24, 24]
    assert item["incomplete_pre_holdout_block"].endswith("not_read_or_used")
    assert item["sealed_final_holdout"].endswith("not_read_or_used")
    assert item["random_cross_validation"] is False


def test_candidate_and_multiplicity_ceiling_is_exact():
    item = _load()
    assert item["candidate_models"]["candidate_count"] == 3
    assert item["candidate_models"]["model_order"] == [
        "C1_designated_single_module", "C2_fixed_linear_pool", "C3_fixed_log_opinion_pool",
    ]
    cells = item["stage1_and_evaluation"]["cell_order"]
    assert len(cells) == len(set(cells)) == 12
    assert item["stage1_and_evaluation"]["multiplicity"]["family"].startswith("all_12")


def test_rejected_credit_is_deterministically_missing_not_dropped():
    item = _load()
    assert item["claim_family"]["credit_claim_retained_for_family_integrity"] is True
    assert item["candidate_models"]["C1_designated_single_module"]["credit_wider"] == "ABSTAIN_at_every_origin"
    assert item["candidate_models"]["C2_fixed_linear_pool"]["denominator_change"] is False
    assert item["candidate_models"]["C3_fixed_log_opinion_pool"]["weight_fitting_or_selection"] is False


def test_numerics_and_bootstrap_are_fully_bounded():
    item = _load()
    mapping = item["component_probability_mapping"]
    assert mapping["solver_limits"] == {
        "maximum_iterations": 100,
        "absolute_max_parameter_delta_tolerance": 1e-12,
        "Hessian_determinant_minimum_absolute": 1e-18,
    }
    bootstrap = item["stage1_and_evaluation"]["bootstrap"]
    assert bootstrap["block_length"] == 12
    assert bootstrap["resamples"] == 9999
    assert "SHA256" in bootstrap["start_index"]


def test_selection_has_climatology_fallback_and_no_portfolio_use():
    item = _load()["forecast_freeze_rule"]
    assert item["no_rejected_candidate"] == "N0_matched_mask_expanding_climatology"
    assert item["full_sample_refit"] is False
    assert item["portfolio_returns_used"] is False
    assert item["forecast_result_does_not_authorize_phase_B"] is True


def test_anchor_and_implementation_gates_block_execution():
    item = _load()
    assert item["strategic_anchor_precondition"]["current_exact_anchor_freeze"] == "PENDING"
    assert item["strategic_anchor_precondition"]["missing_anchor_behavior"] == "phase_A_execution_not_authorized"
    assert item["implementation_gate"]["real_execution_requires_separate_owner_authorization"] is True
    assert item["implementation_gate"]["implementation_must_have_no_database_network_or_outcome_access"] is True


def test_authority_is_design_only():
    authority = _load()["authority"]
    assert authority["design_construction"] is True
    assert all(value is False for key, value in authority.items() if key != "design_construction")
