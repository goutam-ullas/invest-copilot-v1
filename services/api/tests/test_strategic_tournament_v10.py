from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy.strategic_tournament_v10 import (
    CANONICAL_FILE_SHA256,
    EXPECTED_KERNEL_SHA256,
    PREREGISTRATION_PATH,
    StrategicTournamentV10ValidationError,
    load_canonical_preregistration,
    strict_json_loads,
    validate_bound_files,
    validate_preregistration,
    validate_preregistration_semantics,
    validate_schedule_artifact_for_execution,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _document():
    return load_canonical_preregistration(repo_root=REPO_ROOT)


def _write_variant(tmp_path: Path, raw: bytes) -> Path:
    path = tmp_path / PREREGISTRATION_PATH
    path.parent.mkdir(parents=True)
    path.write_bytes(raw)
    return path


def test_exact_v10_bundle_binds_exact_v9_review_and_validates():
    document = validate_preregistration(repo_root=REPO_ROOT)
    path = REPO_ROOT / PREREGISTRATION_PATH
    assert hashlib.sha256(path.read_bytes()).hexdigest() == CANONICAL_FILE_SHA256
    assert document["bindings"]["binding_v9_independent_review"]["sha256"] == (
        "ade18277bea9aef05d957318c4ac257c035f450441033b5537c59bdec5b9dc68"
    )
    assert document["runtime_closure"]["kernel_sha256"] == EXPECTED_KERNEL_SHA256
    assert validate_schedule_artifact_for_execution(repo_root=REPO_ROOT) == document
    validate_bound_files(document, repo_root=REPO_ROOT)


def test_canonical_exact_byte_serialization_is_stable():
    raw = (REPO_ROOT / PREREGISTRATION_PATH).read_bytes()
    document = strict_json_loads(raw)
    assert (json.dumps(document, indent=2, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii") == raw


@pytest.mark.parametrize(
    "raw",
    [
        b'{"a":1,"a":1}',
        b'{"outer":{"fold":1,"fold":1}}',
        b'{"a":{"b":1,"b":2}}',
    ],
)
def test_strict_json_rejects_duplicate_keys_at_every_depth(raw):
    with pytest.raises(StrategicTournamentV10ValidationError, match="duplicate JSON object key"):
        strict_json_loads(raw)


def test_whitespace_duplicate_reordering_and_numeric_drift_fail_full_file_authentication(tmp_path):
    raw = (REPO_ROOT / PREREGISTRATION_PATH).read_bytes()
    document = json.loads(raw)
    reordered = {key: document[key] for key in reversed(tuple(document))}
    variants = {
        "whitespace": raw + b"\n",
        "duplicate": raw.replace(b"{\n", b'{\n  "schema_version": "attacked",\n', 1),
        "reordered": (json.dumps(reordered, indent=2, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii"),
        "numeric": raw.replace(b'"n_returns": 172', b'"n_returns": 172.0', 1),
    }
    for name, variant in variants.items():
        root = tmp_path / name
        _write_variant(root, variant)
        with pytest.raises(StrategicTournamentV10ValidationError, match="full-file hash mismatch"):
            load_canonical_preregistration(repo_root=root)


def test_symlink_substitution_fails_before_parse(tmp_path):
    raw = (REPO_ROOT / PREREGISTRATION_PATH).read_bytes()
    target = tmp_path / "target.json"
    target.write_bytes(raw)
    artifact = tmp_path / PREREGISTRATION_PATH
    artifact.parent.mkdir(parents=True)
    artifact.symlink_to(target)
    with pytest.raises(StrategicTournamentV10ValidationError, match="symlink rejected"):
        load_canonical_preregistration(repo_root=tmp_path)


@pytest.mark.parametrize(
    "mutator",
    [
        lambda d: d["exact_artifact_authentication"].update(raw_hash_before_parse=False),
        lambda d: d["exact_artifact_authentication"].update(duplicate_object_keys_rejected_at_every_depth=False),
        lambda d: d["exact_artifact_authentication"].update(executor_invokes_same_full_file_validator_before_schedule_use=False),
        lambda d: d["canonical_schedule_registry"]["entries"][0].update(n_returns=173),
        lambda d: d["benchmark_contract"].update(calibration_practicality_claim=True),
        lambda d: d["calendar_blocker"].update(current_execution_authorized=True),
        lambda d: d["authority"].update(allocation_authorized=True),
        lambda d: d["bindings"]["binding_v9_independent_review"].update(sha256="0" * 64),
    ],
)
def test_semantic_mutations_fail_closed(mutator):
    document = copy.deepcopy(_document())
    mutator(document)
    with pytest.raises(StrategicTournamentV10ValidationError):
        validate_preregistration_semantics(document)
