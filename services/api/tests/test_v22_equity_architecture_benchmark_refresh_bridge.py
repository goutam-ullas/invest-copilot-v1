from __future__ import annotations

import copy

import pytest

from app.fund_policy import v22_equity_architecture_benchmark_refresh_bridge as bridge


pytestmark = pytest.mark.unit


def _payload():
    return copy.deepcopy(bridge.load_benchmark_refresh_bridge())


def test_benchmark_refresh_bridge_receipt_is_valid_and_blocking():
    payload = _payload()
    summary = bridge.summarize_benchmark_refresh_bridge()

    assert bridge.validate_benchmark_refresh_bridge(payload) == ()
    assert summary["status"] == bridge.STATUS
    assert summary["spyi_refresh_blocked"] is True
    assert summary["spyi_refresh_performed"] is False
    assert summary["existing_benchmark_valid_through"] == "2026-08-05"
    assert summary["private_market_data_mutated"] is False
    assert summary["capital_authority_present"] is False


def test_bridge_rejects_authority_widening_or_fake_refresh():
    payload = _payload()
    payload["authority"]["broker_market_data_fetch"] = True
    payload["decision"]["spyi_refresh_performed"] = True

    issues = bridge.validate_benchmark_refresh_bridge(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_external_authority_present" in issues
    assert "decision_spyi_refresh_performed_must_be_false" in issues


def test_bridge_rejects_silent_registry_rebind_claim():
    payload = _payload()
    payload["observed_state"]["accepted_registry_and_current_private_payload_match"] = True
    payload["observed_state"]["current_private_payload_contains_spyi_benchmark"] = True

    issues = bridge.validate_benchmark_refresh_bridge(payload)

    assert "observed_state_match_flag_must_be_false" in issues
    assert "observed_state_spyi_presence_must_be_false" in issues


def test_bridge_preserves_exact_spyi_identity():
    payload = _payload()
    payload["benchmark_instrument"]["con_id"] = 1

    issues = bridge.validate_benchmark_refresh_bridge(payload)

    assert "benchmark_instrument_changed" in issues
