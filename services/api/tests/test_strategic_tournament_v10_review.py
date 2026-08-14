from __future__ import annotations

import calendar
import copy
import hashlib
import inspect
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import MappingProxyType

import numpy as np
import pytest

from app.fund_policy import strategic_tournament_kernel_v7 as v7
from app.fund_policy import strategic_tournament_kernel_v9 as kernel_v9
from app.fund_policy import strategic_tournament_v10 as validator
from app.fund_policy import strategic_tournament_kernel_v10 as kernel
from app.fund_policy import strategic_tournament_v10_review as review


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


def _calendar(count: int, marker: str = "0"):
    return kernel.authenticate_eligible_calendar(
        _labels(count), source_kind="synthetic_test_fixture",
        source_artifact_sha256=hashlib.sha256(f"v10-review:{count}:{marker}".encode()).hexdigest(),
    )


def _fast_target(configuration, rows, previous, *, workspace=None):
    del configuration, rows, previous, workspace
    return kernel.INITIAL_HOLDINGS.copy()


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


def _result(**event_updates):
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


def _artifact_at(root: Path, raw: bytes) -> Path:
    path = root / validator.PREREGISTRATION_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return path


def test_review_validates_exact_bindings_acceptance_and_zero_authority() -> None:
    assert review.load_and_validate_strategic_tournament_v10_review() == {
        "valid": True,
        "verdict": "strategic_tournament_v10_exact_package_accepted_for_synthetic_foundation_only",
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 2,
        "P3_findings": 1,
        "exact_schedule_authentication_accepted": True,
        "exact_eligible_months": 148,
        "calendar_blocked": True,
        "runtime_practicality_blocked": True,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    for binding in payload["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]
    assert all(
        value is False
        for key, value in review.EXPECTED_AUTHORITY.items()
        if key != "synthetic_non_empirical_testing_only"
    )


@pytest.mark.parametrize(
    "raw",
    [
        b'{"a":1,"a":2}',
        b'{"outer":{"fold":1,"fold":2}}',
        b'{"a":[{"b":{"c":1,"c":2}}]}',
        b'{"a":1,"\\u0061":2}',
    ],
)
def test_duplicate_keys_are_rejected_at_all_attacked_depths(raw: bytes) -> None:
    with pytest.raises(validator.StrategicTournamentV10ValidationError, match="duplicate JSON object key"):
        validator.strict_json_loads(raw)


def test_exported_strict_parser_overflow_is_later_contained() -> None:
    parsed = validator.strict_json_loads(b'{"number":1e999}')
    assert parsed["number"] == float("inf")
    with pytest.raises(validator.StrategicTournamentV10ValidationError, match="canonical JSON serialization failed"):
        validator._canonical_bytes(parsed)


def test_descriptor_is_anchored_across_atomic_path_replacement(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = review.REPO_ROOT / review.EXPECTED_BINDINGS["v10_preregistration"][0]
    path = _artifact_at(tmp_path, source.read_bytes())
    real_open = validator.os.open

    def open_then_replace(candidate, flags):
        descriptor = real_open(candidate, flags)
        replacement = path.with_suffix(".replacement")
        replacement.write_bytes(b"{}\n")
        os.replace(replacement, path)
        return descriptor

    monkeypatch.setattr(validator.os, "open", open_then_replace)
    document = validator.load_canonical_preregistration(repo_root=tmp_path)
    assert document["tournament_version"] == "v10"
    assert path.read_bytes() == b"{}\n"


def test_final_symlink_race_and_directory_are_rejected(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = review.REPO_ROOT / review.EXPECTED_BINDINGS["v10_preregistration"][0]
    race_root = tmp_path / "race"
    path = _artifact_at(race_root, source.read_bytes())
    target = race_root / "target.json"
    target.write_bytes(source.read_bytes())
    real_open = validator.os.open

    def replace_with_symlink_then_open(candidate, flags):
        path.unlink()
        path.symlink_to(target)
        return real_open(candidate, flags)

    monkeypatch.setattr(validator.os, "open", replace_with_symlink_then_open)
    with pytest.raises(validator.StrategicTournamentV10ValidationError, match="open failed"):
        validator._read_regular_nofollow(path)
    monkeypatch.setattr(validator.os, "open", real_open)
    directory = tmp_path / "directory"
    directory.mkdir()
    with pytest.raises(validator.StrategicTournamentV10ValidationError, match="not a regular file"):
        validator._read_regular_nofollow(directory)


def test_FIFO_non_regular_artifact_blocks_before_fstat_and_is_bounded_by_reviewer(tmp_path) -> None:
    root = tmp_path / "fifo-root"
    path = root / validator.PREREGISTRATION_PATH
    path.parent.mkdir(parents=True)
    os.mkfifo(path)
    code = (
        "from pathlib import Path; "
        "from app.fund_policy.strategic_tournament_v10 import load_canonical_preregistration; "
        f"load_canonical_preregistration(repo_root=Path({str(root)!r}))"
    )
    environment = dict(os.environ, PYTHONPATH="services/api")
    child = subprocess.Popen(
        [sys.executable, "-c", code], cwd=review.REPO_ROOT, env=environment,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            child.wait(timeout=0.75)
    finally:
        child.kill()
        child.wait()


@pytest.mark.parametrize("attack", ["whitespace", "top_order", "nested_order", "integer_float", "exponent"])
def test_exact_byte_drift_is_rejected_on_executor_path_before_target(
    attack: str, tmp_path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = review.REPO_ROOT / review.EXPECTED_BINDINGS["v10_preregistration"][0]
    raw = source.read_bytes()
    document = json.loads(raw)
    if attack == "whitespace":
        attacked = raw + b"\n"
    elif attack == "top_order":
        reordered = {key: document[key] for key in reversed(tuple(document))}
        attacked = (json.dumps(reordered, indent=2, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    elif attack == "nested_order":
        document["exact_artifact_authentication"] = {
            key: document["exact_artifact_authentication"][key]
            for key in reversed(tuple(document["exact_artifact_authentication"]))
        }
        attacked = (json.dumps(document, indent=2, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    elif attack == "integer_float":
        attacked = raw.replace(b'"n_returns": 172', b'"n_returns": 172.0', 1)
    else:
        attacked = raw.replace(b'"n_returns": 172', b'"n_returns": 1.72e2', 1)
    _artifact_at(tmp_path, attacked)
    called = False

    def target(*args, **kwargs):
        nonlocal called
        called = True
        return kernel.INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(kernel, "_repository_root", lambda: tmp_path)
    monkeypatch.setattr(v7, "estimate_target", target)
    with pytest.raises(validator.StrategicTournamentV10ValidationError, match="full-file hash mismatch"):
        kernel.execute_tournament_synthetic_v10(np.zeros((172, 6)), _calendar(172, attack))
    assert called is False


def test_executor_enforces_shared_validator_and_has_no_arbitrary_schedule_surface(monkeypatch: pytest.MonkeyPatch) -> None:
    validator_called = False
    target_called = False

    def reject(*, repo_root):
        nonlocal validator_called
        validator_called = True
        raise validator.StrategicTournamentV10ValidationError("independent gate")

    def target(*args, **kwargs):
        nonlocal target_called
        target_called = True
        return kernel.INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(validator, "validate_schedule_artifact_for_execution", reject)
    monkeypatch.setattr(v7, "estimate_target", target)
    with pytest.raises(validator.StrategicTournamentV10ValidationError, match="independent gate"):
        kernel.execute_tournament_synthetic_v10(np.zeros((172, 6)), _calendar(172))
    assert validator_called is True and target_called is False
    assert tuple(inspect.signature(kernel.authenticated_schedule_data).parameters) == ("contract",)
    assert "asserted_schedule" not in inspect.signature(kernel.execute_tournament_synthetic_v10).parameters


def test_exact_schedule_content_and_all_primary_boundaries_preserve_v9() -> None:
    outer, final, digest = kernel.authenticated_schedule_data(_calendar(172, "schedule"))
    old_outer, old_final, old_digest = kernel_v9.authenticated_schedule_data(
        kernel_v9.authenticate_eligible_calendar(
            _labels(172), source_kind="synthetic_test_fixture",
            source_artifact_sha256=hashlib.sha256(b"v9-review-equivalence").hexdigest(),
        )
    )
    assert dict(outer) == dict(old_outer) and dict(final) == dict(old_final)
    assert digest == old_digest == "399b7da595612b0a5511fdb7effd8079dcf44c8a7194107049ad2b7b3a25b4cb"
    assert [fold["outer_training_return_interval"] for fold in outer["folds"]] == [[0, 74], [0, 76], [0, 88], [0, 100], [0, 112]]
    assert [fold["outer_validation_return_interval"] for fold in outer["folds"]] == [[76, 88], [88, 100], [100, 112], [112, 124], [124, 136]]
    assert [fold["outer_training_return_interval"] for fold in final["folds"]] == [[0, 122], [0, 124]]
    assert [fold["outer_validation_return_interval"] for fold in final["folds"]] == [[124, 130], [130, 136]]
    assert outer["holdout_return_cell_interval"] == final["holdout_return_cell_interval"] == [136, 172]


@pytest.mark.parametrize("count", [1, 147, 148, 149, 171, 173, 182, 1000])
def test_only_N172_is_admitted_and_N148_precedes_artifact_and_target(
    count: int, monkeypatch: pytest.MonkeyPatch,
) -> None:
    target_called = False

    def target(*args, **kwargs):
        nonlocal target_called
        target_called = True
        return kernel.INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(v7, "estimate_target", target)
    message = "3 of 5 required outer folds" if count == 148 else "no separately generated and reviewed"
    with pytest.raises(kernel.KernelV10Error, match=message):
        kernel.execute_tournament_synthetic_v10(np.zeros((count, 6)), _calendar(count))
    assert target_called is False


def test_v9_projection_numerics_cache_and_float_canonicalization_are_preserved() -> None:
    raw = np.asarray((1.483201327290904, -0.5836053673820685, 0.3286567804331062, 0.4817341354374046, -0.729240327257855, 3.2011468234655154))
    expected = np.asarray((0.15, 0.02, 0.38, 0.10, 0.0, 0.35))
    workspace = kernel.ProjectionWorkspaceV10()
    first_weights, first = kernel.project_target_with_certificate(raw, kernel.INITIAL_HOLDINGS, workspace=workspace)
    second_weights, second = kernel.project_target_with_certificate(raw, kernel.INITIAL_HOLDINGS, workspace=workspace)
    assert first_weights == pytest.approx(expected, abs=7e-11)
    assert np.array_equal(first_weights, second_weights)
    assert first.provenance == "computed" and second.provenance == "cache_hit"
    assert first.iterations == second.iterations == 72
    assert first.original_certificate_sha256 == second.original_certificate_sha256
    assert kernel._canonicalize(1) != kernel._canonicalize(1.0)
    assert kernel._canonicalize(0.0) != kernel._canonicalize(-0.0)
    assert kernel._canonicalize(float("inf")) != kernel._canonicalize(float("-inf"))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("timestamp", "2020-02-29"), ("information_return_interval", [0, 2]),
        ("target_holdings", (0.2, 0.1, 0.3, 0.1, 0.1, 0.2)),
        ("turnover", 0.2), ("cost", 0.0006), ("net_return", 0.011),
        ("score", 0.03), ("selected", True), ("valid", False),
        ("failure_reason", "failed"),
    ],
)
def test_v9_complete_digest_economic_and_failure_commitment_is_preserved(field, value) -> None:
    baseline = _result()
    changed = _result(**{field: value})
    assert kernel.complete_replay_digest_v10(baseline) == kernel_v9.complete_replay_digest_v9(baseline)
    assert kernel.complete_replay_digest_v10(baseline) != kernel.complete_replay_digest_v10(changed)


def test_v9_full_compact_cache_failure_and_batch_behavior_is_preserved(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(v7, "estimate_target", _fast_target)
    matrix = np.zeros((172, 6))
    contract = _calendar(172, "equivalence")
    cached = kernel.execute_tournament_synthetic_v10(matrix, contract, cache_enabled=True)
    uncached = kernel.execute_tournament_synthetic_v10(matrix, contract, cache_enabled=False)
    expected = kernel.complete_replay_digest_v10(cached)
    assert kernel.complete_replay_digest_v10(uncached) == expected
    compact = kernel.execute_compact_batch_v10((matrix,), (contract,), workers=1, backend="serial")
    assert compact.records[0].complete_replay_sha256 == expected
    assert len(cached.paths) == 490

    failed_id = "fixed_policy__member_id=defensive_real_asset_balance"

    def selectively_failed(configuration, rows, previous, *, workspace=None):
        del rows, previous, workspace
        if configuration.configuration_id == failed_id:
            raise kernel.KernelV10Error("forced-invalid-candidate")
        return kernel.INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(v7, "estimate_target", selectively_failed)
    failed = kernel.execute_tournament_synthetic_v10(matrix, _calendar(172, "failure"))
    events = [
        event for event in failed.ledger
        if event["phase"] == "outer_inner_selection" and event["configuration_id"] == failed_id
    ]
    assert len(events) == 5
    assert all(not event["selected"] and not event["valid"] for event in events)
    assert all(event["score"] is None and event["failure_reason"] == "forced-invalid-candidate" for event in events)

    monkeypatch.setattr(v7, "estimate_target", _fast_target)
    batch = kernel.execute_tournament_batch_v10(
        (np.full((172, 6), "x"), matrix), (contract, contract), fail_fast=False,
    )
    assert batch.results[0] is None and "synthetic matrix conversion failed" in batch.failures[0]
    assert batch.results[1] is not None and batch.failures[1] is None


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p.update(status="rejected"),
        lambda p: p["severity_counts"].update(P1=1),
        lambda p: p["findings"]["F01_non_regular_FIFO_can_block_before_descriptor_type_validation"].update(reader_returned_within_bound=True),
        lambda p: p["calendar_blocker"].update(current_execution_authorized=True),
        lambda p: p["verdict"].update(v10_exact_package_accepted_as_synthetic_executor_foundation=False),
        lambda p: p["verdict"].update(v10_ready_for_inference_power_or_calibration=True),
        lambda p: p["verdict"].update(operational_or_capital_authority_granted=True),
        lambda p: p["preserved_authority"].update(trades_authorized=True),
    ],
)
def test_review_cannot_be_semantically_weakened(mutation) -> None:
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    mutation(payload)
    with pytest.raises(review.StrategicTournamentV10ReviewError):
        review.validate_strategic_tournament_v10_review(
            copy.deepcopy(payload), require_exact_canonical=False, verify_bound_files=False,
        )


def test_review_files_are_ascii_and_path_is_exact() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert review.DEFAULT_PATH == review.REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v10-independent-review-2026-08-08.json"
