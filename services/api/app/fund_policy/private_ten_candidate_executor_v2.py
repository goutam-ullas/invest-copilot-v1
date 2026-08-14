"""Single-entry exact private executor with quarantined, recoverable publication."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft202012Validator

from app.fund_policy import lower_data_ten_candidate_kernel_v3 as kernel
from app.fund_policy import private_evidence_reader_kernel_v3 as reader
from app.fund_policy.private_execution_gate_v2 import (
    COMMIT_PATH,
    EXPECTED_INPUT_SHA256,
    claim_or_recover_execution,
    validate_accepted_private_access_gate,
)


REPO_ROOT = Path(__file__).resolve().parents[4]
PRIVATE_INPUT_PATH = reader.PRIVATE_PATH
PRIVATE_BUNDLE_PATH = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/stage4-ten-candidate-results-v2/staged-bundle.json"
PRIVATE_RESULT_PATH = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/stage4-ten-candidate-results-v2/result.json"
PUBLIC_RECEIPT_PATH = REPO_ROOT / "docs/fund/stage4-ten-candidate-execution-receipt-v2-2026-08-08.json"
EXPECTED_BYTES = 63_884
PRIVATE_RESULT_SCHEMA_PATH = REPO_ROOT / "docs/fund/schemas/stage4-ten-candidate-private-result-v2.schema.json"
PUBLIC_RECEIPT_SCHEMA_PATH = REPO_ROOT / "docs/fund/schemas/stage4-ten-candidate-public-receipt-v2.schema.json"


class PrivateTenCandidateExecutorV2Error(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PrivateTenCandidateExecutorV2Error(message)


def _canonical(payload: Mapping[str, Any]) -> bytes:
    try:
        return (json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise PrivateTenCandidateExecutorV2Error("noncanonical result value") from exc


def _read_exact_private_input() -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(PRIVATE_INPUT_PATH, flags)
    except OSError as exc:
        raise PrivateTenCandidateExecutorV2Error("exact private input open failed") from exc
    try:
        metadata = os.fstat(descriptor)
        _require(stat.S_ISREG(metadata.st_mode) and metadata.st_size == EXPECTED_BYTES, "exact private input descriptor differs")
        with os.fdopen(descriptor, "rb", closefd=True) as stream:
            descriptor = -1
            raw = stream.read(EXPECTED_BYTES + 1)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    _require(len(raw) == EXPECTED_BYTES and hashlib.sha256(raw).hexdigest() == EXPECTED_INPUT_SHA256, "exact private input identity differs")
    return raw


def _execute_verified_buffer(raw: bytes) -> dict[str, Any]:
    _require(hashlib.sha256(raw).hexdigest() == EXPECTED_INPUT_SHA256, "unverified private buffer rejected")
    panel = reader._parse_verified_buffer(raw)
    fixture = {
        "dataset_kind": "synthetic_fixture",
        "dataset_id": "synthetic_lower_data_ten_candidate_v3_exact_transport",
        "month_ends": list(panel.month_ends),
        "sleeves": list(kernel.SLEEVES),
        "synthetic_returns": panel.returns.tolist(),
    }
    result = dict(kernel.execute_public_synthetic_equivalence(fixture))
    result["dataset_id"] = f"exact_reviewed_private_evidence_{EXPECTED_INPUT_SHA256}"
    result["source_kind"] = "exact_reviewed_private_evidence"
    result["authority"] = {
        "private_execution_performed": True,
        "result_use_authorized": False,
        "selection_authorized": False,
        "Pareto_authorized": False,
        "trades_authorized": False,
    }
    _validate_result(result)
    return result


def _validate_result(result: Mapping[str, Any]) -> None:
    expected_top = {"status", "dataset_id", "source_kind", "candidates", "nominal_uncertainty", "winner", "ranking", "Pareto_owner_options", "authority"}
    _require(set(result) == expected_top, "result top-level fields differ")
    _require(result["status"] == "attested_in_memory_matrix_diagnostics_only", "result status differs")
    _require(result["dataset_id"] == f"exact_reviewed_private_evidence_{EXPECTED_INPUT_SHA256}" and result["source_kind"] == "exact_reviewed_private_evidence", "result provenance differs")
    _require(result["winner"] is None and result["ranking"] is None and result["Pareto_owner_options"] is None, "selection output opened")
    candidates = result["candidates"]
    expected_names = [f"static_{name}" for name in kernel.ANCHORS] + [f"optimizer_{name}" for name in kernel.ANCHORS]
    _require(isinstance(candidates, list) and [item.get("candidate") for item in candidates] == expected_names, "candidate set differs")
    candidate_keys = {"candidate", "eligible", "failure_reason", "failure_event", "canonical_ledger", "nominal_diagnostics"}
    _require(all(isinstance(item, dict) and set(item) == candidate_keys for item in candidates), "candidate fields differ")
    _require(result["authority"] == {"private_execution_performed": True, "result_use_authorized": False, "selection_authorized": False, "Pareto_authorized": False, "trades_authorized": False}, "result authority differs")
    _canonical(result)


def _read_existing(path: Path) -> bytes | None:
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        return None
    try:
        metadata = os.fstat(descriptor)
        _require(stat.S_ISREG(metadata.st_mode), "existing output is not regular")
        with os.fdopen(descriptor, "rb", closefd=True) as stream:
            descriptor = -1
            return stream.read()
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _publish_no_clobber(path: Path, raw: bytes) -> None:
    existing = _read_existing(path)
    if existing is not None:
        _require(existing == raw, "existing output bytes differ")
        return
    _require(path.is_absolute() and path.parent.is_dir(), "output parent differs")
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        view = memoryview(raw)
        while view:
            written = os.write(descriptor, view)
            _require(written > 0, "output write failed")
            view = view[written:]
        os.fsync(descriptor)
        os.close(descriptor)
        descriptor = -1
        try:
            os.link(temporary, path, follow_symlinks=False)
        except FileExistsError:
            _require(_read_existing(path) == raw, "concurrent output differs")
        directory = os.open(path.parent, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        temporary.unlink(missing_ok=True)


def _receipt(result_raw: bytes, executable_files: Mapping[str, Any]) -> dict[str, Any]:
    receipt = {
        "input_SHA256": EXPECTED_INPUT_SHA256,
        "reader_SHA256": executable_files["reader_parser"]["sha256"],
        "kernel_SHA256": executable_files["candidate_kernel"]["sha256"],
        "executor_SHA256": executable_files["executor"]["sha256"],
        "private_result_schema_SHA256": executable_files["private_result_schema"]["sha256"],
        "public_receipt_schema_SHA256": executable_files["public_receipt_schema"]["sha256"],
        "result_SHA256": hashlib.sha256(result_raw).hexdigest(),
        "authority": {"hash_only_receipt": True, "result_use_authorized": False, "selection_authorized": False, "trades_authorized": False},
    }
    return receipt


def _validated_schema(path: Path, expected_sha256: str) -> Mapping[str, Any]:
    raw = _read_existing(path)
    _require(raw is not None and hashlib.sha256(raw).hexdigest() == expected_sha256, "frozen schema identity differs")
    try:
        schema = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PrivateTenCandidateExecutorV2Error("frozen schema JSON differs") from exc
    Draft202012Validator.check_schema(schema)
    return schema


def _validate_frozen_schemas(result: Mapping[str, Any], receipt: Mapping[str, Any], executable_files: Mapping[str, Any]) -> None:
    result_schema = _validated_schema(PRIVATE_RESULT_SCHEMA_PATH, executable_files["private_result_schema"]["sha256"])
    receipt_schema = _validated_schema(PUBLIC_RECEIPT_SCHEMA_PATH, executable_files["public_receipt_schema"]["sha256"])
    stored_result = json.loads(_canonical(result).decode("ascii"))
    stored_receipt = json.loads(_canonical(receipt).decode("ascii"))
    result_errors = sorted(Draft202012Validator(result_schema).iter_errors(stored_result), key=lambda item: list(item.path))
    receipt_errors = sorted(Draft202012Validator(receipt_schema).iter_errors(stored_receipt), key=lambda item: list(item.path))
    _require(not result_errors, f"private result schema validation failed: {result_errors[0].message if result_errors else ''}")
    _require(not receipt_errors, f"public receipt schema validation failed: {receipt_errors[0].message if receipt_errors else ''}")


def _publish_bundle(bundle: Mapping[str, Any]) -> dict[str, Any]:
    executable_files = validate_accepted_private_access_gate()["executable_files"]
    _require(set(bundle) == {"result", "receipt"}, "staged bundle shape differs")
    result = bundle["result"]
    receipt = bundle["receipt"]
    _validate_result(result)
    result_raw = _canonical(result)
    _require(receipt == _receipt(result_raw, executable_files), "staged receipt differs")
    _validate_frozen_schemas(result, receipt, executable_files)
    receipt_raw = _canonical(receipt)
    _publish_no_clobber(PRIVATE_RESULT_PATH, result_raw)
    _publish_no_clobber(PUBLIC_RECEIPT_PATH, receipt_raw)
    commit = {
        "artifact": "stage4_ten_candidate_execution_commit_v2",
        "private_result_SHA256": hashlib.sha256(result_raw).hexdigest(),
        "public_receipt_SHA256": hashlib.sha256(receipt_raw).hexdigest(),
        "result_use_authorized": False,
        "trades_authorized": False,
    }
    _publish_no_clobber(COMMIT_PATH, _canonical(commit))
    return receipt


def execute_exact_private_once() -> dict[str, Any]:
    """Perform one exact read, or recover publication without rereading."""
    session = claim_or_recover_execution()
    existing_bundle = _read_existing(PRIVATE_BUNDLE_PATH)
    if session["recovery_only"]:
        _require(existing_bundle is not None, "claimed execution has no recoverable bundle; a new reviewed gate is required")
        return _publish_bundle(json.loads(existing_bundle.decode("ascii")))
    _require(existing_bundle is None, "unexpected preexisting private bundle")
    result = _execute_verified_buffer(_read_exact_private_input())
    result_raw = _canonical(result)
    bundle = {"result": result, "receipt": _receipt(result_raw, session["executable_files"])}
    _publish_no_clobber(PRIVATE_BUNDLE_PATH, _canonical(bundle))
    return _publish_bundle(bundle)


__all__ = ["execute_exact_private_once"]
