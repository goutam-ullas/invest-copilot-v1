from __future__ import annotations

import json

from app.fund_policy import lower_data_hybrid_inference_prereg_v4 as policy


def test_v4_narrows_to_ten_candidates_and_remains_closed():
    assert policy.load_and_validate() == {
        "valid": True,
        "runtime_candidate_count": 10,
        "static_turnover_breach_fails_candidate": True,
        "active_candidates_executed": 0,
        "runtime_authorized": False,
        "winner_selection_authorized": False,
        "trades_authorized": False,
    }


def test_static_breach_has_no_discretionary_fallback():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    gate = payload["static_turnover_gate"]
    assert gate["ceiling"] == 0.25
    assert gate["partial_rebalance_staged_transition_constraint_waiver_or_delayed_retry"] is False
    assert "ineligible" in gate["above_ceiling"]


def test_active_and_Pareto_remain_outside_runtime():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    assert payload["active_scope"]["active_candidates_executed_by_v4"] == 0
    assert payload["comparison_scope"]["Pareto_execution"] is False
    assert payload["comparison_scope"]["owner_options"] is False
