from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from app.fund_policy.strategic_tournament_v11_low_data import (
    CANONICAL_FILE_SHA256,
    EXPECTED_KERNEL_SHA256,
    EXPECTED_SCHEDULE_SHA256,
    PREREGISTRATION_PATH,
    StrategicTournamentV11LowDataValidationError,
    load_canonical_preregistration,
    strict_json_loads,
    validate_preregistration,
    validate_preregistration_semantics,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _document():
    return load_canonical_preregistration(repo_root=REPO_ROOT)


def _write_variant(tmp_path: Path, raw: bytes) -> None:
    path = tmp_path / PREREGISTRATION_PATH
    path.parent.mkdir(parents=True)
    path.write_bytes(raw)


def test_exact_low_data_package_binds_accepted_reviews_and_validates():
    document = validate_preregistration(repo_root=REPO_ROOT)
    raw = (REPO_ROOT / PREREGISTRATION_PATH).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == CANONICAL_FILE_SHA256
    assert document["bindings"]["accepted_v10_independent_review"]["sha256"] == (
        "be828322ec0885c3dd24c62f43b26a4fbd9843ed01c059a412355d6fd2efe5d6"
    )
    assert document["bindings"]["exact_date_v2_independent_review"]["sha256"] == (
        "d98182d5eb4d880a8b64631c6979d26ed390f22344d59b5094843087276c7952"
    )
    assert document["runtime_closure"]["kernel_sha256"] == EXPECTED_KERNEL_SHA256


def test_schedule_is_exact_N148_three_fold_v4_data():
    entry = _document()["canonical_schedule_registry"]["entries"][0]
    schedule = entry["schedule"]
    assert entry["n_returns"] == 148
    assert entry["fold_contract_version"] == "v4"
    assert entry["schedule_sha256"] == EXPECTED_SCHEDULE_SHA256
    assert [fold["outer_validation_return_interval"] for fold in schedule["outer"]["folds"]] == [
        [76, 88], [88, 100], [100, 112],
    ]
    assert [fold["outer_validation_return_interval"] for fold in schedule["final"]["folds"]] == [
        [100, 106], [106, 112],
    ]
    assert schedule["outer"]["holdout_return_cell_interval"] == [112, 148]


@pytest.mark.parametrize(
    "raw",
    [b'{"a":1,"a":2}', b'{"outer":{"fold":1,"fold":2}}', b'{"x":1e999}'],
)
def test_strict_parser_rejects_duplicate_keys_and_nonfinite_conversion(raw):
    with pytest.raises(StrategicTournamentV11LowDataValidationError):
        strict_json_loads(raw)


def test_full_file_authentication_rejects_byte_drift(tmp_path):
    raw = (REPO_ROOT / PREREGISTRATION_PATH).read_bytes()
    document = json.loads(raw)
    variants = [
        raw + b"\n",
        raw.replace(b"{\n", b'{\n  "schema_version": "attacked",\n', 1),
        (json.dumps({key: document[key] for key in reversed(document)}, indent=2) + "\n").encode(),
        raw.replace(b'"n_returns": 148', b'"n_returns": 148.0', 1),
    ]
    for index, variant in enumerate(variants):
        root = tmp_path / str(index)
        _write_variant(root, variant)
        with pytest.raises(
            StrategicTournamentV11LowDataValidationError,
            match="full-file hash mismatch",
        ):
            load_canonical_preregistration(repo_root=root)


def test_symlink_and_fifo_are_rejected_without_blocking(tmp_path):
    raw = (REPO_ROOT / PREREGISTRATION_PATH).read_bytes()
    target = tmp_path / "target.json"
    target.write_bytes(raw)
    symlink_root = tmp_path / "symlink"
    path = symlink_root / PREREGISTRATION_PATH
    path.parent.mkdir(parents=True)
    path.symlink_to(target)
    with pytest.raises(StrategicTournamentV11LowDataValidationError, match="symlink rejected"):
        load_canonical_preregistration(repo_root=symlink_root)

    fifo_root = tmp_path / "fifo"
    fifo = fifo_root / PREREGISTRATION_PATH
    fifo.parent.mkdir(parents=True)
    os.mkfifo(fifo)
    with pytest.raises(StrategicTournamentV11LowDataValidationError, match="not a regular file"):
        load_canonical_preregistration(repo_root=fifo_root)


@pytest.mark.parametrize(
    "mutator",
    [
        lambda d: d["design_identity"].update(outer_fold_count=5),
        lambda d: d["design_identity"].update(five_fold_equivalence_claimed=True),
        lambda d: d["claim_family"]["forbidden_claims"].remove("expected_real_world_outperformance"),
        lambda d: d["fresh_synthetic_power_protocol"].update(required_before_any_empirical_use=False),
        lambda d: d["higher_stability_gates"].update(thresholds_passed=True),
        lambda d: d["canonical_schedule_registry"]["entries"][0].update(n_returns=149),
        lambda d: d["unresolved_gates"].update(fresh_synthetic_power_passed=True),
        lambda d: d["authority"].update(inference_authorized=True),
        lambda d: d["authority"].update(allocation_authorized=True),
    ],
)
def test_semantic_weakening_fails_closed(mutator):
    document = copy.deepcopy(_document())
    mutator(document)
    with pytest.raises(StrategicTournamentV11LowDataValidationError):
        validate_preregistration_semantics(document)


def test_v11_does_not_modify_or_replace_v10():
    assert hashlib.sha256((REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v10-2026-08-08.json").read_bytes()).hexdigest() == (
        "882e55901d5e2d065737943d06c57c58fde6f73c7a18ff6e71f9c065f309342c"
    )
    assert hashlib.sha256((REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v10-independent-review-2026-08-08.json").read_bytes()).hexdigest() == (
        "be828322ec0885c3dd24c62f43b26a4fbd9843ed01c059a412355d6fd2efe5d6"
    )
