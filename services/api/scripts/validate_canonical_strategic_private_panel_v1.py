#!/usr/bin/env python3
"""One-shot, value-free authentication of the canonical strategic panel."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
import sys
from typing import Any, Mapping

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy import canonical_strategic_private_adapter_v1 as adapter  # noqa: E402
from app.fund_policy import canonical_strategic_runtime_v5 as runtime  # noqa: E402


class CanonicalPanelValidationRunnerError(RuntimeError):
    pass


ROOT = Path(__file__).resolve().parents[3]
OWNER_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
PANEL_PATH = OWNER_ROOT / "strategic-outcomes/extended-panels-v1/extended-panels.csv"
LINEAGE_PATH = OWNER_ROOT / "strategic-outcomes/extended-panels-v1/lineage.json"
RUN_STATE = OWNER_ROOT / "canonical-strategic-private-panel-validation-v1.run-state.json"
PUBLIC_RECEIPT = ROOT / "docs/fund/canonical-strategic-private-panel-validation-v1-public-receipt-2026-08-11.json"
RUN_STATE_ARTIFACT = "canonical_strategic_private_panel_validation_v1_run_state"
PUBLIC_RECEIPT_ARTIFACT = "canonical_strategic_private_panel_validation_v1_public_receipt"
IMPLEMENTATION_REVIEW_ARTIFACT = "canonical_strategic_private_panel_validation_runner_v1_implementation_independent_review"
CONTRACT = ROOT / "docs/fund/canonical-strategic-private-panel-validation-runner-contract-v2-remediation-2026-08-11.json"
CONTRACT_SHA256 = "ac13cc675413d784543d2f4534055a44b305a81b66a7cb5e7ed18c3452ccb375"
CONTRACT_REVIEW = ROOT / "docs/fund/canonical-strategic-private-panel-validation-runner-contract-v2-independent-review-2026-08-11.json"
CONTRACT_REVIEW_SHA256 = "d7ac123bd7c77adc8adf47ea45f6564765d38baf97b9c4d36ec02ac301ea062f"
IMPLEMENTATION_REVIEW = ROOT / "docs/fund/canonical-strategic-private-panel-validation-runner-v1-implementation-independent-review-2026-08-11.json"
IMPLEMENTATION_PATHS = (
    ROOT / "services/api/app/fund_policy/canonical_strategic_private_adapter_v1.py",
    ROOT / "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
    Path(__file__).resolve(),
    ROOT / "services/api/tests/test_canonical_strategic_private_panel_validation_runner_v1.py",
)
GOVERNANCE = (
    (ROOT / adapter.CONTRACT[0], adapter.CONTRACT[1]),
    (ROOT / adapter.CONTRACT_REVIEW[0], adapter.CONTRACT_REVIEW[1]),
    (ROOT / "docs/fund/canonical-strategic-private-panel-adapter-v1-implementation-independent-review-2026-08-11.json", "5a87bb57013a0b494177527c690a0e7620339ffde1eff2dbac520c50a18e3eda"),
)


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def implementation_files() -> dict[str, str]:
    return {str(path.relative_to(ROOT)): hash_file(path) for path in IMPLEMENTATION_PATHS}


def verify_governance() -> None:
    for path, expected in (*GOVERNANCE, (CONTRACT, CONTRACT_SHA256), (CONTRACT_REVIEW, CONTRACT_REVIEW_SHA256)):
        raw = path.read_bytes()
        try:
            value = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CanonicalPanelValidationRunnerError("governance serialization differs") from exc
        if hash_file(path) != expected or raw != canonical_bytes(value):
            raise CanonicalPanelValidationRunnerError("governance hash differs")


def require_implementation_review(files: Mapping[str, str]) -> str:
    raw = IMPLEMENTATION_REVIEW.read_bytes()
    review = json.loads(raw)
    expected = {
        "artifact": IMPLEMENTATION_REVIEW_ARTIFACT,
        "schema_version": "1.0",
        "contract_sha256": CONTRACT_SHA256,
        "contract_review_sha256": CONTRACT_REVIEW_SHA256,
        "reviewed_files": {key: files[key] for key in sorted(files)},
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "findings": [],
        "verdict": "pass",
    }
    if raw != canonical_bytes(review) or review != expected:
        raise CanonicalPanelValidationRunnerError("implementation review activation gate failed")
    return sha256(raw)


def read_fixed(path: Path, *, expected_size: int, expected_sha256: str) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size != expected_size:
            raise CanonicalPanelValidationRunnerError("private input file metadata differs")
        chunks = []
        while chunk := os.read(descriptor, 1024 * 1024):
            chunks.append(chunk)
        raw = b"".join(chunks)
    finally:
        os.close(descriptor)
    if len(raw) != expected_size or sha256(raw) != expected_sha256:
        raise CanonicalPanelValidationRunnerError("private input bytes differ")
    return raw


def write_exclusive(path: Path, raw: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as destination:
        destination.write(raw)
        destination.flush()
        os.fsync(destination.fileno())


def fsync_parent(path: Path) -> None:
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def publish_no_replace(path: Path, raw: bytes) -> None:
    pending = path.with_name(path.name + ".pending")
    try:
        if pending.exists():
            if pending.read_bytes() != raw:
                pending.unlink()
                fsync_parent(path)
                write_exclusive(pending, raw)
        else:
            write_exclusive(pending, raw)
        os.link(pending, path)
        fsync_parent(path)
    except FileExistsError:
        if not path.exists() or path.read_bytes() != raw:
            raise CanonicalPanelValidationRunnerError("existing publication differs")
    finally:
        pending.unlink(missing_ok=True)
        fsync_parent(path)


def replace_durable(path: Path, value: Mapping[str, Any]) -> None:
    temporary = path.with_name(path.name + ".next")
    write_exclusive(temporary, canonical_bytes(value))
    os.replace(temporary, path)
    fsync_parent(path)


def cas_state(expected_raw: bytes, value: Mapping[str, Any]) -> bytes:
    raw = canonical_bytes(value)
    temporary = RUN_STATE.with_name(RUN_STATE.name + ".next")
    current = RUN_STATE.read_bytes()
    if current == raw:
        temporary.unlink(missing_ok=True)
        return raw
    if current != expected_raw:
        raise CanonicalPanelValidationRunnerError("run-state predecessor differs")
    if temporary.exists():
        if temporary.read_bytes() != raw:
            raise CanonicalPanelValidationRunnerError("run-state pending transition differs")
    else:
        write_exclusive(temporary, raw)
    if RUN_STATE.read_bytes() != expected_raw:
        raise CanonicalPanelValidationRunnerError("run-state predecessor raced")
    os.replace(temporary, RUN_STATE)
    fsync_parent(RUN_STATE)
    return raw


def receipt(*, status: str, run_identity: str, implementation_sha: str, review_sha: str) -> dict[str, Any]:
    completed = status == "completed"
    if status not in {"completed", "failed"}:
        raise CanonicalPanelValidationRunnerError("receipt status differs")
    return {
        "artifact": PUBLIC_RECEIPT_ARTIFACT,
        "authority": {"allocation": False, "candidate_admission": False, "deployment": False, "orders": False, "owner_options": False, "statistical_execution": False, "trades": False},
        "dataset_identity": adapter.PANEL_SHA256 if completed else None,
        "implementation_review_sha256": review_sha,
        "implementation_sha256": implementation_sha,
        "input_hashes": {"lineage_sha256": adapter.LINEAGE_SHA256, "panel_sha256": adapter.PANEL_SHA256},
        "month_count": 227 if completed else None,
        "run_identity": run_identity,
        "schema_version": "1.0",
        "shape": [135, 227, 6] if completed else None,
        "sleeve_count": 6 if completed else None,
        "status": status,
        "variant_count": 135 if completed else None,
    }


def pending_state(started: Mapping[str, Any], value: Mapping[str, Any]) -> dict[str, Any]:
    raw = canonical_bytes(value)
    return {**started, "state": "publication_pending", "expected_receipt": value, "expected_receipt_sha256": sha256(raw)}


def validate_receipt(value: Any, state: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict) or value.get("status") not in {"completed", "failed"}:
        raise CanonicalPanelValidationRunnerError("receipt schema differs")
    expected = receipt(
        status=value["status"], run_identity=state["run_identity"],
        implementation_sha=state["implementation_sha256"],
        review_sha=state["implementation_review_sha256"],
    )
    if value != expected:
        raise CanonicalPanelValidationRunnerError("receipt schema differs")
    return value


def validate_state(raw: bytes) -> dict[str, Any]:
    try:
        state = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CanonicalPanelValidationRunnerError("run-state serialization differs") from exc
    if raw != canonical_bytes(state) or not isinstance(state, dict):
        raise CanonicalPanelValidationRunnerError("run-state serialization differs")
    base = {"artifact", "implementation_review_sha256", "implementation_sha256", "run_identity", "schema_version", "state"}
    if (
        state.get("artifact") != RUN_STATE_ARTIFACT
        or state.get("schema_version") != "1.0"
        or any(not isinstance(state.get(key), str) or len(state[key]) != 64 for key in ("implementation_review_sha256", "implementation_sha256", "run_identity"))
    ):
        raise CanonicalPanelValidationRunnerError("run-state identity differs")
    name = state.get("state")
    if name == "started" and set(state) == base:
        return state
    if name == "publication_pending" and set(state) == base | {"expected_receipt", "expected_receipt_sha256"}:
        expected = validate_receipt(state["expected_receipt"], state)
        if state["expected_receipt_sha256"] != sha256(canonical_bytes(expected)):
            raise CanonicalPanelValidationRunnerError("pending receipt hash differs")
        return state
    if name in {"public_complete", "public_failed"} and set(state) == base | {"public_receipt_sha256"}:
        if not isinstance(state["public_receipt_sha256"], str) or len(state["public_receipt_sha256"]) != 64:
            raise CanonicalPanelValidationRunnerError("terminal receipt hash differs")
        return state
    raise CanonicalPanelValidationRunnerError("run-state schema differs")


def reconcile_state_next(current_raw: bytes, current: Mapping[str, Any]) -> tuple[bytes, dict[str, Any]]:
    temporary = RUN_STATE.with_name(RUN_STATE.name + ".next")
    if not temporary.exists():
        return current_raw, dict(current)
    next_raw = temporary.read_bytes()
    try:
        successor = validate_state(next_raw)
    except CanonicalPanelValidationRunnerError:
        temporary.unlink()
        fsync_parent(RUN_STATE)
        return current_raw, dict(current)
    allowed = (
        current["state"] == "started" and successor["state"] == "publication_pending"
        or current["state"] == "publication_pending" and successor["state"] in {"public_complete", "public_failed"}
    )
    common = ("artifact", "schema_version", "run_identity", "implementation_sha256", "implementation_review_sha256")
    if not allowed or any(current[key] != successor[key] for key in common):
        raise CanonicalPanelValidationRunnerError("run-state pending transition differs")
    os.replace(temporary, RUN_STATE)
    fsync_parent(RUN_STATE)
    return next_raw, successor


def publish_pending(state_raw: bytes, state: Mapping[str, Any]) -> None:
    validate_state(state_raw)
    value = validate_receipt(state.get("expected_receipt"), state)
    raw = canonical_bytes(value)
    if state.get("expected_receipt_sha256") != sha256(raw):
        raise CanonicalPanelValidationRunnerError("pending receipt hash differs")
    publish_no_replace(PUBLIC_RECEIPT, raw)
    terminal_name = "public_complete" if value.get("status") == "completed" else "public_failed"
    terminal = {key: item for key, item in state.items() if key not in {"expected_receipt"}}
    terminal.update({"state": terminal_name, "public_receipt_sha256": sha256(raw)})
    terminal.pop("expected_receipt_sha256", None)
    cas_state(state_raw, terminal)


def recovery() -> int:
    initial_pending = RUN_STATE.with_name(RUN_STATE.name + ".pending")
    if not RUN_STATE.exists():
        if not initial_pending.exists():
            raise CanonicalPanelValidationRunnerError("recovery run state is unavailable")
        initial_raw = initial_pending.read_bytes()
        try:
            initial = validate_state(initial_raw)
        except CanonicalPanelValidationRunnerError:
            initial_pending.unlink()
            fsync_parent(RUN_STATE)
            return fresh()
        if initial.get("state") != "started":
            raise CanonicalPanelValidationRunnerError("initial pending state differs")
        publish_no_replace(RUN_STATE, initial_raw)
    raw = RUN_STATE.read_bytes()
    state = validate_state(raw)
    raw, state = reconcile_state_next(raw, state)
    state_name = state.get("state")
    if state_name == "started":
        failure = receipt(
            status="failed", run_identity=state["run_identity"],
            implementation_sha=state["implementation_sha256"], review_sha=state["implementation_review_sha256"],
        )
        pending = pending_state(state, failure)
        raw = cas_state(raw, pending)
        state = pending
    if state.get("state") == "publication_pending":
        publish_pending(raw, state)
        return 0
    if state.get("state") in {"public_complete", "public_failed"}:
        receipt_raw = PUBLIC_RECEIPT.read_bytes()
        try:
            public = json.loads(receipt_raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CanonicalPanelValidationRunnerError("terminal receipt serialization differs") from exc
        expected_status = "completed" if state["state"] == "public_complete" else "failed"
        validate_receipt(public, state)
        if receipt_raw != canonical_bytes(public) or public["status"] != expected_status or sha256(receipt_raw) != state.get("public_receipt_sha256"):
            raise CanonicalPanelValidationRunnerError("terminal receipt binding differs")
        return 0
    raise CanonicalPanelValidationRunnerError("recovery state differs")


def fresh() -> int:
    verify_governance()
    files = implementation_files()
    review_sha = require_implementation_review(files)
    if any(path.exists() for path in (RUN_STATE, PUBLIC_RECEIPT, RUN_STATE.with_name(RUN_STATE.name + ".next"), PUBLIC_RECEIPT.with_name(PUBLIC_RECEIPT.name + ".pending"))):
        raise CanonicalPanelValidationRunnerError("one-shot output precondition differs")
    implementation_sha = sha256(canonical_bytes({key: files[key] for key in sorted(files)}))
    run_identity = sha256(canonical_bytes({
        "contract_sha256": CONTRACT_SHA256, "contract_review_sha256": CONTRACT_REVIEW_SHA256,
        "implementation_sha256": implementation_sha, "implementation_review_sha256": review_sha,
        "panel_sha256": adapter.PANEL_SHA256, "lineage_sha256": adapter.LINEAGE_SHA256,
    }))
    started = {
        "artifact": RUN_STATE_ARTIFACT,
        "implementation_review_sha256": review_sha, "implementation_sha256": implementation_sha,
        "run_identity": run_identity, "schema_version": "1.0", "state": "started",
    }
    publish_no_replace(RUN_STATE, canonical_bytes(started))
    started_raw = canonical_bytes(started)
    try:
        lineage = read_fixed(LINEAGE_PATH, expected_size=35618, expected_sha256=adapter.LINEAGE_SHA256)
        panel = read_fixed(PANEL_PATH, expected_size=8561659, expected_sha256=adapter.PANEL_SHA256)
        adapted = adapter.adapt_authenticated_private_panel(panel, lineage)
        if adapted.returns.shape != (135, 227, 6) or adapted.dataset_id != adapter.PANEL_SHA256:
            raise CanonicalPanelValidationRunnerError("adapted panel identity differs")
        completed_receipt = receipt(status="completed", run_identity=run_identity, implementation_sha=implementation_sha, review_sha=review_sha)
        pending = pending_state(started, completed_receipt)
        pending_raw = cas_state(started_raw, pending)
        publish_pending(pending_raw, pending)
    except BaseException:
        current_raw = RUN_STATE.read_bytes()
        current = json.loads(current_raw)
        if current.get("state") == "started":
            failed_receipt = receipt(status="failed", run_identity=run_identity, implementation_sha=implementation_sha, review_sha=review_sha)
            pending = pending_state(started, failed_receipt)
            pending_raw = cas_state(current_raw, pending)
            publish_pending(pending_raw, pending)
        raise
    return 0


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in {"fresh", "recover"}:
        raise CanonicalPanelValidationRunnerError("mode must be fresh or recover")
    verify_governance()
    files = implementation_files()
    require_implementation_review(files)
    return fresh() if sys.argv[1] == "fresh" else recovery()


if __name__ == "__main__":
    raise SystemExit(main())
