from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_mfeh_controlled_translation_review as review


def _payload():
    return copy.deepcopy(review.load_controlled_translation_review())


def test_controlled_translation_review_is_valid_and_non_admitting():
    payload = _payload()
    summary = review.summarize_controlled_translation_review()

    assert review.validate_controlled_translation_review(payload) == ()
    assert summary["status"] == review.STATUS
    assert summary["document_gate_status_after_review"] == "CONTROLLED_TRANSLATION_REVIEW_REDUCES_DOCUMENT_BLOCKER_FOR_RESEARCH_ONLY"
    assert summary["legal_equivalence_claimed"] is False
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_translated_working_facts_capture_mfeh_core_kid_fields():
    payload = _payload()
    facts = payload["translated_working_facts"]

    assert facts["identity"]["isin"] == "LU3359622902"
    assert facts["identity"]["share_class_name"] == "iMGP DBi Managed Futures Fund R EUR HP UCITS ETF"
    assert facts["document_metadata"]["kid_language"] == "DE"
    assert facts["document_metadata"]["document_valid_at"] == "2026-04-29"
    assert facts["currency_and_hedge"]["kid_states_currency_risk_hedged_to_base_currency"] is True
    assert facts["risk"]["summary_risk_indicator_1_to_7"] == 4
    assert facts["risk"]["recommended_holding_years"] == 4
    assert facts["costs"]["ongoing_costs_percent"] == 0.75
    assert facts["costs"]["transaction_costs_percent"] == 0.08


def test_translation_review_excludes_performance_and_legal_equivalence():
    payload = _payload()
    facts = payload["translated_working_facts"]
    result = payload["translation_review_result"]

    assert facts["forbidden_extractions"]["performance_scenarios_extracted"] is False
    assert facts["forbidden_extractions"]["return_ranking_made"] is False
    assert result["legal_equivalence_claimed"] is False
    assert payload["policy"]["working_translation_is_not_legal_equivalence"] is True
    assert payload["quality_controls"]["performance_or_return_inputs_used"] is False


def test_widened_authority_or_selection_claim_is_rejected():
    payload = _payload()
    payload["authority"]["legal_document_equivalence_claim"] = True
    payload["translation_review_result"]["exact_product_selected"] = True
    payload["interpretation"]["candidate_admission_granted"] = True
    payload["quality_controls"]["legal_equivalence_claimed"] = True

    issues = review.validate_controlled_translation_review(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "translation_review_result_exact_product_selected_should_be_false" in issues
    assert "interpretation_candidate_admission_granted_must_be_false" in issues
    assert "quality_control_legal_equivalence_claimed_should_be_false" in issues
