#!/usr/bin/env python3
"""One-shot component diagnostic for the failed canonical strategic execution."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.fund_policy import canonical_strategic_private_adapter_v1 as private_adapter
from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import canonical_strategic_static_optimizer_executor_v1 as executor


class CanonicalStrategicStaticOptimizerDiagnosticV1Error(RuntimeError):
    """A diagnostic governance, state, or publication invariant failed."""


CONTRACT_SHA256 = "527de6d8dc9951975897ea24163eacfd5d5f32b824bb4eda2c4d982d8f937939"
CONTRACT_REVIEW_SHA256 = "48d4931801cd13ef7afce5db55d931e1ec04abfd75d8df16173c035d94cb90ee"
IMPLEMENTATION_PATHS = (
    "services/api/app/fund_policy/canonical_strategic_private_adapter_v1.py",
    "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
    "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v1.py",
    "services/api/scripts/diagnose_canonical_strategic_static_optimizer_v1.py",
    "services/api/tests/test_canonical_strategic_static_optimizer_failure_diagnostic_v1.py",
)
GOVERNANCE_BINDINGS = {
    "docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-contract-v1-2026-08-11.json": "9f0859bb4c10c01929f710b50f9e81294d2cd934e52b516072eee69c5938397b",
    "docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-contract-v2-remediation-2026-08-11.json": CONTRACT_SHA256,
    "docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-contract-v2-independent-review-2026-08-11.json": CONTRACT_REVIEW_SHA256,
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v5-final-precedence-2026-08-11.json": "6d85584f22b5c2e141265d6f850493a6a87df653550798941d2cb6a156c9cf48",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v5-independent-review-2026-08-11.json": "c0f66f0d8201981c1086e3f9cec8a0fc51664ea44f93e05839923df7c1d4b9b6",
    "docs/fund/canonical-strategic-static-optimizer-v1-public-receipt-2026-08-11.json": "99aed173c1015250fc22eff4e0512c63e1aa640cfff7f554fe7fe0987766ec7b",
    "docs/fund/canonical-strategic-static-optimizer-v1-terminal-failure-independent-review-2026-08-11.json": "b642b90b97095068f32ea9aaa7580175b5e5e4035df9c0d8cda2a175b71cd6cd",
    "docs/fund/pilot-project_owner-standing-research-and-construction-authorization-2026-08-10.json": "b962883fb9cbf17ab5172778f112428277bb0b2605198be55651869a39b1b1cf",
}

AUTHORITY = {
    "allocation": False,
    "candidate_admission": False,
    "deployment": False,
    "historical_metrics": False,
    "ledger_admission": False,
    "orders": False,
    "owner_options": False,
    "strategy_selection": False,
    "trades": False,
}
COMPONENT_STAGES = (
    "authenticate_panel",
    "build_manifest",
    "execute_static_path",
    "execute_optimizer_variant_paths",
    "validate_path_record",
    "validate_ledger",
    "serialize_ledger_in_memory",
    "parse_ledger_in_memory",
    "roundtrip_ledger_in_memory",
    "completion_summary",
)
PERMITTED_EXCEPTION_TYPES = (
    private_adapter.CanonicalStrategicPrivateAdapterError,
    runtime.CanonicalStrategicRuntimeV5Error,
    executor.CanonicalStrategicStaticOptimizerExecutorV1Error,
)
PERMITTED_EXCEPTION_NAMES = tuple(item.__name__ for item in PERMITTED_EXCEPTION_TYPES)


@dataclass(frozen=True)
class DiagnosticConfig:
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
    result_final: str
    result_pending: str
    state_final: str
    state_initial_pending: str
    state_next: str


@dataclass(frozen=True)
class DiagnosticOperations:
    adapt: Callable[[bytes, bytes], Any] = private_adapter.adapt_authenticated_private_panel
    build_manifest: Callable[[Any], Any] = executor.build_manifest
    execute_static_path: Callable[[Any, int, str], Any] = executor._execute_static_path
    execute_optimizer_variant_paths: Callable[[Any, int], Any] = executor._execute_optimizer_variant_paths
    validate_path_record: Callable[[Mapping[str, Any], str, str], None] = executor._validate_path_record
    validate_ledger: Callable[[Any], None] = executor.validate_ledger
    serialize: Callable[[Any], bytes] = executor.canonical_ledger_bytes
    parse: Callable[[bytes], Any] = executor.parse_canonical_ledger_bytes
    completion_summary: Callable[[Any], Any] = executor.completion_summary
    checkpoint: Callable[[str], None] = lambda _name: None


PRODUCTION_CONFIG = DiagnosticConfig(
    root=ROOT,
    governance_bindings=GOVERNANCE_BINDINGS,
    contract_path="docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-contract-v2-remediation-2026-08-11.json",
    contract_sha256=CONTRACT_SHA256,
    contract_review_path="docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-contract-v2-independent-review-2026-08-11.json",
    contract_review_sha256=CONTRACT_REVIEW_SHA256,
    implementation_paths=IMPLEMENTATION_PATHS,
    implementation_review_path="docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-v1-implementation-independent-review-2026-08-11.json",
    lineage_path="services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/lineage.json",
    lineage_sha256="48ba25321f3867940dee0e14aa80c3d3e9db57842d04d2410494dae5a8cafc5e",
    lineage_bytes=35618,
    panel_path="services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/extended-panels.csv",
    panel_sha256="ddf3f06fd1f23f86062887966963aca27e8d0d3caa1fe98c03cf58f52f29343e",
    panel_bytes=8561659,
    result_final="docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-v1-public-result-2026-08-11.json",
    result_pending="docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-v1-public-result-2026-08-11.json.pending",
    state_final="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-failure-diagnostic-v1.run-state.json",
    state_initial_pending="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-failure-diagnostic-v1.run-state.json.pending",
    state_next="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-failure-diagnostic-v1.run-state.json.next",
)

_RESULT_KEYS = {
    "artifact", "authority", "candidate_id", "contract_review_sha256",
    "contract_sha256", "exception_class", "exception_message_sha256",
    "implementation_review_sha256", "implementation_sha256", "input_hashes",
    "run_identity", "schema_version", "stage", "status", "variant_id",
}
_BASE_KEYS = {
    "artifact", "contract_review_sha256", "contract_sha256",
    "implementation_review_sha256", "implementation_sha256", "run_identity",
    "schema_version", "state",
}
_RESULT_PENDING_KEYS = _BASE_KEYS | {"expected_result", "expected_result_sha256"}
_TERMINAL_KEYS = _BASE_KEYS | {"public_result_sha256"}
_ALLOWED_TRANSITIONS = {
    "STARTED": {"RESULT_PENDING"},
    "RESULT_PENDING": {"PUBLIC_COMPLETE", "PUBLIC_FAILED"},
}


@dataclass(frozen=True)
class _Outcome:
    status: str
    stage: str
    candidate_id: str | None = None
    variant_id: str | None = None
    exception_class: str | None = None


class _FirstFailure(Exception):
    def __init__(self, outcome: _Outcome) -> None:
        super().__init__()
        self.outcome = outcome


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CanonicalStrategicStaticOptimizerDiagnosticV1Error(message)


def _path(config: DiagnosticConfig, relative: str) -> Path:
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
        raise CanonicalStrategicStaticOptimizerDiagnosticV1Error("canonical serialization failed") from exc


def _parse_canonical_json(raw: bytes, message: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CanonicalStrategicStaticOptimizerDiagnosticV1Error(message) from exc
    _require(type(value) is dict and raw == _canonical_json(value), message)
    return value


def _read_bytes(path: Path, *, mode_0600: bool = False) -> bytes:
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise CanonicalStrategicStaticOptimizerDiagnosticV1Error(f"cannot open {path}") from exc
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


def _publish_no_replace(pending: Path, final: Path, raw: bytes) -> None:
    _require(_read_bytes(pending, mode_0600=True) == raw, "pending publication bytes differ")
    if final.exists() or final.is_symlink():
        _require(_read_bytes(final, mode_0600=True) == raw, "existing final publication conflicts")
    else:
        os.link(pending, final, follow_symlinks=False)
        _fsync_parent(final)
    pending.unlink()
    _fsync_parent(pending)


def _unlink(path: Path) -> None:
    if path.exists() or path.is_symlink():
        path.unlink()
        _fsync_parent(path)


def _governance_gate(config: DiagnosticConfig) -> dict[str, str]:
    _require(config.contract_sha256 == CONTRACT_SHA256 or config.root != ROOT, "production contract hash differs")
    _require(config.contract_review_sha256 == CONTRACT_REVIEW_SHA256 or config.root != ROOT, "production review hash differs")
    for relative, expected_hash in config.governance_bindings.items():
        raw = _read_bytes(_path(config, relative))
        _require(_sha256(raw) == expected_hash, f"governance binding differs: {relative}")
        value = _parse_canonical_json(raw, f"governance binding is not canonical: {relative}")
        _require(type(value.get("artifact")) is str and bool(value["artifact"]), f"governance artifact differs: {relative}")
    review_raw = _read_bytes(_path(config, config.contract_review_path))
    _require(_sha256(review_raw) == config.contract_review_sha256, "contract review hash differs")
    review = _parse_canonical_json(review_raw, "contract review is not canonical")
    _require(
        review == {
            "artifact": "canonical_strategic_static_optimizer_failure_diagnostic_contract_v2_independent_review",
            "findings": [],
            "reviewed_contract": {"path": config.contract_path, "sha256": config.contract_sha256},
            "schema_version": "1.0",
            "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
            "verdict": "pass",
        },
        "contract review schema differs",
    )
    file_hashes = {
        relative: _sha256(_read_bytes(_path(config, relative)))
        for relative in sorted(config.implementation_paths)
    }
    _require(tuple(file_hashes) == tuple(sorted(config.implementation_paths)), "implementation path set differs")
    implementation_review_raw = _read_bytes(_path(config, config.implementation_review_path))
    implementation_review_sha256 = _sha256(implementation_review_raw)
    implementation_review = _parse_canonical_json(
        implementation_review_raw, "implementation review is not canonical"
    )
    _require(
        implementation_review == {
            "artifact": "canonical_strategic_static_optimizer_failure_diagnostic_v1_implementation_independent_review",
            "contract_review_sha256": config.contract_review_sha256,
            "contract_sha256": config.contract_sha256,
            "findings": [],
            "reviewed_files": file_hashes,
            "schema_version": "1.0",
            "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
            "verdict": "pass",
        },
        "implementation review schema or hashes differ",
    )
    return {
        "implementation_review_sha256": implementation_review_sha256,
        "implementation_sha256": _sha256(_canonical_json(file_hashes)),
    }


def _base(config: DiagnosticConfig, identities: Mapping[str, str]) -> dict[str, Any]:
    material = {
        "contract_review_sha256": config.contract_review_sha256,
        "contract_sha256": config.contract_sha256,
        "implementation_review_sha256": identities["implementation_review_sha256"],
        "implementation_sha256": identities["implementation_sha256"],
        "lineage_sha256": config.lineage_sha256,
        "panel_sha256": config.panel_sha256,
    }
    return {
        "artifact": "canonical_strategic_static_optimizer_failure_diagnostic_v1_run_state",
        "contract_review_sha256": config.contract_review_sha256,
        "contract_sha256": config.contract_sha256,
        "implementation_review_sha256": identities["implementation_review_sha256"],
        "implementation_sha256": identities["implementation_sha256"],
        "run_identity": _sha256(_canonical_json(material)),
        "schema_version": "1.0",
    }


def _result(config: DiagnosticConfig, base: Mapping[str, Any], outcome: _Outcome) -> dict[str, Any]:
    value = {
        "artifact": "canonical_strategic_static_optimizer_failure_diagnostic_v1_public_result",
        "authority": dict(AUTHORITY),
        "candidate_id": outcome.candidate_id,
        "contract_review_sha256": base["contract_review_sha256"],
        "contract_sha256": base["contract_sha256"],
        "exception_class": outcome.exception_class,
        "exception_message_sha256": None,
        "implementation_review_sha256": base["implementation_review_sha256"],
        "implementation_sha256": base["implementation_sha256"],
        "input_hashes": {"lineage_sha256": config.lineage_sha256, "panel_sha256": config.panel_sha256},
        "run_identity": base["run_identity"],
        "schema_version": "1.0",
        "stage": outcome.stage,
        "status": outcome.status,
        "variant_id": outcome.variant_id,
    }
    _validate_result(value, config, base)
    return value


def _validate_result(value: Any, config: DiagnosticConfig, base: Mapping[str, Any]) -> None:
    _require(type(value) is dict and set(value) == _RESULT_KEYS, "diagnostic result schema differs")
    _require(
        value["artifact"] == "canonical_strategic_static_optimizer_failure_diagnostic_v1_public_result"
        and value["authority"] == AUTHORITY
        and value["contract_review_sha256"] == base["contract_review_sha256"]
        and value["contract_sha256"] == base["contract_sha256"]
        and value["implementation_review_sha256"] == base["implementation_review_sha256"]
        and value["implementation_sha256"] == base["implementation_sha256"]
        and value["input_hashes"] == {"lineage_sha256": config.lineage_sha256, "panel_sha256": config.panel_sha256}
        and value["run_identity"] == base["run_identity"]
        and value["schema_version"] == "1.0"
        and value["exception_message_sha256"] is None,
        "diagnostic result immutable values differ",
    )
    status, stage = value["status"], value["stage"]
    if status == "diagnostic_failed":
        _require(
            stage == "diagnostic_infrastructure"
            and value["candidate_id"] is None
            and value["variant_id"] is None
            and value["exception_class"] is None,
            "diagnostic-failed result matrix differs",
        )
        return
    if status == "no_failure_reproduced":
        _require(
            stage == "no_failure_reproduced"
            and value["candidate_id"] is None
            and value["variant_id"] is None
            and value["exception_class"] is None,
            "no-failure result matrix differs",
        )
        return
    _require(status == "diagnostic_completed" and stage in COMPONENT_STAGES, "diagnostic-completed status or stage differs")
    _require(value["exception_class"] in PERMITTED_EXCEPTION_NAMES, "diagnostic exception class differs")
    if stage in ("execute_static_path", "validate_path_record"):
        _require(value["candidate_id"] in executor.CANDIDATE_IDS and value["variant_id"] in runtime.CANONICAL_VARIANT_IDS, "diagnostic path identity differs")
    elif stage == "execute_optimizer_variant_paths":
        _require(value["candidate_id"] is None and value["variant_id"] in runtime.CANONICAL_VARIANT_IDS, "optimizer diagnostic identity differs")
    else:
        _require(value["candidate_id"] is None and value["variant_id"] is None, "stage must not expose path identity")


def _component(stage: str, candidate: str | None, variant: str | None, call: Callable[[], Any]) -> Any:
    try:
        return call()
    except PERMITTED_EXCEPTION_TYPES as exc:
        raise _FirstFailure(
            _Outcome("diagnostic_completed", stage, candidate, variant, type(exc).__name__)
        ) from None


def _replay(panel_bytes: bytes, lineage_bytes: bytes, operations: DiagnosticOperations) -> _Outcome:
    try:
        panel = _component(
            "authenticate_panel", None, None,
            lambda: operations.adapt(panel_bytes, lineage_bytes),
        )
        manifest = _component("build_manifest", None, None, lambda: operations.build_manifest(panel))
        static_records: list[Any] = []
        for tier in executor.DESIGN_TIERS:
            candidate = f"static__{tier}"
            for variant_index, variant in enumerate(runtime.CANONICAL_VARIANT_IDS):
                static_records.append(
                    _component(
                        "execute_static_path", candidate, variant,
                        lambda index=variant_index, selected=tier: operations.execute_static_path(panel, index, selected),
                    )
                )
        optimizer_by_tier: dict[str, list[Any]] = {tier: [] for tier in executor.DESIGN_TIERS}
        for variant_index, variant in enumerate(runtime.CANONICAL_VARIANT_IDS):
            paths = _component(
                "execute_optimizer_variant_paths", None, variant,
                lambda index=variant_index: operations.execute_optimizer_variant_paths(panel, index),
            )
            for tier in executor.DESIGN_TIERS:
                optimizer_by_tier[tier].append(paths[tier])
        records = list(static_records)
        for tier in executor.DESIGN_TIERS:
            records.extend(optimizer_by_tier[tier])
        for record_index, candidate in enumerate(executor.CANDIDATE_IDS):
            offset = record_index * runtime.CANONICAL_VARIANT_COUNT
            for variant_index, variant in enumerate(runtime.CANONICAL_VARIANT_IDS):
                record = records[offset + variant_index]
                _component(
                    "validate_path_record", candidate, variant,
                    lambda item=record, selected=candidate, identity=variant: operations.validate_path_record(item, selected, identity),
                )
        ledger = executor.StaticOptimizerLedger(manifest, tuple(records))
        _component("validate_ledger", None, None, lambda: operations.validate_ledger(ledger))
        raw = _component("serialize_ledger_in_memory", None, None, lambda: operations.serialize(ledger))
        parsed = _component("parse_ledger_in_memory", None, None, lambda: operations.parse(raw))

        def roundtrip() -> None:
            if operations.serialize(parsed) != raw:
                raise executor.CanonicalStrategicStaticOptimizerExecutorV1Error(
                    "diagnostic roundtrip differs"
                )

        _component("roundtrip_ledger_in_memory", None, None, roundtrip)
        _component("completion_summary", None, None, lambda: operations.completion_summary(parsed))
        return _Outcome("no_failure_reproduced", "no_failure_reproduced")
    except _FirstFailure as failure:
        return failure.outcome


def _validate_state(state: Any, config: DiagnosticConfig, base: Mapping[str, Any]) -> None:
    _require(type(state) is dict and all(state.get(key) == value for key, value in base.items()), "diagnostic state identities differ")
    name = state.get("state")
    expected = {
        "STARTED": _BASE_KEYS,
        "RESULT_PENDING": _RESULT_PENDING_KEYS,
        "PUBLIC_COMPLETE": _TERMINAL_KEYS,
        "PUBLIC_FAILED": _TERMINAL_KEYS,
    }.get(name)
    _require(expected is not None and set(state) == expected, "diagnostic state schema differs")
    if name == "RESULT_PENDING":
        _validate_result(state["expected_result"], config, base)
        _require(state["expected_result_sha256"] == _sha256(_canonical_json(state["expected_result"])), "embedded result hash differs")


def _read_state(config: DiagnosticConfig, base: Mapping[str, Any], path: Path) -> dict[str, Any]:
    state = _parse_canonical_json(_read_bytes(path, mode_0600=True), "diagnostic state is not canonical")
    _validate_state(state, config, base)
    return state


def _transition(
    config: DiagnosticConfig, base: Mapping[str, Any], current: Mapping[str, Any], successor: dict[str, Any], operations: DiagnosticOperations,
) -> dict[str, Any]:
    _validate_state(successor, config, base)
    _require(successor["state"] in _ALLOWED_TRANSITIONS[current["state"]], "diagnostic transition differs")
    final, next_path = _path(config, config.state_final), _path(config, config.state_next)
    current_raw = _canonical_json(current)
    _require(_read_bytes(final, mode_0600=True) == current_raw, "authoritative diagnostic state changed")
    _write_exclusive(next_path, _canonical_json(successor))
    operations.checkpoint(f"state_next_written:{successor['state']}")
    _require(_read_bytes(final, mode_0600=True) == current_raw, "authoritative diagnostic state changed before CAS")
    os.replace(next_path, final)
    _fsync_parent(final)
    operations.checkpoint(f"state_adopted:{successor['state']}")
    return successor


def _reconcile_next(
    config: DiagnosticConfig, base: Mapping[str, Any], state: dict[str, Any], operations: DiagnosticOperations,
) -> dict[str, Any]:
    next_path = _path(config, config.state_next)
    if not (next_path.exists() or next_path.is_symlink()):
        return state
    try:
        successor = _read_state(config, base, next_path)
        _require(successor["state"] in _ALLOWED_TRANSITIONS.get(state["state"], set()), "stale diagnostic successor")
        _require(_read_bytes(_path(config, config.state_final), mode_0600=True) == _canonical_json(state), "authoritative diagnostic state changed")
        os.replace(next_path, _path(config, config.state_final))
        _fsync_parent(_path(config, config.state_final))
        operations.checkpoint(f"state_next_recovered:{successor['state']}")
        return successor
    except CanonicalStrategicStaticOptimizerDiagnosticV1Error:
        _unlink(next_path)
        return state


def _pending_state(base: Mapping[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    return {
        **base,
        "expected_result": result,
        "expected_result_sha256": _sha256(_canonical_json(result)),
        "state": "RESULT_PENDING",
    }


def _prepare_result(
    config: DiagnosticConfig, base: Mapping[str, Any], state: dict[str, Any], result: dict[str, Any], operations: DiagnosticOperations,
) -> dict[str, Any]:
    _replace_pending(_path(config, config.result_pending), _canonical_json(result))
    operations.checkpoint("result_pending_written")
    return _transition(config, base, state, _pending_state(base, result), operations)


def _finish_result(
    config: DiagnosticConfig, base: Mapping[str, Any], state: dict[str, Any], operations: DiagnosticOperations,
) -> dict[str, Any]:
    result = state["expected_result"]
    raw = _canonical_json(result)
    pending, final = _path(config, config.result_pending), _path(config, config.result_final)
    pending_matches = False
    if pending.exists() and not pending.is_symlink():
        try:
            pending_matches = _read_bytes(pending, mode_0600=True) == raw
        except CanonicalStrategicStaticOptimizerDiagnosticV1Error:
            pending_matches = False
    if not pending_matches:
        _replace_pending(pending, raw)
    _publish_no_replace(pending, final, raw)
    operations.checkpoint("result_published")
    terminal_name = "PUBLIC_FAILED" if result["status"] == "diagnostic_failed" else "PUBLIC_COMPLETE"
    terminal = {**base, "public_result_sha256": _sha256(raw), "state": terminal_name}
    state = _transition(config, base, state, terminal, operations)
    operations.checkpoint("terminal_state")
    return state


def _infrastructure_result(config: DiagnosticConfig, base: Mapping[str, Any]) -> dict[str, Any]:
    return _result(config, base, _Outcome("diagnostic_failed", "diagnostic_infrastructure"))


def _recover(
    config: DiagnosticConfig, base: dict[str, Any], operations: DiagnosticOperations,
) -> dict[str, Any]:
    state = _read_state(config, base, _path(config, config.state_final))
    state = _reconcile_next(config, base, state, operations)
    while True:
        if state["state"] == "STARTED":
            _unlink(_path(config, config.result_pending))
            _require(
                not (
                    _path(config, config.result_final).exists()
                    or _path(config, config.result_final).is_symlink()
                ),
                "result final conflicts before pending state",
            )
            state = _prepare_result(
                config, base, state, _infrastructure_result(config, base), operations
            )
            continue
        if state["state"] == "RESULT_PENDING":
            return _finish_result(config, base, state, operations)
        if state["state"] in ("PUBLIC_COMPLETE", "PUBLIC_FAILED"):
            raw = _read_bytes(_path(config, config.result_final), mode_0600=True)
            _require(_sha256(raw) == state["public_result_sha256"], "terminal diagnostic result hash differs")
            result = _parse_canonical_json(raw, "terminal diagnostic result is not canonical")
            _validate_result(result, config, base)
            _require(
                (state["state"] == "PUBLIC_FAILED" and result["status"] == "diagnostic_failed")
                or (
                    state["state"] == "PUBLIC_COMPLETE"
                    and result["status"] in ("diagnostic_completed", "no_failure_reproduced")
                ),
                "terminal diagnostic status differs",
            )
            pending = _path(config, config.result_pending)
            if pending.exists() or pending.is_symlink():
                _require(not pending.is_symlink() and _read_bytes(pending, mode_0600=True) == raw, "terminal pending result conflicts")
                _unlink(pending)
            initial = _path(config, config.state_initial_pending)
            if initial.exists() or initial.is_symlink():
                _require(
                    not initial.is_symlink()
                    and _read_bytes(initial, mode_0600=True)
                    == _canonical_json({**base, "state": "STARTED"}),
                    "terminal initial-state residue conflicts",
                )
                _unlink(initial)
            return state
        raise CanonicalStrategicStaticOptimizerDiagnosticV1Error("unknown diagnostic state")


def _fresh(
    config: DiagnosticConfig, base: dict[str, Any], operations: DiagnosticOperations,
) -> dict[str, Any]:
    paths = (
        config.result_final, config.result_pending, config.state_final,
        config.state_initial_pending, config.state_next,
    )
    _require(all(not (_path(config, item).exists() or _path(config, item).is_symlink()) for item in paths), "diagnostic output paths are not absent")
    started = {**base, "state": "STARTED"}
    initial, final = _path(config, config.state_initial_pending), _path(config, config.state_final)
    raw = _canonical_json(started)
    _write_exclusive(initial, raw)
    operations.checkpoint("initial_pending_written")
    _publish_no_replace(initial, final, raw)
    operations.checkpoint("started_published")
    try:
        lineage = _read_bytes(_path(config, config.lineage_path), mode_0600=True)
        _require(len(lineage) == config.lineage_bytes and _sha256(lineage) == config.lineage_sha256, "diagnostic lineage identity differs")
        operations.checkpoint("private_lineage_read")
        panel = _read_bytes(_path(config, config.panel_path), mode_0600=True)
        _require(len(panel) == config.panel_bytes and _sha256(panel) == config.panel_sha256, "diagnostic panel identity differs")
        operations.checkpoint("private_panel_read")
        outcome = _replay(panel, lineage, operations)
        result = _result(config, base, outcome)
    except Exception:
        result = _infrastructure_result(config, base)
    state = _prepare_result(config, base, started, result, operations)
    return _recover(config, base, operations)


def run(
    config: DiagnosticConfig = PRODUCTION_CONFIG,
    operations: DiagnosticOperations = DiagnosticOperations(),
) -> dict[str, Any]:
    """Execute the one diagnostic replay or perform deterministic recovery."""

    identities = _governance_gate(config)
    base = _base(config, identities)
    final, initial = _path(config, config.state_final), _path(config, config.state_initial_pending)
    if not (final.exists() or final.is_symlink()):
        if initial.exists() or initial.is_symlink():
            started_raw = _canonical_json({**base, "state": "STARTED"})
            if initial.is_symlink() or _read_bytes(initial, mode_0600=True) != started_raw:
                _replace_pending(initial, started_raw)
            _publish_no_replace(initial, final, started_raw)
            return _recover(config, base, operations)
        return _fresh(config, base, operations)
    return _recover(config, base, operations)


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    state = run()
    print(json.dumps({"run_identity": state["run_identity"], "state": state["state"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
