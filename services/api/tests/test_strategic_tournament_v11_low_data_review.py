from __future__ import annotations

import calendar
import copy
import hashlib
import inspect
import json
import os
from datetime import date
from types import MappingProxyType

import numpy as np
import pytest

from app.fund_policy import strategic_tournament_kernel_v7 as v7
from app.fund_policy import strategic_tournament_kernel_v10 as kernel_v10
from app.fund_policy import strategic_tournament_v11_low_data as validator
from app.fund_policy import strategic_tournament_kernel_v11_low_data as kernel
from app.fund_policy import strategic_tournament_v11_low_data_review as review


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
        source_artifact_sha256=hashlib.sha256(f"v11-review:{count}:{marker}".encode()).hexdigest(),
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


def _artifact_at(root, raw: bytes):
    path = root / validator.PREREGISTRATION_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return path


def test_review_validates_exact_bindings_narrow_acceptance_and_zero_authority() -> None:
    assert review.load_and_validate_strategic_tournament_v11_low_data_review() == {
        "valid": True,
        "verdict": "v11_low_data_accepted_as_synthetic_research_executor_only",
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 3,
        "exact_N": 148,
        "outer_folds": 3,
        "five_fold_equivalence": False,
        "fresh_power_blocked": True,
        "empirical_authority": False,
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
        if key != "synthetic_integrity_testing_only"
    )


def test_every_exact_fold_v4_schedule_boundary_is_independently_checked() -> None:
    document = validator.load_canonical_preregistration(repo_root=review.REPO_ROOT)
    entry = document["canonical_schedule_registry"]["entries"][0]
    outer, final = entry["schedule"]["outer"], entry["schedule"]["final"]
    assert entry["n_returns"] == 148 and entry["fold_contract_version"] == "v4"
    assert entry["schedule_sha256"] == "c02faeb17724ca6cf333a2a5beb2ab7f0137cc85286e1a500c4ead397e9908da"
    expected_outer = (
        ([0, 74], [74, 75], [75, 76], [76, 88], [88, 89], 89),
        ([0, 76], [86, 87], [87, 88], [88, 100], [100, 101], 101),
        ([0, 88], [98, 99], [99, 100], [100, 112], [112, 113], 113),
    )
    expected_outer_inner = (
        (([0, 60], [60, 61], [61, 62], [62, 68], [68, 69], 69), ([0, 62], [66, 67], [67, 68], [68, 74], [74, 75], 75)),
        (([0, 62], [62, 63], [63, 64], [64, 70], [70, 71], 71), ([0, 64], [68, 69], [69, 70], [70, 76], [76, 77], 77)),
        (([0, 74], [74, 75], [75, 76], [76, 82], [82, 83], 83), ([0, 76], [80, 81], [81, 82], [82, 88], [88, 89], 89)),
    )
    expected_final = (
        ([0, 98], [98, 99], [99, 100], [100, 106], [106, 107], 107),
        ([0, 100], [104, 105], [105, 106], [106, 112], [112, 113], 113),
    )
    expected_final_inner = (
        (([0, 84], [84, 85], [85, 86], [86, 92], [92, 93], 93), ([0, 86], [90, 91], [91, 92], [92, 98], [98, 99], 99)),
        (([0, 86], [86, 87], [87, 88], [88, 94], [94, 95], 95), ([0, 88], [92, 93], [93, 94], [94, 100], [100, 101], 101)),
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

    assert tuple(outer_tuple(fold) for fold in outer["folds"]) == expected_outer
    assert tuple(tuple(inner_tuple(item) for item in fold["inner_schedule_recomputed_for_this_outer_fold"]) for fold in outer["folds"]) == expected_outer_inner
    assert tuple(outer_tuple(fold) for fold in final["folds"]) == expected_final
    assert tuple(tuple(inner_tuple(item) for item in fold["inner_schedule_recomputed_for_this_outer_fold"]) for fold in final["folds"]) == expected_final_inner
    assert outer["return_cell_domain"] == final["return_cell_domain"] == [0, 148]
    assert outer["champion_freeze_boundary"] == final["champion_freeze_boundary"] == 112
    assert outer["holdout_return_cell_interval"] == final["holdout_return_cell_interval"] == [112, 148]


def test_final_selection_and_holdout_are_isolated_under_opposite_holdouts(monkeypatch: pytest.MonkeyPatch) -> None:
    def adaptive_target(configuration, rows, previous, *, workspace=None):
        del configuration, previous, workspace
        result = kernel.INITIAL_HOLDINGS.copy()
        if len(rows) > 112:
            shift = 0.01 if float(rows[112:].sum()) >= 0 else -0.01
            result[1] += shift
            result[2] -= shift
        return result

    monkeypatch.setattr(v7, "estimate_target", adaptive_target)
    pre_holdout = np.random.Generator(np.random.PCG64DXSM(1111)).normal(0.001, 0.01, (112, 6))
    positive = np.vstack((pre_holdout, np.full((36, 6), 0.02)))
    negative = np.vstack((pre_holdout, np.full((36, 6), -0.02)))
    first = kernel.execute_tournament_synthetic_v11_low_data(positive, _calendar(148, "positive"))
    second = kernel.execute_tournament_synthetic_v11_low_data(negative, _calendar(148, "negative"))
    assert first.frozen_family_id == second.frozen_family_id
    assert first.final_configuration_id == second.final_configuration_id
    assert dict(first.family_results) == dict(second.family_results)
    assert kernel.complete_replay_digest_v11_low_data(first) != kernel.complete_replay_digest_v11_low_data(second)
    selection_paths = [path for path in first.paths.values() if "holdout" not in path.phase]
    holdout_paths = [path for path in first.paths.values() if "holdout" in path.phase]
    assert selection_paths and all(path.interval[1] <= 112 for path in selection_paths)
    assert len(holdout_paths) == 1 and holdout_paths[0].interval == (112, 148)
    assert all(
        event["information_return_interval"][1] <= event["month_index"]
        for event in holdout_paths[0].ledger
    )


@pytest.mark.parametrize(
    "raw",
    [
        b'{"a":1,"a":2}',
        b'{"a":[{"b":{"c":1,"c":2}}]}',
        b'{"a":1,"\\u0061":2}',
        b'{"x":1e999}',
        b'{"x":NaN}',
    ],
)
def test_v10_strict_parser_security_is_preserved(raw: bytes) -> None:
    with pytest.raises(validator.StrategicTournamentV11LowDataValidationError):
        validator.strict_json_loads(raw)


def test_v10_FIFO_size_symlink_and_exact_byte_security_is_preserved(tmp_path) -> None:
    source = review.REPO_ROOT / review.EXPECTED_BINDINGS["v11_preregistration"][0]
    raw = source.read_bytes()
    fifo_root = tmp_path / "fifo"
    fifo = fifo_root / validator.PREREGISTRATION_PATH
    fifo.parent.mkdir(parents=True)
    os.mkfifo(fifo)
    with pytest.raises(validator.StrategicTournamentV11LowDataValidationError, match="not a regular file"):
        validator.load_canonical_preregistration(repo_root=fifo_root)
    symlink_root = tmp_path / "symlink"
    symlink = symlink_root / validator.PREREGISTRATION_PATH
    symlink.parent.mkdir(parents=True)
    symlink.symlink_to(source)
    with pytest.raises(validator.StrategicTournamentV11LowDataValidationError, match="symlink rejected"):
        validator.load_canonical_preregistration(repo_root=symlink_root)
    oversized_root = tmp_path / "oversized"
    oversized = _artifact_at(oversized_root, b"x" * (validator.MAXIMUM_ARTIFACT_BYTES + 1))
    assert oversized.stat().st_size > validator.MAXIMUM_ARTIFACT_BYTES
    with pytest.raises(validator.StrategicTournamentV11LowDataValidationError, match="size is outside bound"):
        validator.load_canonical_preregistration(repo_root=oversized_root)
    drift_root = tmp_path / "drift"
    _artifact_at(drift_root, raw + b"\n")
    with pytest.raises(validator.StrategicTournamentV11LowDataValidationError, match="full-file hash mismatch"):
        validator.load_canonical_preregistration(repo_root=drift_root)


@pytest.mark.parametrize("attack", ["duplicate", "schedule", "whitespace", "key_order", "number"])
def test_schedule_and_parser_mutations_fail_on_executor_path_before_target(
    attack: str, tmp_path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = review.REPO_ROOT / review.EXPECTED_BINDINGS["v11_preregistration"][0]
    raw = source.read_bytes()
    document = json.loads(raw)
    if attack == "duplicate":
        attacked = raw.replace(b"{\n", b'{\n  "schema_version": "attacked",\n', 1)
    elif attack == "schedule":
        document["canonical_schedule_registry"]["entries"][0]["schedule"]["outer"]["folds"][0]["outer_validation_return_interval"] = [75, 87]
        attacked = (json.dumps(document, indent=2, ensure_ascii=True) + "\n").encode("ascii")
    elif attack == "whitespace":
        attacked = raw + b"\n"
    elif attack == "key_order":
        attacked = (json.dumps({key: document[key] for key in reversed(tuple(document))}, indent=2, ensure_ascii=True) + "\n").encode("ascii")
    else:
        attacked = raw.replace(b'"n_returns": 148', b'"n_returns": 148.0', 1)
    _artifact_at(tmp_path, attacked)
    target_called = False

    def target(*args, **kwargs):
        nonlocal target_called
        target_called = True
        return kernel.INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(kernel, "_repository_root", lambda: tmp_path)
    monkeypatch.setattr(v7, "estimate_target", target)
    with pytest.raises(validator.StrategicTournamentV11LowDataValidationError, match="full-file hash mismatch"):
        kernel.execute_tournament_synthetic_v11_low_data(np.zeros((148, 6)), _calendar(148, attack))
    assert target_called is False


@pytest.mark.parametrize("count", [1, 147, 149, 172, 1000])
def test_exact_N148_only_and_no_arbitrary_schedule_surface(count: int) -> None:
    with pytest.raises(kernel.KernelV11LowDataError, match="exactly N=148"):
        kernel.authenticated_schedule_data(_calendar(count))
    assert tuple(inspect.signature(kernel.authenticated_schedule_data).parameters) == ("contract",)
    assert "asserted_schedule" not in inspect.signature(kernel.execute_tournament_synthetic_v11_low_data).parameters


def test_v10_projection_cache_digest_and_float_semantics_are_preserved() -> None:
    raw = np.asarray((1.483201327290904, -0.5836053673820685, 0.3286567804331062, 0.4817341354374046, -0.729240327257855, 3.2011468234655154))
    workspace = kernel.ProjectionWorkspaceV10()
    first_weights, first = kernel.project_target_with_certificate(raw, kernel.INITIAL_HOLDINGS, workspace=workspace)
    second_weights, second = kernel.project_target_with_certificate(raw, kernel.INITIAL_HOLDINGS, workspace=workspace)
    assert first_weights == pytest.approx((0.15, 0.02, 0.38, 0.10, 0.0, 0.35), abs=7e-11)
    assert np.array_equal(first_weights, second_weights)
    assert first.provenance == "computed" and second.provenance == "cache_hit"
    assert first.original_certificate_sha256 == second.original_certificate_sha256
    baseline = _result()
    assert kernel.complete_replay_digest_v11_low_data(baseline) == kernel_v10.complete_replay_digest_v10(baseline)
    assert kernel_v10._canonicalize(1) != kernel_v10._canonicalize(1.0)
    assert kernel_v10._canonicalize(0.0) != kernel_v10._canonicalize(-0.0)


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
def test_v10_complete_digest_commitment_is_preserved(field, value) -> None:
    assert kernel.complete_replay_digest_v11_low_data(_result()) != kernel.complete_replay_digest_v11_low_data(
        _result(**{field: value})
    )


def test_v10_cache_and_candidate_failure_semantics_are_preserved(monkeypatch: pytest.MonkeyPatch) -> None:
    matrix = np.zeros((148, 6))
    contract = _calendar(148, "cache")
    monkeypatch.setattr(v7, "estimate_target", _fast_target)
    cached = kernel.execute_tournament_synthetic_v11_low_data(matrix, contract, cache_enabled=True)
    uncached = kernel.execute_tournament_synthetic_v11_low_data(matrix, contract, cache_enabled=False)
    assert kernel.complete_replay_digest_v11_low_data(cached) == kernel.complete_replay_digest_v11_low_data(uncached)
    failed_id = "fixed_policy__member_id=defensive_real_asset_balance"

    def selectively_failed(configuration, rows, previous, *, workspace=None):
        del rows, previous, workspace
        if configuration.configuration_id == failed_id:
            raise kernel.KernelV11LowDataError("forced-invalid-candidate")
        return kernel.INITIAL_HOLDINGS.copy()

    monkeypatch.setattr(v7, "estimate_target", selectively_failed)
    failed = kernel.execute_tournament_synthetic_v11_low_data(matrix, _calendar(148, "failure"))
    events = [
        event for event in failed.ledger
        if event["phase"] == "outer_inner_selection" and event["configuration_id"] == failed_id
    ]
    assert len(events) == 3
    assert all(not event["selected"] and not event["valid"] for event in events)
    assert all(event["score"] is None and event["failure_reason"] == "forced-invalid-candidate" for event in events)


def test_claim_power_and_stability_boundaries_are_narrow_and_still_closed() -> None:
    document = validator.load_canonical_preregistration(repo_root=review.REPO_ROOT)
    claim = document["claim_family"]
    power = document["fresh_synthetic_power_protocol"]
    stability = document["higher_stability_gates"]
    assert claim["name"] == "three_fold_low_data_synthetic_selection_stability"
    assert "equivalent_to_or_better_than_five_fold_v10" in claim["forbidden_claims"]
    assert document["design_identity"]["five_fold_v10_replaced"] is False
    assert document["design_identity"]["five_fold_equivalence_claimed"] is False
    assert power["required_before_any_empirical_use"] is True
    assert power["calibration_or_power_currently_authorized"] is False
    assert stability["all_thresholds_jointly_required"] is True
    assert stability["thresholds_passed"] is False
    for missing in (
        "null_DGP_definitions", "alternative_DGP_definitions", "minimum_effect_values",
        "test_statistic", "rejection_rule", "seed_policy", "cross_DGP_pass_rule",
    ):
        assert missing not in power
    for missing in ("block_perturbation_generator", "joint_gate_evaluator"):
        assert missing not in stability
    assert all(value is False for value in document["unresolved_gates"].values())


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p.update(status="empirically_accepted"),
        lambda p: p["severity_counts"].update(P1=1),
        lambda p: p["verified_components"].update(five_fold_equivalence_claimed=True),
        lambda p: p["findings"]["F01_fresh_power_gate_is_a_threshold_envelope_not_yet_an_executable_preregistration"].update(present_and_closed=False),
        lambda p: p["verdict"].update(v11_accepted_as_replacement_for_five_fold_v10=True),
        lambda p: p["verdict"].update(v11_ready_for_fresh_power_execution=True),
        lambda p: p["verdict"].update(v11_ready_for_empirical_use_inference_or_admission=True),
        lambda p: p["preserved_authority"].update(allocation_authorized=True),
        lambda p: p["preserved_authority"].update(trades_authorized=True),
    ],
)
def test_review_cannot_be_weakened_post_hoc(mutation) -> None:
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    mutation(payload)
    with pytest.raises(review.StrategicTournamentV11LowDataReviewError):
        review.validate_strategic_tournament_v11_low_data_review(
            copy.deepcopy(payload), require_exact_canonical=False, verify_bound_files=False,
        )


@pytest.mark.parametrize(
    "mutator",
    [
        lambda d: d["design_identity"].update(five_fold_equivalence_claimed=True),
        lambda d: d["claim_family"]["forbidden_claims"].remove("expected_real_world_outperformance"),
        lambda d: d["fresh_synthetic_power_protocol"].update(calibration_or_power_currently_authorized=True),
        lambda d: d["higher_stability_gates"].update(thresholds_passed=True),
        lambda d: d["unresolved_gates"].update(fresh_synthetic_power_passed=True),
        lambda d: d["authority"].update(inference_authorized=True),
    ],
)
def test_preregistration_cannot_be_weakened_post_hoc(mutator) -> None:
    document = validator.load_canonical_preregistration(repo_root=review.REPO_ROOT)
    mutator(document)
    with pytest.raises(validator.StrategicTournamentV11LowDataValidationError):
        validator.validate_preregistration_semantics(copy.deepcopy(document))


def test_review_files_are_ascii_and_path_is_exact() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert review.DEFAULT_PATH == review.REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v11-low-data-independent-review-2026-08-08.json"
