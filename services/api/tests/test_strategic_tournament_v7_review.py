from __future__ import annotations

import calendar
import copy
import hashlib
import json
from datetime import date

import numpy as np
import pytest

from app.fund_policy import calendar_fold_contract_v4 as fold_v4
from app.fund_policy import strategic_tournament_kernel_v7 as kernel
from app.fund_policy import strategic_tournament_v7_review as review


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


def _calendar(count: int, marker: str = "0") -> kernel.EligibleCalendarContract:
    return kernel.authenticate_eligible_calendar(
        _labels(count), source_kind="synthetic_test_fixture", source_artifact_sha256=marker * 64,
    )


def test_review_validates_and_preserves_zero_authority() -> None:
    assert review.load_and_validate_strategic_tournament_v7_review() == {
        "valid": True,
        "verdict": "strategic_tournament_v7_exact_package_rejected",
        "P1_findings": 2,
        "P2_findings": 2,
        "full_projection_accepted": True,
        "complete_ledger_inventory_accepted": True,
        "exact_eligible_months": 148,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }
    assert all(
        value is False
        for key, value in review.EXPECTED_AUTHORITY.items()
        if key != "synthetic_non_empirical_testing_only"
    )


def test_review_binds_exact_v7_package_and_transitive_dependencies() -> None:
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    assert set(payload["bindings"]) == set(review.EXPECTED_BINDINGS)
    for binding in payload["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_v6_projection_counterexample_is_remediated() -> None:
    raw = np.asarray((1.483201327290904, -0.5836053673820685, 0.3286567804331062, 0.4817341354374046, -0.729240327257855, 3.2011468234655154))
    expected = np.asarray((0.15, 0.02, 0.38, 0.10, 0.0, 0.35))
    projected, certificate = kernel.project_target_with_certificate(raw, kernel.INITIAL_HOLDINGS)
    assert projected == pytest.approx(expected, abs=7e-11)
    assert 0.5 * float(np.sum((projected - raw) ** 2)) == pytest.approx(5.475475979416473, abs=5e-10)
    assert certificate.iterations == 72
    assert certificate.primal_violation <= kernel.PROJECTION_PRIMAL_TOLERANCE
    assert certificate.iterate_residual <= kernel.PROJECTION_ITERATE_TOLERANCE
    assert certificate.correction_residual <= kernel.PROJECTION_CORRECTION_TOLERANCE


def test_scheduler_helper_substitution_changes_schedule_while_verification_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    contract = _calendar(172)
    kernel._cached_schedule_bytes.cache_clear()
    canonical_outer, _, canonical_sha = kernel.generated_authenticated_schedules(contract)
    original = fold_v4.strategic_first_outer_start
    monkeypatch.setattr(fold_v4, "strategic_first_outer_start", lambda **kwargs: original(**kwargs) - 1)
    kernel._cached_schedule_bytes.cache_clear()
    try:
        kernel.verify_fold_v4_runtime()
        attacked_outer, _, attacked_sha = kernel.generated_authenticated_schedules(contract)
    finally:
        kernel._cached_schedule_bytes.cache_clear()
    assert canonical_outer["folds"][0]["outer_validation_return_interval"] == [76, 88]
    assert attacked_outer["folds"][0]["outer_validation_return_interval"] == [75, 87]
    assert canonical_sha != attacked_sha


def test_compact_replay_digest_collides_when_economic_ledger_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kernel, "estimate_target", lambda *args, **kwargs: kernel.INITIAL_HOLDINGS.copy())
    contract = _calendar(172, "1")
    first = kernel.execute_tournament_synthetic_v7(np.zeros((172, 6)), contract)
    second = kernel.execute_tournament_synthetic_v7(np.full((172, 6), 0.001), contract)
    first_net = next(event["net_return"] for event in first.ledger if event["event_type"] == "month")
    second_net = next(event["net_return"] for event in second.ledger if event["event_type"] == "month")
    assert first_net != second_net
    assert kernel._replay_digest(first) == kernel._replay_digest(second)


def test_failed_nonselected_candidate_status_is_truthful(monkeypatch: pytest.MonkeyPatch) -> None:
    failed_id = "fixed_policy__member_id=defensive_real_asset_balance"

    def target(configuration, rows, previous, *, workspace=None):
        del rows, previous, workspace
        if configuration.configuration_id == failed_id:
            raise kernel.KernelV7Error("forced-invalid-candidate")
        return kernel.INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(kernel, "estimate_target", target)
    result = kernel.execute_tournament_synthetic_v7(np.zeros((172, 6)), _calendar(172, "2"))
    events = [
        event for event in result.ledger
        if event["phase"] == "outer_inner_selection" and event["configuration_id"] == failed_id
    ]
    assert len(events) == 5
    assert all(not event["selected"] and not event["valid"] for event in events)
    assert all(event["score"] is None and event["failure_reason"] == "forced-invalid-candidate" for event in events)


def test_non_fail_fast_batch_contains_conversion_failure_and_continues(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kernel, "estimate_target", lambda *args, **kwargs: kernel.INITIAL_HOLDINGS.copy())
    contract = _calendar(172, "3")
    batch = kernel.execute_tournament_batch_v7(
        (np.full((172, 6), "x"), np.zeros((172, 6))), (contract, contract), fail_fast=False,
    )
    assert batch.results[0] is None and "synthetic matrix conversion failed" in batch.failures[0]
    assert batch.results[1] is not None and batch.failures[1] is None


def test_projection_cache_changes_certificate_semantics_but_not_target() -> None:
    raw = np.asarray((1.483201327290904, -0.5836053673820685, 0.3286567804331062, 0.4817341354374046, -0.729240327257855, 3.2011468234655154))
    workspace = kernel.ReplayWorkspace(np.zeros((172, 6)))
    first, first_certificate = kernel.project_target_with_certificate(raw, kernel.INITIAL_HOLDINGS, workspace=workspace)
    second, cached_certificate = kernel.project_target_with_certificate(raw, kernel.INITIAL_HOLDINGS, workspace=workspace)
    assert np.array_equal(first, second)
    assert first_certificate.iterations == 72
    assert cached_certificate.iterations == 0
    assert cached_certificate.iterate_residual == cached_certificate.correction_residual == 0.0


def test_complete_fast_replay_ledger_inventory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kernel, "estimate_target", lambda *args, **kwargs: kernel.INITIAL_HOLDINGS.copy())
    matrix = np.random.Generator(np.random.PCG64DXSM(7)).normal(0.001, 0.005, (172, 6))
    result = kernel.execute_tournament_synthetic_v7(matrix, _calendar(172, "4"))
    master_month = [event for event in result.ledger if event["event_type"] == "month"]
    path_month = [event for path in result.paths.values() for event in path.ledger]
    assert result.valid and len(result.paths) == 490
    assert len(master_month) == 3180 and len(result.ledger) - len(master_month) == 277
    assert master_month == path_month
    assert len({(event["path_id"], event["month_index"]) for event in master_month}) == len(master_month)
    assert all(set(event) == set(result.ledger[0]) for event in result.ledger)


def test_N148_three_of_five_and_24_month_blocker_remains_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    def target(*args, **kwargs):
        nonlocal called
        called = True
        return kernel.INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(kernel, "estimate_target", target)
    with pytest.raises(kernel.KernelV7Error, match="3 of 5 required outer folds"):
        kernel.execute_tournament_synthetic_v7(np.zeros((148, 6)), _calendar(148, "5"))
    assert called is False


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p.update(status="accepted"),
        lambda p: p["severity_counts"].update(P1=0),
        lambda p: p["findings"]["F01_schedule_runtime_authentication_does_not_bind_transitive_helper_globals"].update(runtime_verification_passed=False),
        lambda p: p["findings"]["F02_compact_replay_digest_does_not_commit_to_economic_ledger_content"].update(digest_collision_observed=False),
        lambda p: p["calendar_blocker"].update(current_execution_authorized=True),
        lambda p: p["verdict"].update(v7_exact_package_accepted_as_synthetic_executor_foundation=True),
        lambda p: p["verdict"].update(v7_ready_for_inference_or_power_work=True),
        lambda p: p["preserved_authority"].update(source_or_outcome_value_access_authorized=True),
        lambda p: p["preserved_authority"].update(trades_authorized=True),
    ],
)
def test_rebound_review_cannot_be_semantically_weakened(mutation) -> None:
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    mutation(payload)
    with pytest.raises(review.StrategicTournamentV7ReviewError):
        review.validate_strategic_tournament_v7_review(
            copy.deepcopy(payload), require_exact_canonical=False, verify_bound_files=False,
        )


def test_review_files_are_ascii_and_path_is_exact() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert review.DEFAULT_PATH == review.REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v7-independent-review-2026-08-08.json"
