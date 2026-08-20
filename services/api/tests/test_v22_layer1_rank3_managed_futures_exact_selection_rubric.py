from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_managed_futures_exact_selection_rubric as rubric


def _payload():
    return copy.deepcopy(rubric.load_exact_selection_rubric())


def test_exact_selection_rubric_is_valid_and_non_admitting():
    payload = _payload()
    summary = rubric.summarize_exact_selection_rubric()

    assert rubric.validate_exact_selection_rubric(payload) == ()
    assert summary["status"] == rubric.STATUS
    assert summary["next_workstream_priority"] == "DBMFE_FIRST_NONRETURN_GATES"
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_rubric_uses_no_return_or_performance_inputs():
    payload = _payload()

    assert payload["rubric"]["performance_or_return_inputs_used"] is False
    assert payload["quality_controls"]["performance_or_return_inputs_used"] is False
    assert payload["authority"]["return_ranking"] is False
    assert payload["authority"]["historical_performance_claim"] is False


def test_dbmfe_is_prioritized_but_not_selected():
    payload = _payload()
    applications = {item["subject_id"]: item for item in payload["applications"]}
    dbmfe = applications["managed-futures-imgp-r-eur"]

    assert dbmfe["overall_status"] == "PRIORITIZE_NEXT_GATES_NOT_SELECTED"
    assert dbmfe["exact_product_selected"] is False
    assert dbmfe["hard_blocks"] == []
    assert "currency_hedge_fit" in dbmfe["defer_items"]
    assert payload["quality_controls"]["dbmfe_prioritized_but_not_selected"] is True


def test_mfeh_is_hard_blocked_by_document_gate():
    payload = _payload()
    applications = {item["subject_id"]: item for item in payload["applications"]}
    mfeh = applications["managed-futures-imgp-mfeh"]

    assert mfeh["overall_status"] == "HARD_BLOCKED_NOT_SELECTED"
    assert mfeh["exact_product_selected"] is False
    assert mfeh["hard_blocks"] == ["document_availability"]
    assert payload["quality_controls"]["mfeh_hard_document_block_preserved"] is True


def test_widened_authority_or_selection_is_rejected():
    payload = _payload()
    payload["authority"]["exact_product_selection"] = True
    payload["applications"][0]["exact_product_selected"] = True
    payload["interpretation"]["exact_product_selected"] = True

    issues = rubric.validate_exact_selection_rubric(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "application_0_exact_product_selected_forbidden" in issues
    assert "interpretation_exact_product_selected_must_be_false" in issues
