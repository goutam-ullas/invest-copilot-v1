from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
from datetime import date

import numpy as np
import pytest

import app.fund_policy.strategic_tournament_kernel_v6 as kernel
from app.fund_policy.strategic_tournament_kernel_v6 import (
    BOUNDS,
    FAMILY_IDS,
    INITIAL_HOLDINGS,
    KernelV6Error,
    authenticate_eligible_calendar,
    configuration_registry,
    execute_tournament_batch_v6,
    execute_tournament_synthetic_v6,
    execute_path,
    generated_authenticated_schedules,
    project_bounded_simplex,
    project_target,
    validate_eligible_calendar,
)


def _month_ends(count: int, start_year: int = 2010, start_month: int = 1) -> tuple[str, ...]:
    labels = []
    year, month = start_year, start_month
    for _ in range(count):
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
        labels.append((date(next_year, next_month, 1) - __import__("datetime").timedelta(days=1)).isoformat())
        year, month = next_year, next_month
    return tuple(labels)


def _contract(count: int):
    return authenticate_eligible_calendar(
        _month_ends(count), source_kind="synthetic_test_fixture",
        source_artifact_sha256=hashlib.sha256(f"fixture:{count}".encode()).hexdigest(),
    )


def _synthetic(count: int) -> np.ndarray:
    generator = np.random.Generator(np.random.PCG64DXSM(20260808))
    return generator.normal(0.002, 0.008, size=(count, 6))


def _fast_target(configuration, rows, previous):
    del configuration, rows, previous
    return INITIAL_HOLDINGS.copy()


def test_exact_seven_family_45_configuration_registry():
    registry = configuration_registry()
    assert len(registry) == len({item.configuration_id for item in registry}) == 45
    assert [sum(item.family_id == family for item in registry) for family in FAMILY_IDS] == [2, 2, 4, 4, 1, 16, 16]


def test_bounded_simplex_adversarial_vector_satisfies_kkt_and_unique_sum():
    raw = np.asarray((2.0, -1.0, 3.0, 0.0, 0.4, 0.2))
    projected = project_bounded_simplex(raw, BOUNDS[:, 0], BOUNDS[:, 1])
    assert projected == pytest.approx([0.15, 0.02, 0.65, 0.0, 0.08, 0.10], abs=2e-12)
    free = (projected > BOUNDS[:, 0] + 1e-12) & (projected < BOUNDS[:, 1] - 1e-12)
    tau = float(np.mean(raw[free] - projected[free]))
    assert np.all(raw[projected <= BOUNDS[:, 0] + 1e-12] - tau <= BOUNDS[projected <= BOUNDS[:, 0] + 1e-12, 0] + 2e-12)
    assert np.all(raw[projected >= BOUNDS[:, 1] - 1e-12] - tau >= BOUNDS[projected >= BOUNDS[:, 1] - 1e-12, 1] - 2e-12)
    assert projected.sum() == pytest.approx(1.0, abs=2e-12)


def test_bounded_simplex_projection_variational_inequality_proof_check():
    raw = np.asarray((0.91, -0.44, 1.72, 0.67, -0.31, 0.28))
    projected = project_bounded_simplex(raw, BOUNDS[:, 0], BOUNDS[:, 1])
    generator = np.random.Generator(np.random.PCG64DXSM(61))
    for _ in range(500):
        feasible = project_bounded_simplex(generator.normal(size=6), BOUNDS[:, 0], BOUNDS[:, 1])
        assert float((raw - projected) @ (feasible - projected)) <= 3e-11


def test_full_projection_remediates_v5_adversarial_direction_and_is_feasible():
    raw = np.asarray((2.0, -1.0, 3.0, 0.8, -0.5, -2.0))
    projected = project_target(raw, INITIAL_HOLDINGS)
    assert float(np.sum((projected - raw) ** 2)) == pytest.approx(16.04769345586459, abs=2e-9)
    assert projected.sum() == pytest.approx(1.0, abs=2e-9)
    assert np.all(projected >= BOUNDS[:, 0] - 2e-9)
    assert np.all(projected <= BOUNDS[:, 1] + 2e-9)
    assert 0.5 * np.abs(projected - INITIAL_HOLDINGS).sum() <= 0.25 + 2e-9
    assert projected @ projected <= 0.35 + 2e-9


@pytest.mark.parametrize(
    "labels, message",
    [
        (("2020-01-30",), "month ends"),
        (("2020-01-31", "2020-03-31"), "monthly contiguous"),
        (("2020-02-29", "2020-01-31"), "monthly contiguous"),
        (("not-a-date",), "valid ISO"),
    ],
)
def test_calendar_rejects_malformed_date_labels(labels, message):
    with pytest.raises(KernelV6Error, match=message):
        authenticate_eligible_calendar(labels, source_kind="synthetic_test_fixture", source_artifact_sha256="0" * 64)


def test_calendar_contract_rejects_field_tampering():
    contract = _contract(172)
    with pytest.raises(KernelV6Error, match="authentication failed"):
        validate_eligible_calendar(dataclasses.replace(contract, n_returns=171))


def test_current_N148_fails_closed_before_any_tournament(monkeypatch):
    called = False
    def attacked(*args, **kwargs):
        nonlocal called
        called = True
        return INITIAL_HOLDINGS.copy()
    monkeypatch.setattr(kernel, "estimate_target", attacked)
    with pytest.raises(KernelV6Error, match="3 of 5 required outer folds"):
        execute_tournament_synthetic_v6(_synthetic(148), _contract(148))
    assert called is False


def test_common_initialization_first_transition_30bps_and_drift(monkeypatch):
    target = np.asarray((0.10, 0.05, 0.40, 0.10, 0.15, 0.20))
    monkeypatch.setattr(kernel, "estimate_target", lambda *args, **kwargs: target.copy())
    rows = np.zeros((88, 6))
    rows[76, 0] = 0.10
    result = execute_path(
        rows, configuration_registry()[0], [76, 88], estimation_stop=74,
        phase="accounting_test", fold="1", date_labels=_month_ends(88),
    )
    first = result.ledger[0]
    expected_turnover = 0.5 * float(np.abs(target - INITIAL_HOLDINGS).sum())
    expected_gross = float(target @ rows[76])
    expected_post = target * (1.0 + rows[76]) / (1.0 + expected_gross)
    assert first["pretrade_holdings"] == pytest.approx(INITIAL_HOLDINGS)
    assert first["target_holdings"] == pytest.approx(target)
    assert first["turnover"] == pytest.approx(expected_turnover)
    assert first["cost"] == pytest.approx(expected_turnover * 0.003)
    assert first["net_return"] == pytest.approx((1.0 - expected_turnover * 0.003) * (1.0 + expected_gross) - 1.0)
    assert first["post_return_holdings"] == pytest.approx(expected_post)


def test_executor_authenticates_schedules_and_rejects_arbitrary_assertion(monkeypatch):
    monkeypatch.setattr(kernel, "estimate_target", _fast_target)
    contract = _contract(172)
    outer, final, digest = generated_authenticated_schedules(contract)
    asserted = {"outer": copy.deepcopy(outer), "final": copy.deepcopy(final), "sha256": digest}
    asserted["outer"]["holdout_return_cell_interval"] = [0, 12]
    with pytest.raises(KernelV6Error, match="differs from authenticated fold-v4"):
        execute_tournament_synthetic_v6(_synthetic(172), contract, asserted_schedules=asserted)


def test_complete_tournament_freezes_one_family_then_one_config_and_retains_all_paths(monkeypatch):
    monkeypatch.setattr(kernel, "estimate_target", _fast_target)
    result = execute_tournament_synthetic_v6(_synthetic(172), _contract(172))
    assert result.valid
    assert result.frozen_family_id == "fixed_policy"
    assert result.final_configuration_id == "fixed_policy__member_id=diversified_growth"
    assert result.holdout_path_id is not None
    assert sum(item.valid for item in result.family_results.values()) == 7
    assert all(len(item.outer_path_ids) == 5 for item in result.family_results.values())
    assert len(result.paths) == 490
    month_events = [event for event in result.ledger if event["event_type"] == "month"]
    assert len(month_events) == 3180
    assert all(set(event) == set(result.ledger[0]) for event in result.ledger)
    assert all(event["phase"] and event["fold"] and event["family_id"] and event["configuration_id"] for event in month_events)
    assert all(event["target_holdings"] is not None and event["turnover"] is not None for event in month_events)
    assert len([event for event in result.ledger if event["phase"] == "family_freeze" and event["selected"]]) == 1
    assert len([event for event in result.ledger if event["phase"] == "final_configuration_freeze" and event["selected"]]) == 1
    assert len([path for path in result.paths.values() if path.phase == "outer_inner_candidate"]) == 450
    assert len([path for path in result.paths.values() if path.phase == "final_candidate"]) == 4


def test_incomplete_family_abstains_and_cannot_win(monkeypatch):
    def fail_one_family(configuration, rows, previous):
        if configuration.family_id == "fixed_policy":
            raise KernelV6Error("synthetic forced family failure")
        return _fast_target(configuration, rows, previous)
    monkeypatch.setattr(kernel, "estimate_target", fail_one_family)
    result = execute_tournament_synthetic_v6(_synthetic(172), _contract(172))
    fixed = result.family_results["fixed_policy"]
    assert fixed.valid is False
    assert fixed.score is None
    assert fixed.failure_reason == "incomplete-five-fold-family-procedure"
    assert fixed.outer_selected_configurations == (kernel.NO_VALID_CONFIGURATION,) * 5
    assert result.frozen_family_id != "fixed_policy"


def test_no_valid_configuration_propagates_to_no_family_and_no_holdout(monkeypatch):
    def always_fail(*args, **kwargs):
        raise KernelV6Error("synthetic forced failure")
    monkeypatch.setattr(kernel, "estimate_target", always_fail)
    result = execute_tournament_synthetic_v6(_synthetic(172), _contract(172))
    assert result.valid is False
    assert result.frozen_family_id is None
    assert result.final_configuration_id is None
    assert result.holdout_path_id is None
    assert result.failure_reason == "no-valid-family"
    assert all(item.failure_reason == "incomplete-five-fold-family-procedure" for item in result.family_results.values())


def test_replay_is_deterministic_and_batch_api_preserves_ordered_failures(monkeypatch):
    monkeypatch.setattr(kernel, "estimate_target", _fast_target)
    matrix = _synthetic(172)
    contract = _contract(172)
    first = execute_tournament_synthetic_v6(matrix, contract)
    second = execute_tournament_synthetic_v6(matrix, contract)
    def digest(result):
        material = [(event["phase"], event["fold"], event["family_id"], event["configuration_id"], event["selected"], event["valid"]) for event in result.ledger]
        return hashlib.sha256(json.dumps(material, separators=(",", ":")).encode()).hexdigest()
    assert digest(first) == digest(second)
    batch = execute_tournament_batch_v6((matrix, np.zeros((171, 6))), (contract, contract))
    assert batch.results[0] is not None and batch.failures[0] is None
    assert batch.results[1] is None and "must match authenticated N" in batch.failures[1]


def test_no_real_data_inference_allocation_or_trading_surface():
    for name in ("load_database", "load_provider", "load_outcomes", "run_inference", "run_power", "allocate", "order", "trade"):
        assert not hasattr(kernel, name)
