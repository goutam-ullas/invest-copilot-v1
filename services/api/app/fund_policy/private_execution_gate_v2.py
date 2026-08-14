"""Exact future-gate validator and durable single-execution claim for executor V2."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path, PurePosixPath
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[4]
GATE_PATH = REPO_ROOT / "docs/fund/stage4-private-access-gate-v2-2026-08-08.json"
REVIEW_PATH = REPO_ROOT / "docs/fund/stage4-private-access-gate-v2-independent-review-2026-08-08.json"
ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/stage4-private-access-owner-acceptance-v2-2026-08-08.json"
CLAIM_PATH = REPO_ROOT / "docs/fund/stage4-private-access-execution-claim-v2.json"
COMMIT_PATH = REPO_ROOT / "docs/fund/stage4-ten-candidate-execution-commit-v2.json"
EXPECTED_INPUT_SHA256 = "55b23421e81940bf6966fcc59cb9df0c36f6617c3a0e296f5d929372587fec0f"
EXPECTED_EXECUTABLE_KEYS = {
    "gate_validator",
    "reader_parser",
    "candidate_kernel",
    "executor",
    "private_result_schema",
    "public_receipt_schema",
}


class PrivateExecutionGateV2Error(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PrivateExecutionGateV2Error(message)


def _read_fixed_public_bytes(path: Path) -> tuple[bytes, str]:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise PrivateExecutionGateV2Error(f"required gate document is absent: {path.name}") from exc
    try:
        metadata = os.fstat(descriptor)
        _require(stat.S_ISREG(metadata.st_mode), "gate document is not a regular file")
        with os.fdopen(descriptor, "rb", closefd=True) as stream:
            descriptor = -1
            raw = stream.read()
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    return raw, hashlib.sha256(raw).hexdigest()


def _read_fixed_public_json(path: Path) -> tuple[dict[str, Any], bytes, str]:
    raw, sha256 = _read_fixed_public_bytes(path)
    try:
        payload = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PrivateExecutionGateV2Error("gate document is not strict ASCII JSON") from exc
    _require(isinstance(payload, dict), "gate document root differs")
    return payload, raw, sha256


def _verify_binding(binding: Any, *, exact_path: Path | None = None) -> str:
    _require(isinstance(binding, dict) and set(binding) == {"path", "sha256"}, "gate binding shape differs")
    relative = PurePosixPath(binding["path"])
    _require(not relative.is_absolute() and ".." not in relative.parts and "." not in relative.parts, "gate binding path is not canonical relative")
    path = REPO_ROOT.joinpath(*relative.parts)
    if exact_path is not None:
        _require(path == exact_path, "gate binding path differs")
    _raw, actual = _read_fixed_public_bytes(path)
    _require(actual == binding["sha256"], "gate binding hash differs")
    return actual


def validate_accepted_private_access_gate() -> dict[str, Any]:
    gate, _gate_raw, gate_sha = _read_fixed_public_json(GATE_PATH)
    review, _review_raw, review_sha = _read_fixed_public_json(REVIEW_PATH)
    acceptance, _acceptance_raw, acceptance_sha = _read_fixed_public_json(ACCEPTANCE_PATH)

    _require(gate.get("artifact") == "stage4_private_access_gate_v2", "private access gate identity differs")
    _require(review.get("artifact") == "stage4_private_access_gate_v2_independent_review", "private access review identity differs")
    _require(acceptance.get("artifact") == "stage4_private_access_owner_acceptance_v2", "private access acceptance identity differs")
    _require(review.get("severity_counts", {}).get("P0") == 0 and review.get("severity_counts", {}).get("P1") == 0, "private access review has material findings")
    _require(review.get("verdict", {}).get("one_exact_private_execution_may_proceed") is True, "private access review remains closed")
    _require(acceptance.get("owner_response") == "accepted", "private access owner acceptance differs")
    _require(_verify_binding(review.get("reviewed_gate"), exact_path=GATE_PATH) == gate_sha, "reviewed gate differs")
    _require(_verify_binding(acceptance.get("accepted_gate"), exact_path=GATE_PATH) == gate_sha, "accepted gate differs")
    _require(_verify_binding(acceptance.get("accepted_review"), exact_path=REVIEW_PATH) == review_sha, "accepted review differs")

    for payload in (gate, acceptance):
        _require(payload.get("exact_private_input_SHA256") == EXPECTED_INPUT_SHA256, "accepted private input differs")
    scope = acceptance.get("accepted_scope", {})
    _require(
        scope == {
            "one_exact_private_read_and_ten_candidate_nominal_execution": True,
            "quarantined_private_result_and_hash_only_public_receipt": True,
            "post_execution_independent_review_required": True,
            "result_use_before_post_review": False,
            "candidate_selection_or_Pareto": False,
            "allocation_capital_orders_or_trades": False,
        },
        "accepted private execution scope differs",
    )
    gate_files = gate.get("executable_files")
    accepted_files = acceptance.get("executable_files")
    _require(isinstance(gate_files, dict) and set(gate_files) == EXPECTED_EXECUTABLE_KEYS, "gate executable set differs")
    _require(accepted_files == gate_files, "accepted executable set differs")
    for binding in gate_files.values():
        _verify_binding(binding)
    _verify_binding(gate.get("accepted_executor_construction"))
    construction_review_binding = gate.get("accepted_executor_construction_review")
    _verify_binding(construction_review_binding)
    construction_review_path = REPO_ROOT.joinpath(*PurePosixPath(construction_review_binding["path"]).parts)
    construction_review, _raw, _sha256 = _read_fixed_public_json(construction_review_path)
    _require(construction_review.get("severity_counts", {}).get("P0") == 0 and construction_review.get("severity_counts", {}).get("P1") == 0, "executor construction review has material findings")
    _require(construction_review.get("verdict", {}).get("executor_construction_accepted") is True, "executor construction was not accepted")
    return {
        "gate_sha256": gate_sha,
        "review_sha256": review_sha,
        "acceptance_sha256": acceptance_sha,
        "executable_files": gate_files,
    }


def claim_or_recover_execution() -> dict[str, Any]:
    validated = validate_accepted_private_access_gate()
    bindings = {key: validated[key] for key in ("gate_sha256", "review_sha256", "acceptance_sha256")}
    claim = {
        "artifact": "stage4_private_access_execution_claim_v2",
        "exact_private_input_SHA256": EXPECTED_INPUT_SHA256,
        **bindings,
    }
    raw = (json.dumps(claim, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(CLAIM_PATH, flags, 0o600)
    except FileExistsError:
        existing, existing_raw, _sha = _read_fixed_public_json(CLAIM_PATH)
        _require(existing == claim and existing_raw == raw, "existing execution claim differs")
        try:
            _read_fixed_public_json(COMMIT_PATH)
        except PrivateExecutionGateV2Error as exc:
            _require("is absent" in str(exc), "execution commit validation failed")
        else:
            raise PrivateExecutionGateV2Error("private execution has already been published")
        return {**validated, "recovery_only": True}
    try:
        view = memoryview(raw)
        while view:
            written = os.write(descriptor, view)
            _require(written > 0, "execution claim write failed")
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    directory = os.open(CLAIM_PATH.parent, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    return {**validated, "recovery_only": False}


__all__ = ["claim_or_recover_execution", "validate_accepted_private_access_gate"]
