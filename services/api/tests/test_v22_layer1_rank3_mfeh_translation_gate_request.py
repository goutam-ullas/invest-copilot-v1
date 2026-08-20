from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_mfeh_translation_gate_request as gate


def _payload():
    return copy.deepcopy(gate.load_translation_gate_request())


def test_translation_gate_request_is_valid_and_non_admitting():
    payload = _payload()
    summary = gate.summarize_translation_gate_request()

    assert gate.validate_translation_gate_request(payload) == ()
    assert summary["status"] == gate.STATUS
    assert summary["english_kid_http_status"] == 404
    assert summary["decision_status"] == "OWNER_DECISION_REQUIRED_NOT_RECORDED"
    assert summary["mfeh_document_gate_passed"] is False
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_english_kid_recheck_preserves_current_404_blocker():
    payload = _payload()
    recheck = payload["english_kid_recheck"]

    assert recheck["http_status"] == 404
    assert recheck["content_length_bytes"] == 0
    assert recheck["sha256"] is None
    assert "LU3359622902" in recheck["url"]
    assert payload["quality_controls"]["english_kid_rechecked"] is True
    assert payload["quality_controls"]["english_kid_still_missing"] is True


def test_translation_gate_requires_owner_decision_and_defaults_to_hard_block():
    payload = _payload()
    request = payload["translation_gate_request"]

    assert request["decision_status"] == "OWNER_DECISION_REQUIRED_NOT_RECORDED"
    assert request["allowed_owner_responses"] == [
        "APPROVE_TRANSLATION_REVIEW_GATE",
        "REJECT_TRANSLATION_REVIEW_GATE",
    ]
    assert request["default_until_owner_decision"] == "MFEH_REMAINS_HARD_BLOCKED"
    assert payload["quality_controls"]["german_kid_bound_as_source"] is True
    assert payload["quality_controls"]["owner_translation_gate_approved"] is False
    assert payload["interpretation"]["mfeh_document_gate_passed"] is False


def test_translation_workflow_keeps_translation_non_legal_and_non_selection():
    payload = _payload()
    request = payload["translation_gate_request"]

    assert any("legal source" in item for item in request["proposed_translation_workflow"])
    assert any("machine translation" in item for item in request["forbidden_uses"])
    assert any("Do not select MFEH" in item for item in request["forbidden_uses"])
    assert payload["policy"]["machine_translation_is_supporting_review_not_legal_equivalence"] is True
    assert payload["policy"]["mfeh_remains_hard_blocked_until_gate_approved_and_reviewed"] is True


def test_widened_authority_or_gate_pass_is_rejected():
    payload = _payload()
    payload["authority"]["exact_product_selection"] = True
    payload["quality_controls"]["owner_translation_gate_approved"] = True
    payload["quality_controls"]["mfeh_document_gate_passed"] = True
    payload["interpretation"]["mfeh_document_gate_passed"] = True

    issues = gate.validate_translation_gate_request(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "quality_control_owner_translation_gate_approved_should_be_false" in issues
    assert "quality_control_mfeh_document_gate_passed_should_be_false" in issues
    assert "interpretation_mfeh_document_gate_passed_must_be_false" in issues
