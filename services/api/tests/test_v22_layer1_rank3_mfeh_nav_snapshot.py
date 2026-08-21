from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_mfeh_nav_snapshot as nav_snapshot


def _payload():
    return copy.deepcopy(nav_snapshot.load_nav_snapshot())


def test_mfeh_nav_snapshot_is_valid_and_non_admitting():
    payload = _payload()
    summary = nav_snapshot.summarize_nav_snapshot()

    assert nav_snapshot.validate_nav_snapshot(payload) == ()
    assert summary["status"] == nav_snapshot.STATUS
    assert summary["nav_currency"] == "EUR"
    assert summary["nav_value"] > 0
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_nav_fact_is_bound_to_mfeh_issuer_archive():
    payload = _payload()
    source = payload["source_binding"]
    nav = payload["nav_fact"]

    assert source["document_id"] == "mfeh_product_page_issuer_html"
    assert source["url"] == nav_snapshot.SOURCE_URL
    assert source["private_archive"]["mode"] == "0600"
    assert nav["instrument_id"] == "managed-futures-imgp-mfeh"
    assert nav["isin"] == "LU3359622902"
    assert nav["source_label"] == "issuer_product_page_net_asset_value"
    assert nav["fact_status"] == "PARSED_FROM_BOUND_ISSUER_HTML"
    assert nav["nav_as_of_date"] == "2026-08-18"


def test_nav_snapshot_does_not_publish_raw_html_or_return_inputs():
    payload = _payload()

    assert payload["quality_controls"]["official_bound_source_verified"] is True
    assert payload["quality_controls"]["private_archive_hash_verified"] is True
    assert payload["quality_controls"]["raw_html_published"] is False
    assert payload["quality_controls"]["performance_or_return_inputs_used"] is False
    assert payload["quality_controls"]["nav_deviation_gate_completed"] is False
    assert payload["authority"]["return_ranking"] is False


def test_widened_authority_or_completed_nav_gate_is_rejected():
    payload = _payload()
    payload["authority"]["orders"] = True
    payload["quality_controls"]["nav_deviation_gate_completed"] = True
    payload["interpretation"]["capital_authority_present"] = True

    issues = nav_snapshot.validate_nav_snapshot(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "quality_control_nav_deviation_gate_completed_should_be_false" in issues
    assert "interpretation_capital_authority_present_must_be_false" in issues
