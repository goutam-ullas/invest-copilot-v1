from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_mfeh_identity_reconciliation as identity


def _payload():
    return copy.deepcopy(identity.load_identity_reconciliation())


def test_mfeh_identity_reconciliation_is_valid_and_non_admitting():
    payload = _payload()
    summary = identity.summarize_identity_reconciliation()

    assert identity.validate_identity_reconciliation(payload) == ()
    assert summary["status"] == identity.STATUS
    assert summary["core_identity_matched"] is True
    assert summary["venue_alias_caveat_present"] is True
    assert summary["translation_legal_equivalence_claimed"] is False
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_core_identity_fields_match_across_sources():
    payload = _payload()
    fields = payload["source_identity_fields"]

    assert fields["issuer"]["isin"] == "LU3359622902"
    assert fields["xetra_new_etfs"]["isin"] == "LU3359622902"
    assert fields["deutsche_boerse"]["isin"] == "LU3359622902"
    assert fields["ibkr_lineage"]["isin"] == "LU3359622902"
    assert fields["registry"]["isin"] == "LU3359622902"
    assert fields["xetra_new_etfs"]["symbol"] == "MFEH"
    assert fields["deutsche_boerse"]["symbol"] == "MFEH"
    assert fields["registry"]["con_id"] == 884715186
    assert fields["issuer"]["wkn_code"] == "A42B34"
    assert fields["deutsche_boerse"]["wkn"] == "A42B34"


def test_translation_venue_and_broker_caveats_are_preserved():
    payload = _payload()
    checks = {item["check_id"]: item for item in payload["reconciliation_checks"]}

    assert checks["hedge_class"]["status"] == "PASS_WITH_CAVEAT"
    assert checks["venue_alias"]["status"] == "PASS_WITH_CAVEAT"
    assert checks["broker_security_type"]["status"] == "PASS_WITH_CAVEAT"
    assert payload["identity_gate_result"]["broker_security_type_caveat_present"] is True
    assert payload["identity_gate_result"]["venue_alias_caveat_present"] is True
    assert payload["identity_gate_result"]["translation_legal_equivalence_claimed"] is False


def test_no_return_inputs_legal_equivalence_or_private_payload_publication():
    payload = _payload()

    assert payload["quality_controls"]["performance_or_return_inputs_used"] is False
    assert payload["quality_controls"]["legal_document_equivalence_claimed"] is False
    assert payload["quality_controls"]["raw_private_ibkr_payload_published"] is False
    assert payload["authority"]["return_ranking"] is False
    assert payload["authority"]["historical_performance_claim"] is False


def test_widened_authority_or_selection_is_rejected():
    payload = _payload()
    payload["authority"]["exact_product_selection"] = True
    payload["identity_gate_result"]["exact_product_selected"] = True
    payload["interpretation"]["exact_product_selected"] = True

    issues = identity.validate_identity_reconciliation(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "identity_gate_exact_product_selected_forbidden" in issues
    assert "interpretation_exact_product_selected_must_be_false" in issues
