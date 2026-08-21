from __future__ import annotations

import copy

from app.fund_policy import (
    v22_layer1_rank3_mfeh_schedule_activation_owner_authorization as auth,
)


def _payload():
    return copy.deepcopy(auth.load_schedule_activation_authorization())


def test_mfeh_schedule_activation_authorization_is_valid_and_non_admitting():
    payload = _payload()
    summary = auth.summarize_schedule_activation_authorization()

    assert auth.validate_schedule_activation_authorization(payload) == ()
    assert summary["status"] == auth.STATUS
    assert summary["owner_response"] == "YES_ACTIVATE_MFEH_READ_ONLY_SCHEDULE_COLLECTION_ALONGSIDE_DBMFE"
    assert summary["mfeh_added_to_read_only_schedule"] is True
    assert summary["live_collection_now_blocked"] is False
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_authorization_binds_mfeh_primary_ibis2_without_live_collection():
    payload = _payload()
    schedule = payload["schedule_config_state"]
    preflight = payload["registry_preflight_state"]

    assert schedule["schedule_config_contains_mfeh"] is True
    assert schedule["mfeh_enabled"] is True
    assert schedule["mfeh_venue_scope"] == "PRIMARY"
    assert schedule["mfeh_exchange"] == "IBIS2"
    assert schedule["mfeh_primary_exchange"] == "IBIS2"
    assert preflight["status"] == "PREFLIGHT_PASS"
    assert preflight["runtime_scheduler_validation_passed"] is True
    assert "market_data_rebind_authorization" in payload["input_references"]
    assert payload["quality_controls"]["ibkr_invoked"] is False


def test_registry_payload_rebind_is_preserved_as_preflight_pass():
    payload = _payload()
    preflight = payload["registry_preflight_state"]

    assert preflight["expected_private_payload_sha256"] == (
        preflight["stage2_summary_private_payload_sha256"]
    )
    assert preflight["current_private_payload_sha256"] == (
        preflight["expected_private_payload_sha256"]
    )
    assert payload["quality_controls"]["registry_preflight_passed"] is True
    assert payload["quality_controls"][
        "stage2_registry_rebound_to_versioned_recovery_payload"
    ] is True
    assert preflight["blocker"] == "none"


def test_widened_authority_or_removed_blocker_is_rejected():
    payload = _payload()
    payload["authority"]["orders"] = True
    payload["decision_effects"]["live_collection_now_blocked"] = True
    payload["interpretation"]["capital_authority_present"] = True

    issues = auth.validate_schedule_activation_authorization(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_selection_authority_present" in issues
    assert "decision_effect_live_collection_now_blocked_invalid" in issues
    assert "interpretation_capital_authority_present_must_be_false" in issues
