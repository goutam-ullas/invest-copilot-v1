from __future__ import annotations

import calendar
import hashlib
from datetime import date

import numpy as np
import pytest

from app.fund_policy import strategic_tournament_kernel_v7 as v7
from app.fund_policy import strategic_tournament_v11_low_data as validator
import app.fund_policy.strategic_tournament_kernel_v11_low_data as kernel
from app.fund_policy.strategic_tournament_kernel_v11_low_data import (
    INITIAL_HOLDINGS,
    KernelV11LowDataError,
    authenticated_schedule_data,
    authenticate_eligible_calendar,
    complete_replay_digest_v11_low_data,
    configuration_registry,
    execute_tournament_synthetic_v11_low_data,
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
        _labels(count),
        source_kind="synthetic_test_fixture",
        source_artifact_sha256=hashlib.sha256(f"v11-low-data:{count}".encode()).hexdigest(),
    )


def _fast_target(configuration, rows, previous, *, workspace=None):
    del configuration, rows, previous, workspace
    return INITIAL_HOLDINGS.copy()


def test_authenticated_schedule_is_only_N148_and_exact_bytes():
    outer, final, digest = authenticated_schedule_data(_calendar(148))
    assert digest == kernel.EXPECTED_SCHEDULE_SHA256
    assert len(outer["folds"]) == 3
    assert len(final["folds"]) == 2
    assert outer["holdout_return_cell_interval"] == [112, 148]
    with pytest.raises(KernelV11LowDataError, match="exactly N=148"):
        authenticated_schedule_data(_calendar(172))


def test_executor_authenticates_exact_artifact_before_target_estimation(monkeypatch):
    validator_called = False
    target_called = False

    def reject(*, repo_root):
        nonlocal validator_called
        validator_called = True
        raise validator.StrategicTournamentV11LowDataValidationError("blocked exact artifact")

    def target(*args, **kwargs):
        nonlocal target_called
        target_called = True
        return INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(validator, "validate_schedule_artifact_for_execution", reject)
    monkeypatch.setattr(v7, "estimate_target", target)
    with pytest.raises(
        validator.StrategicTournamentV11LowDataValidationError,
        match="blocked exact artifact",
    ):
        execute_tournament_synthetic_v11_low_data(np.zeros((148, 6)), _calendar(148))
    assert validator_called is True
    assert target_called is False


@pytest.mark.parametrize("count", [147, 149, 172])
def test_non_N148_inputs_fail_closed(count):
    with pytest.raises(KernelV11LowDataError):
        execute_tournament_synthetic_v11_low_data(np.zeros((count, 6)), _calendar(count))


def test_three_fold_executor_retains_complete_economic_ledger(monkeypatch):
    monkeypatch.setattr(v7, "estimate_target", _fast_target)
    result = execute_tournament_synthetic_v11_low_data(np.zeros((148, 6)), _calendar(148))
    assert result.n_returns == 148
    assert result.schedule_sha256 == kernel.EXPECTED_SCHEDULE_SHA256
    assert len(result.family_results) == 7
    assert len(configuration_registry()) == 45
    assert all(len(item.outer_selected_configurations) == 3 for item in result.family_results.values())
    assert all(len(item.outer_path_ids) == 3 for item in result.family_results.values())
    assert any(event["phase"] == "family_scoring_low_data_research_only" for event in result.ledger)
    month_events = [event for event in result.ledger if event["event_type"] == "month"]
    assert month_events
    required = {
        "event_type", "phase", "fold", "family_id", "configuration_id", "path_id",
        "month_index", "timestamp", "information_return_interval", "rebalance",
        "pretrade_holdings", "target_holdings", "post_return_holdings", "turnover",
        "cost", "net_return", "selected", "score", "valid", "failure_reason",
    }
    assert all(set(event) == required for event in month_events)
    assert len(complete_replay_digest_v11_low_data(result)) == 64


def test_cached_and_uncached_complete_economic_digests_match(monkeypatch):
    monkeypatch.setattr(v7, "estimate_target", _fast_target)
    matrix = np.zeros((148, 6))
    contract = _calendar(148)
    cached = execute_tournament_synthetic_v11_low_data(matrix, contract, cache_enabled=True)
    uncached = execute_tournament_synthetic_v11_low_data(matrix, contract, cache_enabled=False)
    assert complete_replay_digest_v11_low_data(cached) == complete_replay_digest_v11_low_data(uncached)


def test_runtime_manifest_has_narrow_claim_and_zero_authority():
    manifest = kernel.runtime_semantics_manifest()
    assert manifest["admissible_schedule_N"] == [148]
    assert manifest["outer_fold_count"] == 3
    assert manifest["five_fold_equivalence_claimed"] is False
    assert manifest["inference_calibration_admission_or_operational_authority"] is False
    for name in (
        "load_outcomes", "run_inference", "run_power", "calibrate", "admit",
        "allocate", "order", "trade",
    ):
        assert not hasattr(kernel, name)
