#!/usr/bin/env python3
"""Governed one-shot runner for the canonical static/optimizer primary ledger."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT / "services" / "api") not in sys.path:
    sys.path.insert(0, str(ROOT / "services" / "api"))

from app.fund_policy import canonical_strategic_private_adapter_v1 as private_adapter
from app.fund_policy import canonical_strategic_static_optimizer_executor_v1 as executor


class CanonicalStrategicStaticOptimizerRunnerV1Error(RuntimeError):
    """A governance, state, publication, or recovery invariant failed."""


CONTRACT_SHA256 = "6d85584f22b5c2e141265d6f850493a6a87df653550798941d2cb6a156c9cf48"
CONTRACT_REVIEW_SHA256 = "c0f66f0d8201981c1086e3f9cec8a0fc51664ea44f93e05839923df7c1d4b9b6"
IMPLEMENTATION_PATHS = (
    "services/api/app/fund_policy/canonical_strategic_private_adapter_v1.py",
    "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
    "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v1.py",
    "services/api/scripts/run_canonical_strategic_static_optimizer_v1.py",
    "services/api/tests/test_canonical_strategic_runtime_v5.py",
    "services/api/tests/test_canonical_strategic_runtime_v5_boundaries.py",
    "services/api/tests/test_canonical_strategic_static_optimizer_executor_v1.py",
    "services/api/tests/test_run_canonical_strategic_static_optimizer_v1.py",
)
GOVERNANCE_BINDINGS = {
    "docs/fund/canonical-strategic-evidence-successor-v3-independent-review-2026-08-10.json": "a35392a8089d241d3019bce5014501ccc373ad9942bed0a3808d8f655318c56d",
    "docs/fund/canonical-strategic-evidence-successor-v3-prereg-2026-08-10.json": "6b21e96b1750b88b17b7d82f0f407a2831a84e5f314257a8b37a208caecfa0fb",
    "docs/fund/canonical-strategic-evidence-successor-v4-independent-review-2026-08-10.json": "1fdbc39f90393494ccc2026976934c5e617920f83469da30a3bffebba15df01e",
    "docs/fund/canonical-strategic-evidence-successor-v4-remediation-2026-08-10.json": "7d1c23f0d519480b2c84e692a8932b3a39841b3a16ebb4fb6d43af8d0aded848",
    "docs/fund/canonical-strategic-evidence-successor-v5-final-remediation-2026-08-10.json": "f6247c16a005a30aff76b2e5a8f5532afe67beeb4a3319af50ca2b7d5cfd82d0",
    "docs/fund/canonical-strategic-evidence-successor-v5-independent-review-2026-08-10.json": "cef536a4695a47ccc2458e54c6de5f6d3e526b45d6cef15400c2780dde9fc4a3",
    "docs/fund/canonical-strategic-private-panel-validation-v2-public-receipt-2026-08-11.json": "eed940803eb8042bfdfcf59a1be49252c834b7924927370a053be47f820f458e",
    "docs/fund/canonical-strategic-private-panel-validation-v2-terminal-independent-review-2026-08-11.json": "dd61b0158dad95a224dd8de87e8225c62a87ef9aba70548ccb67448f8ccf1e17",
    "docs/fund/canonical-strategic-runtime-v5-boundary-closure-independent-review-2026-08-11.json": "a3c305262faa46d1fdbe9c3bec59decff10711eac0c033a1f8060877d8d71bb5",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v1-2026-08-11.json": "aa0bc570747939fb3a29e0cd07554bdf7380574cecf284298237effa3a44f0d4",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v2-remediation-2026-08-11.json": "e133370a83de91b1f70696b1ea952e868a030a13ea5decbca131c0a21c9d0541",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v3-terminal-remediation-2026-08-11.json": "38ae838c031627eb63143710d0febe7942ab7b9f27cb811d2d2f180afdfd935c",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v4-crash-closure-2026-08-11.json": "13e05fd8612e81e6fd6bfab0e6e701a41be8977816e0ae68bccf08b1e561dacf",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v5-final-precedence-2026-08-11.json": CONTRACT_SHA256,
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v5-independent-review-2026-08-11.json": CONTRACT_REVIEW_SHA256,
    "docs/fund/pilot-project_owner-standing-research-and-construction-authorization-2026-08-10.json": "b962883fb9cbf17ab5172778f112428277bb0b2605198be55651869a39b1b1cf",
}


@dataclass(frozen=True)
class RunnerConfig:
    root: Path
    governance_bindings: Mapping[str, str]
    contract_path: str
    contract_sha256: str
    contract_review_path: str
    contract_review_sha256: str
    implementation_paths: tuple[str, ...]
    implementation_review_path: str
    lineage_path: str
    lineage_sha256: str
    lineage_bytes: int
    panel_path: str
    panel_sha256: str
    panel_bytes: int
    ledger_final: str
    ledger_pending: str
    receipt_final: str
    receipt_pending: str
    state_final: str
    state_initial_pending: str
    state_next: str


@dataclass(frozen=True)
class Operations:
    adapt: Callable[[bytes, bytes], Any] = private_adapter.adapt_authenticated_private_panel
    execute: Callable[[Any], Any] = executor.execute_static_optimizer
    serialize: Callable[[Any], bytes] = executor.canonical_ledger_bytes
    parse: Callable[[bytes], Any] = executor.parse_canonical_ledger_bytes
    summarize: Callable[[Any], tuple[dict[str, dict[str, int]], dict[str, str | None]]] = executor.completion_summary
    checkpoint: Callable[[str], None] = lambda _name: None


PRODUCTION_CONFIG = RunnerConfig(
    root=ROOT,
    governance_bindings=GOVERNANCE_BINDINGS,
    contract_path="docs/fund/canonical-strategic-static-optimizer-ledger-contract-v5-final-precedence-2026-08-11.json",
    contract_sha256=CONTRACT_SHA256,
    contract_review_path="docs/fund/canonical-strategic-static-optimizer-ledger-contract-v5-independent-review-2026-08-11.json",
    contract_review_sha256=CONTRACT_REVIEW_SHA256,
    implementation_paths=IMPLEMENTATION_PATHS,
    implementation_review_path="docs/fund/canonical-strategic-static-optimizer-v1-implementation-independent-review-2026-08-11.json",
    lineage_path="services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/lineage.json",
    lineage_sha256="48ba25321f3867940dee0e14aa80c3d3e9db57842d04d2410494dae5a8cafc5e",
    lineage_bytes=35618,
    panel_path="services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/extended-panels.csv",
    panel_sha256="ddf3f06fd1f23f86062887966963aca27e8d0d3caa1fe98c03cf58f52f29343e",
    panel_bytes=8561659,
    ledger_final="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-primary-ledger-v1.jsonl",
    ledger_pending="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-primary-ledger-v1.jsonl.pending",
    receipt_final="docs/fund/canonical-strategic-static-optimizer-v1-public-receipt-2026-08-11.json",
    receipt_pending="docs/fund/canonical-strategic-static-optimizer-v1-public-receipt-2026-08-11.json.pending",
    state_final="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-v1.run-state.json",
    state_initial_pending="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-v1.run-state.json.pending",
    state_next="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-v1.run-state.json.next",
)

_BASE_KEYS = {
    "artifact", "contract_review_sha256", "contract_sha256",
    "implementation_review_sha256", "implementation_sha256",
    "run_identity", "schema_version", "state",
}
_LEDGER_STATE_KEYS = _BASE_KEYS | {
    "completion_summary", "first_failure_origin_by_candidate", "ledger_bytes",
    "ledger_sha256", "written_path_records",
}
_RECEIPT_STATE_KEYS = _BASE_KEYS | {"expected_receipt", "expected_receipt_sha256"}
_TERMINAL_COMPLETE_KEYS = _BASE_KEYS | {
    "ledger_bytes", "ledger_sha256", "public_receipt_sha256", "written_path_records",
}
_TERMINAL_FAILED_KEYS = _BASE_KEYS | {"public_receipt_sha256"}
_ALLOWED_TRANSITIONS = {
    "STARTED": {"LEDGER_PENDING", "RECEIPT_PENDING"},
    "LEDGER_PENDING": {"LEDGER_COMPLETE"},
    "LEDGER_COMPLETE": {"RECEIPT_PENDING"},
    "RECEIPT_PENDING": {"PUBLIC_COMPLETE", "PUBLIC_FAILED"},
}
_RECEIPT_KEYS = {
    "artifact", "authority", "completion_summary", "contract_review_sha256",
    "contract_sha256", "expected_path_records", "first_failure_origin_by_candidate",
    "implementation_review_sha256", "implementation_sha256", "input_hashes",
    "ledger_bytes", "ledger_sha256", "run_identity", "schema_version", "status",
    "written_path_records",
}
_AUTHORITY = {
    "allocation": False,
    "candidate_admission": False,
    "deployment": False,
    "orders": False,
    "owner_options": False,
    "trades": False,
}
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CanonicalStrategicStaticOptimizerRunnerV1Error(message)


def _path(config: RunnerConfig, relative: str) -> Path:
    path = config.root / relative
    _require(path.is_absolute(), "configured path is not absolute")
    return path


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _canonical_json(value: Any) -> bytes:
    try:
        return json.dumps(
            value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
        ).encode("ascii") + b"\n"
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise CanonicalStrategicStaticOptimizerRunnerV1Error("canonical JSON serialization failed") from exc


def _parse_canonical_json(raw: bytes, message: str, *, require_canonical: bool = True) -> dict[str, Any]:
    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            _require(key not in value, message)
            value[key] = item
        return value

    try:
        value = json.loads(
            raw,
            object_pairs_hook=unique_object,
            parse_constant=lambda _value: (_ for _ in ()).throw(ValueError(message)),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise CanonicalStrategicStaticOptimizerRunnerV1Error(message) from exc
    _require(type(value) is dict, message)
    if require_canonical:
        _require(raw == _canonical_json(value), message)
    else:
        _canonical_json(value)
    return value


def _read_bytes(path: Path, *, mode_0600: bool = False) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise CanonicalStrategicStaticOptimizerRunnerV1Error(f"cannot open {path}") from exc
    try:
        metadata = os.fstat(descriptor)
        _require(stat.S_ISREG(metadata.st_mode), f"{path} is not a regular file")
        if mode_0600:
            _require(stat.S_IMODE(metadata.st_mode) == 0o600, f"{path} mode differs")
        chunks: list[bytes] = []
        while True:
            chunk = os.read(descriptor, 1024 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(descriptor)


def _fsync_parent(path: Path) -> None:
    descriptor = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write_exclusive(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        offset = 0
        while offset < len(raw):
            offset += os.write(descriptor, raw[offset:])
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    _fsync_parent(path)


def _replace_pending(path: Path, raw: bytes) -> None:
    if path.exists() or path.is_symlink():
        path.unlink()
        _fsync_parent(path)
    _write_exclusive(path, raw)


def _publish_no_replace(pending: Path, final: Path, expected: bytes) -> None:
    _require(_read_bytes(pending, mode_0600=True) == expected, "pending publication bytes differ")
    if final.exists() or final.is_symlink():
        _require(_read_bytes(final, mode_0600=True) == expected, "existing final publication conflicts")
    else:
        os.link(pending, final, follow_symlinks=False)
        _fsync_parent(final)
    pending.unlink()
    _fsync_parent(pending)


def _unlink_if_present(path: Path) -> None:
    if path.exists() or path.is_symlink():
        path.unlink()
        _fsync_parent(path)


def _validate_contract_review(value: Mapping[str, Any], config: RunnerConfig) -> None:
    _require(
        value == {
            "artifact": "canonical_strategic_static_optimizer_ledger_contract_v5_independent_review",
            "findings": [],
            "reviewed_contract": {"path": config.contract_path, "sha256": config.contract_sha256},
            "schema_version": "1.0",
            "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
            "verdict": "pass",
        },
        "contract review schema or verdict differs",
    )


def _validate_bound_governance_artifact(relative: str, value: Mapping[str, Any]) -> None:
    _require(
        type(value) is dict
        and type(value.get("artifact")) is str
        and bool(value["artifact"])
        and value["artifact"].isascii(),
        f"governance artifact identity differs: {relative}",
    )
    if "schema_version" in value:
        _require(
            type(value["schema_version"]) is str
            and bool(value["schema_version"])
            and value["schema_version"].isascii(),
            f"governance artifact schema version differs: {relative}",
        )


def _is_sha256(value: Any) -> bool:
    return type(value) is str and _SHA256_RE.fullmatch(value) is not None


def _governance_gate(config: RunnerConfig) -> dict[str, str]:
    _require(config.contract_sha256 == CONTRACT_SHA256 or config.root != ROOT, "production contract hash differs")
    _require(config.contract_review_sha256 == CONTRACT_REVIEW_SHA256 or config.root != ROOT, "production review hash differs")
    for relative, expected_hash in config.governance_bindings.items():
        raw = _read_bytes(_path(config, relative))
        _require(_sha256(raw) == expected_hash, f"governance binding differs: {relative}")
        artifact = _parse_canonical_json(
            raw, f"governance binding is not valid JSON: {relative}", require_canonical=False
        )
        _validate_bound_governance_artifact(relative, artifact)
    review_raw = _read_bytes(_path(config, config.contract_review_path))
    _require(_sha256(review_raw) == config.contract_review_sha256, "contract review hash differs")
    _validate_contract_review(
        _parse_canonical_json(review_raw, "contract review is not canonical JSON"), config
    )
    implementation_hashes = {
        relative: _sha256(_read_bytes(_path(config, relative)))
        for relative in sorted(config.implementation_paths)
    }
    _require(tuple(implementation_hashes) == tuple(sorted(config.implementation_paths)), "implementation path set differs")
    implementation_review_raw = _read_bytes(_path(config, config.implementation_review_path))
    implementation_review_sha256 = _sha256(implementation_review_raw)
    review = _parse_canonical_json(
        implementation_review_raw, "implementation review is not canonical JSON"
    )
    _require(
        review == {
            "artifact": "canonical_strategic_static_optimizer_v1_implementation_independent_review",
            "contract_review_sha256": config.contract_review_sha256,
            "contract_sha256": config.contract_sha256,
            "findings": [],
            "reviewed_files": implementation_hashes,
            "schema_version": "1.0",
            "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
            "verdict": "pass",
        },
        "implementation review schema, hashes, or verdict differs",
    )
    implementation_sha256 = _sha256(_canonical_json(implementation_hashes))
    return {
        "implementation_review_sha256": implementation_review_sha256,
        "implementation_sha256": implementation_sha256,
    }


def _base_state(config: RunnerConfig, identities: Mapping[str, str]) -> dict[str, Any]:
    run_material = {
        "contract_review_sha256": config.contract_review_sha256,
        "contract_sha256": config.contract_sha256,
        "implementation_review_sha256": identities["implementation_review_sha256"],
        "implementation_sha256": identities["implementation_sha256"],
        "lineage_sha256": config.lineage_sha256,
        "panel_sha256": config.panel_sha256,
    }
    return {
        "artifact": "canonical_strategic_static_optimizer_v1_run_state",
        "contract_review_sha256": config.contract_review_sha256,
        "contract_sha256": config.contract_sha256,
        "implementation_review_sha256": identities["implementation_review_sha256"],
        "implementation_sha256": identities["implementation_sha256"],
        "run_identity": _sha256(_canonical_json(run_material)),
        "schema_version": "1.0",
    }


def _validate_summary(summary: Any, failures: Any) -> None:
    _require(
        type(summary) is dict and set(summary) == set(executor.CANDIDATE_IDS),
        "completion summary candidates differ",
    )
    _require(
        type(failures) is dict and set(failures) == set(executor.CANDIDATE_IDS),
        "failure summary candidates differ",
    )
    for candidate in executor.CANDIDATE_IDS:
        item = summary[candidate]
        _require(
            type(item) is dict
            and set(item) == {"complete", "ineligible"}
            and type(item["complete"]) is int
            and type(item["ineligible"]) is int
            and 0 <= item["complete"] <= 135
            and 0 <= item["ineligible"] <= 135
            and item["complete"] + item["ineligible"] == 135,
            "completion summary values differ",
        )
        failure = failures[candidate]
        _require(
            (failure is None and item["ineligible"] == 0)
            or (type(failure) is str and failure in executor.ORIGINS and item["ineligible"] > 0),
            "first-failure summary differs",
        )


def _completed_receipt(
    config: RunnerConfig, base: Mapping[str, Any], ledger_raw: bytes,
    summary: dict[str, dict[str, int]], failures: dict[str, str | None],
) -> dict[str, Any]:
    _validate_summary(summary, failures)
    return {
        "artifact": "canonical_strategic_static_optimizer_v1_public_receipt",
        "authority": dict(_AUTHORITY),
        "completion_summary": summary,
        "contract_review_sha256": base["contract_review_sha256"],
        "contract_sha256": base["contract_sha256"],
        "expected_path_records": executor.EXPECTED_PATH_RECORDS,
        "first_failure_origin_by_candidate": failures,
        "implementation_review_sha256": base["implementation_review_sha256"],
        "implementation_sha256": base["implementation_sha256"],
        "input_hashes": {"lineage_sha256": config.lineage_sha256, "panel_sha256": config.panel_sha256},
        "ledger_bytes": len(ledger_raw),
        "ledger_sha256": _sha256(ledger_raw),
        "run_identity": base["run_identity"],
        "schema_version": "1.0",
        "status": "completed",
        "written_path_records": executor.EXPECTED_PATH_RECORDS,
    }


def _failed_receipt(config: RunnerConfig, base: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "artifact": "canonical_strategic_static_optimizer_v1_public_receipt",
        "authority": dict(_AUTHORITY),
        "completion_summary": None,
        "contract_review_sha256": base["contract_review_sha256"],
        "contract_sha256": base["contract_sha256"],
        "expected_path_records": executor.EXPECTED_PATH_RECORDS,
        "first_failure_origin_by_candidate": None,
        "implementation_review_sha256": base["implementation_review_sha256"],
        "implementation_sha256": base["implementation_sha256"],
        "input_hashes": {"lineage_sha256": config.lineage_sha256, "panel_sha256": config.panel_sha256},
        "ledger_bytes": None,
        "ledger_sha256": None,
        "run_identity": base["run_identity"],
        "schema_version": "1.0",
        "status": "failed",
        "written_path_records": None,
    }


def _validate_receipt(receipt: Any, config: RunnerConfig, base: Mapping[str, Any]) -> None:
    _require(type(receipt) is dict and set(receipt) == _RECEIPT_KEYS, "receipt schema differs")
    common = {
        "artifact": "canonical_strategic_static_optimizer_v1_public_receipt",
        "authority": _AUTHORITY,
        "contract_review_sha256": base["contract_review_sha256"],
        "contract_sha256": base["contract_sha256"],
        "expected_path_records": executor.EXPECTED_PATH_RECORDS,
        "implementation_review_sha256": base["implementation_review_sha256"],
        "implementation_sha256": base["implementation_sha256"],
        "input_hashes": {"lineage_sha256": config.lineage_sha256, "panel_sha256": config.panel_sha256},
        "run_identity": base["run_identity"],
        "schema_version": "1.0",
    }
    _require(all(receipt[key] == value for key, value in common.items()), "receipt immutable values differ")
    _require(receipt["status"] in ("completed", "failed"), "receipt status differs")
    if receipt["status"] == "failed":
        _require(receipt == _failed_receipt(config, base), "failed receipt values differ")
    else:
        _validate_summary(receipt["completion_summary"], receipt["first_failure_origin_by_candidate"])
        _require(
            type(receipt["ledger_bytes"]) is int and receipt["ledger_bytes"] > 0
            and _is_sha256(receipt["ledger_sha256"])
            and receipt["written_path_records"] == executor.EXPECTED_PATH_RECORDS,
            "completed receipt ledger values differ",
        )


def _validate_state(state: Any, config: RunnerConfig, base: Mapping[str, Any]) -> None:
    _require(type(state) is dict and all(state.get(key) == value for key, value in base.items()), "state immutable values differ")
    name = state.get("state")
    expected_keys = {
        "STARTED": _BASE_KEYS,
        "LEDGER_PENDING": _LEDGER_STATE_KEYS,
        "LEDGER_COMPLETE": _LEDGER_STATE_KEYS,
        "RECEIPT_PENDING": _RECEIPT_STATE_KEYS,
        "PUBLIC_COMPLETE": _TERMINAL_COMPLETE_KEYS,
        "PUBLIC_FAILED": _TERMINAL_FAILED_KEYS,
    }.get(name)
    _require(expected_keys is not None and set(state) == expected_keys, "state schema differs")
    if name in ("LEDGER_PENDING", "LEDGER_COMPLETE"):
        _validate_summary(state["completion_summary"], state["first_failure_origin_by_candidate"])
        _require(
            type(state["ledger_bytes"]) is int and state["ledger_bytes"] > 0
            and _is_sha256(state["ledger_sha256"])
            and state["written_path_records"] == executor.EXPECTED_PATH_RECORDS,
            "ledger state values differ",
        )
    elif name == "RECEIPT_PENDING":
        _validate_receipt(state["expected_receipt"], config, base)
        _require(state["expected_receipt_sha256"] == _sha256(_canonical_json(state["expected_receipt"])), "embedded receipt hash differs")
    elif name == "PUBLIC_COMPLETE":
        _require(
            type(state["ledger_bytes"]) is int
            and state["ledger_bytes"] > 0
            and _is_sha256(state["ledger_sha256"])
            and state["written_path_records"] == executor.EXPECTED_PATH_RECORDS,
            "terminal ledger state values differ",
        )


def _read_state(path: Path, config: RunnerConfig, base: Mapping[str, Any]) -> tuple[dict[str, Any], bytes]:
    raw = _read_bytes(path, mode_0600=True)
    state = _parse_canonical_json(raw, "run state is not canonical JSON")
    _validate_state(state, config, base)
    return state, raw


def _transition(
    config: RunnerConfig, base: Mapping[str, Any], current: Mapping[str, Any], successor: dict[str, Any], operations: Operations,
) -> dict[str, Any]:
    _validate_state(successor, config, base)
    _require(successor["state"] in _ALLOWED_TRANSITIONS[current["state"]], "state transition is not allowed")
    final = _path(config, config.state_final)
    next_path = _path(config, config.state_next)
    current_raw = _canonical_json(current)
    _require(_read_bytes(final, mode_0600=True) == current_raw, "authoritative state changed")
    raw = _canonical_json(successor)
    _write_exclusive(next_path, raw)
    operations.checkpoint(f"state_next_written:{successor['state']}")
    _require(_read_bytes(final, mode_0600=True) == current_raw, "authoritative state changed before CAS")
    os.replace(next_path, final)
    _fsync_parent(final)
    operations.checkpoint(f"state_adopted:{successor['state']}")
    return successor


def _reconcile_state_next(
    config: RunnerConfig, base: Mapping[str, Any], state: dict[str, Any], operations: Operations,
) -> dict[str, Any]:
    next_path = _path(config, config.state_next)
    if not (next_path.exists() or next_path.is_symlink()):
        return state
    try:
        successor, raw = _read_state(next_path, config, base)
        _require(successor["state"] in _ALLOWED_TRANSITIONS.get(state["state"], set()), "next state is not an exact successor")
        _require(_read_bytes(_path(config, config.state_final), mode_0600=True) == _canonical_json(state), "authoritative state changed")
        os.replace(next_path, _path(config, config.state_final))
        _fsync_parent(_path(config, config.state_final))
        operations.checkpoint(f"state_next_recovered:{successor['state']}")
        return successor
    except CanonicalStrategicStaticOptimizerRunnerV1Error:
        _unlink_if_present(next_path)
        return state


def _ledger_details(raw: bytes, operations: Operations) -> tuple[Any, dict[str, dict[str, int]], dict[str, str | None]]:
    ledger = operations.parse(raw)
    summary, failures = operations.summarize(ledger)
    _validate_summary(summary, failures)
    return ledger, summary, failures


def _ledger_state(base: Mapping[str, Any], raw: bytes, summary: Any, failures: Any, name: str) -> dict[str, Any]:
    return {
        **base,
        "completion_summary": summary,
        "first_failure_origin_by_candidate": failures,
        "ledger_bytes": len(raw),
        "ledger_sha256": _sha256(raw),
        "state": name,
        "written_path_records": executor.EXPECTED_PATH_RECORDS,
    }


def _receipt_state(base: Mapping[str, Any], receipt: dict[str, Any]) -> dict[str, Any]:
    return {
        **base,
        "expected_receipt": receipt,
        "expected_receipt_sha256": _sha256(_canonical_json(receipt)),
        "state": "RECEIPT_PENDING",
    }


def _prepare_receipt(
    config: RunnerConfig, base: Mapping[str, Any], state: dict[str, Any], receipt: dict[str, Any], operations: Operations,
) -> dict[str, Any]:
    pending = _path(config, config.receipt_pending)
    _replace_pending(pending, _canonical_json(receipt))
    operations.checkpoint("receipt_pending_written")
    return _transition(config, base, state, _receipt_state(base, receipt), operations)


def _finish_receipt(
    config: RunnerConfig, base: Mapping[str, Any], state: dict[str, Any], operations: Operations,
) -> dict[str, Any]:
    receipt = state["expected_receipt"]
    raw = _canonical_json(receipt)
    pending = _path(config, config.receipt_pending)
    final = _path(config, config.receipt_final)
    if not (pending.exists() or pending.is_symlink()) or _read_bytes(pending, mode_0600=True) != raw:
        _replace_pending(pending, raw)
    _publish_no_replace(pending, final, raw)
    operations.checkpoint("receipt_published")
    if receipt["status"] == "completed":
        terminal = {
            **base,
            "ledger_bytes": receipt["ledger_bytes"],
            "ledger_sha256": receipt["ledger_sha256"],
            "public_receipt_sha256": _sha256(raw),
            "state": "PUBLIC_COMPLETE",
            "written_path_records": executor.EXPECTED_PATH_RECORDS,
        }
    else:
        terminal = {**base, "public_receipt_sha256": _sha256(raw), "state": "PUBLIC_FAILED"}
    state = _transition(config, base, state, terminal, operations)
    operations.checkpoint("terminal_state")
    return state


def _start_failed_receipt(
    config: RunnerConfig, base: Mapping[str, Any], state: dict[str, Any], operations: Operations,
) -> dict[str, Any]:
    _require(state["state"] == "STARTED", "only STARTED may fail")
    _unlink_if_present(_path(config, config.ledger_pending))
    _unlink_if_present(_path(config, config.receipt_pending))
    _require(not _path(config, config.receipt_final).exists(), "receipt final conflicts before receipt state")
    return _prepare_receipt(config, base, state, _failed_receipt(config, base), operations)


def _fresh(config: RunnerConfig, base: dict[str, Any], operations: Operations) -> dict[str, Any]:
    artifact_paths = (
        config.ledger_final, config.ledger_pending, config.receipt_final, config.receipt_pending,
        config.state_final, config.state_initial_pending, config.state_next,
    )
    _require(all(not (_path(config, item).exists() or _path(config, item).is_symlink()) for item in artifact_paths), "fresh output paths are not all absent")
    started = {**base, "state": "STARTED"}
    pending = _path(config, config.state_initial_pending)
    final = _path(config, config.state_final)
    raw = _canonical_json(started)
    _write_exclusive(pending, raw)
    operations.checkpoint("initial_pending_written")
    _publish_no_replace(pending, final, raw)
    operations.checkpoint("started_published")
    complete_ledger_materialized = False
    try:
        lineage = _read_bytes(_path(config, config.lineage_path), mode_0600=True)
        _require(len(lineage) == config.lineage_bytes and _sha256(lineage) == config.lineage_sha256, "private lineage identity differs")
        operations.checkpoint("private_lineage_read")
        panel = _read_bytes(_path(config, config.panel_path), mode_0600=True)
        _require(len(panel) == config.panel_bytes and _sha256(panel) == config.panel_sha256, "private panel identity differs")
        operations.checkpoint("private_panel_read")
        adapted = operations.adapt(panel, lineage)
        ledger = operations.execute(adapted)
        ledger_raw = operations.serialize(ledger)
        parsed, summary, failures = _ledger_details(ledger_raw, operations)
        _require(operations.serialize(parsed) == ledger_raw, "ledger parser round trip differs")
        _write_exclusive(_path(config, config.ledger_pending), ledger_raw)
        complete_ledger_materialized = True
        operations.checkpoint("ledger_pending_written")
        state = _transition(
            config, base, started, _ledger_state(base, ledger_raw, summary, failures, "LEDGER_PENDING"), operations
        )
    except Exception:
        if complete_ledger_materialized:
            return _recover(config, base, started, operations)
        return _finish_receipt(
            config, base, _start_failed_receipt(config, base, started, operations), operations
        )
    return _recover(config, base, state, operations)


def _recover(config: RunnerConfig, base: dict[str, Any], state: dict[str, Any], operations: Operations) -> dict[str, Any]:
    state, _ = _read_state(_path(config, config.state_final), config, base)
    state = _reconcile_state_next(config, base, state, operations)
    while True:
        name = state["state"]
        if name == "STARTED":
            _require(not _path(config, config.receipt_final).exists(), "receipt final conflicts before receipt state")
            pending = _path(config, config.ledger_pending)
            if pending.exists() and not pending.is_symlink():
                try:
                    raw = _read_bytes(pending, mode_0600=True)
                    _, summary, failures = _ledger_details(raw, operations)
                except Exception:
                    _unlink_if_present(pending)
                else:
                    state = _transition(
                        config, base, state,
                        _ledger_state(base, raw, summary, failures, "LEDGER_PENDING"), operations,
                    )
                    continue
            state = _start_failed_receipt(config, base, state, operations)
            continue
        if name == "LEDGER_PENDING":
            pending = _path(config, config.ledger_pending)
            final = _path(config, config.ledger_final)
            expected_hash, expected_bytes = state["ledger_sha256"], state["ledger_bytes"]
            pending_raw = _read_bytes(pending, mode_0600=True) if pending.exists() and not pending.is_symlink() else None
            final_raw = _read_bytes(final, mode_0600=True) if final.exists() and not final.is_symlink() else None
            for raw in (pending_raw, final_raw):
                if raw is not None:
                    _require(len(raw) == expected_bytes and _sha256(raw) == expected_hash, "ledger publication conflicts with state")
                    _, summary, failures = _ledger_details(raw, operations)
                    _require(summary == state["completion_summary"] and failures == state["first_failure_origin_by_candidate"], "ledger summary conflicts with state")
            _require(pending_raw is not None or final_raw is not None, "no authenticated ledger is available")
            if pending_raw is not None:
                _publish_no_replace(pending, final, pending_raw)
                final_raw = pending_raw
            _unlink_if_present(_path(config, config.receipt_pending))
            operations.checkpoint("ledger_published")
            state = _transition(
                config, base, state,
                {**state, "state": "LEDGER_COMPLETE"}, operations,
            )
            continue
        if name == "LEDGER_COMPLETE":
            final = _path(config, config.ledger_final)
            raw = _read_bytes(final, mode_0600=True)
            _require(len(raw) == state["ledger_bytes"] and _sha256(raw) == state["ledger_sha256"], "completed ledger identity differs")
            _, summary, failures = _ledger_details(raw, operations)
            _require(summary == state["completion_summary"] and failures == state["first_failure_origin_by_candidate"], "completed ledger summary differs")
            pending = _path(config, config.ledger_pending)
            if pending.exists() and not pending.is_symlink():
                _require(_read_bytes(pending, mode_0600=True) == raw, "leftover ledger pending conflicts")
                _unlink_if_present(pending)
            _unlink_if_present(_path(config, config.receipt_pending))
            receipt = _completed_receipt(config, base, raw, summary, failures)
            state = _prepare_receipt(config, base, state, receipt, operations)
            continue
        if name == "RECEIPT_PENDING":
            return _finish_receipt(config, base, state, operations)
        if name in ("PUBLIC_COMPLETE", "PUBLIC_FAILED"):
            receipt_raw = _read_bytes(_path(config, config.receipt_final), mode_0600=True)
            _require(_sha256(receipt_raw) == state["public_receipt_sha256"], "terminal receipt identity differs")
            receipt = _parse_canonical_json(receipt_raw, "terminal receipt is not canonical JSON")
            _validate_receipt(receipt, config, base)
            _require(
                (name == "PUBLIC_COMPLETE" and receipt["status"] == "completed")
                or (name == "PUBLIC_FAILED" and receipt["status"] == "failed"),
                "terminal state and receipt status differ",
            )
            if name == "PUBLIC_COMPLETE":
                ledger_raw = _read_bytes(_path(config, config.ledger_final), mode_0600=True)
                _require(
                    len(ledger_raw) == state["ledger_bytes"]
                    and _sha256(ledger_raw) == state["ledger_sha256"]
                    and receipt["ledger_bytes"] == state["ledger_bytes"]
                    and receipt["ledger_sha256"] == state["ledger_sha256"],
                    "terminal ledger identity differs",
                )
                _ledger_details(ledger_raw, operations)
            else:
                _require(
                    not (
                        _path(config, config.ledger_final).exists()
                        or _path(config, config.ledger_final).is_symlink()
                    ),
                    "failed terminal cannot contain a private ledger",
                )
            for pending_relative, final_relative in (
                (config.ledger_pending, config.ledger_final),
                (config.receipt_pending, config.receipt_final),
            ):
                pending = _path(config, pending_relative)
                if pending.exists() and not pending.is_symlink():
                    _require(_read_bytes(pending, mode_0600=True) == _read_bytes(_path(config, final_relative), mode_0600=True), "terminal pending artifact conflicts")
                    _unlink_if_present(pending)
            initial_pending = _path(config, config.state_initial_pending)
            if initial_pending.exists() or initial_pending.is_symlink():
                _require(not initial_pending.is_symlink(), "initial-state pending residue conflicts")
                _require(
                    _read_bytes(initial_pending, mode_0600=True)
                    == _canonical_json({**base, "state": "STARTED"}),
                    "initial-state pending residue conflicts",
                )
                _unlink_if_present(initial_pending)
            return state
        raise CanonicalStrategicStaticOptimizerRunnerV1Error("unknown run state")


def run(config: RunnerConfig = PRODUCTION_CONFIG, operations: Operations = Operations()) -> dict[str, Any]:
    """Perform the sole fresh execution or deterministic recovery."""

    identities = _governance_gate(config)
    base = _base_state(config, identities)
    state_final = _path(config, config.state_final)
    initial_pending = _path(config, config.state_initial_pending)
    if not (state_final.exists() or state_final.is_symlink()):
        if initial_pending.exists() or initial_pending.is_symlink():
            expected = _canonical_json({**base, "state": "STARTED"})
            if initial_pending.is_symlink() or _read_bytes(initial_pending, mode_0600=True) != expected:
                _replace_pending(initial_pending, expected)
            _publish_no_replace(initial_pending, state_final, expected)
            state = {**base, "state": "STARTED"}
            return _recover(config, base, state, operations)
        return _fresh(config, base, operations)
    state, _ = _read_state(state_final, config, base)
    return _recover(config, base, state, operations)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    state = run()
    print(json.dumps({"state": state["state"], "run_identity": state["run_identity"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
