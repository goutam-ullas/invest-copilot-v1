from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_managed_futures_tax_evidence_request as tax


def _payload():
    return copy.deepcopy(tax.load_tax_evidence_request())


def test_tax_evidence_request_is_valid_and_non_admitting():
    payload = _payload()
    summary = tax.summarize_tax_evidence_request()

    assert tax.validate_tax_evidence_request(payload) == ()
    assert summary["status"] == tax.STATUS
    assert summary["specialist_confirmed"] is False
    assert summary["after_tax_candidate_ranking_authorized"] is False
    assert summary["vehicle_specific_tax_admission_authorized"] is False
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_subject_profiles_cover_dbmfe_and_mfeh_vehicle_facts():
    payload = _payload()
    subjects = {item["subject_id"]: item for item in payload["subject_tax_profiles"]}

    assert set(subjects) == {
        "managed-futures-imgp-r-eur",
        "managed-futures-imgp-mfeh",
    }
    assert subjects["managed-futures-imgp-r-eur"]["isin"] == "LU2951555403"
    assert subjects["managed-futures-imgp-r-eur"]["currency_hedge_status"] == "unhedged"
    assert subjects["managed-futures-imgp-mfeh"]["isin"] == "LU3359622902"
    assert subjects["managed-futures-imgp-mfeh"]["currency_hedge_status"] == "hedged"
    assert all(item["dividend_policy"] == "Accumulating" for item in subjects.values())
    assert all(item["fund_accounting_currency"] == "USD" for item in subjects.values())


def test_specialist_request_preserves_tax_boundary():
    payload = _payload()
    gate = payload["tax_gate_status"]
    request = payload["specialist_evidence_request"]

    assert "pre_tax_reporting" in gate["allowed_until_confirmation"]
    assert "after_tax_candidate_ranking" in gate["blocked_until_confirmation"]
    assert "vehicle_specific_tax_admission" in gate["blocked_until_confirmation"]
    assert any("Box 3" in item for item in request["cross_vehicle_questions"])
    assert any("look-through" in item for item in request["managed_futures_specific_questions"])
    assert payload["quality_controls"]["tax_advice_claimed"] is False
    assert payload["policy"]["model_may_not_infer_tax_law"] is True


def test_authority_widening_or_tax_advice_claim_is_rejected():
    payload = _payload()
    payload["authority"]["after_tax_candidate_ranking"] = True
    payload["tax_gate_status"]["specialist_confirmed"] = True
    payload["quality_controls"]["tax_advice_claimed"] = True
    payload["interpretation"]["tax_advice_claimed"] = True

    issues = tax.validate_tax_evidence_request(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "tax_gate_status_specialist_confirmed_must_be_false" in issues
    assert "quality_control_tax_advice_claimed_should_be_false" in issues
    assert "interpretation_tax_advice_claimed_must_be_false" in issues
