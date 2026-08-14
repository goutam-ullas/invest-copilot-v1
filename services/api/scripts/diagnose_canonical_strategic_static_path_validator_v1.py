#!/usr/bin/env python3
"""One-shot narrow validator diagnostic for canonical static F1 variant zero."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Mapping

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.fund_policy import canonical_strategic_private_adapter_v1 as private_adapter
from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import canonical_strategic_static_optimizer_executor_v1 as executor


class CanonicalStrategicStaticPathValidatorDiagnosticV1Error(RuntimeError):
    """A governance, diagnostic-state, or publication invariant failed."""


CONTRACT_SHA256 = "a92039eb450cd57713d421dcd071ceac9e3ce45c9c16896c5f7c611cadda669f"
CONTRACT_REVIEW_SHA256 = "edcdefceb49c4d7988c431a63f78023602b5c9c234a3db2827db004c9c43e5b8"
CANDIDATE_ID = "static__F1_defensive"
VARIANT_ID = "eq_55_35_10__gold_base__bond_D5_DE_NL_IT_equal"
REASON_CODES = (
    "path_schema",
    "path_identity",
    "completed_origin_count",
    "common_array_lengths",
    "target_vector_shape",
    "target_decimal_text",
    "target_weight_sum",
    "fund_return_bound",
    "turnover_or_cost_bound",
    "failure_fields",
    "static_optimizer_fields",
    "no_failure_reproduced",
    "diagnostic_infrastructure",
)
AUTHORITY = {
    "allocation": False,
    "candidate_admission": False,
    "deployment": False,
    "historical_metrics": False,
    "ledger_admission": False,
    "orders": False,
    "owner_options": False,
    "private_value_read": True,
    "strategy_selection": False,
    "trades": False,
    "validator_diagnostic": True,
}
IMPLEMENTATION_PATHS = (
    "services/api/app/fund_policy/canonical_strategic_private_adapter_v1.py",
    "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
    "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v1.py",
    "services/api/scripts/diagnose_canonical_strategic_static_path_validator_v1.py",
    "services/api/tests/test_canonical_strategic_static_path_validator_diagnostic_v1.py",
)
GOVERNANCE_BINDINGS = {
    "docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-contract-v2-remediation-2026-08-11.json": "527de6d8dc9951975897ea24163eacfd5d5f32b824bb4eda2c4d982d8f937939",
    "docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-contract-v2-independent-review-2026-08-11.json": "48d4931801cd13ef7afce5db55d931e1ec04abfd75d8df16173c035d94cb90ee",
    "docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-v1-public-result-2026-08-11.json": "bd496a13c5eeed0924cf90f12f5d73e5c6e66103e6e0f40f2f371ec6a6f3050f",
    "docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-v1-terminal-independent-review-2026-08-11.json": "908104c96819779e958cdc3c77a0d06d1eaa2d9f8960c0344d6971254a8643c5",
    "docs/fund/canonical-strategic-static-path-validator-diagnostic-contract-v1-2026-08-11.json": "0a7194a475854be655e7c87652d608d85577d59daa144825a2536aac8e6363e6",
    "docs/fund/canonical-strategic-static-path-validator-diagnostic-contract-v2-closure-2026-08-11.json": CONTRACT_SHA256,
    "docs/fund/canonical-strategic-static-path-validator-diagnostic-contract-v2-independent-review-2026-08-11.json": CONTRACT_REVIEW_SHA256,
}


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
    execute_static_path: Callable[[Any, int, str], Mapping[str, Any]] = executor._execute_static_path
    checkpoint: Callable[[str], None] = lambda _name: None


PRODUCTION_CONFIG = DiagnosticConfig(
    root=ROOT,
    governance_bindings=GOVERNANCE_BINDINGS,
    contract_path="docs/fund/canonical-strategic-static-path-validator-diagnostic-contract-v2-closure-2026-08-11.json",
    contract_sha256=CONTRACT_SHA256,
    contract_review_path="docs/fund/canonical-strategic-static-path-validator-diagnostic-contract-v2-independent-review-2026-08-11.json",
    contract_review_sha256=CONTRACT_REVIEW_SHA256,
    implementation_paths=IMPLEMENTATION_PATHS,
    implementation_review_path="docs/fund/canonical-strategic-static-path-validator-diagnostic-v1-implementation-independent-review-2026-08-11.json",
    lineage_path="services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/lineage.json",
    lineage_sha256="48ba25321f3867940dee0e14aa80c3d3e9db57842d04d2410494dae5a8cafc5e",
    lineage_bytes=35618,
    panel_path="services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/extended-panels.csv",
    panel_sha256="ddf3f06fd1f23f86062887966963aca27e8d0d3caa1fe98c03cf58f52f29343e",
    panel_bytes=8561659,
    result_final="docs/fund/canonical-strategic-static-path-validator-diagnostic-v1-public-result-2026-08-11.json",
    result_pending="docs/fund/canonical-strategic-static-path-validator-diagnostic-v1-public-result-2026-08-11.json.pending",
    state_final="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-path-validator-diagnostic-v1.run-state.json",
    state_initial_pending="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-path-validator-diagnostic-v1.run-state.json.pending",
    state_next="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-path-validator-diagnostic-v1.run-state.json.next",
)

_RESULT_KEYS = {
    "artifact", "authority", "candidate_id", "contract_review_sha256",
    "contract_sha256", "implementation_review_sha256", "implementation_sha256",
    "input_hashes", "reason_code", "run_identity", "schema_version", "status",
    "variant_id",
}
_BASE_KEYS = {
    "artifact", "contract_review_sha256", "contract_sha256",
    "implementation_review_sha256", "implementation_sha256", "run_identity",
    "schema_version", "state",
}
_PENDING_KEYS = _BASE_KEYS | {"expected_result", "expected_result_sha256"}
_TERMINAL_KEYS = _BASE_KEYS | {"public_result_sha256"}
_TRANSITIONS = {
    "STARTED": {"RESULT_PENDING"},
    "RESULT_PENDING": {"PUBLIC_COMPLETE", "PUBLIC_FAILED"},
}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CanonicalStrategicStaticPathValidatorDiagnosticV1Error(message)


def _path(config: DiagnosticConfig, relative: str) -> Path:
    value = config.root / relative
    _require(value.is_absolute(), "configured path is not absolute")
    return value


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _canonical_json(value: Any) -> bytes:
    try:
        return json.dumps(
            value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
        ).encode("ascii") + b"\n"
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise CanonicalStrategicStaticPathValidatorDiagnosticV1Error("canonical serialization failed") from exc


def _parse_json(raw: bytes, message: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CanonicalStrategicStaticPathValidatorDiagnosticV1Error(message) from exc
    _require(type(value) is dict and raw == _canonical_json(value), message)
    return value


def _read(path: Path, *, private_mode: bool = False) -> bytes:
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise CanonicalStrategicStaticPathValidatorDiagnosticV1Error(f"cannot open {path}") from exc
    try:
        metadata = os.fstat(descriptor)
        _require(stat.S_ISREG(metadata.st_mode), f"{path} is not a regular file")
        if private_mode:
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


def _publish(pending: Path, final: Path, raw: bytes) -> None:
    _require(_read(pending, private_mode=True) == raw, "pending publication differs")
    if final.exists() or final.is_symlink():
        _require(_read(final, private_mode=True) == raw, "final publication conflicts")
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
    _require(config.contract_sha256 == CONTRACT_SHA256 or config.root != ROOT, "production contract differs")
    _require(config.contract_review_sha256 == CONTRACT_REVIEW_SHA256 or config.root != ROOT, "production review differs")
    for relative, expected_hash in config.governance_bindings.items():
        raw = _read(_path(config, relative))
        _require(_sha256(raw) == expected_hash, f"governance binding differs: {relative}")
        value = _parse_json(raw, f"governance binding is not canonical: {relative}")
        _require(type(value.get("artifact")) is str and bool(value["artifact"]), f"governance artifact differs: {relative}")
    review_raw = _read(_path(config, config.contract_review_path))
    _require(_sha256(review_raw) == config.contract_review_sha256, "contract review hash differs")
    _require(
        _parse_json(review_raw, "contract review is not canonical")
        == {
            "artifact": "canonical_strategic_static_path_validator_diagnostic_contract_v2_independent_review",
            "findings": [],
            "reviewed_contract": {"path": config.contract_path, "sha256": config.contract_sha256},
            "schema_version": "1.0",
            "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
            "verdict": "pass",
        },
        "contract review schema differs",
    )
    file_hashes = {
        relative: _sha256(_read(_path(config, relative)))
        for relative in sorted(config.implementation_paths)
    }
    _require(tuple(file_hashes) == tuple(sorted(config.implementation_paths)), "implementation path set differs")
    review_bytes = _read(_path(config, config.implementation_review_path))
    review = _parse_json(review_bytes, "implementation review is not canonical")
    _require(
        review == {
            "artifact": "canonical_strategic_static_path_validator_diagnostic_v1_implementation_independent_review",
            "contract_review_sha256": config.contract_review_sha256,
            "contract_sha256": config.contract_sha256,
            "findings": [],
            "reviewed_files": file_hashes,
            "schema_version": "1.0",
            "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
            "verdict": "pass",
        },
        "implementation review differs",
    )
    return {
        "implementation_review_sha256": _sha256(review_bytes),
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
        "artifact": "canonical_strategic_static_path_validator_diagnostic_v1_run_state",
        "contract_review_sha256": config.contract_review_sha256,
        "contract_sha256": config.contract_sha256,
        "implementation_review_sha256": identities["implementation_review_sha256"],
        "implementation_sha256": identities["implementation_sha256"],
        "run_identity": _sha256(_canonical_json(material)),
        "schema_version": "1.0",
    }


def classify_static_path(record: Any) -> str:
    """Evaluate the static path predicates in exact executor source order."""

    if type(record) is not dict or set(record) != executor._PATH_KEYS:
        return "path_schema"
    if not (
        record["candidate_id"] == CANDIDATE_ID
        and record["kind"] == "static_anchor"
        and record["tier"] == "F1_defensive"
        and record["variant_id"] == VARIANT_ID
    ):
        return "path_identity"
    completed = record["completed_origin_count"]
    if type(completed) is not int or not 0 <= completed <= len(executor.ORIGINS):
        return "completed_origin_count"
    common = ("fund_returns", "target_weights", "trading_costs", "turnovers")
    if not all(type(record[key]) is list and len(record[key]) == completed for key in common):
        return "common_array_lengths"
    for weights in record["target_weights"]:
        if type(weights) is not list or len(weights) != 6:
            return "target_vector_shape"
        try:
            parsed = [
                executor._canonical_decimal(value, name="target weight", minimum=Decimal(0))
                for value in weights
            ]
        except executor.CanonicalStrategicStaticOptimizerExecutorV1Error:
            return "target_decimal_text"
        if abs(sum(parsed) - Decimal("1.000000000000")) > Decimal("0.000000000001"):
            return "target_weight_sum"
    for value in record["fund_returns"]:
        try:
            valid = executor._canonical_decimal(value, name="fund return") > Decimal(-1)
        except executor.CanonicalStrategicStaticOptimizerExecutorV1Error:
            valid = False
        if not valid:
            return "fund_return_bound"
    for key in ("trading_costs", "turnovers"):
        for value in record[key]:
            try:
                executor._canonical_decimal(value, name=key, minimum=Decimal(0))
            except executor.CanonicalStrategicStaticOptimizerExecutorV1Error:
                return "turnover_or_cost_bound"
    if completed == len(executor.ORIGINS):
        failure_valid = record["failure_origin"] is None and record["failure_reason"] is None
    else:
        failure_valid = (
            record["failure_origin"] == executor.ORIGINS[completed]
            and record["failure_reason"] == "static_per_rebalance_turnover_breach"
        )
    if not failure_valid:
        return "failure_fields"
    if not (
        record["target_weight_units"] is None
        and record["objectives"] is None
        and record["feasible_candidates"] is None
    ):
        return "static_optimizer_fields"
    return "no_failure_reproduced"


def _result(config: DiagnosticConfig, base: Mapping[str, Any], reason: str) -> dict[str, Any]:
    value = {
        "artifact": "canonical_strategic_static_path_validator_diagnostic_v1_public_result",
        "authority": dict(AUTHORITY),
        "candidate_id": CANDIDATE_ID,
        "contract_review_sha256": base["contract_review_sha256"],
        "contract_sha256": base["contract_sha256"],
        "implementation_review_sha256": base["implementation_review_sha256"],
        "implementation_sha256": base["implementation_sha256"],
        "input_hashes": {"lineage_sha256": config.lineage_sha256, "panel_sha256": config.panel_sha256},
        "reason_code": reason,
        "run_identity": base["run_identity"],
        "schema_version": "1.0",
        "status": "diagnostic_failed" if reason == "diagnostic_infrastructure" else "diagnostic_completed",
        "variant_id": VARIANT_ID,
    }
    _validate_result(value, config, base)
    return value


def _validate_result(value: Any, config: DiagnosticConfig, base: Mapping[str, Any]) -> None:
    _require(type(value) is dict and set(value) == _RESULT_KEYS, "result schema differs")
    _require(
        value["artifact"] == "canonical_strategic_static_path_validator_diagnostic_v1_public_result"
        and value["authority"] == AUTHORITY
        and value["candidate_id"] == CANDIDATE_ID
        and value["variant_id"] == VARIANT_ID
        and value["contract_review_sha256"] == base["contract_review_sha256"]
        and value["contract_sha256"] == base["contract_sha256"]
        and value["implementation_review_sha256"] == base["implementation_review_sha256"]
        and value["implementation_sha256"] == base["implementation_sha256"]
        and value["input_hashes"] == {"lineage_sha256": config.lineage_sha256, "panel_sha256": config.panel_sha256}
        and value["run_identity"] == base["run_identity"]
        and value["schema_version"] == "1.0"
        and value["reason_code"] in REASON_CODES,
        "result identities or reason differ",
    )
    expected_status = "diagnostic_failed" if value["reason_code"] == "diagnostic_infrastructure" else "diagnostic_completed"
    _require(value["status"] == expected_status, "result status matrix differs")


def _validate_state(state: Any, config: DiagnosticConfig, base: Mapping[str, Any]) -> None:
    _require(type(state) is dict and all(state.get(key) == value for key, value in base.items()), "state identities differ")
    expected = {
        "STARTED": _BASE_KEYS,
        "RESULT_PENDING": _PENDING_KEYS,
        "PUBLIC_COMPLETE": _TERMINAL_KEYS,
        "PUBLIC_FAILED": _TERMINAL_KEYS,
    }.get(state.get("state"))
    _require(expected is not None and set(state) == expected, "state schema differs")
    if state["state"] == "RESULT_PENDING":
        _validate_result(state["expected_result"], config, base)
        _require(state["expected_result_sha256"] == _sha256(_canonical_json(state["expected_result"])), "embedded result hash differs")


def _read_state(config: DiagnosticConfig, base: Mapping[str, Any], path: Path) -> dict[str, Any]:
    state = _parse_json(_read(path, private_mode=True), "state is not canonical")
    _validate_state(state, config, base)
    return state


def _transition(
    config: DiagnosticConfig, base: Mapping[str, Any], current: Mapping[str, Any], successor: dict[str, Any], operations: DiagnosticOperations,
) -> dict[str, Any]:
    _validate_state(successor, config, base)
    _require(successor["state"] in _TRANSITIONS[current["state"]], "transition differs")
    final, next_path = _path(config, config.state_final), _path(config, config.state_next)
    current_raw = _canonical_json(current)
    _require(_read(final, private_mode=True) == current_raw, "authoritative state changed")
    _write_exclusive(next_path, _canonical_json(successor))
    operations.checkpoint(f"state_next_written:{successor['state']}")
    _require(_read(final, private_mode=True) == current_raw, "authoritative state changed before CAS")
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
        _require(successor["state"] in _TRANSITIONS.get(state["state"], set()), "stale successor")
        _require(_read(_path(config, config.state_final), private_mode=True) == _canonical_json(state), "authoritative state changed")
        os.replace(next_path, _path(config, config.state_final))
        _fsync_parent(_path(config, config.state_final))
        operations.checkpoint(f"state_next_recovered:{successor['state']}")
        return successor
    except CanonicalStrategicStaticPathValidatorDiagnosticV1Error:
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
    result, pending = state["expected_result"], _path(config, config.result_pending)
    raw = _canonical_json(result)
    matches = False
    if pending.exists() and not pending.is_symlink():
        try:
            matches = _read(pending, private_mode=True) == raw
        except CanonicalStrategicStaticPathValidatorDiagnosticV1Error:
            matches = False
    if not matches:
        _replace_pending(pending, raw)
    _publish(pending, _path(config, config.result_final), raw)
    operations.checkpoint("result_published")
    terminal_name = "PUBLIC_FAILED" if result["status"] == "diagnostic_failed" else "PUBLIC_COMPLETE"
    terminal = {**base, "public_result_sha256": _sha256(raw), "state": terminal_name}
    state = _transition(config, base, state, terminal, operations)
    operations.checkpoint("terminal_state")
    return state


def _recover(config: DiagnosticConfig, base: dict[str, Any], operations: DiagnosticOperations) -> dict[str, Any]:
    state = _read_state(config, base, _path(config, config.state_final))
    state = _reconcile_next(config, base, state, operations)
    while True:
        if state["state"] == "STARTED":
            _unlink(_path(config, config.result_pending))
            final = _path(config, config.result_final)
            _require(not (final.exists() or final.is_symlink()), "result final conflicts before pending state")
            state = _prepare_result(
                config, base, state, _result(config, base, "diagnostic_infrastructure"), operations
            )
            continue
        if state["state"] == "RESULT_PENDING":
            return _finish_result(config, base, state, operations)
        if state["state"] in ("PUBLIC_COMPLETE", "PUBLIC_FAILED"):
            raw = _read(_path(config, config.result_final), private_mode=True)
            _require(_sha256(raw) == state["public_result_sha256"], "terminal result hash differs")
            result = _parse_json(raw, "terminal result is not canonical")
            _validate_result(result, config, base)
            _require(
                (state["state"] == "PUBLIC_FAILED" and result["status"] == "diagnostic_failed")
                or (state["state"] == "PUBLIC_COMPLETE" and result["status"] == "diagnostic_completed"),
                "terminal status differs",
            )
            pending = _path(config, config.result_pending)
            if pending.exists() or pending.is_symlink():
                _require(not pending.is_symlink() and _read(pending, private_mode=True) == raw, "terminal pending conflicts")
                _unlink(pending)
            initial = _path(config, config.state_initial_pending)
            if initial.exists() or initial.is_symlink():
                _require(
                    not initial.is_symlink()
                    and _read(initial, private_mode=True) == _canonical_json({**base, "state": "STARTED"}),
                    "terminal initial pending conflicts",
                )
                _unlink(initial)
            return state
        raise CanonicalStrategicStaticPathValidatorDiagnosticV1Error("unknown state")


def _fresh(config: DiagnosticConfig, base: dict[str, Any], operations: DiagnosticOperations) -> dict[str, Any]:
    paths = (
        config.result_final, config.result_pending, config.state_final,
        config.state_initial_pending, config.state_next,
    )
    _require(all(not (_path(config, item).exists() or _path(config, item).is_symlink()) for item in paths), "output paths are not absent")
    started = {**base, "state": "STARTED"}
    initial, final = _path(config, config.state_initial_pending), _path(config, config.state_final)
    started_raw = _canonical_json(started)
    _write_exclusive(initial, started_raw)
    operations.checkpoint("initial_pending_written")
    _publish(initial, final, started_raw)
    operations.checkpoint("started_published")
    try:
        lineage = _read(_path(config, config.lineage_path), private_mode=True)
        _require(len(lineage) == config.lineage_bytes and _sha256(lineage) == config.lineage_sha256, "lineage identity differs")
        operations.checkpoint("private_lineage_read")
        panel = _read(_path(config, config.panel_path), private_mode=True)
        _require(len(panel) == config.panel_bytes and _sha256(panel) == config.panel_sha256, "panel identity differs")
        operations.checkpoint("private_panel_read")
        adapted = operations.adapt(panel, lineage)
        record = operations.execute_static_path(adapted, 0, "F1_defensive")
        reason = classify_static_path(record)
    except Exception:
        reason = "diagnostic_infrastructure"
    state = _prepare_result(config, base, started, _result(config, base, reason), operations)
    return _recover(config, base, operations)


def run(
    config: DiagnosticConfig = PRODUCTION_CONFIG,
    operations: DiagnosticOperations = DiagnosticOperations(),
) -> dict[str, Any]:
    """Execute the one narrow private path or perform output-only recovery."""

    identities = _governance_gate(config)
    base = _base(config, identities)
    final, initial = _path(config, config.state_final), _path(config, config.state_initial_pending)
    if not (final.exists() or final.is_symlink()):
        if initial.exists() or initial.is_symlink():
            raw = _canonical_json({**base, "state": "STARTED"})
            if initial.is_symlink() or _read(initial, private_mode=True) != raw:
                _replace_pending(initial, raw)
            _publish(initial, final, raw)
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
