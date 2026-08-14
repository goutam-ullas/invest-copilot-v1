from __future__ import annotations

import calendar
import copy
import hashlib
import inspect
import json
from datetime import date
from types import MappingProxyType

import numpy as np
import pytest

from app.fund_policy import strategic_tournament_kernel_v7 as v7
import app.fund_policy.strategic_tournament_kernel_v9 as kernel
from app.fund_policy.strategic_tournament_kernel_v9 import (
    INITIAL_HOLDINGS,
    KernelV9Error,
    ProjectionWorkspaceV9,
    authenticated_schedule_data,
    authenticate_eligible_calendar,
    benchmark_runtime_v9,
    complete_replay_digest_v9,
    configuration_registry,
    execute_compact_batch_v9,
    execute_tournament_synthetic_v9,
    project_target_with_certificate,
)


def _labels(count: int) -> tuple[str, ...]:
    result = []
    year, month = 2010, 1
    for _ in range(count):
        result.append(date(year, month, calendar.monthrange(year, month)[1]).isoformat())
        month += 1
        if month == 13:
            year += 1
            month = 1
    return tuple(result)


def _calendar(count: int):
    return authenticate_eligible_calendar(
        _labels(count), source_kind="synthetic_test_fixture",
        source_artifact_sha256=hashlib.sha256(f"v9:{count}".encode()).hexdigest(),
    )


def _fast_target(configuration, rows, previous, *, workspace=None):
    del configuration, rows, previous, workspace
    return INITIAL_HOLDINGS.copy()


def _event(**updates):
    values = {
        "event_type": "month", "phase": "phase", "fold": "1",
        "family_id": "fixed_policy", "configuration_id": "config",
        "path_id": "path", "month_index": 0, "timestamp": "2020-01-31",
        "information_return_interval": [0, 1], "rebalance": True,
        "pretrade_holdings": (0.1, 0.1, 0.4, 0.1, 0.1, 0.2),
        "target_holdings": (0.1, 0.1, 0.4, 0.1, 0.1, 0.2),
        "post_return_holdings": (0.1, 0.1, 0.4, 0.1, 0.1, 0.2),
        "turnover": 0.1, "cost": 0.0003, "net_return": 0.01,
        "selected": False, "score": 0.02, "valid": True,
        "failure_reason": None,
    }
    values.update(updates)
    return MappingProxyType(values)


def _minimal_result(**event_updates):
    event = _event(**event_updates)
    path = v7.PathResult(
        "path", "phase", "1", "fixed_policy", "config", (0, 1),
        (float(event["net_return"]),), bool(event["valid"]),
        event["failure_reason"], (event,),
    )
    family = v7.FamilyResult("fixed_policy", True, 0.02, ("config",), ("path",), None)
    return v7.TournamentResult(
        True, 1, "a" * 64, MappingProxyType({"fixed_policy": family}),
        "fixed_policy", "config", "path", MappingProxyType({"path": path}),
        (event,), None,
    )


def test_authenticated_schedule_is_frozen_data_and_exactly_matches_fold_v4_output():
    contract = _calendar(172)
    outer, final, digest = authenticated_schedule_data(contract)
    v7_outer, v7_final, v7_digest = v7.generated_authenticated_schedules(contract)
    assert dict(outer) == v7_outer and dict(final) == v7_final
    assert digest == v7_digest == "399b7da595612b0a5511fdb7effd8079dcf44c8a7194107049ad2b7b3a25b4cb"
    signature = inspect.signature(authenticated_schedule_data)
    assert tuple(signature.parameters) == ("contract",)


def test_mutable_builtin_and_scheduler_dependency_attacks_cannot_change_boundaries(monkeypatch):
    contract = _calendar(172)
    expected = authenticated_schedule_data(contract)
    monkeypatch.setattr(kernel, "range", lambda *args: (), raising=False)
    monkeypatch.setattr(v7, "generated_authenticated_schedules", lambda *_: ({}, {}, "bad"))
    attacked = authenticated_schedule_data(contract)
    assert attacked == expected


def test_mutated_or_unreviewed_schedule_artifact_fails_closed(tmp_path, monkeypatch):
    source = kernel._repository_root() / kernel.SCHEDULE_ARTIFACT_PATH
    document = json.loads(source.read_text(encoding="ascii"))
    document["canonical_schedule_registry"]["entries"][0]["schedule"]["outer"]["folds"][0][
        "outer_validation_return_interval"
    ] = [75, 87]
    target = tmp_path / "attacked.json"
    target.write_text(json.dumps(document), encoding="ascii")
    monkeypatch.setattr(kernel, "_repository_root", lambda: tmp_path)
    monkeypatch.setattr(kernel, "SCHEDULE_ARTIFACT_PATH", target.relative_to(tmp_path))
    with pytest.raises(KernelV9Error, match="registry bytes differ"):
        authenticated_schedule_data(_calendar(172))


@pytest.mark.parametrize("count", [148, 171, 173, 182])
def test_only_separately_reviewed_N172_schedule_is_admitted(count):
    message = "3 of 5 required outer folds" if count == 148 else "no separately generated and reviewed"
    with pytest.raises(KernelV9Error, match=message):
        authenticated_schedule_data(_calendar(count))


def test_N148_fails_before_target_estimation(monkeypatch):
    called = False

    def attacked(*args, **kwargs):
        nonlocal called
        called = True
        return INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(v7, "estimate_target", attacked)
    with pytest.raises(KernelV9Error, match="3 of 5 required outer folds"):
        execute_tournament_synthetic_v9(np.zeros((148, 6)), _calendar(148))
    assert called is False


def test_projection_cache_retains_v8_numerical_certificate():
    raw = np.asarray((1.483201327290904, -0.5836053673820685, 0.3286567804331062, 0.4817341354374046, -0.729240327257855, 3.2011468234655154))
    workspace = ProjectionWorkspaceV9()
    first_weights, first = project_target_with_certificate(raw, INITIAL_HOLDINGS, workspace=workspace)
    second_weights, second = project_target_with_certificate(raw, INITIAL_HOLDINGS, workspace=workspace)
    assert np.array_equal(first_weights, second_weights)
    assert first.provenance == "computed" and second.provenance == "cache_hit"
    assert first.iterations == second.iterations == 72
    assert first.original_certificate_sha256 == second.original_certificate_sha256
    assert workspace.misses == 1 and workspace.hits == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("timestamp", "2020-02-29"), ("target_holdings", (0.2, 0.1, 0.3, 0.1, 0.1, 0.2)),
        ("turnover", 0.2), ("cost", 0.0006), ("net_return", 0.011),
        ("score", 0.03), ("valid", False), ("failure_reason", "failed"),
    ],
)
def test_complete_digest_preserves_v8_economic_and_status_commitment(field, value):
    assert complete_replay_digest_v9(_minimal_result()) != complete_replay_digest_v9(
        _minimal_result(**{field: value})
    )


def test_full_compact_digest_equivalence_and_complete_ledgers(monkeypatch):
    monkeypatch.setattr(v7, "estimate_target", _fast_target)
    matrix = np.zeros((172, 6))
    contract = _calendar(172)
    full = execute_tournament_synthetic_v9(matrix, contract)
    compact = execute_compact_batch_v9((matrix,), (contract,), workers=1, backend="serial")
    assert len(full.paths) == 490
    assert compact.records[0].complete_replay_sha256 == complete_replay_digest_v9(full)
    assert compact.records[0].valid == full.valid


def test_benchmark_and_zero_authority_surface():
    report = benchmark_runtime_v9(
        (np.zeros((148, 6)),), (_calendar(148),),
        workers=1, backend="serial", maximum_batch_size=1,
    )
    assert report.schema_version == "strategic-tournament-v9-benchmark:v1"
    assert report.failed_records == 1
    assert report.calibration_practicality_claim is False
    assert report.extrapolation_authorized is False
    registry = configuration_registry()
    assert len(registry) == 45
    assert [sum(item.family_id == family for item in registry) for family in kernel.FAMILY_IDS] == [2, 2, 4, 4, 1, 16, 16]
    for name in ("load_outcomes", "run_inference", "run_power", "allocate", "order", "trade"):
        assert not hasattr(kernel, name)
