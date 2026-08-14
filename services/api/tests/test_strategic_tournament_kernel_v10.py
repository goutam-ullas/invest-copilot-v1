from __future__ import annotations

import calendar
import hashlib
import json
from datetime import date
from pathlib import Path
from types import MappingProxyType

import numpy as np
import pytest

from app.fund_policy import strategic_tournament_kernel_v7 as v7
from app.fund_policy import strategic_tournament_v9 as validator_v9
from app.fund_policy import strategic_tournament_kernel_v9 as kernel_v9
from app.fund_policy import strategic_tournament_v10 as validator_v10
import app.fund_policy.strategic_tournament_kernel_v10 as kernel
from app.fund_policy.strategic_tournament_kernel_v10 import (
    INITIAL_HOLDINGS,
    KernelV10Error,
    ProjectionWorkspaceV10,
    authenticated_schedule_data,
    authenticate_eligible_calendar,
    benchmark_runtime_v10,
    complete_replay_digest_v10,
    configuration_registry,
    execute_compact_batch_v10,
    execute_tournament_synthetic_v10,
    project_target_with_certificate,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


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
        source_artifact_sha256=hashlib.sha256(f"v10:{count}".encode()).hexdigest(),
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


def test_exact_v9_schedule_data_and_digest_schema_are_preserved():
    contract = _calendar(172)
    outer, final, digest = authenticated_schedule_data(contract)
    old_outer, old_final, old_digest = kernel_v9.authenticated_schedule_data(
        kernel_v9.authenticate_eligible_calendar(
            _labels(172), source_kind="synthetic_test_fixture",
            source_artifact_sha256=hashlib.sha256(b"v9-equivalence").hexdigest(),
        )
    )
    assert dict(outer) == dict(old_outer)
    assert dict(final) == dict(old_final)
    assert digest == old_digest == "399b7da595612b0a5511fdb7effd8079dcf44c8a7194107049ad2b7b3a25b4cb"
    result = _minimal_result()
    assert complete_replay_digest_v10(result) == kernel_v9.complete_replay_digest_v9(result)
    assert kernel.runtime_semantics_manifest()["complete_digest_schema"] == "strategic-tournament-v9-complete-replay:v1"


def test_executor_invokes_shared_full_file_validator_before_schedule_use(monkeypatch):
    called = False
    target_called = False

    def rejected(*, repo_root):
        nonlocal called
        called = True
        raise validator_v10.StrategicTournamentV10ValidationError("blocked exact artifact")

    def target(*args, **kwargs):
        nonlocal target_called
        target_called = True
        return INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(validator_v10, "validate_schedule_artifact_for_execution", rejected)
    monkeypatch.setattr(v7, "estimate_target", target)
    with pytest.raises(validator_v10.StrategicTournamentV10ValidationError, match="blocked exact artifact"):
        execute_tournament_synthetic_v10(np.zeros((172, 6)), _calendar(172))
    assert called is True
    assert target_called is False


@pytest.mark.parametrize("attack", ["whitespace", "duplicate", "reordered", "numeric"])
def test_executor_rejects_noncanonical_artifact_bytes_before_target_estimation(tmp_path, monkeypatch, attack):
    raw = (REPO_ROOT / validator_v10.PREREGISTRATION_PATH).read_bytes()
    document = json.loads(raw)
    if attack == "whitespace":
        variant = raw + b"\n"
    elif attack == "duplicate":
        variant = raw.replace(b"{\n", b'{\n  "schema_version": "attacked",\n', 1)
    elif attack == "reordered":
        reordered = {key: document[key] for key in reversed(tuple(document))}
        variant = (json.dumps(reordered, indent=2, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    else:
        variant = raw.replace(b'"n_returns": 172', b'"n_returns": 172.0', 1)
    path = tmp_path / validator_v10.PREREGISTRATION_PATH
    path.parent.mkdir(parents=True)
    path.write_bytes(variant)
    called = False

    def target(*args, **kwargs):
        nonlocal called
        called = True
        return INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(kernel, "_repository_root", lambda: tmp_path)
    monkeypatch.setattr(v7, "estimate_target", target)
    with pytest.raises(validator_v10.StrategicTournamentV10ValidationError, match="full-file hash mismatch"):
        execute_tournament_synthetic_v10(np.zeros((172, 6)), _calendar(172))
    assert called is False


def test_executor_rejects_symlink_artifact_before_target_estimation(tmp_path, monkeypatch):
    raw = (REPO_ROOT / validator_v10.PREREGISTRATION_PATH).read_bytes()
    target = tmp_path / "target.json"
    target.write_bytes(raw)
    path = tmp_path / validator_v10.PREREGISTRATION_PATH
    path.parent.mkdir(parents=True)
    path.symlink_to(target)
    monkeypatch.setattr(kernel, "_repository_root", lambda: tmp_path)
    with pytest.raises(validator_v10.StrategicTournamentV10ValidationError, match="symlink rejected"):
        execute_tournament_synthetic_v10(np.zeros((172, 6)), _calendar(172))


def test_N148_remains_blocked_before_artifact_or_target_use(monkeypatch):
    validator_called = False
    target_called = False

    def validator(*args, **kwargs):
        nonlocal validator_called
        validator_called = True
        raise AssertionError

    def target(*args, **kwargs):
        nonlocal target_called
        target_called = True
        raise AssertionError

    monkeypatch.setattr(validator_v10, "validate_schedule_artifact_for_execution", validator)
    monkeypatch.setattr(v7, "estimate_target", target)
    with pytest.raises(KernelV10Error, match="3 of 5 required outer folds"):
        execute_tournament_synthetic_v10(np.zeros((148, 6)), _calendar(148))
    assert validator_called is False
    assert target_called is False


def test_projection_certificate_preserves_v9_numerics():
    raw = np.asarray((1.483201327290904, -0.5836053673820685, 0.3286567804331062, 0.4817341354374046, -0.729240327257855, 3.2011468234655154))
    workspace = ProjectionWorkspaceV10()
    first_weights, first = project_target_with_certificate(raw, INITIAL_HOLDINGS, workspace=workspace)
    second_weights, second = project_target_with_certificate(raw, INITIAL_HOLDINGS, workspace=workspace)
    assert np.array_equal(first_weights, second_weights)
    assert first.provenance == "computed" and second.provenance == "cache_hit"
    assert first.iterations == second.iterations == 72
    assert first.original_certificate_sha256 == second.original_certificate_sha256


def test_full_compact_equivalence_and_zero_authority(monkeypatch):
    monkeypatch.setattr(v7, "estimate_target", _fast_target)
    matrix = np.zeros((172, 6))
    contract = _calendar(172)
    full = execute_tournament_synthetic_v10(matrix, contract)
    compact = execute_compact_batch_v10((matrix,), (contract,), workers=1, backend="serial")
    assert len(full.paths) == 490
    assert compact.records[0].complete_replay_sha256 == complete_replay_digest_v10(full)
    assert len(configuration_registry()) == 45
    for name in ("load_outcomes", "run_inference", "run_power", "allocate", "order", "trade"):
        assert not hasattr(kernel, name)


def test_runtime_remains_P2_without_practicality_claim():
    report = benchmark_runtime_v10(
        (np.zeros((148, 6)),), (_calendar(148),),
        workers=1, backend="serial", maximum_batch_size=1,
    )
    assert report.schema_version == "strategic-tournament-v10-benchmark:v1"
    assert report.failed_records == 1
    assert report.calibration_practicality_claim is False
    assert report.extrapolation_authorized is False
