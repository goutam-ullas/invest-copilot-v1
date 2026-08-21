from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_managed_futures_tax_deferral_owner_direction as direction


def _payload():
    return copy.deepcopy(direction.load_tax_deferral_owner_direction())


def test_tax_deferral_direction_is_valid_and_non_admitting():
    payload = _payload()
    summary = direction.summarize_tax_deferral_owner_direction()

    assert direction.validate_tax_deferral_owner_direction(payload) == ()
    assert summary["status"] == direction.STATUS
    assert summary["active_priority"] == "MANAGED_FUTURES_EXECUTION_EVIDENCE_TAX_REVIEW_DEFERRED"
    assert summary["tax_specialist_review_deferred"] is True
    assert summary["tax_gate_satisfied"] is False
    assert summary["exact_product_selected"] is False
    assert summary["capital_authority_present"] is False


def test_tax_review_is_deferred_not_waived_or_passed():
    payload = _payload()
    owner = payload["owner_direction"]
    boundary = payload["tax_boundary"]

    assert owner["owner_instruction"] == "DEFER_SPECIALIST_TAX_REVIEW_AND_CONTINUE_PRE_TAX_RESEARCH"
    assert owner["specialist_review_deferred"] is True
    assert owner["deferred_not_cancelled"] is True
    assert boundary["specialist_confirmed"] is False
    assert boundary["tax_gate_passed"] is False
    assert "pre_tax_research_reporting" in boundary["allowed_while_deferred"]
    assert "after_tax_candidate_ranking" in boundary["blocked_while_deferred"]
    assert "vehicle_specific_tax_admission" in boundary["blocked_while_deferred"]


def test_workstream_moves_to_execution_evidence_only():
    payload = _payload()
    workstream = payload["workstream_effect"]

    assert workstream["active_priority"] == "MANAGED_FUTURES_EXECUTION_EVIDENCE_TAX_REVIEW_DEFERRED"
    assert workstream["inactive_priority"] == "SPECIALIST_TAX_REVIEW_UNTIL_OWNER_REOPENS"
    assert any("execution/NAV-deviation evidence" in item for item in workstream["allowed_next_work"])
    assert {"after_tax_ranking", "exact_product_selection", "orders", "trades"} <= set(workstream["forbidden_next_work"])
    assert payload["quality_controls"]["execution_evidence_work_may_continue"] is True


def test_reopen_triggers_preserve_future_tax_review():
    payload = _payload()
    triggers = payload["tax_boundary"]["reopen_triggers"]

    assert any("after-tax ranking" in item for item in triggers)
    assert any("execution evidence clears" in item for item in triggers)
    assert any("actual spend or trade authority" in item for item in triggers)


def test_authority_widening_or_tax_pass_is_rejected():
    payload = _payload()
    payload["authority"]["tax_gate_pass"] = True
    payload["tax_boundary"]["tax_gate_passed"] = True
    payload["interpretation"]["tax_gate_satisfied"] = True
    payload["quality_controls"]["tax_gate_passed"] = True

    issues = direction.validate_tax_deferral_owner_direction(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "tax_boundary_tax_gate_passed_must_be_false" in issues
    assert "interpretation_tax_gate_satisfied_must_be_false" in issues
    assert "quality_control_tax_gate_passed_should_be_false" in issues
