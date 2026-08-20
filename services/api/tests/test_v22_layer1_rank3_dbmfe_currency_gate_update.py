from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_dbmfe_currency_gate_update as gate


def _payload():
    return copy.deepcopy(gate.load_currency_gate_update())


def test_currency_gate_update_is_valid_and_non_admitting():
    payload = _payload()
    summary = gate.summarize_currency_gate_update()

    assert gate.validate_currency_gate_update(payload) == ()
    assert summary["status"] == gate.STATUS
    assert summary["gate_status"] == "PASS_FOR_FUTURE_CONSIDERATION_ONLY"
    assert summary["owner_response"] == "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE"
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_currency_gate_preserves_remaining_gate_stack():
    payload = _payload()

    assert payload["currency_gate_result"]["selection_blocking_after_update"] is False
    assert payload["currency_gate_result"]["capital_authority_created"] is False
    assert "vehicle_specific_dutch_tax_and_withholding_confirmation" in payload["remaining_gate_stack"]
    assert "prospective_execution_nav_deviation_evidence_sufficiency" in payload["remaining_gate_stack"]
    assert payload["quality_controls"]["all_other_gates_preserved"] is True


def test_widened_authority_or_changed_gate_status_is_rejected():
    payload = _payload()
    payload["authority"]["candidate_admission"] = True
    payload["currency_gate_result"]["gate_status"] = "PASS_SELECTED"
    payload["quality_controls"]["candidate_admission_or_allocation"] = True

    issues = gate.validate_currency_gate_update(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "currency_gate_result_gate_status_invalid" in issues
    assert "quality_control_candidate_admission_or_allocation_should_be_false" in issues
