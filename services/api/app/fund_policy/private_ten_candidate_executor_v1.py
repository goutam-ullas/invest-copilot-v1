"""Hash-bound ten-candidate executor, closed until the second gate is accepted."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy.lower_data_ten_candidate_kernel_v3 import (
    execute_authorized_private_matrix,
    execute_public_synthetic_equivalence,
)
from app.fund_policy.private_evidence_reader_kernel_v3 import read_exact_private_panel
from app.fund_policy.private_execution_authority_v1 import mint_private_execution_authority


REPO_ROOT = Path(__file__).resolve().parents[4]
EXECUTOR_PATH = Path(__file__).resolve()
PRIVATE_RESULT_SCHEMA_PATH = REPO_ROOT / "docs/fund/schemas/stage4-ten-candidate-private-result-v1.schema.json"
PUBLIC_RECEIPT_SCHEMA_PATH = REPO_ROOT / "docs/fund/schemas/stage4-ten-candidate-public-receipt-v1.schema.json"
PRIVATE_RESULT_SCHEMA_SHA256 = "1642afaa4effe3ecd18a49db875f60e9b9e7812d9e2a1bfd2eaf5d52ad2a0f07"
PUBLIC_RECEIPT_SCHEMA_SHA256 = "b77d2d85e3e00b1503451d8f24c855c77e995e4accdd2bb209c4db41e701f302"
PRIVATE_INPUT_SHA256 = "55b23421e81940bf6966fcc59cb9df0c36f6617c3a0e296f5d929372587fec0f"
READER_PATH = REPO_ROOT / "services/api/app/fund_policy/private_evidence_reader_kernel_v3.py"
KERNEL_PATH = REPO_ROOT / "services/api/app/fund_policy/lower_data_ten_candidate_kernel_v3.py"
PRIVATE_RESULT_PATH = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/stage4-ten-candidate-results-v1/result.json"
PUBLIC_RECEIPT_PATH = REPO_ROOT / "docs/fund/stage4-ten-candidate-execution-receipt-v1-2026-08-08.json"


class PrivateTenCandidateExecutorError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PrivateTenCandidateExecutorError(message)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_json(payload: Mapping[str, Any]) -> bytes:
    try:
        return (json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise PrivateTenCandidateExecutorError("result is not canonical ASCII JSON") from exc


def _validate_result(result: Mapping[str, Any], *, require_private: bool) -> None:
    required = {"status", "dataset_id", "source_kind", "candidates", "nominal_uncertainty", "winner", "ranking", "Pareto_owner_options", "authority"}
    _require(isinstance(result, Mapping) and set(result) == required, "private result top-level schema differs")
    _require(result["status"] == "attested_in_memory_matrix_diagnostics_only", "private result status differs")
    if require_private:
        _require(result["source_kind"] == "exact_reviewed_private_evidence" and result["dataset_id"] == f"exact_reviewed_private_evidence_{PRIVATE_INPUT_SHA256}", "private result identity differs")
    else:
        _require(result["source_kind"] == "public_synthetic_fixture", "public golden provenance differs")
    _require(isinstance(result["candidates"], list) and len(result["candidates"]) == 10, "candidate result count differs")
    expected_names = [
        f"{family}_F{index}_{suffix}"
        for family in ("static", "optimizer")
        for index, suffix in enumerate(("defensive_25_equity", "balanced_45_equity", "growth_65_equity", "aggressive_80_equity", "maximum_liquid_growth_100_equity"), start=1)
    ]
    _require([candidate.get("candidate") for candidate in result["candidates"]] == expected_names, "candidate identity or order differs")
    _require(result["winner"] is None and result["ranking"] is None and result["Pareto_owner_options"] is None, "selection output opened")
    _canonical_json(result)


def _validate_receipt(receipt: Mapping[str, Any]) -> None:
    expected = {"input_SHA256", "reader_SHA256", "kernel_SHA256", "executor_SHA256", "private_result_schema_SHA256", "public_receipt_schema_SHA256", "result_SHA256", "authority"}
    _require(set(receipt) == expected, "public receipt fields differ")
    _require(all(isinstance(receipt[key], str) and len(receipt[key]) == 64 and set(receipt[key]) <= set("0123456789abcdef") for key in expected - {"authority"}), "public receipt hash differs")
    _require(receipt["authority"] == {"hash_only_receipt": True, "result_use_authorized": False, "selection_authorized": False, "trades_authorized": False}, "public receipt authority differs")


def _atomic_write(path: Path, raw: bytes) -> None:
    _require(path.is_absolute() and path.parent.exists() and path.parent.is_dir(), "atomic output parent differs")
    temporary = path.with_name(path.name + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_CLOEXEC", 0), 0o600)
    try:
        view = memoryview(raw)
        while view:
            written = os.write(descriptor, view)
            _require(written > 0, "atomic output write failed")
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    os.replace(temporary, path)
    directory = os.open(path.parent, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _receipt_for(result_raw: bytes, *, input_sha256: str) -> dict[str, Any]:
    _require(_sha(PRIVATE_RESULT_SCHEMA_PATH) == PRIVATE_RESULT_SCHEMA_SHA256, "private result schema differs")
    _require(_sha(PUBLIC_RECEIPT_SCHEMA_PATH) == PUBLIC_RECEIPT_SCHEMA_SHA256, "public receipt schema differs")
    receipt = {
        "input_SHA256": input_sha256,
        "reader_SHA256": _sha(READER_PATH),
        "kernel_SHA256": _sha(KERNEL_PATH),
        "executor_SHA256": _sha(EXECUTOR_PATH),
        "private_result_schema_SHA256": PRIVATE_RESULT_SCHEMA_SHA256,
        "public_receipt_schema_SHA256": PUBLIC_RECEIPT_SCHEMA_SHA256,
        "result_SHA256": hashlib.sha256(result_raw).hexdigest(),
        "authority": {"hash_only_receipt": True, "result_use_authorized": False, "selection_authorized": False, "trades_authorized": False},
    }
    _validate_receipt(receipt)
    return receipt


def execute_exact_private_once() -> dict[str, Any]:
    """Execute only after the future second gate and owner acceptance validate."""
    authority = mint_private_execution_authority()
    panel = read_exact_private_panel(authority)
    result = execute_authorized_private_matrix(dataset_id=panel.dataset_id, month_ends=panel.month_ends, returns=panel.returns, authority=authority)
    result = dict(result)
    result["authority"] = {"private_execution_performed": True, "result_use_authorized": False, "selection_authorized": False, "Pareto_authorized": False, "trades_authorized": False}
    _validate_result(result, require_private=True)
    result_raw = _canonical_json(result)
    receipt = _receipt_for(result_raw, input_sha256=PRIVATE_INPUT_SHA256)
    _atomic_write(PRIVATE_RESULT_PATH, result_raw)
    _atomic_write(PUBLIC_RECEIPT_PATH, _canonical_json(receipt))
    return receipt


def execute_public_golden(fixture: Mapping[str, Any], *, result_path: Path, receipt_path: Path) -> dict[str, Any]:
    """Construction-only end-to-end test path using public synthetic values."""
    result = execute_public_synthetic_equivalence(fixture)
    _validate_result(result, require_private=False)
    result_raw = _canonical_json(result)
    fixture_sha256 = hashlib.sha256(_canonical_json(fixture)).hexdigest()
    receipt = _receipt_for(result_raw, input_sha256=fixture_sha256)
    _atomic_write(result_path, result_raw)
    _atomic_write(receipt_path, _canonical_json(receipt))
    return receipt


__all__ = ["execute_exact_private_once", "execute_public_golden"]
