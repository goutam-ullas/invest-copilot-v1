from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import hybrid_risk_frontier_prereg_v2 as policy


def _payload():
    return json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))


def test_repository_hybrid_prereg_is_results_blind_and_unallocated():
    result = policy.load_and_validate()
    assert result == {
        "valid": True,
        "tier_count": 5,
        "current_mandate_eligible_tiers": ["defensive", "balanced"],
        "above_mandate_research_tiers": ["growth", "aggressive", "maximum_liquid_growth"],
        "outcome_access_authorized": False,
        "allocation_authorized": False,
    }


def test_all_frontier_weights_sum_to_one():
    for candidate in _payload()["strategic_risk_frontier"].values():
        assert sum(candidate["weights"].values()) == pytest.approx(1.0)


@pytest.mark.parametrize("mutation", [
    lambda p: p["authority"].update(outcome_access_authorized=True),
    lambda p: p["authority"].update(active_overlay_approved=True),
    lambda p: p["authority"].update(trades_authorized=True),
    lambda p: p["research_question"].update(historical_best_may_be_automatically_selected=True),
    lambda p: p["risk_preference_policy"].update(capital_policy_above_current_ceiling_authorized=True),
    lambda p: p["strategic_risk_frontier"]["growth"].update(current_mandate_eligible_if_evidence_passes=True),
    lambda p: p["strategic_risk_frontier"]["balanced"]["weights"].update(global_public_equity=0.55),
    lambda p: p["common_ex_ante_risk_scaler"].update(leverage_permitted=True),
    lambda p: p["active_challengers"]["long_cash_trend_common_volatility_control"].update(shorting_permitted=True),
    lambda p: p["active_challengers"]["managed_futures"].update(capital_weight=0.05),
    lambda p: p["matched_risk_evaluation"].update(historical_pass_grants_capital_authority=True),
    lambda p: p["robust_optimizer_program"].update(optimizer_weights_authorized=True),
])
def test_mutated_bytes_fail_closed(mutation):
    payload = copy.deepcopy(_payload())
    mutation(payload)
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))
