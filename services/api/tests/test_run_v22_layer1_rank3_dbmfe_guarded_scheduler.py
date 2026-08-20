from __future__ import annotations

import json

import pytest

from scripts.run_v22_layer1_rank3_dbmfe_guarded_scheduler import (
    _receipt,
    build_runtime_environment,
)


def _environment() -> dict[str, str]:
    return {
        "IBKR_ENABLED": "false",
        "IBKR_MARKET_DATA_READ_ONLY_ENABLED": "true",
        "IBKR_MARKET_DATA_READ_ONLY_ATTESTATION": json.dumps({
            "platform": "IB_GATEWAY",
            "mode": "live",
            "host": "127.0.0.1",
            "port": 4001,
            "read_only_enabled": True,
            "attested_at": "2026-08-20T00:00:00+00:00",
            "evidence_reference": "owner-attestation.json",
            "evidence_sha256": "a" * 64,
        }),
    }


def test_runtime_confirmation_refreshes_only_timestamp():
    source = _environment()
    before = json.loads(source["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"])
    after_env = build_runtime_environment(source)
    after = json.loads(after_env["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"])

    assert after["attested_at"] != before["attested_at"]
    assert {key: value for key, value in after.items() if key != "attested_at"} == {
        key: value for key, value in before.items() if key != "attested_at"
    }


@pytest.mark.parametrize(
    ("key", "value"),
    (("IBKR_ENABLED", "true"), ("IBKR_MARKET_DATA_READ_ONLY_ENABLED", "false")),
)
def test_runtime_confirmation_rejects_unsafe_feature_flags(key, value):
    environment = _environment()
    environment[key] = value
    with pytest.raises(RuntimeError):
        build_runtime_environment(environment)


@pytest.mark.parametrize("field", ("platform", "mode", "host", "port", "read_only_enabled"))
def test_runtime_confirmation_rejects_wrong_gateway_identity(field):
    environment = _environment()
    attestation = json.loads(environment["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"])
    attestation[field] = "wrong"
    environment["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"] = json.dumps(attestation)
    with pytest.raises(RuntimeError):
        build_runtime_environment(environment)


def test_receipt_summarizes_without_authority():
    runtime = build_runtime_environment(_environment())
    summary = {
        "dry_run": False,
        "ibkr_invoked": True,
        "gate_status": {
            "eligible_observations": 0,
            "invalid_observations": 3,
            "all_enabled_slots_provisional_research_sufficiency_satisfied": False,
            "all_enabled_slots_gate_satisfied": False,
        },
        "results": [
            {
                "sample_label": "session_25",
                "status": "missed",
                "window_open": "2026-08-20T11:05:00+02:00",
                "window_close": "2026-08-20T11:15:00+02:00",
            },
            {
                "sample_label": "session_75",
                "status": "pending",
                "window_open": "2026-08-20T15:25:00+02:00",
                "window_close": "2026-08-20T15:35:00+02:00",
            },
        ],
    }

    receipt = _receipt(runtime, summary)

    assert receipt["run_result"]["status"] == "completed_no_due_slots"
    assert receipt["run_result"]["missed_actions"] == 1
    assert receipt["run_result"]["pending_actions"] == 1
    assert receipt["controls"]["orders_authorized"] is False
    assert receipt["controls"]["trades_authorized"] is False
    assert receipt["controls"]["product_selected"] is False
