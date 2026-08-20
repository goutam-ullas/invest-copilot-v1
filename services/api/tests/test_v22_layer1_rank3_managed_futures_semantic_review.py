from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_managed_futures_semantic_review as semantic


def _payload():
    return copy.deepcopy(semantic.load_semantic_review())


def test_rank3_semantic_review_is_valid_and_non_admitting():
    payload = _payload()
    summary = semantic.summarize_semantic_review()

    assert semantic.validate_semantic_review(payload) == ()
    assert summary["status"] == semantic.STATUS
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False
    assert summary["risk_indicator"] == 4


def test_dbmfe_advances_only_with_unhedged_currency_caveat():
    payload = _payload()
    reviews = {item["subject_id"]: item for item in payload["subject_semantic_reviews"]}
    dbmfe = reviews["managed-futures-imgp-r-eur"]

    assert dbmfe["gate_status"] == "ADVANCE_TO_EXACT_SELECTION_RUBRIC_WITH_CURRENCY_UNHEDGED_CAVEAT"
    assert dbmfe["currency_and_hedge"]["issuer_currency_hedged_flag"] is False
    assert "not treated as EUR hedging" in dbmfe["currency_and_hedge"]["conclusion"]
    assert dbmfe["identity"]["share_class_name"] == "iMGP DBi Managed Futures Fund R EUR UCITS ETF"


def test_mfeh_preserves_english_kid_blocker_despite_hedged_indicator():
    payload = _payload()
    reviews = {item["subject_id"]: item for item in payload["subject_semantic_reviews"]}
    mfeh = reviews["managed-futures-imgp-mfeh"]

    assert mfeh["gate_status"] == "BLOCKED_PENDING_ENGLISH_KID_OR_OWNER_APPROVED_TRANSLATION_REVIEW"
    assert mfeh["currency_and_hedge"]["issuer_currency_hedged_flag"] is True
    assert "HP_PASSIVE_HEDGING" in mfeh["currency_and_hedge"]["share_class_hedge_indicator"]
    assert payload["quality_controls"]["mfeh_english_kid_blocker_preserved"] is True


def test_performance_tables_are_not_used_and_costs_are_due_diligence_only():
    payload = _payload()

    assert payload["extraction_controls"]["performance_tables_extracted"] is False
    assert payload["quality_controls"]["performance_tables_extracted"] is False
    for review in payload["subject_semantic_reviews"]:
        costs = review["cost_semantics"]
        assert costs["ongoing_costs_kid_percent"] == 0.75
        assert costs["transaction_costs_kid_percent"] == 0.08
        assert costs["ranking_use_status"] == "DUE_DILIGENCE_ONLY_NO_AFTER_TAX_RANKING"


def test_widened_authority_or_product_selection_is_rejected():
    payload = _payload()
    payload["authority"]["candidate_admission"] = True
    payload["interpretation"]["candidate_admission_granted"] = True

    issues = semantic.validate_semantic_review(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "interpretation_candidate_admission_granted_must_be_false" in issues
