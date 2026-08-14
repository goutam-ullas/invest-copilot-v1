from __future__ import annotations

import calendar
import copy
import hashlib
import json
from datetime import date

import numpy as np
import pytest

from app.fund_policy import calendar_fold_contract_v4 as fold_v4
import app.fund_policy.strategic_tournament_kernel_v7 as kernel
from app.fund_policy.strategic_tournament_kernel_v7 import (
    FAMILY_IDS,
    INITIAL_HOLDINGS,
    KernelV7Error,
    authenticate_eligible_calendar,
    benchmark_candidate_independent_cache_v7,
    configuration_registry,
    execute_calibration_batch_v7,
    execute_tournament_batch_v7,
    execute_tournament_synthetic_v7,
    generated_authenticated_schedules,
    project_target,
    project_target_with_certificate,
    verify_fold_v4_runtime,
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
        source_artifact_sha256=hashlib.sha256(f"v7:{count}".encode()).hexdigest(),
    )


def _synthetic(count: int) -> np.ndarray:
    generator = np.random.Generator(np.random.PCG64DXSM(20260808))
    return generator.normal(0.002, 0.008, size=(count, 6))


def _fast_target(configuration, rows, previous, *, workspace=None):
    del configuration, rows, previous, workspace
    return INITIAL_HOLDINGS.copy()


def _ledger_digest(result) -> str:
    material = [
        [event["event_type"], event["phase"], event["fold"], event["family_id"],
         event["configuration_id"], event["path_id"], event["month_index"],
         event["selected"], event["score"], event["valid"], event["failure_reason"]]
        for event in result.ledger
    ]
    return hashlib.sha256(json.dumps(material, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def test_exact_seven_family_45_configuration_registry():
    registry = configuration_registry()
    assert len(registry) == len({item.configuration_id for item in registry}) == 45
    assert [sum(item.family_id == family for item in registry) for family in FAMILY_IDS] == [2, 2, 4, 4, 1, 16, 16]


def test_review_counterexample_reaches_independent_trusted_optimum_with_full_certificate():
    raw = np.asarray((1.483201327290904, -0.5836053673820685, 0.3286567804331062, 0.4817341354374046, -0.729240327257855, 3.2011468234655154))
    expected = np.asarray((0.15, 0.02, 0.38, 0.10, 0.0, 0.35))
    projected, certificate = project_target_with_certificate(raw, INITIAL_HOLDINGS)
    assert projected == pytest.approx(expected, abs=7e-11)
    assert 0.5 * float(np.sum((projected - raw) ** 2)) == pytest.approx(5.475475979416473, abs=5e-10)
    assert certificate.iterations > 1
    assert certificate.primal_violation <= kernel.PROJECTION_PRIMAL_TOLERANCE
    assert certificate.iterate_residual <= kernel.PROJECTION_ITERATE_TOLERANCE
    assert certificate.correction_residual <= kernel.PROJECTION_CORRECTION_TOLERANCE


def test_independent_affine_optimum_when_other_constraints_are_slack():
    raw = np.asarray((0.10, 0.10, 0.40, 0.10, 0.10, 0.10))
    expected = raw + np.full(6, (1.0 - float(raw.sum())) / 6.0)
    projected, certificate = project_target_with_certificate(raw, INITIAL_HOLDINGS)
    assert projected == pytest.approx(expected, abs=5e-11)
    assert certificate.primal_violation <= 1e-11
    for feasible in (
        INITIAL_HOLDINGS,
        np.asarray((0.10, 0.05, 0.40, 0.10, 0.15, 0.20)),
        np.asarray((0.10, 0.15, 0.25, 0.15, 0.15, 0.20)),
    ):
        assert float((raw - projected) @ (feasible - projected)) <= 2e-10


def test_projection_cache_returns_same_optimum_and_certificate_is_feasible():
    workspace = kernel.ReplayWorkspace(_synthetic(172))
    raw = np.asarray((2.0, -1.0, 3.0, 0.8, -0.5, -2.0))
    first = project_target(raw, INITIAL_HOLDINGS, workspace=workspace)
    second, certificate = project_target_with_certificate(raw, INITIAL_HOLDINGS, workspace=workspace)
    assert np.array_equal(first, second)
    assert certificate.primal_violation <= 1e-11
    assert workspace.projection_hits == 1 and workspace.projection_misses == 1


def test_fold_runtime_binding_rejects_in_memory_scheduler_substitution(monkeypatch):
    original = fold_v4.strategic_schedule
    def substituted(**kwargs):
        return original(**kwargs)
    monkeypatch.setattr(fold_v4, "strategic_schedule", substituted)
    with pytest.raises(KernelV7Error, match="scheduler path identity|implementation identity"):
        verify_fold_v4_runtime()


def test_authenticated_schedule_cache_returns_defensive_copies():
    contract = _calendar(172)
    first_outer, _, first_digest = generated_authenticated_schedules(contract)
    first_outer["holdout_return_cell_interval"] = [0, 12]
    second_outer, _, second_digest = generated_authenticated_schedules(contract)
    assert second_outer["holdout_return_cell_interval"] == [136, 172]
    assert first_digest == second_digest


def test_N148_preserves_three_of_five_and_24_month_blocker_before_estimation(monkeypatch):
    called = False
    def attacked(*args, **kwargs):
        nonlocal called
        called = True
        return INITIAL_HOLDINGS.copy()
    monkeypatch.setattr(kernel, "estimate_target", attacked)
    with pytest.raises(KernelV7Error, match="3 of 5 required outer folds"):
        execute_tournament_synthetic_v7(np.zeros((148, 6)), _calendar(148))
    assert called is False


def test_failed_nonselected_candidate_selection_events_are_truthful(monkeypatch):
    failed_id = "fixed_policy__member_id=defensive_real_asset_balance"
    def partial_failure(configuration, rows, previous, *, workspace=None):
        del rows, previous, workspace
        if configuration.configuration_id == failed_id:
            raise KernelV7Error("forced-invalid-candidate")
        return INITIAL_HOLDINGS.copy()
    monkeypatch.setattr(kernel, "estimate_target", partial_failure)
    result = execute_tournament_synthetic_v7(np.zeros((172, 6)), _calendar(172))
    events = [
        event for event in result.ledger
        if event["phase"] == "outer_inner_selection" and event["configuration_id"] == failed_id
    ]
    assert len(events) == 5
    assert all(event["selected"] is False for event in events)
    assert all(event["valid"] is False for event in events)
    assert all(event["score"] is None for event in events)
    assert all(event["failure_reason"] == "forced-invalid-candidate" for event in events)


def test_non_fail_fast_batch_contains_string_matrix_and_continues(monkeypatch):
    monkeypatch.setattr(kernel, "estimate_target", _fast_target)
    batch = execute_tournament_batch_v7(
        (np.full((172, 6), "x"), np.zeros((172, 6))),
        (_calendar(172), _calendar(172)), fail_fast=False,
    )
    assert batch.results[0] is None and "synthetic matrix conversion failed" in batch.failures[0]
    assert batch.results[1] is not None and batch.failures[1] is None


def test_fail_fast_normalizes_string_matrix_to_kernel_error():
    with pytest.raises(KernelV7Error, match="synthetic matrix conversion failed"):
        execute_tournament_batch_v7((np.full((172, 6), "x"),), (_calendar(172),), fail_fast=True)


def test_complete_ledger_and_cached_uncached_replay_are_semantically_identical(monkeypatch):
    monkeypatch.setattr(kernel, "estimate_target", _fast_target)
    matrix = _synthetic(172)
    contract = _calendar(172)
    cached = execute_tournament_synthetic_v7(matrix, contract, cache_enabled=True)
    uncached = execute_tournament_synthetic_v7(matrix, contract, cache_enabled=False)
    assert cached.valid and uncached.valid
    assert cached.frozen_family_id == uncached.frozen_family_id == "fixed_policy"
    assert len(cached.paths) == len(uncached.paths) == 490
    assert len([event for event in cached.ledger if event["event_type"] == "month"]) == 3180
    assert _ledger_digest(cached) == _ledger_digest(uncached)


def test_candidate_independent_cache_benchmark_is_exact_and_material():
    evidence = benchmark_candidate_independent_cache_v7(_synthetic(172), repeats=2000)
    assert evidence["exact_result_equivalence"] is True
    assert evidence["cache_hits"] == 1999 and evidence["cache_misses"] == 1
    assert evidence["speedup"] > 2.0


def test_compact_calibration_api_preserves_order_and_bounds_without_full_results():
    matrices = (np.zeros((148, 6)), np.zeros((148, 6)))
    calendars = (_calendar(148), _calendar(148))
    result = execute_calibration_batch_v7(matrices, calendars, workers=1, parallel_backend="serial")
    assert [record.index for record in result.records] == [0, 1]
    assert all(record.valid is False and "3 of 5 required outer folds" in record.failure for record in result.records)
    assert result.parallel_backend == "serial"
    with pytest.raises(KernelV7Error, match="resource bound"):
        execute_calibration_batch_v7(matrices, calendars, maximum_batch_size=1)


def test_no_real_data_inference_allocation_or_trading_surface():
    for name in ("load_database", "load_provider", "load_outcomes", "run_inference", "run_power", "allocate", "order", "trade"):
        assert not hasattr(kernel, name)


def _run_parallel_benchmark() -> None:
    matrix = _synthetic(172)
    contract = _calendar(172)
    result = execute_calibration_batch_v7(
        (matrix, matrix), (contract, contract), workers=2,
        parallel_backend="process", cache_enabled=True,
    )
    print(json.dumps({
        "seconds": result.elapsed_seconds,
        "workers": result.workers,
        "backend": result.parallel_backend,
        "records": [
            {
                "index": record.index, "valid": record.valid,
                "family": record.frozen_family_id,
                "config": record.final_configuration_id,
                "replay_sha256": record.replay_sha256,
                "failure": record.failure,
            }
            for record in result.records
        ],
    }))


if __name__ == "__main__":
    _run_parallel_benchmark()
