from __future__ import annotations

import builtins
import calendar
import copy
import hashlib
import json
from datetime import date
from types import MappingProxyType

import numpy as np
import pytest

from app.fund_policy import strategic_tournament_kernel_v7 as v7
from app.fund_policy import strategic_tournament_kernel_v8 as kernel
from app.fund_policy import strategic_tournament_v8_review as review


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
        _labels(count), source_kind="synthetic_test_fixture", source_artifact_sha256=marker * 64,
    )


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
        (float(event["net_return"]),), bool(event["valid"]), event["failure_reason"], (event,),
    )
    family = v7.FamilyResult("fixed_policy", True, 0.02, ("config",), ("path",), None)
    return v7.TournamentResult(
        True, 1, "a" * 64, MappingProxyType({"fixed_policy": family}),
        "fixed_policy", "config", "path", MappingProxyType({"path": path}), (event,), None,
    )


def test_review_validates_and_preserves_zero_authority() -> None:
    assert review.load_and_validate_strategic_tournament_v8_review() == {
        "valid": True,
        "verdict": "strategic_tournament_v8_exact_package_rejected",
        "P0_findings": 0,
        "P1_findings": 1,
        "P2_findings": 1,
        "economic_digest_accepted": True,
        "cache_certificate_accepted": True,
        "exact_eligible_months": 148,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }
    assert all(
        value is False
        for key, value in review.EXPECTED_AUTHORITY.items()
        if key != "synthetic_non_empirical_testing_only"
    )


def test_review_binds_exact_v8_package_and_dependencies() -> None:
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    assert set(payload["bindings"]) == set(review.EXPECTED_BINDINGS)
    for binding in payload["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_scheduler_has_no_defaults_or_closure_but_nested_global_attack_passes_verification(monkeypatch: pytest.MonkeyPatch) -> None:
    function = kernel._internal_strategic_schedules
    assert function.__defaults__ is None and function.__kwdefaults__ is None and function.__closure__ is None
    contract = _calendar(172)
    kernel._cached_schedule_bytes.cache_clear()
    canonical, _, canonical_sha = kernel.generated_authenticated_schedules(contract)

    def attacked_range(*args):
        result = builtins.range(*args)
        return builtins.range(4) if len(args) == 1 and args[0] == 5 else result

    monkeypatch.setattr(kernel, "range", attacked_range, raising=False)
    kernel._cached_schedule_bytes.cache_clear()
    try:
        kernel.verify_internal_scheduler_runtime()
        attacked, _, attacked_sha = kernel.generated_authenticated_schedules(contract)
    finally:
        kernel._cached_schedule_bytes.cache_clear()
    assert len(canonical["folds"]) == 5 and len(attacked["folds"]) == 4
    assert canonical_sha == "399b7da595612b0a5511fdb7effd8079dcf44c8a7194107049ad2b7b3a25b4cb"
    assert attacked_sha == "b72bfac40e3105683e35527a866fdaf97331b7834d2e4e2f42ed261ade75d372"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("timestamp", "2020-02-29"),
        ("information_return_interval", [0, 2]),
        ("pretrade_holdings", (0.2, 0.1, 0.3, 0.1, 0.1, 0.2)),
        ("target_holdings", (0.1, 0.2, 0.3, 0.1, 0.1, 0.2)),
        ("post_return_holdings", (0.1, 0.1, 0.3, 0.2, 0.1, 0.2)),
        ("turnover", 0.2), ("cost", 0.0006), ("net_return", 0.011),
        ("score", 0.03), ("selected", True), ("valid", False),
        ("failure_reason", "failed"),
    ],
)
def test_complete_digest_commits_to_economic_and_status_fields(field, value) -> None:
    assert kernel.complete_replay_digest_v8(_result()) != kernel.complete_replay_digest_v8(_result(**{field: value}))


def test_float_canonicalization_is_typed_exact_and_nonfinite_explicit() -> None:
    encode = kernel._canonicalize
    assert encode(1) != encode(1.0)
    assert encode(0.0) != encode(-0.0)
    assert encode(0.1) == {"float": float(0.1).hex()}
    assert encode(float("nan")) == {"float": "nan"}
    assert encode(float("inf")) == {"float": "+inf"}
    assert encode(float("-inf")) == {"float": "-inf"}


def test_projection_cache_certificate_is_truthful() -> None:
    raw = np.asarray((1.483201327290904, -0.5836053673820685, 0.3286567804331062, 0.4817341354374046, -0.729240327257855, 3.2011468234655154))
    workspace = kernel.ProjectionWorkspaceV8()
    first_weights, first = kernel.project_target_with_certificate(raw, kernel.INITIAL_HOLDINGS, workspace=workspace)
    second_weights, second = kernel.project_target_with_certificate(raw, kernel.INITIAL_HOLDINGS, workspace=workspace)
    assert np.array_equal(first_weights, second_weights)
    assert first.provenance == "computed" and second.provenance == "cache_hit"
    assert first.iterations == second.iterations == 72
    assert first.primal_violation == second.primal_violation
    assert first.iterate_residual == second.iterate_residual
    assert first.correction_residual == second.correction_residual
    assert first.original_certificate_sha256 == second.original_certificate_sha256


def test_cached_uncached_full_and_compact_equivalence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(v7, "estimate_target", lambda *args, **kwargs: kernel.INITIAL_HOLDINGS.copy())
    matrix = np.zeros((172, 6))
    contract = _calendar(172, "1")
    cached = kernel.execute_tournament_synthetic_v8(matrix, contract, cache_enabled=True)
    uncached = kernel.execute_tournament_synthetic_v8(matrix, contract, cache_enabled=False)
    expected = kernel.complete_replay_digest_v8(cached)
    assert kernel.complete_replay_digest_v8(uncached) == expected
    compact = kernel.execute_compact_batch_v8((matrix,), (contract,), workers=1, backend="serial")
    assert compact.records[0].complete_replay_sha256 == expected


def test_N148_remains_fail_closed_before_target_estimation(monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    def target(*args, **kwargs):
        nonlocal called
        called = True
        return kernel.INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(v7, "estimate_target", target)
    with pytest.raises(kernel.KernelV8Error, match="3 of 5 required outer folds"):
        kernel.execute_tournament_synthetic_v8(np.zeros((148, 6)), _calendar(148, "2"))
    assert called is False


def test_benchmark_reports_observation_without_practicality_or_extrapolation_claim() -> None:
    report = kernel.benchmark_runtime_v8(
        (np.zeros((148, 6)),), (_calendar(148, "3"),),
        workers=1, backend="serial", maximum_batch_size=1,
    )
    assert report.elapsed_seconds >= 0.0 and report.seconds_per_replication is not None
    assert report.calibration_practicality_claim is False
    assert report.extrapolation_authorized is False


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p.update(status="accepted"),
        lambda p: p["severity_counts"].update(P1=0),
        lambda p: p["findings"]["F01_internal_scheduler_authentication_does_not_bind_nested_global_resolution"].update(runtime_verification_passed=False),
        lambda p: p["calendar_blocker"].update(current_execution_authorized=True),
        lambda p: p["verdict"].update(v8_exact_package_accepted_as_synthetic_executor_foundation=True),
        lambda p: p["verdict"].update(v8_ready_for_inference_power_or_calibration=True),
        lambda p: p["preserved_authority"].update(source_or_outcome_value_access_authorized=True),
        lambda p: p["preserved_authority"].update(trades_authorized=True),
    ],
)
def test_rebound_review_cannot_be_semantically_weakened(mutation) -> None:
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    mutation(payload)
    with pytest.raises(review.StrategicTournamentV8ReviewError):
        review.validate_strategic_tournament_v8_review(
            copy.deepcopy(payload), require_exact_canonical=False, verify_bound_files=False,
        )


def test_review_files_are_ascii_and_path_is_exact() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert review.DEFAULT_PATH == review.REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v8-independent-review-2026-08-08.json"
