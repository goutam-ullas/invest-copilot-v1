from __future__ import annotations

import calendar
import copy
import dataclasses
import hashlib
from datetime import date
from types import MappingProxyType

import numpy as np
import pytest

from app.fund_policy import calendar_fold_contract_v4 as fold_v4
from app.fund_policy import strategic_tournament_kernel_v7 as v7
import app.fund_policy.strategic_tournament_kernel_v8 as kernel
from app.fund_policy.strategic_tournament_kernel_v8 import (
    INITIAL_HOLDINGS,
    KernelV8Error,
    ProjectionWorkspaceV8,
    authenticate_eligible_calendar,
    benchmark_runtime_v8,
    complete_replay_digest_v8,
    configuration_registry,
    execute_compact_batch_v8,
    execute_tournament_synthetic_v8,
    generated_authenticated_schedules,
    project_target_with_certificate,
    verify_internal_scheduler_runtime,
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
        source_artifact_sha256=hashlib.sha256(f"v8:{count}".encode()).hexdigest(),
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


def test_internal_scheduler_exactly_matches_v7_but_ignores_imported_helper_attack(monkeypatch):
    contract = _calendar(172)
    outer, final, digest = generated_authenticated_schedules(contract)
    v7_outer, v7_final, v7_digest = v7.generated_authenticated_schedules(contract)
    assert outer == v7_outer and final == v7_final
    assert digest == v7_digest == "399b7da595612b0a5511fdb7effd8079dcf44c8a7194107049ad2b7b3a25b4cb"
    monkeypatch.setattr(fold_v4, "strategic_first_outer_start", lambda **kwargs: 75)
    attacked_outer, attacked_final, attacked_digest = generated_authenticated_schedules(contract)
    assert attacked_outer == outer and attacked_final == final and attacked_digest == digest


def test_direct_internal_scheduler_substitution_is_rejected(monkeypatch):
    original = kernel._internal_strategic_schedules
    monkeypatch.setattr(kernel, "_internal_strategic_schedules", lambda n: original(n))
    with pytest.raises(KernelV8Error, match="source identity|inspectable"):
        verify_internal_scheduler_runtime()


def test_projection_cache_retains_truthful_original_certificate_and_provenance():
    raw = np.asarray((1.483201327290904, -0.5836053673820685, 0.3286567804331062, 0.4817341354374046, -0.729240327257855, 3.2011468234655154))
    workspace = ProjectionWorkspaceV8()
    first_weights, first = project_target_with_certificate(raw, INITIAL_HOLDINGS, workspace=workspace)
    second_weights, second = project_target_with_certificate(raw, INITIAL_HOLDINGS, workspace=workspace)
    assert np.array_equal(first_weights, second_weights)
    assert first.provenance == "computed" and second.provenance == "cache_hit"
    assert first.iterations == second.iterations == 72
    assert first.primal_violation == second.primal_violation
    assert first.iterate_residual == second.iterate_residual
    assert first.correction_residual == second.correction_residual
    assert first.original_certificate_sha256 == second.original_certificate_sha256
    assert workspace.misses == 1 and workspace.hits == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("timestamp", "2020-02-29"),
        ("information_return_interval", [0, 2]),
        ("pretrade_holdings", (0.2, 0.1, 0.3, 0.1, 0.1, 0.2)),
        ("target_holdings", (0.1, 0.2, 0.3, 0.1, 0.1, 0.2)),
        ("post_return_holdings", (0.1, 0.1, 0.3, 0.2, 0.1, 0.2)),
        ("turnover", 0.2),
        ("cost", 0.0006),
        ("net_return", 0.011),
        ("score", 0.03),
        ("phase", "changed"),
        ("fold", "2"),
        ("family_id", "changed_family"),
        ("configuration_id", "changed_config"),
        ("path_id", "changed_path"),
        ("month_index", 1),
        ("rebalance", False),
        ("selected", True),
        ("valid", False),
        ("failure_reason", "failed"),
    ],
)
def test_complete_digest_commits_to_every_economic_identity_and_status_field(field, value):
    baseline = complete_replay_digest_v8(_minimal_result())
    changed = complete_replay_digest_v8(_minimal_result(**{field: value}))
    assert changed != baseline


def test_complete_digest_has_explicit_deterministic_nonfinite_encoding():
    first = complete_replay_digest_v8(_minimal_result(net_return=float("nan"), valid=False, failure_reason="nan"))
    second = complete_replay_digest_v8(_minimal_result(net_return=float("nan"), valid=False, failure_reason="nan"))
    positive = complete_replay_digest_v8(_minimal_result(net_return=float("inf"), valid=False, failure_reason="inf"))
    negative = complete_replay_digest_v8(_minimal_result(net_return=float("-inf"), valid=False, failure_reason="inf"))
    assert first == second
    assert len({first, positive, negative}) == 3


def test_different_economic_returns_with_same_identity_produce_different_complete_digests(monkeypatch):
    monkeypatch.setattr(v7, "estimate_target", _fast_target)
    contract = _calendar(172)
    first = execute_tournament_synthetic_v8(np.zeros((172, 6)), contract)
    second = execute_tournament_synthetic_v8(np.full((172, 6), 0.001), contract)
    assert first.frozen_family_id == second.frozen_family_id
    assert len(first.paths) == len(second.paths) == 490
    assert complete_replay_digest_v8(first) != complete_replay_digest_v8(second)


def test_cached_uncached_full_and_compact_digests_are_equivalent(monkeypatch):
    monkeypatch.setattr(v7, "estimate_target", _fast_target)
    matrix = np.zeros((172, 6))
    contract = _calendar(172)
    cached = execute_tournament_synthetic_v8(matrix, contract, cache_enabled=True)
    uncached = execute_tournament_synthetic_v8(matrix, contract, cache_enabled=False)
    expected = complete_replay_digest_v8(cached)
    assert complete_replay_digest_v8(uncached) == expected
    compact = execute_compact_batch_v8((matrix,), (contract,), workers=1, backend="serial")
    assert compact.records[0].complete_replay_sha256 == expected
    assert compact.records[0].valid == cached.valid


def test_N148_blocker_remains_before_target_estimation(monkeypatch):
    called = False
    def attacked(*args, **kwargs):
        nonlocal called
        called = True
        return INITIAL_HOLDINGS.copy()
    monkeypatch.setattr(v7, "estimate_target", attacked)
    with pytest.raises(KernelV8Error, match="3 of 5 required outer folds"):
        execute_tournament_synthetic_v8(np.zeros((148, 6)), _calendar(148))
    assert called is False


def test_benchmark_contract_reports_runtime_without_practicality_claim():
    report = benchmark_runtime_v8(
        (np.zeros((148, 6)),), (_calendar(148),),
        workers=1, backend="serial", maximum_batch_size=1,
    )
    assert report.schema_version == "strategic-tournament-v8-benchmark:v1"
    assert report.elapsed_seconds >= 0.0 and report.seconds_per_replication is not None
    assert report.repetitions == 1 and report.failed_records == 1
    assert report.calibration_practicality_claim is False
    assert report.extrapolation_authorized is False


def test_seven_families_45_configurations_and_zero_operational_surface():
    registry = configuration_registry()
    assert len(registry) == 45
    assert [sum(item.family_id == family for item in registry) for family in kernel.FAMILY_IDS] == [2, 2, 4, 4, 1, 16, 16]
    for name in ("load_outcomes", "run_inference", "run_power", "allocate", "order", "trade"):
        assert not hasattr(kernel, name)
