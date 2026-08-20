from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_mfeh_execution_nav_deviation_plan as plan


def _payload():
    return copy.deepcopy(plan.load_execution_nav_deviation_plan())


def test_mfeh_execution_nav_plan_is_valid_and_non_admitting():
    payload = _payload()
    summary = plan.summarize_execution_nav_deviation_plan()

    assert plan.validate_execution_nav_deviation_plan(payload) == ()
    assert summary["status"] == plan.STATUS
    assert summary["execution_gate_status"] == "NOT_SCHEDULED_NO_OBSERVATIONS"
    assert summary["schedule_activation_required"] is True
    assert summary["current_schedule_contains_mfeh"] is False
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_mfeh_roster_draft_uses_identity_bound_ibis2_contract():
    payload = _payload()
    roster = payload["mfeh_roster_draft"]
    quote = payload["measurement_protocol"]["quote_depth_evidence"]

    assert roster["instrument_id"] == "managed-futures-imgp-mfeh"
    assert roster["isin"] == "LU3359622902"
    assert roster["con_id"] == 884715186
    assert roster["symbol"] == "MFEH"
    assert roster["exchange"] == "SMART"
    assert roster["primary_exchange"] == "IBIS2"
    assert roster["activation_state"] == "DRAFT_NOT_ACTIVE"
    assert quote["activation_requires_owner_authorization"] is True
    assert quote["no_backfill"] is True


def test_nav_probe_is_available_but_not_nav_deviation_evidence():
    payload = _payload()
    nav = payload["nav_source_probe"]

    assert nav["source_status"] == "BOUND_ISSUER_SNAPSHOT_CONTAINS_NAV_FIELD"
    assert nav["source_document_id"] == "mfeh_product_page_issuer_html"
    assert nav["nav_currency"] == "EUR"
    assert nav["nav_value"] > 0
    assert nav["paired_quote_depth_available"] is False
    assert nav["use_status"] == "HASH_BOUND_NAV_FACT_AVAILABLE_NOT_NAV_DEVIATION_GATE_EVIDENCE"


def test_activation_and_trading_authority_remain_closed():
    payload = _payload()

    assert payload["authority"]["live_schedule_activation"] is False
    assert payload["authority"]["live_market_data_collection"] is False
    assert payload["authority"]["orders"] is False
    assert payload["authority"]["trades"] is False
    assert payload["quality_controls"]["schedule_activation_not_granted"] is True
    assert payload["quality_controls"]["private_raw_observations_published"] is False
    assert "orders" in payload["guardrails"]["forbidden_requests"]
    assert "trades" in payload["guardrails"]["forbidden_requests"]


def test_widened_authority_or_schedule_activation_is_rejected():
    payload = _payload()
    payload["authority"]["live_schedule_activation"] = True
    payload["current_schedule_status"]["current_schedule_contains_mfeh"] = True
    payload["quality_controls"]["schedule_activation_not_granted"] = False
    payload["interpretation"]["capital_authority_present"] = True

    issues = plan.validate_execution_nav_deviation_plan(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "current_schedule_current_schedule_contains_mfeh_invalid" in issues
    assert "quality_control_schedule_activation_not_granted_should_be_true" in issues
    assert "interpretation_capital_authority_present_must_be_false" in issues
