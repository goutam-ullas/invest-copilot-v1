from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_owner_decision_receipt as receipt


def _payload():
    return copy.deepcopy(receipt.load_owner_decision_receipt())


def test_owner_decision_receipt_is_valid_and_non_admitting():
    payload = _payload()
    summary = receipt.summarize_owner_decision_receipt()

    assert receipt.validate_owner_decision_receipt(payload) == ()
    assert summary["status"] == receipt.STATUS
    assert summary["dbmfe_currency_policy_response"] == "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE"
    assert summary["mfeh_translation_gate_response"] == "APPROVE_TRANSLATION_REVIEW_GATE"
    assert summary["tax_specialist_action_response"] == "OWNER_ACKNOWLEDGES_TAX_SPECIALIST_ACTION_REQUIRED"
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_owner_decisions_open_research_gates_only():
    payload = _payload()

    assert payload["gate_effects"]["dbmfe_currency_gate_effect"] == "MAY_PASS_CURRENCY_FIT_IN_DOWNSTREAM_GATE_NO_SELECTION"
    assert payload["gate_effects"]["mfeh_translation_gate_effect"] == "MAY_BUILD_CONTROLLED_TRANSLATION_REVIEW_NO_LEGAL_EQUIVALENCE"
    assert payload["gate_effects"]["tax_gate_effect"] == "SPECIALIST_REQUEST_ACTION_ACKNOWLEDGED_TAX_GATE_STILL_BLOCKED"
    assert payload["policy"]["all_other_gates_remain_required"] is True
    assert payload["quality_controls"]["all_other_gates_preserved"] is True


def test_widened_authority_or_changed_owner_response_is_rejected():
    payload = _payload()
    payload["authority"]["allocation"] = True
    payload["owner_responses"]["dbmfe_currency_policy_response"] = "B_CONTINUE_READ_ONLY_GATES_NO_SELECTION"
    payload["interpretation"]["exact_product_selected"] = True

    issues = receipt.validate_owner_decision_receipt(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "dbmfe_currency_policy_response_invalid" in issues
    assert "interpretation_exact_product_selected_must_be_false" in issues
