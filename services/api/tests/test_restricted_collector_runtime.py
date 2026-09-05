from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from app.fund_policy.restricted_collector_runtime import classify_failure
from scripts.run_guarded_restricted_collector_v1 import TARGETS, build_runtime_environment


def _environment() -> dict[str, str]:
    return {
        "IBKR_ENABLED": "false",
        "IBKR_MARKET_DATA_READ_ONLY_ENABLED": "true",
        "IBKR_HOST": "127.0.0.1",
        "IBKR_PORT": "4001",
        "IBKR_MARKET_DATA_CLIENT_ID": "72",
        "IBKR_MARKET_DATA_READ_ONLY_ATTESTATION": json.dumps({
            "platform": "IB_GATEWAY",
            "mode": "live",
            "owner_profile_id": "pilot_project_owner_personal_fund",
            "host": "127.0.0.1",
            "port": 4001,
            "client_id": 72,
            "read_only_enabled": True,
            "attested_at": "2026-08-14T00:00:00+00:00",
            "evidence_reference": "owner-attestation.json",
            "evidence_sha256": "a" * 64,
        }),
    }


def test_guard_refreshes_only_timestamp_for_exact_runtime():
    source = _environment()
    before = json.loads(source["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"])
    confirmed_at = datetime(2026, 9, 5, 12, tzinfo=timezone.utc)
    runtime = build_runtime_environment(source, confirmed_at=confirmed_at)
    after = json.loads(runtime["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"])
    assert after["attested_at"] == confirmed_at.isoformat()
    assert {key: value for key, value in after.items() if key != "attested_at"} == {
        key: value for key, value in before.items() if key != "attested_at"
    }


@pytest.mark.parametrize(
    ("key", "value"),
    (
        ("IBKR_ENABLED", "true"),
        ("IBKR_MARKET_DATA_READ_ONLY_ENABLED", "false"),
        ("IBKR_HOST", "localhost"),
        ("IBKR_PORT", "7497"),
        ("IBKR_MARKET_DATA_CLIENT_ID", "73"),
    ),
)
def test_guard_rejects_runtime_drift(key, value):
    environment = _environment()
    environment[key] = value
    with pytest.raises(RuntimeError):
        build_runtime_environment(environment)


@pytest.mark.parametrize(
    "field", ("platform", "mode", "owner_profile_id", "host", "port", "client_id", "read_only_enabled"),
)
def test_guard_rejects_attestation_drift(field):
    environment = _environment()
    attestation = json.loads(environment["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"])
    attestation[field] = "wrong"
    environment["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"] = json.dumps(attestation)
    with pytest.raises(RuntimeError):
        build_runtime_environment(environment)


def test_target_allowlist_is_exact():
    assert set(TARGETS) == {"qv_us_pair", "bnp_liquidity"}


@pytest.mark.parametrize(
    ("message", "expected"),
    (
        ("attestation is older than 24 hours", "READ_ONLY_ATTESTATION_INVALID"),
        ("contract did not qualify uniquely", "CONTRACT_QUALIFICATION_FAILED"),
        ("qualified contract identity differs", "CONTRACT_IDENTITY_MISMATCH"),
        ("restricted adapter audit failed", "RESTRICTED_ADAPTER_AUDIT_FAILED"),
        ("connection refused", "GATEWAY_UNAVAILABLE"),
        ("unexpected", "INTERNAL_ERROR"),
    ),
)
def test_failure_classification_is_stable_and_non_sensitive(message, expected):
    assert classify_failure(RuntimeError(message)) == expected
