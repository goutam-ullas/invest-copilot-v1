from __future__ import annotations

import json

from app.fund_policy import lower_data_hybrid_inference_prereg_v3 as policy


def test_v3_closes_v2_P1s_without_opening_runtime():
    assert policy.load_and_validate() == {
        "valid": True,
        "actual_turnover_ceiling_frozen": True,
        "product_fee_double_count_removed": True,
        "monthly_recurrence_frozen": True,
        "runtime_authorized": False,
        "Pareto_owner_options_authorized": False,
        "trades_authorized": False,
    }


def test_v3_uses_actual_holdings_and_zero_embedded_product_cost():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    optimizer = payload["optimizer_v3_successor"]
    assert optimizer["actual_pretrade_weights"] == "continuous_drifted_holdings_vector_h_t"
    assert optimizer["annual_product_cost"] == 0
    assert "actual_one_way_turnover" in optimizer["turnover_constraint"]


def test_v3_preserves_active_and_Pareto_blocks():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    scope = payload["runtime_scope_after_clean_review"]
    assert scope["active_admission"] is False
    assert scope["Pareto_owner_options"] is False
    assert scope["candidate_or_policy_selection"] is False
