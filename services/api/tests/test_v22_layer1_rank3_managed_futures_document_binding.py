from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_managed_futures_document_binding as binding


def _payload():
    return copy.deepcopy(binding.load_document_binding())


def test_rank3_document_binding_receipt_is_valid_and_non_admitting():
    payload = _payload()
    summary = binding.summarize_document_binding()

    assert binding.validate_document_binding(payload) == ()
    assert summary["status"] == binding.STATUS
    assert summary["bound_document_count"] >= 10
    assert summary["missing_current_http_error_count"] == 1
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_mfeh_english_kid_blocker_is_explicit_and_alternate_kid_is_bound():
    payload = _payload()
    documents = {item["document_id"]: item for item in payload["document_bindings"]}
    subject_summaries = {item["subject_id"]: item for item in payload["status_summary"]["subjects"]}

    assert documents["mfeh_kid_en_issuer_advertised_current_404"]["status"] == "MISSING_CURRENT_HTTP_404"
    assert documents["mfeh_kid_en_issuer_advertised_current_404"]["http_status"] == 404
    assert documents["mfeh_kid_en_issuer_advertised_current_404"]["sha256"] is None
    assert documents["mfeh_kid_en_issuer_advertised_current_404"]["private_archive"] is None
    assert documents["mfeh_kid_de_issuer_pdf"]["status"] == "BOUND"
    assert subject_summaries["managed-futures-imgp-mfeh"]["document_gate_status"] == (
        "BLOCKED_PENDING_ENGLISH_KID_OR_OWNER_APPROVED_TRANSLATION_REVIEW"
    )


def test_bound_documents_publish_hashes_not_raw_text_or_ibkr_rows():
    payload = _payload()

    assert payload["quality_controls"]["public_receipt_contains_raw_document_text"] is False
    assert payload["quality_controls"]["public_receipt_contains_raw_ibkr_rows"] is False
    assert payload["quality_controls"]["successful_raw_bytes_archived_private"] is True
    assert all(
        item["private_archive"]["mode"] == "0600"
        for item in payload["document_bindings"]
        if item["status"] == "BOUND"
    )
    assert all("raw_text" not in item for item in payload["document_bindings"])


def test_widened_authority_or_product_selection_is_rejected():
    payload = _payload()
    payload["authority"]["exact_product_selection"] = True
    payload["interpretation"]["exact_product_selected"] = True

    issues = binding.validate_document_binding(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "interpretation_exact_product_selected_must_be_false" in issues
