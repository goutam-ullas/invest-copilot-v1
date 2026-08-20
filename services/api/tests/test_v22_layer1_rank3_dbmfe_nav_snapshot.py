from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_dbmfe_nav_snapshot as nav


def _payload():
    return copy.deepcopy(nav.load_nav_snapshot())


def test_nav_snapshot_is_valid_and_non_admitting():
    payload = _payload()
    summary = nav.summarize_nav_snapshot()

    assert nav.validate_nav_snapshot(payload) == ()
    assert summary["status"] == nav.STATUS
    assert summary["nav_currency"] == "EUR"
    assert summary["nav_value"] > 0
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_source_retrieval_is_private_hash_bound():
    payload = _payload()
    source = payload["source_retrieval"]
    archive = source["private_archive"]

    assert source["url"] == nav.SOURCE_URL
    assert source["http_status"] == 200
    assert source["content_length_bytes"] == archive["bytes"]
    assert archive["mode"] == "0600"
    assert archive["path"].startswith(
        "services/api/.fund-account-truth/pilot_project_owner_personal_fund/nav-snapshots/"
    )
    assert payload["quality_controls"]["raw_html_published"] is False


def test_nav_fact_identity_and_boundary_are_preserved():
    payload = _payload()
    fact = payload["nav_fact"]

    assert fact["instrument_id"] == "managed-futures-imgp-r-eur"
    assert fact["isin"] == "LU2951555403"
    assert fact["fact_status"] == "PARSED_FROM_ISSUER_HTML"
    assert fact["nav_currency"] == "EUR"
    assert payload["quality_controls"]["nav_deviation_gate_completed"] is False
    assert payload["quality_controls"]["performance_or_return_inputs_used"] is False
    assert payload["policy"]["paired_quote_depth_required_for_nav_deviation_gate"] is True


def test_authority_widening_or_gate_completion_claim_is_rejected():
    payload = _payload()
    payload["authority"]["allocation"] = True
    payload["quality_controls"]["nav_deviation_gate_completed"] = True
    payload["interpretation"]["candidate_admission_granted"] = True

    issues = nav.validate_nav_snapshot(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "quality_control_nav_deviation_gate_completed_should_be_false" in issues
    assert "interpretation_candidate_admission_granted_must_be_false" in issues
