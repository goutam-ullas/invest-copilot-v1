from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.fund_policy.execution_evidence import (
    build_execution_observation,
    write_private_observation,
)
from app.fund_policy.execution_evidence_schedule import (
    MAX_TARGET_DEVIATION_SECONDS,
    MINIMUM_CALENDAR_DAYS,
    MINIMUM_REGULAR_SESSIONS,
    SessionMetadata,
    _authorized_timing_substitution,
    _expected_lineage,
    _candidate_expected_lineages,
    _sample_slot_lock,
    execute_scheduled_actions,
    execution_evidence_gate_status,
    load_execution_evidence_schedule,
    plan_scheduled_actions,
    schedule_summary,
    validate_retained_observation,
)


OWNER = "pilot_project_owner_personal_fund"
SLOT = "managed-futures-imgp-r-eur|PRIMARY"
MFEH_SLOT = "managed-futures-imgp-mfeh|PRIMARY"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _config_path() -> Path:
    return _repo_root() / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund.json"


def _registry_private_payload_blocker() -> str | None:
    repo = _repo_root()
    schedule = json.loads(_config_path().read_text())
    registry_ref = schedule["accepted_registry"]["reference"]
    registry = json.loads((repo / registry_ref).read_text())
    private_ref = next(
        item for item in registry["evidence"]
        if item["role"] == "contract_discovery_private_payload"
    )
    summary_ref = next(
        item for item in registry["evidence"]
        if item["role"] == "contract_discovery_summary"
    )
    private_path = repo / private_ref["reference"]
    expected_hash = private_ref["sha256"]
    if not private_path.is_file():
        return f"hash-bound private registry payload missing: {private_ref['reference']}"
    current_hash = hashlib.sha256(private_path.read_bytes()).hexdigest()
    if current_hash != expected_hash:
        return (
            "hash-bound private registry payload mismatch: "
            f"expected {expected_hash}, found {current_hash}"
        )
    summary = json.loads((repo / summary_ref["reference"]).read_text())
    if summary.get("private_payload_sha256") != expected_hash:
        return "contract-discovery summary no longer binds the expected private payload"
    return None


def _load_config(root: Path | None = None):
    if blocker := _registry_private_payload_blocker():
        pytest.skip(blocker)
    repo = _repo_root()
    config = load_execution_evidence_schedule(
        _config_path(), owner_profile_id=OWNER, repo_root=repo,
    )
    if root is not None:
        config = type(config)(**{**config.__dict__, "private_observation_root": root})
    return config


def _sessions(day: str = "2026-08-06") -> dict[str, SessionMetadata]:
    compact = day.replace("-", "")
    return {
        SLOT: SessionMetadata("Europe/Amsterdam", f"{compact}:0900-{compact}:1740"),
        MFEH_SLOT: SessionMetadata("Europe/Amsterdam", f"{compact}:0900-{compact}:1740"),
    }


def _entry(config, slot_id: str = SLOT):
    return next(item for item in config.roster if item.slot_id == slot_id)


def _action(actions, slot_id: str = SLOT, label: str = "session_75"):
    return next(
        item for item in actions
        if item.entry.slot_id == slot_id and item.sample_label == label
    )


def _dbmfe_action(actions, label: str = "session_75"):
    return _action(actions, SLOT, label)


def _result(
    results,
    instrument_id: str = "managed-futures-imgp-r-eur",
    label: str = "session_75",
):
    return next(
        item for item in results
        if item["instrument_id"] == instrument_id
        and item["venue_scope"] == "PRIMARY"
        and item["sample_label"] == label
    )


def _dbmfe_result(results, label: str = "session_75"):
    return _result(results, "managed-futures-imgp-r-eur", label)


def _mfeh_result(results, label: str = "session_75"):
    return _result(results, "managed-futures-imgp-mfeh", label)


def _slot(gate, slot_id: str = SLOT):
    return next(item for item in gate["slots"] if item["slot_id"] == slot_id)


def _load_runner_module():
    path = _repo_root() / "services/api/scripts/run_scheduled_ibkr_execution_evidence.py"
    spec = importlib.util.spec_from_file_location("scheduled_execution_evidence_runner", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _gateway(config) -> dict:
    owner = config.registry_lineage["gateway_attestation"]
    evidence = next(
        item for item in config.registry_lineage["evidence"]
        if item["role"] == "gateway_owner_attestation"
    )
    return {
        "owner_profile_id": OWNER,
        "host": owner["host"],
        "port": owner["port"],
        "client_id": owner["approved_client_ids"][0],
        "platform": owner["platform"],
        "mode": owner["mode"],
        "read_only_enabled": True,
        "attested_at": owner["attested_at"],
        "evidence_reference": evidence["reference"],
        "evidence_sha256": evidence["sha256"],
    }


def test_candidate_lineages_are_exact_observed_generations_only():
    config = _load_config()
    entry = _entry(config)
    candidates = _candidate_expected_lineages(config, _gateway(config), entry)
    implementation_tuples = {
        (
            item["execution_evidence_builder_sha256"],
            item["adapter_sha256"],
            item["collector_sha256"],
        )
        for item in candidates
    }
    assert len(implementation_tuples) == 4
    mixed = next(iter(implementation_tuples))[:2] + ("0" * 64,)
    assert mixed not in implementation_tuples


def _payload(
    config,
    *,
    day: str = "2026-08-06",
    label: str = "session_75",
    slot_id: str = SLOT,
    blocked: bool = False,
) -> dict:
    action = _action(
        plan_scheduled_actions(
            config,
            sessions=_sessions(day),
            now=datetime.fromisoformat(f"{day}T15:30:00+02:00"),
        ),
        slot_id,
        label,
    )
    entry = action.entry
    accepted = next(
        item for item in config.registry["instruments"]
        if item["instrument_id"] == entry.instrument_id
    )
    target = action.target_at
    received = target.isoformat()
    exchange = (target - timedelta(seconds=1)).isoformat()
    depth = []
    for position in range(entry.depth_rows):
        depth.extend(({
            "side": "bid", "position": position,
            "price": 99.9 - position * 0.1, "size": 100 + position,
            "market_maker": None, "is_smart_depth": False,
            "received_at": received,
        }, {
            "side": "ask", "position": position,
            "price": 100.1 + position * 0.1, "size": 100 + position,
            "market_maker": None, "is_smart_depth": False,
            "received_at": received,
        }))
    lineage = {
        **_expected_lineage(config, _gateway(config), entry),
        "adapter_controls": {
            "request_counts": {
                "contract_details": 1, "tick_by_tick_bid_ask": 1,
                "market_depth": 1, "account_portfolio": 0,
                "orders_executions": 0,
            },
            "handshake_managed_account_callbacks_discarded": 1,
            "unsolicited_account_or_order_callbacks_discarded": 0,
            "global_ibkr_errors_observed": 0,
            "restricted_request_surface_observed": True,
            "account_order_methods_exposed_by_adapter": False,
            "orders_or_executions_requested": False,
        },
    }
    return build_execution_observation(
        owner_profile_id=OWNER,
        instrument={
            "instrument_id": entry.instrument_id,
            "sleeve": accepted["sleeve"],
            "isin": entry.isin,
            "con_id": entry.con_id,
            "symbol": entry.symbol,
            "exchange": entry.exchange,
            "primary_exchange": entry.primary_exchange,
            "currency": accepted["currency"],
        },
        venue_scope=entry.venue_scope, sample_label=label,
        session_open=action.session_open, session_close=action.session_close,
        collected_at=target,
        quote=None if blocked else {
            "exchange_at": exchange, "received_at": received,
            "bid": 99.9, "ask": 100.1, "bid_size": 100, "ask_size": 100,
        },
        depth=depth, depth_rows_requested=entry.depth_rows,
        request_errors=[], connection_events=[{"code": 2104, "message": "farm OK"}],
        lineage=lineage,
    )


def _write(config, **kwargs):
    return write_private_observation(config.private_observation_root, _payload(config, **kwargs))


def _collector_result(config, action, *, mutate=None):
    path, digest = _write(
        config,
        day=action.session_date,
        label=action.sample_label,
        slot_id=action.entry.slot_id,
    )
    payload = json.loads(path.read_text())
    result = {
        "ok": True,
        "instrument_id": action.entry.instrument_id,
        "venue_scope": action.entry.venue_scope,
        "sample_label": action.sample_label,
        "private_output": True,
        "observation_sha256": digest,
        "methodology_development_observation": True,
        "blockers": payload["methodology_state"]["blockers"],
        "database_mutation_performed": False,
        "orders_created": False,
        "trades_authorized": False,
    }
    if mutate:
        mutate(result)
    return result


def test_pilot_config_binds_governance_and_exact_managed_futures_roster():
    config = _load_config()
    entries = {entry.slot_id: entry for entry in config.roster}
    assert config.owner_config_sha256 == hashlib.sha256(
        (_repo_root() / config.owner_config_reference).read_bytes()
    ).hexdigest()
    assert config.registry_sha256 == hashlib.sha256(
        (_repo_root() / config.registry_reference).read_bytes()
    ).hexdigest()
    assert (entries[SLOT].instrument_id, entries[SLOT].symbol, entries[SLOT].venue_scope, entries[SLOT].exchange) == (
        "managed-futures-imgp-r-eur", "DBMFE", "PRIMARY", "SBF",
    )
    assert (
        entries[MFEH_SLOT].instrument_id,
        entries[MFEH_SLOT].symbol,
        entries[MFEH_SLOT].venue_scope,
        entries[MFEH_SLOT].exchange,
    ) == ("managed-futures-imgp-mfeh", "MFEH", "PRIMARY", "IBIS2")
    assert config.collector_timeout_seconds == 30


def test_config_rejects_hash_semantic_schedule_and_venue_drift(tmp_path):
    if blocker := _registry_private_payload_blocker():
        pytest.skip(blocker)
    payload = json.loads(_config_path().read_text())

    bad = deepcopy(payload)
    bad["owner_config"]["sha256"] = "0" * 64
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="owner config hash mismatch"):
        load_execution_evidence_schedule(path, owner_profile_id=OWNER, repo_root=_repo_root())

    bad = deepcopy(payload)
    bad["accepted_registry"] = deepcopy(payload["owner_config"])
    path.write_text(json.dumps(bad))
    with pytest.raises(ValueError):
        load_execution_evidence_schedule(path, owner_profile_id=OWNER, repo_root=_repo_root())

    bad = deepcopy(payload)
    bad["schedule"]["minimum_regular_sessions"] = 19
    path.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="cannot be changed"):
        load_execution_evidence_schedule(path, owner_profile_id=OWNER, repo_root=_repo_root())

    bad = deepcopy(payload)
    bad["roster"][0]["venue_scope"] = "SMART"
    path.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="venue semantics"):
        load_execution_evidence_schedule(path, owner_profile_id=OWNER, repo_root=_repo_root())

    bad = deepcopy(payload)
    bad["roster"][1]["exchange"] = "SMART"
    path.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="venue semantics"):
        load_execution_evidence_schedule(path, owner_profile_id=OWNER, repo_root=_repo_root())


def test_targets_come_from_liquid_hours_with_inclusive_five_minute_window(tmp_path):
    config = _load_config(tmp_path)
    actions = plan_scheduled_actions(
        config, sessions=_sessions(),
        now=datetime.fromisoformat("2026-08-06T15:30:00+02:00"),
    )
    assert len(actions) == 6
    assert {
        (item.entry.slot_id, item.sample_label): item.target_at.isoformat()
        for item in actions
    } == {
        (SLOT, "session_25"): "2026-08-06T11:10:00+02:00",
        (SLOT, "session_50"): "2026-08-06T13:20:00+02:00",
        (SLOT, "session_75"): "2026-08-06T15:30:00+02:00",
        (MFEH_SLOT, "session_25"): "2026-08-06T11:10:00+02:00",
        (MFEH_SLOT, "session_50"): "2026-08-06T13:20:00+02:00",
        (MFEH_SLOT, "session_75"): "2026-08-06T15:30:00+02:00",
    }
    assert {item.sample_label: item.target_at.isoformat() for item in actions} == {
        "session_25": "2026-08-06T11:10:00+02:00",
        "session_50": "2026-08-06T13:20:00+02:00",
        "session_75": "2026-08-06T15:30:00+02:00",
    }
    due = _dbmfe_action(actions)
    assert due.status == "due"
    assert (due.window_close - due.target_at).total_seconds() == MAX_TARGET_DEVIATION_SECONDS


@pytest.mark.parametrize(("now", "expected"), (
    ("2026-08-06T15:24:59+02:00", "pending"),
    ("2026-08-06T15:25:00+02:00", "due"),
    ("2026-08-06T15:35:00+02:00", "due"),
    ("2026-08-06T15:35:01+02:00", "missed"),
))
def test_due_window_is_inclusive(tmp_path, now, expected):
    action = _dbmfe_action(
        plan_scheduled_actions(
            _load_config(tmp_path), sessions=_sessions(), now=datetime.fromisoformat(now),
        )
    )
    assert action.status == expected


def test_timing_substitution_requires_exact_hash_and_timing_only_blockers(tmp_path):
    config = _load_config(tmp_path / "private")
    repo = tmp_path / "repo"
    docs = repo / "docs/fund"
    docs.mkdir(parents=True)
    observation = tmp_path / "replacement.json"
    observation.write_text("replacement\n")
    digest = hashlib.sha256(observation.read_bytes()).hexdigest()
    config = type(config)(**{**config.__dict__, "repo_root": repo})
    authorization = {
        "schema_version": "1.0",
        "artifact": "d3_execution_evidence_substitution_owner_authorization",
        "owner_profile_id": OWNER,
        "session_date": "2026-08-19",
        "sample_label": "session_25",
        "waived_blockers": sorted({
            "outside_preregistered_sampling_tolerance",
            "quote_outside_preregistered_sampling_tolerance",
            "depth_outside_preregistered_sampling_tolerance",
        }),
        "accepted_observations": [{
            "instrument_id": "example",
            "venue_scope": "PRIMARY",
            "observation_file": observation.name,
            "observation_sha256": digest,
        }],
        "controls": {
            "one_date_one_slot_only": True,
            "allocation_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }
    (docs / "d3-execution-evidence-substitution-owner-authorization-test.json").write_text(
        json.dumps(authorization)
    )
    payload = {
        "instrument": {"instrument_id": "example"},
        "venue_scope": "PRIMARY",
        "sample": {
            "label": "session_25",
            "session_open": "2026-08-19T09:00:00+02:00",
        },
    }
    timing = ("outside_preregistered_sampling_tolerance",)
    assert _authorized_timing_substitution(config, observation, payload, timing)
    assert _authorized_timing_substitution(
        config, observation, payload, timing + ("simultaneous_bid_ask_missing",),
    ) is None
    observation.write_text("changed\n")
    assert _authorized_timing_substitution(config, observation, payload, timing) is None


def test_scheduler_results_publish_deterministic_status_reason_codes(tmp_path):
    config = _load_config(tmp_path)
    actions = plan_scheduled_actions(
        config, sessions=_sessions(),
        now=datetime.fromisoformat("2026-08-06T15:35:01+02:00"),
    )
    results = execute_scheduled_actions(
        config, actions, dry_run=False, collector=lambda *_: pytest.fail("no collection"),
    )
    by_instrument_label = {
        (item["instrument_id"], item["sample_label"]): item
        for item in results
    }
    assert by_instrument_label[
        ("managed-futures-imgp-r-eur", "session_25")
    ]["status_reason_code"] == (
        "AFTER_SAMPLING_WINDOW_NO_BACKFILL"
    )
    assert by_instrument_label[
        ("managed-futures-imgp-r-eur", "session_50")
    ]["status_reason_code"] == (
        "AFTER_SAMPLING_WINDOW_NO_BACKFILL"
    )
    assert by_instrument_label[
        ("managed-futures-imgp-r-eur", "session_75")
    ]["status_reason_code"] == (
        "AFTER_SAMPLING_WINDOW_NO_BACKFILL"
    )
    assert by_instrument_label[
        ("managed-futures-imgp-mfeh", "session_75")
    ]["status_reason_code"] == (
        "AFTER_SAMPLING_WINDOW_NO_BACKFILL"
    )


def test_closed_exchange_date_produces_explicit_closed_actions_and_summary(tmp_path):
    config = _load_config(tmp_path)
    sessions = {
        SLOT: SessionMetadata(
            "Europe/Amsterdam",
            "20260815:0900-20260815:1730;20260816:CLOSED;20260817:0900-20260817:1730",
        ),
        MFEH_SLOT: SessionMetadata(
            "Europe/Amsterdam",
            "20260815:0900-20260815:1730;20260816:CLOSED;20260817:0900-20260817:1730",
        ),
    }
    actions = plan_scheduled_actions(
        config, sessions=sessions,
        now=datetime.fromisoformat("2026-08-16T12:00:00+02:00"),
    )
    assert len(actions) == 6
    assert all(action.status == "closed" for action in actions)
    results = execute_scheduled_actions(
        config, actions, dry_run=False, collector=lambda *_: pytest.fail("no collection"),
    )
    assert {item["status_reason_code"] for item in results} == {
        "CLOSED_NO_REGULAR_SESSION"
    }
    assert schedule_summary(config, results)["run_status_reason_code"] == "NO_REGULAR_SESSION"


def test_empty_action_input_is_not_misclassified_as_closed_session(tmp_path):
    assert schedule_summary(
        _load_config(tmp_path), [],
    )["run_status_reason_code"] == "NO_SCHEDULED_ACTIONS"


def test_retained_validator_accepts_exact_sample_and_rejects_lineage_slot_authority(tmp_path):
    config = _load_config(tmp_path)
    path, _ = _write(config)
    retained = validate_retained_observation(config, path)
    assert (retained.status, retained.slot_id, retained.sample_label) == (
        "eligible", SLOT, "session_75",
    )

    original = json.loads(path.read_text())
    for mutation, match in (
        (lambda body: body["lineage"].__setitem__("registry_sha256", "0" * 64), "lineage"),
        (lambda body: body["sample"].__setitem__("label", "session_50"), "reproduce"),
        (lambda body: body["controls"].__setitem__("orders_authorized", True), "reproduce"),
    ):
        path.write_text(json.dumps(original, indent=2, sort_keys=True) + "\n")
        body = json.loads(path.read_text())
        mutation(body)
        path.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n")
        manifest_path = path.with_suffix(".manifest.json")
        manifest = json.loads(manifest_path.read_text())
        manifest["observation_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        with pytest.raises(ValueError, match=match):
            validate_retained_observation(config, path)


def test_retained_validator_rejects_gateway_and_expected_slot_mismatch(tmp_path):
    config = _load_config(tmp_path)
    path, _ = _write(config, label="session_50")
    expected = _dbmfe_action(
        plan_scheduled_actions(
            config, sessions=_sessions(),
            now=datetime.fromisoformat("2026-08-06T15:30:00+02:00"),
        )
    )
    with pytest.raises(ValueError, match="slot identity mismatch"):
        validate_retained_observation(config, path, expected_action=expected)

    body = json.loads(path.read_text())
    body["lineage"]["gateway_attestation"]["read_only_enabled"] = False
    path.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n")
    manifest_path = path.with_suffix(".manifest.json")
    manifest = json.loads(manifest_path.read_text())
    manifest["observation_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    with pytest.raises(ValueError, match="not read-only"):
        validate_retained_observation(config, path)


def test_blocked_methodology_record_occupies_slot_without_counting_or_retry(tmp_path):
    config = _load_config(tmp_path)
    path, _ = _write(config, blocked=True)
    retained = validate_retained_observation(config, path)
    assert retained.status == "invalid"
    assert "simultaneous_bid_ask_missing" in retained.reasons
    action = _dbmfe_action(
        plan_scheduled_actions(
            config, sessions=_sessions(),
            now=datetime.fromisoformat("2026-08-06T15:30:00+02:00"),
        )
    )
    assert (action.status, action.retained_status) == (
        "existing_invalid", "retained_invalid",
    )
    calls = []
    result = execute_scheduled_actions(
        config, [action], dry_run=False,
        collector=lambda *_: calls.append(True),
    )[0]
    assert calls == []
    assert (result["status"], result["retained_status"]) == (
        "existing_invalid", "retained_invalid",
    )


def test_corrupt_retained_record_blocks_slot_for_manual_quarantine(tmp_path):
    config = _load_config(tmp_path)
    path, _ = _write(config)
    path.with_suffix(".manifest.json").unlink()
    action = _dbmfe_action(
        plan_scheduled_actions(
            config, sessions=_sessions(),
            now=datetime.fromisoformat("2026-08-06T15:30:00+02:00"),
        )
    )
    calls = []
    result = execute_scheduled_actions(
        config, [action], dry_run=False,
        collector=lambda *_: calls.append(True),
    )[0]
    assert calls == []
    assert (result["status"], result["retained_status"]) == (
        "blocked_corrupt", "corrupt",
    )


def test_gate_counts_only_complete_eligible_sessions_over_thirty_days(tmp_path):
    config = _load_config(tmp_path)
    start = datetime.fromisoformat("2026-08-06T00:00:00+02:00")
    for index in range(20):
        day = (start + timedelta(days=index * 2)).date().isoformat()
        for label in ("session_25", "session_50", "session_75"):
            _write(config, day=day, label=label)
    _write(config, day="2026-09-15", label="session_25", blocked=True)
    gate = execution_evidence_gate_status(config)
    slot = _slot(gate)
    assert gate["eligible_observations"] == 60
    assert gate["invalid_observations"] == 1
    assert slot["complete_regular_sessions"] == 20
    assert slot["calendar_day_span"] == 39
    assert slot["provisional_research_sufficiency_satisfied"] is True
    assert slot["gate_satisfied"] is True
    assert _slot(gate, MFEH_SLOT)["complete_regular_sessions"] == 0
    assert gate["all_enabled_slots_provisional_research_sufficiency_satisfied"] is False
    assert gate["all_enabled_slots_gate_satisfied"] is False


def test_provisional_research_sufficiency_does_not_satisfy_full_gate(tmp_path):
    config = _load_config(tmp_path)
    for day in ("2026-08-06", "2026-08-07", "2026-08-10", "2026-08-11", "2026-08-12"):
        for label in ("session_25", "session_50", "session_75"):
            _write(config, day=day, label=label)
    _write(config, day="2026-08-13", label="session_25")

    gate = execution_evidence_gate_status(config)
    slot = _slot(gate)

    assert slot["complete_regular_sessions"] == 5
    assert slot["calendar_day_span"] == 7
    assert slot["remaining_provisional_research_regular_sessions"] == 0
    assert slot["remaining_provisional_research_calendar_days"] == 0
    assert slot["provisional_research_sufficiency_date"] == "2026-08-12"
    assert slot["provisional_research_cohort_regular_sessions"] == 5
    assert slot["provisional_research_sufficiency_satisfied"] is True
    assert slot["gate_satisfied"] is False
    assert gate["all_enabled_slots_provisional_research_sufficiency_satisfied"] is False
    assert gate["all_enabled_slots_gate_satisfied"] is False


@pytest.mark.parametrize(
    ("days", "expected_sessions", "expected_span"),
    [
        (("2026-08-06", "2026-08-08", "2026-08-13", "2026-08-15"), 4, 10),
        (("2026-08-06", "2026-08-07", "2026-08-08", "2026-08-09", "2026-08-10"), 5, 5),
    ],
)
def test_provisional_research_sufficiency_requires_both_boundaries(
    tmp_path, days, expected_sessions, expected_span,
):
    config = _load_config(tmp_path)
    for day in days:
        for label in ("session_25", "session_50", "session_75"):
            _write(config, day=day, label=label)

    slot = _slot(execution_evidence_gate_status(config))

    assert slot["complete_regular_sessions"] == expected_sessions
    assert slot["calendar_day_span"] == expected_span
    assert slot["provisional_research_sufficiency_satisfied"] is False
    assert slot["gate_satisfied"] is False


def test_provisional_cohort_includes_sixth_session_when_it_first_closes_span(tmp_path):
    config = _load_config(tmp_path)
    days = (
        "2026-08-17", "2026-08-18", "2026-08-19",
        "2026-08-20", "2026-08-21", "2026-08-24",
    )
    for day in days:
        for label in ("session_25", "session_50", "session_75"):
            _write(config, day=day, label=label)

    slot = _slot(execution_evidence_gate_status(config))

    assert slot["complete_regular_sessions"] == 6
    assert slot["calendar_day_span"] == 8
    assert slot["provisional_research_sufficiency_date"] == "2026-08-24"
    assert slot["provisional_research_cohort_regular_sessions"] == 6
    assert slot["provisional_research_sufficiency_satisfied"] is True
    assert slot["gate_satisfied"] is False


def test_gate_inventory_ignores_files_outside_exact_roster(tmp_path):
    config = _load_config(tmp_path)
    (tmp_path / "other-instrument-primary.json").write_text(json.dumps({
        "instrument": {"instrument_id": "other-instrument"},
        "venue_scope": "PRIMARY",
    }))
    gate = execution_evidence_gate_status(config)
    assert gate["eligible_observations"] == 0
    assert gate["invalid_observations"] == 0


def test_dry_run_never_calls_collector(tmp_path):
    config = _load_config(tmp_path)
    actions = plan_scheduled_actions(
        config, sessions=_sessions(),
        now=datetime.fromisoformat("2026-08-06T15:30:00+02:00"),
    )
    calls = []
    results = execute_scheduled_actions(
        config, actions, dry_run=True,
        collector=lambda *_: calls.append(True),
    )
    assert calls == []
    assert _dbmfe_result(results)["status"] == "due_dry_run"
    assert _dbmfe_result(results)["status_reason_code"] == "DRY_RUN_INSIDE_SAMPLING_WINDOW"


def test_post_lock_recheck_skips_collector(monkeypatch, tmp_path):
    config = _load_config(tmp_path)
    actions = plan_scheduled_actions(
        config, sessions=_sessions(),
        now=datetime.fromisoformat("2026-08-06T15:30:00+02:00"),
    )

    @contextmanager
    def appear_after_lock(_root, action):
        _write(
            config,
            day=action.session_date,
            label=action.sample_label,
            slot_id=action.entry.slot_id,
        )
        yield True

    monkeypatch.setattr(
        "app.fund_policy.execution_evidence_schedule._sample_slot_lock",
        appear_after_lock,
    )
    calls = []
    results = execute_scheduled_actions(
        config, actions, dry_run=False,
        collector=lambda *_: calls.append(True),
    )
    assert calls == []
    assert _dbmfe_result(results)["status"] == "existing"
    assert _mfeh_result(results)["status"] == "existing"


def test_live_collection_requires_exact_new_bound_artifact_and_result(tmp_path):
    config = _load_config(tmp_path)
    actions = plan_scheduled_actions(
        config, sessions=_sessions(),
        now=datetime.fromisoformat("2026-08-06T15:30:00+02:00"),
    )
    due = _dbmfe_action(actions)
    results = execute_scheduled_actions(
        config, [due], dry_run=False,
        collector=lambda *_: _collector_result(config, due),
    )
    assert results[0]["status"] == "collected"
    assert results[0]["retained_status"] == "eligible"
    assert results[0]["status_reason_code"] == "COLLECTED_ELIGIBLE_OBSERVATION"


@pytest.mark.parametrize("mutation", (
    lambda body: body.__setitem__("orders_created", True),
    lambda body: body.__setitem__("instrument_id", "wrong"),
    lambda body: body.__setitem__("methodology_development_observation", False),
    lambda body: body.__setitem__("observation_sha256", "0" * 64),
    lambda body: body.__setitem__("extra", False),
))
def test_collector_result_tampering_fails_closed(tmp_path, mutation):
    config = _load_config(tmp_path)
    due = _dbmfe_action(
        plan_scheduled_actions(
            config, sessions=_sessions(),
            now=datetime.fromisoformat("2026-08-06T15:30:00+02:00"),
        )
    )
    with pytest.raises(ValueError):
        execute_scheduled_actions(
            config, [due], dry_run=False,
            collector=lambda *_: _collector_result(config, due, mutate=mutation),
        )


def test_collector_claim_without_new_artifact_fails_closed(tmp_path):
    config = _load_config(tmp_path)
    due = _dbmfe_action(
        plan_scheduled_actions(
            config, sessions=_sessions(),
            now=datetime.fromisoformat("2026-08-06T15:30:00+02:00"),
        )
    )
    result = {
        "ok": True, "instrument_id": due.entry.instrument_id,
        "venue_scope": "PRIMARY", "sample_label": "session_75",
        "private_output": True, "observation_sha256": "0" * 64,
        "methodology_development_observation": True, "blockers": [],
        "database_mutation_performed": False, "orders_created": False,
        "trades_authorized": False,
    }
    with pytest.raises(ValueError, match="exactly one"):
        execute_scheduled_actions(
            config, [due], dry_run=False, collector=lambda *_: result,
        )


def test_collector_cannot_hide_an_extra_created_observation(tmp_path):
    config = _load_config(tmp_path)
    due = _dbmfe_action(
        plan_scheduled_actions(
            config, sessions=_sessions(),
            now=datetime.fromisoformat("2026-08-06T15:30:00+02:00"),
        )
    )

    def collect(*_args):
        result = _collector_result(config, due)
        extra = tmp_path / "unbound-extra.json"
        extra.write_text("{}")
        return result

    with pytest.raises(ValueError, match="exactly one"):
        execute_scheduled_actions(
            config, [due], dry_run=False, collector=collect,
        )


def test_os_lock_is_busy_while_held_and_released_on_close(tmp_path):
    config = _load_config(tmp_path)
    action = _dbmfe_action(
        plan_scheduled_actions(
            config, sessions=_sessions(),
            now=datetime.fromisoformat("2026-08-06T15:30:00+02:00"),
        )
    )
    with _sample_slot_lock(tmp_path, action) as first:
        assert first is True
        with _sample_slot_lock(tmp_path, action) as second:
            assert second is False
    with _sample_slot_lock(tmp_path, action) as recovered:
        assert recovered is True


def test_summary_preserves_gate_minimums_and_zero_authority(tmp_path):
    summary = schedule_summary(_load_config(tmp_path), [])
    assert summary["minimum_regular_sessions"] == MINIMUM_REGULAR_SESSIONS == 20
    assert summary["minimum_calendar_days"] == MINIMUM_CALENDAR_DAYS == 30
    assert summary["provisional_research_minimum_regular_sessions"] == 5
    assert summary["provisional_research_minimum_calendar_days"] == 7
    assert all(value is False for value in summary["controls"].values())


def test_runner_timeout_and_restricted_command_surface(monkeypatch):
    runner = _load_runner_module()
    config = _load_config()
    command = runner._collector_command(
        _repo_root(), config, _entry(config), "session_75",
    )
    forbidden = {"--account", "--portfolio", "--order", "--orders", "--trade", "--trades"}
    assert forbidden.isdisjoint(command)
    monkeypatch.setattr(
        runner.subprocess, "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(args[0], kwargs["timeout"])
        ),
    )
    with pytest.raises(RuntimeError, match="exceeded 30s"):
        runner._run_collector(command, repo_root=_repo_root(), timeout=30)


def test_runner_dry_run_without_metadata_never_discovers_ibkr(monkeypatch, capsys):
    if blocker := _registry_private_payload_blocker():
        pytest.skip(blocker)
    runner = _load_runner_module()
    monkeypatch.setattr(
        runner, "_discover_ibkr_sessions",
        lambda *_args, **_kwargs: pytest.fail("dry-run invoked IBKR discovery"),
    )
    monkeypatch.setattr(sys, "argv", ["runner", "--dry-run"])
    assert runner.main() == 0
    output = json.loads(capsys.readouterr().out)
    assert output["dry_run"] is True
    assert output["ibkr_invoked"] is False
