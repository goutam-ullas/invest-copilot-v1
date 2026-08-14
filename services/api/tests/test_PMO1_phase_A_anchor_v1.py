import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
ANCHOR = ROOT / "docs/fund/PMO1-phase-A-anchor-v1-2026-08-11.json"


def load_anchor():
    return json.loads(ANCHOR.read_bytes())


def test_anchor_binds_owner_admission_and_sealed_masks():
    anchor = load_anchor()
    admission = anchor["bindings"]["owner_module_admission"]
    assert hashlib.sha256((ROOT / admission["path"]).read_bytes()).hexdigest() == admission["sha256"]
    assert anchor["module_disposition"]["admitted"] == [
        "M_growth_INDPRO", "M_inflation_CPI", "M_real_yield",
    ]
    assert anchor["module_disposition"]["missing_for_all_historical_phase_A_uses"] == ["M_credit_HYOAS"]
    assert set(anchor["sealed_masks"]) >= {
        "M_growth_INDPRO", "M_inflation_CPI", "M_real_yield", "M_credit_HYOAS",
    }


def test_confirmatory_family_and_missing_credit_behavior_are_fixed():
    anchor = load_anchor()
    family = anchor["confirmatory_family"]
    assert len(family["claims"]) * len(family["models"]) == family["hypothesis_count"] == 12
    rules = anchor["candidate_rules"]
    assert rules["C1_designated_single_module"]["credit_wider"].startswith("ABSTAIN")
    assert rules["C2_fixed_linear_pool"]["denominator_change_permitted"] is False
    assert rules["C3_log_opinion_pool"]["subset_refit"] is False


def test_probability_mapping_is_training_only_and_labels_remain_closed():
    anchor = load_anchor()
    mapping = anchor["component_probability_mapping"]
    assert mapping["lambda"] == "1.0_fixed_not_selected"
    assert mapping["fit_scope"].startswith("outer_training_only")
    assert mapping["stage1_gate_per_cell"] == {
        "minimum_label_one": 5, "minimum_label_zero": 5,
        "checked_before_fit": True, "failure": "cell_ABSTAIN",
    }
    authority = anchor["authority"]
    assert authority["forecast_label_access"] is False
    assert authority["historical_forecast_execution"] is False
    assert authority["portfolio_outcome_access"] is False
    assert all(authority[item] is False for item in ("allocation", "deployment", "orders", "trades"))


def test_outer_folds_and_holdout_are_unchanged():
    anchor = load_anchor()
    assert [item["id"] for item in anchor["outer_protocol"]["folds"]] == ["F1", "F2", "F3"]
    assert anchor["outer_protocol"]["incomplete_pre_holdout_block_used"] is False
    assert anchor["outer_protocol"]["final_holdout_used"] is False
    assert anchor["outcome_and_scoring_boundary"]["portfolio_returns_accessed"] is False
