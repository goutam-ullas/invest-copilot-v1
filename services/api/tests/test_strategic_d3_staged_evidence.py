from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.fund_policy.execution_evidence_schedule import RetainedObservation
from app.fund_policy import strategic_d3_staged_evidence as staged


def _record(day: str, label: str, *, status: str = "eligible") -> RetainedObservation:
    return RetainedObservation(
        path=Path(f"{day}-{label}.json"),
        status=status,
        slot_id="instrument|PRIMARY",
        session_date=day,
        sample_label=label,
        observation_sha256="a" * 64 if status == "eligible" else None,
        reasons=() if status == "eligible" else ("synthetic",),
        payload={} if status == "eligible" else None,
    )


def _session(day: str):
    return [_record(day, label) for label in ("session_25", "session_50", "session_75")]


def test_provisional_cohort_freezes_at_earliest_five_session_seven_day_date():
    records = [
        *_session("2026-08-17"),
        *_session("2026-08-18"),
        *_session("2026-08-19"),
        *_session("2026-08-20"),
        *_session("2026-08-21"),
        *_session("2026-08-24"),
        *_session("2026-08-25"),
    ]
    result = staged._slot_cohort(records, "instrument|PRIMARY", "provisional")
    assert result["sufficiency_date"] == "2026-08-24"
    assert result["frozen_cohort_dates"] == [
        "2026-08-17", "2026-08-18", "2026-08-19", "2026-08-20", "2026-08-21", "2026-08-24",
    ]


def test_incomplete_and_invalid_sessions_never_count():
    records = [*_session("2026-08-17"), *_session("2026-08-18")]
    records += [_record("2026-08-19", "session_25"), _record("2026-08-19", "session_50")]
    records += [_record("2026-08-20", "session_75", status="invalid")]
    result = staged._slot_cohort(records, "instrument|PRIMARY", "provisional")
    assert result["complete_sessions"] == 2
    assert result["invalid_observations"] == 1
    assert result["miss_reason_counts"] == {"synthetic": 1}
    assert result["sufficiency_satisfied"] is False


def test_quote_age_is_diagnostic_and_does_not_change_eligibility():
    records = [
        replace(_record("2026-08-17", "session_25"), payload={
            "simultaneous_quote": {"quote_age_seconds": 10.0},
        }),
        replace(_record("2026-08-17", "session_50"), payload={
            "simultaneous_quote": {"quote_age_seconds": 700.0},
        }),
    ]
    result = staged._slot_cohort(records, "instrument|PRIMARY", "provisional")
    assert result["eligible_observations"] == 2
    assert result["quote_age_diagnostic"] == {
        "semantics": "LAST_STATE_CHANGE_AGE_NOT_TRANSPORT_OR_BOOK_FRESHNESS",
        "eligibility_effect": "NONE_DIAGNOSTIC_ONLY",
        "review_threshold_seconds": 300.0,
        "observations_with_age": 2,
        "observations_over_review_threshold": 1,
        "median_seconds": 355.0,
        "maximum_seconds": 700.0,
    }


def test_full_gate_requires_twenty_sessions_and_thirty_days():
    records = []
    for day in range(1, 21):
        records.extend(_session(f"2026-08-{day:02d}"))
    result = staged._slot_cohort(records, "instrument|PRIMARY", "full")
    assert result["complete_sessions"] == 20
    assert result["sufficiency_satisfied"] is False

    records.extend(_session("2026-08-30"))
    result = staged._slot_cohort(records, "instrument|PRIMARY", "full")
    assert result["sufficiency_date"] == "2026-08-30"
    assert len(result["frozen_cohort_dates"]) == 21


def test_unknown_stage_fails_closed():
    with pytest.raises(KeyError):
        staged._slot_cohort([], "instrument|PRIMARY", "unknown")


def _eligible_payload() -> dict:
    depth = []
    for position in range(5):
        depth.extend((
            {"side": "bid", "position": position, "price": 99.9 - position * 0.1, "size": 100},
            {"side": "ask", "position": position, "price": 100.1 + position * 0.1, "size": 100},
        ))
    return {
        "artifact": "stage2_ibkr_prospective_execution_observation",
        "venue_scope": "PRIMARY",
        "methodology_state": {"development_observation": True, "blockers": []},
        "depth_collection": {
            "rows_requested_per_side": 5,
            "rows_observed": {"bid": 5, "ask": 5},
            "observed_component_span_seconds": 0.5,
        },
        "simultaneous_quote": {"bid": 99.9, "ask": 100.1, "quote_age_seconds": 0.5},
        "depth": depth,
        "request_errors": [],
        "controls": {
            "candidate_admission_granted": False,
            "allocation_approved": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }


def test_package_binds_frozen_cohort_and_reports_costs_without_authority(monkeypatch):
    entry = SimpleNamespace(
        enabled=True,
        slot_id="instrument|PRIMARY",
        instrument_id="instrument",
        symbol="TEST",
        venue_scope="PRIMARY",
        exchange="TESTEX",
    )
    config = SimpleNamespace(
        owner_profile_id="pilot_project_owner_personal_fund",
        roster=(entry,),
        registry={"instruments": [{"instrument_id": "instrument", "sleeve": "global_equity"}]},
    )
    records = []
    for day in ("2026-08-17", "2026-08-18", "2026-08-19", "2026-08-20", "2026-08-21", "2026-08-24"):
        for label in ("session_25", "session_50", "session_75"):
            records.append(replace(_record(day, label), payload=_eligible_payload()))
    monkeypatch.setattr(staged, "retained_observations", lambda _config: records)
    transition = {
        "artifact": "strategic_d3_execution_capacity_contract",
        "owner_profile_id": config.owner_profile_id,
        "signed_deployable_capital_eur": 100_000,
        "maximum_research_weights": {"global_equity": 1.0},
        "capacity_fractions": [0.25, 0.5, 1.0],
        "additive_notionals_eur": {},
        "controls": {
            "research_only": True,
            "instrument_admission_granted": False,
            "allocation_authorized": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
        "execution_scenarios": {
            "primary_book_direct_fixed": {
                "capacity_cost_eligible": True,
                "book_venue_scope": "PRIMARY",
                "order_route": "DIRECT_PRIMARY",
                "pricing_plan": "FIXED",
                "rate_bps": 10.0,
                "minimum_eur": 4.0,
                "maximum_eur": None,
            }
        },
    }
    transition_bytes = (json.dumps(transition, sort_keys=True, separators=(",", ":")) + "\n").encode()
    monkeypatch.setattr(staged, "TRANSITION_CONTRACT_SHA256", staged.hashlib.sha256(transition_bytes).hexdigest())
    result = staged.build_staged_package(config, transition_bytes, stage="provisional")
    assert result["all_enabled_slots_satisfied"] is True
    assert result["authority"] == staged.AUTHORITY
    assert len(result["slots"][0]["observation_bindings"]) == 18
    assert len(result["slots"][0]["target_diagnostics"]) == 6
    assert result["slots"][0]["target_diagnostics"][0]["commission_eur"] == 25.0
    assert result["slots"][0]["target_diagnostics"][-1]["unfilled_notional_at_mid_eur"]["maximum"] > 0


def test_package_rejects_transition_bytes_outside_frozen_contract(monkeypatch):
    monkeypatch.setattr(staged, "staged_status", lambda *_args, **_kwargs: {"all_enabled_slots_satisfied": True})
    with pytest.raises(ValueError, match="hash differs"):
        staged.build_staged_package(SimpleNamespace(), b"{}\n", stage="provisional")
