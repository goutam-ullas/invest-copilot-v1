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
from app.fund_policy import strategic_tournament_kernel_v9 as kernel
from app.fund_policy import strategic_tournament_v9_review as review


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
        source_artifact_sha256=hashlib.sha256(f"v9-review:{count}:{marker}".encode()).hexdigest(),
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


def _strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def test_review_validates_binds_exact_v9_and_preserves_zero_authority() -> None:
    assert review.load_and_validate_strategic_tournament_v9_review() == {
        "valid": True,
        "verdict": "strategic_tournament_v9_exact_package_rejected",
        "P0_findings": 0,
        "P1_findings": 1,
        "P2_findings": 1,
        "exact_schedule_content_accepted": True,
        "immutable_schedule_authentication_accepted": False,
        "exact_eligible_months": 148,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    assert set(payload["bindings"]) == set(review.EXPECTED_BINDINGS)
    for binding in payload["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]
    assert all(
        value is False
        for key, value in review.EXPECTED_AUTHORITY.items()
        if key != "synthetic_non_empirical_testing_only"
    )


def test_canonical_JSON_is_strict_and_every_fold_v4_boundary_is_independently_checked() -> None:
    source = review.REPO_ROOT / review.EXPECTED_BINDINGS["v9_preregistration"][0]
    document = json.loads(source.read_text(encoding="ascii"), object_pairs_hook=_strict_object)
    entry = document["canonical_schedule_registry"]["entries"][0]
    outer = entry["schedule"]["outer"]
    final = entry["schedule"]["final"]
    assert entry["n_returns"] == 172 and entry["fold_contract_version"] == "v4"
    assert entry["schedule_sha256"] == "399b7da595612b0a5511fdb7effd8079dcf44c8a7194107049ad2b7b3a25b4cb"
    assert outer["return_cell_domain"] == final["return_cell_domain"] == [0, 172]
    assert outer["holdout_return_cell_interval"] == final["holdout_return_cell_interval"] == [136, 172]
    assert outer["champion_freeze_boundary"] == final["champion_freeze_boundary"] == 136
    outer_expected = (
        ([0, 74], [74, 75], [75, 76], [76, 88], [88, 89], 89),
        ([0, 76], [86, 87], [87, 88], [88, 100], [100, 101], 101),
        ([0, 88], [98, 99], [99, 100], [100, 112], [112, 113], 113),
        ([0, 100], [110, 111], [111, 112], [112, 124], [124, 125], 125),
        ([0, 112], [122, 123], [123, 124], [124, 136], [136, 137], 137),
    )
    outer_inner_expected = (
        (([0, 60], [60, 61], [61, 62], [62, 68], [68, 69], 69), ([0, 62], [66, 67], [67, 68], [68, 74], [74, 75], 75)),
        (([0, 62], [62, 63], [63, 64], [64, 70], [70, 71], 71), ([0, 64], [68, 69], [69, 70], [70, 76], [76, 77], 77)),
        (([0, 74], [74, 75], [75, 76], [76, 82], [82, 83], 83), ([0, 76], [80, 81], [81, 82], [82, 88], [88, 89], 89)),
        (([0, 86], [86, 87], [87, 88], [88, 94], [94, 95], 95), ([0, 88], [92, 93], [93, 94], [94, 100], [100, 101], 101)),
        (([0, 98], [98, 99], [99, 100], [100, 106], [106, 107], 107), ([0, 100], [104, 105], [105, 106], [106, 112], [112, 113], 113)),
    )
    final_expected = (
        ([0, 122], [122, 123], [123, 124], [124, 130], [130, 131], 131),
        ([0, 124], [128, 129], [129, 130], [130, 136], [136, 137], 137),
    )
    final_inner_expected = (
        (([0, 108], [108, 109], [109, 110], [110, 116], [116, 117], 117), ([0, 110], [114, 115], [115, 116], [116, 122], [122, 123], 123)),
        (([0, 110], [110, 111], [111, 112], [112, 118], [118, 119], 119), ([0, 112], [116, 117], [117, 118], [118, 124], [124, 125], 125)),
    )

    def outer_tuple(fold):
        return (
            fold["outer_training_return_interval"], fold["outer_label_overlap_purge_interval"],
            fold["outer_publication_gap_interval"], fold["outer_validation_return_interval"],
            fold["outer_post_validation_embargo_interval"], fold["outer_validation_reusable_at_boundary"],
        )

    def inner_tuple(fold):
        return (
            fold["estimation_return_interval"], fold["label_overlap_purge_interval"],
            fold["publication_gap_interval"], fold["validation_return_interval"],
            fold["post_validation_embargo_interval"], fold["validation_reusable_at_boundary"],
        )

    assert tuple(outer_tuple(fold) for fold in outer["folds"]) == outer_expected
    assert tuple(tuple(inner_tuple(item) for item in fold["inner_schedule_recomputed_for_this_outer_fold"]) for fold in outer["folds"]) == outer_inner_expected
    assert tuple(outer_tuple(fold) for fold in final["folds"]) == final_expected
    assert tuple(tuple(inner_tuple(item) for item in fold["inner_schedule_recomputed_for_this_outer_fold"]) for fold in final["folds"]) == final_inner_expected


@pytest.mark.parametrize("attack", ["whitespace", "duplicate_key"])
def test_runtime_loader_accepts_changed_or_parser_ambiguous_schedule_artifact(
    attack: str, tmp_path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = review.REPO_ROOT / review.EXPECTED_BINDINGS["v9_preregistration"][0]
    canonical = source.read_text(encoding="ascii")
    if attack == "whitespace":
        attacked = canonical + "\n   \n"
    else:
        attacked = canonical.replace(
            '"canonical_schedule_registry": {',
            '"canonical_schedule_registry": {"attacker_schedule": true}, "canonical_schedule_registry": {',
            1,
        )
        with pytest.raises(ValueError, match="duplicate JSON object key"):
            json.loads(attacked, object_pairs_hook=_strict_object)
    target = tmp_path / "attacked-v9.json"
    target.write_text(attacked, encoding="ascii")
    assert hashlib.sha256(target.read_bytes()).hexdigest() != hashlib.sha256(source.read_bytes()).hexdigest()
    monkeypatch.setattr(kernel, "_repository_root", lambda: tmp_path)
    monkeypatch.setattr(kernel, "SCHEDULE_ARTIFACT_PATH", target.relative_to(tmp_path))
    outer, final, digest = kernel.authenticated_schedule_data(_calendar(172, attack))
    assert len(outer["folds"]) == 5 and len(final["folds"]) == 2
    assert digest == "399b7da595612b0a5511fdb7effd8079dcf44c8a7194107049ad2b7b3a25b4cb"


def test_no_runtime_schedule_generation_or_arbitrary_schedule_surface() -> None:
    source = inspect.getsource(kernel)
    signature = inspect.signature(kernel.authenticated_schedule_data)
    execution_signature = inspect.signature(kernel.execute_tournament_synthetic_v9)
    assert tuple(signature.parameters) == ("contract",)
    assert "asserted_schedule" not in execution_signature.parameters
    assert "generated_authenticated_schedules" not in source
    with pytest.raises(TypeError):
        kernel.authenticated_schedule_data(_calendar(172), asserted_schedule={})


@pytest.mark.parametrize("count", [1, 147, 148, 149, 171, 173, 182, 1000])
def test_only_exact_N172_is_admitted_and_N148_fails_before_target(count, monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    def target(*args, **kwargs):
        nonlocal called
        called = True
        return kernel.INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(v7, "estimate_target", target)
    message = "3 of 5 required outer folds" if count == 148 else "no separately generated and reviewed"
    with pytest.raises(kernel.KernelV9Error, match=message):
        kernel.execute_tournament_synthetic_v9(np.zeros((count, 6)), _calendar(count))
    assert called is False


def test_v8_projection_numerics_and_truthful_cache_certificate_are_preserved() -> None:
    raw = np.asarray((1.483201327290904, -0.5836053673820685, 0.3286567804331062, 0.4817341354374046, -0.729240327257855, 3.2011468234655154))
    expected = np.asarray((0.15, 0.02, 0.38, 0.10, 0.0, 0.35))
    workspace = kernel.ProjectionWorkspaceV9()
    first_weights, first = kernel.project_target_with_certificate(raw, kernel.INITIAL_HOLDINGS, workspace=workspace)
    second_weights, second = kernel.project_target_with_certificate(raw, kernel.INITIAL_HOLDINGS, workspace=workspace)
    assert first_weights == pytest.approx(expected, abs=7e-11)
    assert 0.5 * float(np.sum((first_weights - raw) ** 2)) == pytest.approx(5.475475979416473, abs=5e-10)
    assert np.array_equal(first_weights, second_weights)
    assert first.provenance == "computed" and second.provenance == "cache_hit"
    assert first.iterations == second.iterations == 72
    assert first.primal_violation == second.primal_violation
    assert first.iterate_residual == second.iterate_residual
    assert first.correction_residual == second.correction_residual
    assert first.original_certificate_sha256 == second.original_certificate_sha256


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("timestamp", "2020-02-29"), ("information_return_interval", [0, 2]),
        ("pretrade_holdings", (0.2, 0.1, 0.3, 0.1, 0.1, 0.2)),
        ("target_holdings", (0.1, 0.2, 0.3, 0.1, 0.1, 0.2)),
        ("post_return_holdings", (0.1, 0.1, 0.3, 0.2, 0.1, 0.2)),
        ("turnover", 0.2), ("cost", 0.0006), ("net_return", 0.011),
        ("score", 0.03), ("selected", True), ("valid", False),
        ("failure_reason", "failed"),
    ],
)
def test_complete_digest_commits_to_economic_identity_and_failure_status(field, value) -> None:
    assert kernel.complete_replay_digest_v9(_result()) != kernel.complete_replay_digest_v9(
        _result(**{field: value})
    )


def test_float_canonicalization_remains_typed_exact_and_explicit() -> None:
    encode = kernel._canonicalize
    assert encode(1) != encode(1.0)
    assert encode(0.0) != encode(-0.0)
    assert encode(0.1) == {"float": float(0.1).hex()}
    assert encode(float("nan")) == {"float": "nan"}
    assert encode(float("inf")) == {"float": "+inf"}
    assert encode(float("-inf")) == {"float": "-inf"}


def test_cached_uncached_full_compact_ledger_and_failure_semantics(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(v7, "estimate_target", _fast_target)
    matrix = np.zeros((172, 6))
    contract = _calendar(172, "equivalence")
    cached = kernel.execute_tournament_synthetic_v9(matrix, contract, cache_enabled=True)
    uncached = kernel.execute_tournament_synthetic_v9(matrix, contract, cache_enabled=False)
    expected = kernel.complete_replay_digest_v9(cached)
    assert kernel.complete_replay_digest_v9(uncached) == expected
    compact = kernel.execute_compact_batch_v9((matrix,), (contract,), workers=1, backend="serial")
    assert compact.records[0].complete_replay_sha256 == expected
    assert len(cached.paths) == 490
    master_month = [event for event in cached.ledger if event["event_type"] == "month"]
    path_month = [event for path in cached.paths.values() for event in path.ledger]
    assert len(master_month) == 3180 and master_month == path_month

    failed_id = "fixed_policy__member_id=defensive_real_asset_balance"

    def selectively_failed(configuration, rows, previous, *, workspace=None):
        del rows, previous, workspace
        if configuration.configuration_id == failed_id:
            raise kernel.KernelV9Error("forced-invalid-candidate")
        return kernel.INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(v7, "estimate_target", selectively_failed)
    failed = kernel.execute_tournament_synthetic_v9(matrix, _calendar(172, "failure"))
    events = [
        event for event in failed.ledger
        if event["phase"] == "outer_inner_selection" and event["configuration_id"] == failed_id
    ]
    assert len(events) == 5
    assert all(not event["selected"] and not event["valid"] for event in events)
    assert all(event["score"] is None and event["failure_reason"] == "forced-invalid-candidate" for event in events)

    monkeypatch.setattr(v7, "estimate_target", _fast_target)
    batch = kernel.execute_tournament_batch_v9(
        (np.full((172, 6), "x"), matrix), (contract, contract), fail_fast=False,
    )
    assert batch.results[0] is None and "synthetic matrix conversion failed" in batch.failures[0]
    assert batch.results[1] is not None and batch.failures[1] is None


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p.update(status="accepted"),
        lambda p: p["severity_counts"].update(P1=0),
        lambda p: p["findings"]["F01_schedule_loader_authenticates_post_parse_value_not_exact_bytes_or_unique_object_keys"].update(duplicate_registry_key_artifact_accepted_by_runtime_loader=False),
        lambda p: p["calendar_blocker"].update(current_execution_authorized=True),
        lambda p: p["verdict"].update(v9_exact_package_accepted_as_synthetic_executor_foundation=True),
        lambda p: p["verdict"].update(v9_ready_for_inference_power_or_calibration=True),
        lambda p: p["preserved_authority"].update(source_or_outcome_value_access_authorized=True),
        lambda p: p["preserved_authority"].update(trades_authorized=True),
    ],
)
def test_review_cannot_be_semantically_weakened(mutation) -> None:
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    mutation(payload)
    with pytest.raises(review.StrategicTournamentV9ReviewError):
        review.validate_strategic_tournament_v9_review(
            copy.deepcopy(payload), require_exact_canonical=False, verify_bound_files=False,
        )


def test_review_files_are_ascii_and_path_is_exact() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert review.DEFAULT_PATH == review.REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v9-independent-review-2026-08-08.json"
