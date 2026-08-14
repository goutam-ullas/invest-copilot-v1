from __future__ import annotations

import calendar
import copy
from datetime import date

import numpy as np
import pytest

from app.fund_policy import calendar_fold_contract_v4 as fold_v4
from app.fund_policy import strategic_tournament_kernel_v6 as kernel
from app.fund_policy import strategic_tournament_v6 as prereg
from app.fund_policy import strategic_tournament_v6_review as review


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


def _calendar(count: int) -> kernel.EligibleCalendarContract:
    return kernel.authenticate_eligible_calendar(
        _labels(count), source_kind="synthetic_test_fixture", source_artifact_sha256="0" * 64,
    )


def test_review_validates_and_preserves_zero_authority() -> None:
    assert review.load_and_validate_strategic_tournament_v6_review() == {
        "valid": True,
        "verdict": "strategic_tournament_v6_exact_package_rejected",
        "P1_findings": 5,
        "P2_findings": 1,
        "bounded_simplex_component_accepted": True,
        "full_intersection_projection_accepted": False,
        "exact_eligible_months": 148,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }
    assert all(
        value is False
        for key, value in review.EXPECTED_AUTHORITY.items()
        if key != "synthetic_non_empirical_testing_only"
    )


def test_review_binds_all_five_reviewed_files_and_current_snapshot() -> None:
    payload = review.load_and_validate_strategic_tournament_v6_review()
    assert payload["valid"] is True
    canonical = __import__("json").loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    assert set(canonical["bindings"]) == set(review.EXPECTED_BINDINGS)


def test_full_projection_has_independent_feasible_better_point() -> None:
    raw = np.asarray((1.483201327290904, -0.5836053673820685, 0.3286567804331062, 0.4817341354374046, -0.729240327257855, 3.2011468234655154))
    previous = kernel.INITIAL_HOLDINGS.copy()
    attacked = kernel.project_target(raw, previous)
    independent = np.asarray((0.15, 0.02, 0.38, 0.10, 0.0, 0.35))
    assert kernel._basic_feasible(attacked, previous)
    assert kernel._basic_feasible(independent, previous)
    assert 0.5 * float(np.sum((independent - raw) ** 2)) < 0.5 * float(np.sum((attacked - raw) ** 2)) - 0.04


def test_runtime_closure_accepts_imported_schedule_substitution(monkeypatch: pytest.MonkeyPatch) -> None:
    original = fold_v4.strategic_schedule

    def substituted(**kwargs):
        return original(**kwargs) | {"substituted_runtime_schedule": True}

    monkeypatch.setattr(fold_v4, "strategic_schedule", substituted)
    prereg.validate_runtime_closure(prereg.load_canonical_preregistration())


def test_failed_nonselected_candidate_is_falsely_marked_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    def partial_failure(configuration, rows, previous):
        del rows, previous
        if configuration.configuration_id == "fixed_policy__member_id=defensive_real_asset_balance":
            raise kernel.KernelV6Error("forced-invalid-candidate")
        return kernel.INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(kernel, "estimate_target", partial_failure)
    result = kernel.execute_tournament_synthetic_v6(np.zeros((172, 6)), _calendar(172))
    attacked = [
        event for event in result.ledger
        if event["phase"] == "outer_inner_selection"
        and event["configuration_id"] == "fixed_policy__member_id=defensive_real_asset_balance"
    ]
    assert len(attacked) == 5
    assert all(event["valid"] is True and event["failure_reason"] is None for event in attacked)


def test_non_fail_fast_batch_leaks_ordinary_conversion_error() -> None:
    with pytest.raises(ValueError, match="could not convert string to float"):
        kernel.execute_tournament_batch_v6((np.full((172, 6), "x"),), (_calendar(172),))


def test_N148_remains_fail_closed_before_estimation(monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    def attacked(*args, **kwargs):
        nonlocal called
        called = True
        return kernel.INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(kernel, "estimate_target", attacked)
    with pytest.raises(kernel.KernelV6Error, match="3 of 5 required outer folds"):
        kernel.execute_tournament_synthetic_v6(np.zeros((148, 6)), _calendar(148))
    assert called is False


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p.update(status="accepted"),
        lambda p: p["severity_counts"].update(P1=0),
        lambda p: p["verdict"].update(v6_exact_package_accepted_as_synthetic_executor_foundation=True),
        lambda p: p["verdict"].update(v6_ready_for_inference_or_power_work=True),
        lambda p: p["preserved_authority"].update(source_or_outcome_value_access_authorized=True),
        lambda p: p["preserved_authority"].update(trades_authorized=True),
    ],
)
def test_rebound_review_cannot_be_semantically_weakened(mutation) -> None:
    payload = __import__("json").loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    mutation(payload)
    with pytest.raises(review.StrategicTournamentV6ReviewError):
        review.validate_strategic_tournament_v6_review(
            copy.deepcopy(payload), require_exact_canonical=False, verify_bound_files=False,
        )


def test_review_files_are_ascii_and_path_is_exact() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert review.DEFAULT_PATH == review.REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v6-independent-review-2026-08-08.json"
