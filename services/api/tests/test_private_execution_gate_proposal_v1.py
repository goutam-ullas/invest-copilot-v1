from __future__ import annotations

import json

from app.fund_policy import private_execution_gate_proposal_v1 as gate


def test_gate_proposal_is_exact_and_current_private_authority_is_closed():
    assert gate.load_and_validate() == {"valid": True, "owner_acceptance_required": True, "private_access_now": False, "real_execution_now": False, "selection_now": False, "trades": False}


def test_proposed_authority_is_narrow_and_requires_both_future_gates():
    payload = json.loads(gate.PROPOSAL_PATH.read_text(encoding="ascii"))
    proposed = payload["proposed_private_authority_after_both_gates"]
    assert proposed["required_independent_review"].startswith("zero_P0_and_zero_P1")
    assert proposed["required_owner_acceptance"] == "exact_gate_proposal_SHA256_and_exact_review_SHA256"
    assert proposed["active_candidates"] == 0
    assert "five_static_plus_five_optimizer" in proposed["kernel_authority"]
    assert proposed["method_or_input_change_after_access"].startswith("forbidden")


def test_results_remain_private_and_unusable_before_post_execution_review():
    payload = json.loads(gate.PROPOSAL_PATH.read_text(encoding="ascii"))
    protocol = payload["execution_and_output_protocol"]
    assert protocol["public_manifest_excludes"] == "returns_metrics_weights_rankings_and_private_values"
    assert protocol["result_use_before_post_execution_independent_review"] == "prohibited"
    assert payload["post_execution_gate"]["candidate_comparison_claim_before_review"] is False
    assert payload["post_execution_gate"]["selection_Pareto_owner_options_or_policy_before_review"] is False
    assert all(value is False for value in payload["current_review_boundary"].values())
