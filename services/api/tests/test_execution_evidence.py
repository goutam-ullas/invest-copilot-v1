from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import pytest

from app.fund_policy.execution_evidence import (
    LEGACY_EXECUTION_IMPLEMENTATION_LINEAGES,
    build_execution_observation,
    ibkr_liquid_session_or_none,
    parse_ibkr_liquid_session,
    session_target,
    validate_private_observation,
    write_private_observation,
)


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _expected_lineage(payload):
    return {
        key: value
        for key, value in payload["lineage"].items()
        if key != "adapter_controls"
    }


def _build(**overrides):
    values = {
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "instrument": {
            "instrument_id": "managed-futures-imgp-r-eur",
            "isin": "LU2951555403",
            "exchange": "SMART",
            "primary_exchange": "SBF",
        },
        "venue_scope": "SMART",
        "sample_label": "session_50",
        "session_open": _dt("2026-08-06T09:00:00+02:00"),
        "session_close": _dt("2026-08-06T17:30:00+02:00"),
        "collected_at": _dt("2026-08-06T13:15:10+02:00"),
        "quote": {
            "exchange_at": "2026-08-06T11:15:09+00:00",
            "received_at": "2026-08-06T11:15:10+00:00",
            "bid": 9.99,
            "ask": 10.01,
            "bid_size": 100,
            "ask_size": 200,
        },
        "depth": [
            {
                "side": "bid", "position": 0, "price": 9.99, "size": 100,
                "received_at": "2026-08-06T11:15:10+00:00", "is_smart_depth": True,
            },
            {
                "side": "ask", "position": 0, "price": 10.01, "size": 200,
                "received_at": "2026-08-06T11:15:10+00:00", "is_smart_depth": True,
            },
        ],
        "depth_rows_requested": 1,
        "request_errors": [],
        "connection_events": [{"code": 2104, "message": "farm is OK"}],
        "lineage": {
            "registry_sha256": "c" * 64,
            "methodology_acceptance_reference": "docs/fund/methodology-acceptance.json",
            "methodology_acceptance_sha256": "a" * 64,
            "methodology_not_before_date": "2026-08-06",
            "managed_futures_acceptance_sha256": "d" * 64,
            "adapter_version": "1.0",
            "adapter_sha256": "e" * 64,
            "execution_evidence_builder_sha256": "b" * 64,
            "collector_sha256": "f" * 64,
            "gateway_attestation": {
                "owner_profile_id": "pilot_project_owner_personal_fund",
                "read_only_enabled": True,
            },
            "adapter_controls": {
                "request_counts": {
                    "contract_details": 1,
                    "tick_by_tick_bid_ask": 1,
                    "market_depth": 1,
                    "account_portfolio": 0,
                    "orders_executions": 0,
                },
                "handshake_managed_account_callbacks_discarded": 1,
                "global_ibkr_errors_observed": 0,
                "restricted_request_surface_observed": True,
                "account_order_methods_exposed_by_adapter": False,
                "orders_or_executions_requested": False,
                "unsolicited_account_or_order_callbacks_discarded": 0,
            },
        },
    }
    values.update(overrides)
    return build_execution_observation(**values)


def test_session_parser_and_targets_are_deterministic():
    opened, closed = parse_ibkr_liquid_session(
        "20260805:0900-20260805:1730;20260806:0900-20260806:1730",
        "Europe/Amsterdam",
        local_date="2026-08-06",
    )
    assert opened.isoformat() == "2026-08-06T09:00:00+02:00"
    assert closed.isoformat() == "2026-08-06T17:30:00+02:00"
    assert session_target(opened, closed, "session_25").isoformat() == "2026-08-06T11:07:30+02:00"
    assert session_target(opened, closed, "session_75").isoformat() == "2026-08-06T15:22:30+02:00"


def test_explicit_ibkr_closed_date_has_no_regular_session():
    assert ibkr_liquid_session_or_none(
        "20260815:0900-20260815:1730;20260816:CLOSED;20260817:0900-20260817:1730",
        "Europe/Amsterdam",
        local_date="2026-08-16",
    ) is None


def test_absent_or_ambiguous_session_still_fails_closed():
    with pytest.raises(ValueError, match="exactly one"):
        ibkr_liquid_session_or_none(
            "20260815:0900-20260815:1730",
            "Europe/Amsterdam",
            local_date="2026-08-16",
        )


def test_clean_observation_is_development_only_and_never_gate_eligible():
    result = _build()
    assert result["methodology_state"]["development_observation"] is True
    assert result["methodology_state"]["admission_gate_eligible"] is False
    assert result["methodology_state"]["depth_capacity_gate_eligible"] is False
    assert result["controls"]["capital_deployment_authorized"] is False
    assert result["simultaneous_quote"]["bid_ask_timestamp_skew_seconds"] == 0


def test_primary_observation_requires_primary_exchange_and_direct_depth():
    instrument = {
        "instrument_id": "managed-futures-imgp-r-eur",
        "isin": "LU2951555403",
        "exchange": "SBF",
        "primary_exchange": "SBF",
    }
    depth = [
        {**item, "is_smart_depth": False}
        for item in _build()["depth"]
    ]
    result = _build(instrument=instrument, venue_scope="PRIMARY", depth=depth)
    assert result["methodology_state"]["development_observation"] is True
    with pytest.raises(ValueError, match="venue scope"):
        _build(venue_scope="PRIMARY")


@pytest.mark.parametrize(
    ("overrides", "blocker"),
    (
        ({"collected_at": _dt("2026-08-06T18:00:00+02:00")}, "outside_regular_session"),
        ({"collected_at": _dt("2026-08-05T13:15:00+02:00")}, "before_accepted_methodology_development_window"),
        ({"collected_at": _dt("2026-08-06T13:30:00+02:00")}, "outside_preregistered_sampling_tolerance"),
        ({"quote": None}, "simultaneous_bid_ask_missing"),
        ({"depth": []}, "two_sided_depth_missing"),
        ({"request_errors": [{"code": 101, "message": "failed"}]}, "ibkr_request_errors_present"),
    ),
)
def test_observation_fails_closed(overrides, blocker):
    result = _build(**overrides)
    assert result["methodology_state"]["development_observation"] is False
    assert blocker in result["methodology_state"]["blockers"]


def test_future_exchange_timestamp_or_crossed_quote_is_not_development_evidence():
    quote = {
        "exchange_at": "2026-08-06T11:15:13+00:00",
        "received_at": "2026-08-06T11:15:10+00:00",
        "bid": 10.01,
        "ask": 10.00,
        "bid_size": 100,
        "ask_size": 200,
    }
    result = _build(quote=quote)
    assert "locked_or_crossed_quote" in result["methodology_state"]["blockers"]
    assert "quote_exchange_timestamp_after_receipt" in result["methodology_state"]["blockers"]


def test_unchanged_live_quote_state_is_eligible_when_current_book_matches():
    quote = {
        **_build()["simultaneous_quote"],
        "exchange_at": "2026-08-06T11:14:00+00:00",
        "received_at": "2026-08-06T11:15:10+00:00",
    }
    for derived in (
        "quote_age_seconds", "quote_age_semantics", "bid_ask_timestamp_skew_seconds",
        "spread_bps",
    ):
        quote.pop(derived, None)
    result = _build(quote=quote)
    assert result["methodology_state"]["development_observation"] is True
    assert result["simultaneous_quote"]["quote_age_seconds"] == 70
    assert result["simultaneous_quote"]["quote_age_semantics"] == (
        "last_bid_ask_state_change_to_local_receipt"
    )


def test_old_components_and_wrong_venue_flags_fail_closed():
    quote = {
        "exchange_at": "2020-08-06T11:15:09+00:00",
        "received_at": "2020-08-06T11:15:10+00:00",
        "bid": 9.99,
        "ask": 10.01,
        "bid_size": 100,
        "ask_size": 200,
    }
    depth = [{
        "side": side,
        "position": 0,
        "price": 9.99 if side == "bid" else 10.01,
        "size": 100,
        "received_at": "2020-08-06T11:15:10+00:00",
        "is_smart_depth": False,
    } for side in ("bid", "ask")]
    result = _build(quote=quote, depth=depth)
    assert "quote_outside_preregistered_sampling_tolerance" in result["methodology_state"]["blockers"]
    assert "depth_outside_preregistered_sampling_tolerance" in result["methodology_state"]["blockers"]
    assert "invalid_depth_row" in result["methodology_state"]["blockers"]


def test_duplicate_depth_and_fatal_adapter_events_fail_closed():
    row = _build()["depth"][0]
    ask = _build()["depth"][1]
    depth = [row, dict(row), ask, dict(ask)]
    lineage = dict(_build()["lineage"])
    lineage["adapter_controls"] = {
        **lineage["adapter_controls"],
        "unsolicited_account_or_order_callbacks_discarded": 1,
    }
    result = _build(
        depth=depth,
        depth_rows_requested=2,
        connection_events=[{"code": "connection_closed", "message": "closed"}],
        lineage=lineage,
    )
    assert "duplicate_depth_position" in result["methodology_state"]["blockers"]
    assert "depth_positions_not_exact_and_contiguous" in result["methodology_state"]["blockers"]
    assert "fatal_ibkr_connection_event_present" in result["methodology_state"]["blockers"]
    assert "adapter_read_only_audit_failed" in result["methodology_state"]["blockers"]


def test_numeric_string_depth_is_canonicalized_before_top_check():
    depth = [
        {**item, "price": "1.00" if item["side"] == "bid" else "2.00"}
        for item in _build()["depth"]
    ]
    result = _build(depth=depth)
    assert "quote_depth_top_of_book_mismatch" in result["methodology_state"]["blockers"]
    assert all(type(item["price"]) is float for item in result["depth"])


def test_naive_timestamps_and_closed_sessions_are_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        session_target(datetime(2026, 8, 6, 9), _dt("2026-08-06T17:30:00+02:00"), "session_50")
    with pytest.raises(ValueError, match="exactly one"):
        parse_ibkr_liquid_session("20260806:CLOSED", "UTC", local_date="2026-08-06")


def test_private_writer_rejects_unsafe_instrument_id(tmp_path):
    payload = _build()
    payload["instrument"]["instrument_id"] = "../../escape"
    with pytest.raises(ValueError, match="unsafe"):
        write_private_observation(tmp_path, payload)


def test_private_writer_creates_a_valid_hash_bound_sidecar(tmp_path):
    payload = _build()
    path, digest = write_private_observation(tmp_path, payload)
    assert path.with_suffix(".manifest.json").is_file()
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()
    validated = validate_private_observation(
        path,
        expected_owner_profile_id="pilot_project_owner_personal_fund",
        expected_lineage=_expected_lineage(payload),
    )
    assert validated["methodology_state"]["admission_gate_eligible"] is False


def test_private_validator_rejects_coordinated_sidecar_tampering(tmp_path):
    path, _digest = write_private_observation(tmp_path, _build())
    payload = json.loads(path.read_text())
    payload["simultaneous_quote"]["exchange_at"] = "2020-08-06T11:15:09+00:00"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    manifest_path = path.with_suffix(".manifest.json")
    manifest = json.loads(manifest_path.read_text())
    manifest["observation_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    with pytest.raises(ValueError, match="do not reproduce"):
        validate_private_observation(
            path,
            expected_owner_profile_id="pilot_project_owner_personal_fund",
            expected_lineage=_expected_lineage(_build()),
        )


def test_private_validator_rejects_self_declared_lineage(tmp_path):
    payload = _build()
    path, _digest = write_private_observation(tmp_path, payload)
    expected = _expected_lineage(payload)
    expected["methodology_not_before_date"] = "2026-08-07"
    with pytest.raises(ValueError, match="external lineage mismatch"):
        validate_private_observation(
            path,
            expected_owner_profile_id="pilot_project_owner_personal_fund",
            expected_lineage=expected,
        )


def test_private_validator_replays_exact_legacy_quote_age_semantics(tmp_path):
    quote = {
        **_build()["simultaneous_quote"],
        "exchange_at": "2026-08-06T11:14:00+00:00",
        "received_at": "2026-08-06T11:15:10+00:00",
    }
    for derived in (
        "quote_age_seconds", "quote_age_semantics", "bid_ask_timestamp_skew_seconds",
        "spread_bps",
    ):
        quote.pop(derived, None)
    legacy = LEGACY_EXECUTION_IMPLEMENTATION_LINEAGES[0]
    lineage = dict(_build()["lineage"])
    for key in (
        "execution_evidence_builder_sha256", "adapter_sha256", "collector_sha256",
    ):
        lineage[key] = legacy[key]
    payload = _build(quote=quote, lineage=lineage)
    payload["simultaneous_quote"].pop("quote_age_semantics")
    payload["methodology_state"]["blockers"] = ["quote_age_exceeds_methodology_limit"]
    payload["methodology_state"]["development_observation"] = False
    path, _digest = write_private_observation(tmp_path, payload)
    validated = validate_private_observation(
        path,
        expected_owner_profile_id="pilot_project_owner_personal_fund",
        expected_lineage=_expected_lineage(payload),
    )
    assert validated["methodology_state"]["blockers"] == [
        "quote_age_exceeds_methodology_limit"
    ]
