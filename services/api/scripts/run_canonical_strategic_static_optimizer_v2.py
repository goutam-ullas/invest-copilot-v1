#!/usr/bin/env python3
"""Governed one-shot runner for the canonical strategic V2 successor ledger."""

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
API_ROOT = ROOT / "services" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.fund_policy import canonical_strategic_private_adapter_v1 as private_adapter
from app.fund_policy import canonical_strategic_static_optimizer_executor_v2 as executor


class CanonicalStrategicStaticOptimizerRunnerV2Error(RuntimeError):
    """A V2 governance, state, publication, or recovery invariant failed."""


CONTRACT_SHA256 = "24aacec099ec4c2cede1e87c2eaac309194693ca9ba9ec9eb51a9efe33b0e3d3"
CONTRACT_REVIEW_SHA256 = "3ab3da318045c9f45f4a6cff1f7dacc4b4cb9c5145b77e2e7f7db4440257fdd4"
IMPLEMENTATION_PATHS = (
    "services/api/app/__init__.py",
    "services/api/app/fund_policy/__init__.py",
    "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
    "services/api/app/fund_policy/canonical_strategic_private_adapter_v1.py",
    "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v1.py",
    "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v2.py",
    "services/api/scripts/run_canonical_strategic_static_optimizer_v2.py",
    "services/api/tests/test_canonical_strategic_runtime_v5.py",
    "services/api/tests/test_canonical_strategic_runtime_v5_boundaries.py",
    "services/api/tests/test_canonical_strategic_static_optimizer_executor_v2.py",
    "services/api/tests/test_run_canonical_strategic_static_optimizer_v2.py",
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
    "docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-v1-public-result-2026-08-11.json": "bd496a13c5eeed0924cf90f12f5d73e5c6e66103e6e0f40f2f371ec6a6f3050f",
    "docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-v1-terminal-independent-review-2026-08-11.json": "908104c96819779e958cdc3c77a0d06d1eaa2d9f8960c0344d6971254a8643c5",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v1-2026-08-11.json": "aa0bc570747939fb3a29e0cd07554bdf7380574cecf284298237effa3a44f0d4",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v2-remediation-2026-08-11.json": "e133370a83de91b1f70696b1ea952e868a030a13ea5decbca131c0a21c9d0541",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v3-terminal-remediation-2026-08-11.json": "38ae838c031627eb63143710d0febe7942ab7b9f27cb811d2d2f180afdfd935c",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v4-crash-closure-2026-08-11.json": "13e05fd8612e81e6fd6bfab0e6e701a41be8977816e0ae68bccf08b1e561dacf",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v5-final-precedence-2026-08-11.json": "6d85584f22b5c2e141265d6f850493a6a87df653550798941d2cb6a156c9cf48",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v5-independent-review-2026-08-11.json": "c0f66f0d8201981c1086e3f9cec8a0fc51664ea44f93e05839923df7c1d4b9b6",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v6-serialization-successor-2026-08-11.json": "cc14366bdd7f60558445e212583a547b1b5c3ce2117d253dd5312147aaba96e1",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v7-successor-precedence-2026-08-11.json": "f2127b3cfdba5a595a74987fb3a622d859d9f18a486478a0cf0f1f9c93549b2b",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v7-independent-review-2026-08-11.json": "1705df34dabdf2b872bc134aa9c4108cd7ee71f4054d201600e16498a6866869",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v8-dependency-closure-2026-08-11.json": "4212bb5d44ae9e6bb29fd717c439be194f142ae04d2b3a40029b6f6c204d8779",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v9-import-closure-2026-08-11.json": "1cb343f4e9dc280726ae42b6d033b607c70fb0f214e9e05658689b346ddb0bf4",
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v10-root-import-closure-2026-08-11.json": CONTRACT_SHA256,
    "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v10-independent-review-2026-08-11.json": CONTRACT_REVIEW_SHA256,
    "docs/fund/canonical-strategic-static-optimizer-v1-public-receipt-2026-08-11.json": "99aed173c1015250fc22eff4e0512c63e1aa640cfff7f554fe7fe0987766ec7b",
    "docs/fund/canonical-strategic-static-optimizer-v1-terminal-failure-independent-review-2026-08-11.json": "b642b90b97095068f32ea9aaa7580175b5e5e4035df9c0d8cda2a175b71cd6cd",
    "docs/fund/canonical-strategic-static-path-validator-diagnostic-v1-public-result-2026-08-11.json": "4229e72335121048048154717f6f17cce36848d581d8ca8d4772eda884f77315",
    "docs/fund/canonical-strategic-static-path-validator-diagnostic-v1-terminal-independent-review-2026-08-11.json": "1099a5f629a1ee717b2cb9f77131f461b11e275ed0f032c6b989625f81c04372",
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
    contract_path="docs/fund/canonical-strategic-static-optimizer-ledger-contract-v10-root-import-closure-2026-08-11.json",
    contract_sha256=CONTRACT_SHA256,
    contract_review_path="docs/fund/canonical-strategic-static-optimizer-ledger-contract-v10-independent-review-2026-08-11.json",
    contract_review_sha256=CONTRACT_REVIEW_SHA256,
    implementation_paths=IMPLEMENTATION_PATHS,
    implementation_review_path="docs/fund/canonical-strategic-static-optimizer-v2-implementation-independent-review-2026-08-11.json",
    lineage_path="services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/lineage.json",
    lineage_sha256="48ba25321f3867940dee0e14aa80c3d3e9db57842d04d2410494dae5a8cafc5e",
    lineage_bytes=35618,
    panel_path="services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/extended-panels.csv",
    panel_sha256="ddf3f06fd1f23f86062887966963aca27e8d0d3caa1fe98c03cf58f52f29343e",
    panel_bytes=8561659,
    ledger_final="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-primary-ledger-v2.jsonl",
    ledger_pending="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-primary-ledger-v2.jsonl.pending",
    receipt_final="docs/fund/canonical-strategic-static-optimizer-v2-public-receipt-2026-08-11.json",
    receipt_pending="docs/fund/canonical-strategic-static-optimizer-v2-public-receipt-2026-08-11.json.pending",
    state_final="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-v2.run-state.json",
    state_initial_pending="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-v2.run-state.json.pending",
    state_next="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-v2.run-state.json.next",
)

AUTHORITY = {
    "allocation": False, "candidate_admission": False, "deployment": False,
    "orders": False, "owner_options": False, "trades": False,
}
_BASE_KEYS = {
    "artifact", "contract_review_sha256", "contract_sha256",
    "implementation_review_sha256", "implementation_sha256", "run_identity",
    "schema_version", "state",
}
_LEDGER_KEYS = _BASE_KEYS | {
    "completion_summary", "first_failure_origin_by_candidate", "ledger_bytes",
    "ledger_sha256", "written_path_records",
}
_RECEIPT_PENDING_KEYS = _BASE_KEYS | {"expected_receipt", "expected_receipt_sha256"}
_TERMINAL_COMPLETE_KEYS = _BASE_KEYS | {
    "ledger_bytes", "ledger_sha256", "public_receipt_sha256", "written_path_records",
}
_TERMINAL_FAILED_KEYS = _BASE_KEYS | {"public_receipt_sha256"}
_RECEIPT_KEYS = {
    "artifact", "authority", "completion_summary", "contract_review_sha256",
    "contract_sha256", "expected_path_records", "first_failure_origin_by_candidate",
    "implementation_review_sha256", "implementation_sha256", "input_hashes",
    "ledger_bytes", "ledger_sha256", "run_identity", "schema_version", "status",
    "written_path_records",
}
_TRANSITIONS = {
    "STARTED": {"LEDGER_PENDING", "RECEIPT_PENDING"},
    "LEDGER_PENDING": {"LEDGER_COMPLETE"},
    "LEDGER_COMPLETE": {"RECEIPT_PENDING"},
    "RECEIPT_PENDING": {"PUBLIC_COMPLETE", "PUBLIC_FAILED"},
}
_SHA_RE = re.compile(r"[0-9a-f]{64}")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CanonicalStrategicStaticOptimizerRunnerV2Error(message)


def _path(config: RunnerConfig, relative: str) -> Path:
    value = config.root / relative
    _require(value.is_absolute(), "configured path is not absolute")
    return value


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(
            value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
        ).encode("ascii") + b"\n"
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise CanonicalStrategicStaticOptimizerRunnerV2Error("canonical JSON failed") from exc


def _parse(raw: bytes, message: str, *, require_canonical: bool = True) -> dict[str, Any]:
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
        raise CanonicalStrategicStaticOptimizerRunnerV2Error(message) from exc
    _require(type(value) is dict, message)
    if require_canonical:
        _require(raw == _canonical(value), message)
    else:
        _canonical(value)
    return value


def _validate_governance_artifact(relative: str, value: Mapping[str, Any]) -> None:
    _require(
        type(value) is dict
        and type(value.get("artifact")) is str
        and bool(value["artifact"])
        and value["artifact"].isascii(),
        f"governance artifact differs: {relative}",
    )
    if "schema_version" in value:
        _require(
            type(value["schema_version"]) is str
            and bool(value["schema_version"])
            and value["schema_version"].isascii(),
            f"governance schema version differs: {relative}",
        )


def _read(path: Path, *, mode: bool = False) -> bytes:
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise CanonicalStrategicStaticOptimizerRunnerV2Error(f"cannot open {path}") from exc
    try:
        metadata = os.fstat(descriptor)
        _require(stat.S_ISREG(metadata.st_mode), f"{path} is not regular")
        if mode:
            _require(stat.S_IMODE(metadata.st_mode) == 0o600, f"{path} mode differs")
        chunks = []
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


def _write(path: Path, raw: bytes) -> None:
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
    _write(path, raw)


def _publish(pending: Path, final: Path, raw: bytes) -> None:
    _require(_read(pending, mode=True) == raw, "pending bytes differ")
    if final.exists() or final.is_symlink():
        _require(_read(final, mode=True) == raw, "final publication conflicts")
    else:
        os.link(pending, final, follow_symlinks=False)
        _fsync_parent(final)
    pending.unlink()
    _fsync_parent(pending)


def _unlink(path: Path) -> None:
    if path.exists() or path.is_symlink():
        path.unlink()
        _fsync_parent(path)


def _governance_gate(config: RunnerConfig) -> dict[str, str]:
    _require(config.contract_sha256 == CONTRACT_SHA256 or config.root != ROOT, "production contract differs")
    _require(config.contract_review_sha256 == CONTRACT_REVIEW_SHA256 or config.root != ROOT, "production review differs")
    for relative, expected in config.governance_bindings.items():
        raw = _read(_path(config, relative))
        _require(_sha(raw) == expected, f"governance binding differs: {relative}")
        artifact = _parse(
            raw, f"governance binding is not valid JSON: {relative}", require_canonical=False
        )
        _validate_governance_artifact(relative, artifact)
    review_raw = _read(_path(config, config.contract_review_path))
    _require(_sha(review_raw) == config.contract_review_sha256, "contract review hash differs")
    _require(
        _parse(review_raw, "contract review is not canonical")
        == {
            "artifact": "canonical_strategic_static_optimizer_ledger_contract_v10_independent_review",
            "findings": [],
            "reviewed_contract": {"path": config.contract_path, "sha256": config.contract_sha256},
            "schema_version": "1.0",
            "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
            "verdict": "pass",
        },
        "contract review schema differs",
    )
    file_hashes = {
        relative: _sha(_read(_path(config, relative)))
        for relative in sorted(config.implementation_paths)
    }
    _require(
        len(config.implementation_paths) == 11
        and tuple(file_hashes) == tuple(sorted(config.implementation_paths)),
        "implementation path set differs",
    )
    review_bytes = _read(_path(config, config.implementation_review_path))
    _require(
        _parse(review_bytes, "implementation review is not canonical")
        == {
            "artifact": "canonical_strategic_static_optimizer_v2_implementation_independent_review",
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
        "implementation_review_sha256": _sha(review_bytes),
        "implementation_sha256": _sha(_canonical(file_hashes)),
    }


def _base(config: RunnerConfig, identities: Mapping[str, str]) -> dict[str, Any]:
    material = {
        "contract_review_sha256": config.contract_review_sha256,
        "contract_sha256": config.contract_sha256,
        "implementation_review_sha256": identities["implementation_review_sha256"],
        "implementation_sha256": identities["implementation_sha256"],
        "lineage_sha256": config.lineage_sha256,
        "panel_sha256": config.panel_sha256,
    }
    return {
        "artifact": "canonical_strategic_static_optimizer_v2_run_state",
        "contract_review_sha256": config.contract_review_sha256,
        "contract_sha256": config.contract_sha256,
        "implementation_review_sha256": identities["implementation_review_sha256"],
        "implementation_sha256": identities["implementation_sha256"],
        "run_identity": _sha(_canonical(material)),
        "schema_version": "2.0",
    }


def _valid_hash(value: Any) -> bool:
    return type(value) is str and _SHA_RE.fullmatch(value) is not None


def _validate_summary(summary: Any, failures: Any) -> None:
    _require(type(summary) is dict and set(summary) == set(executor.CANDIDATE_IDS), "summary candidates differ")
    _require(type(failures) is dict and set(failures) == set(executor.CANDIDATE_IDS), "failure candidates differ")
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
            "summary values differ",
        )
        failure = failures[candidate]
        _require(
            (failure is None and item["ineligible"] == 0)
            or (type(failure) is str and failure in executor.ORIGINS and item["ineligible"] > 0),
            "failure summary differs",
        )


def _receipt(
    config: RunnerConfig, base: Mapping[str, Any], *, ledger: bytes | None = None,
    summary: Any = None, failures: Any = None,
) -> dict[str, Any]:
    completed = ledger is not None
    if completed:
        _validate_summary(summary, failures)
    return {
        "artifact": "canonical_strategic_static_optimizer_v2_public_receipt",
        "authority": dict(AUTHORITY),
        "completion_summary": summary if completed else None,
        "contract_review_sha256": base["contract_review_sha256"],
        "contract_sha256": base["contract_sha256"],
        "expected_path_records": executor.EXPECTED_PATH_RECORDS,
        "first_failure_origin_by_candidate": failures if completed else None,
        "implementation_review_sha256": base["implementation_review_sha256"],
        "implementation_sha256": base["implementation_sha256"],
        "input_hashes": {"lineage_sha256": config.lineage_sha256, "panel_sha256": config.panel_sha256},
        "ledger_bytes": len(ledger) if completed else None,
        "ledger_sha256": _sha(ledger) if completed else None,
        "run_identity": base["run_identity"],
        "schema_version": "2.0",
        "status": "completed" if completed else "failed",
        "written_path_records": executor.EXPECTED_PATH_RECORDS if completed else None,
    }


def _validate_receipt(value: Any, config: RunnerConfig, base: Mapping[str, Any]) -> None:
    _require(type(value) is dict and set(value) == _RECEIPT_KEYS, "receipt schema differs")
    common = {
        "artifact": "canonical_strategic_static_optimizer_v2_public_receipt",
        "authority": AUTHORITY,
        "contract_review_sha256": base["contract_review_sha256"],
        "contract_sha256": base["contract_sha256"],
        "expected_path_records": executor.EXPECTED_PATH_RECORDS,
        "implementation_review_sha256": base["implementation_review_sha256"],
        "implementation_sha256": base["implementation_sha256"],
        "input_hashes": {"lineage_sha256": config.lineage_sha256, "panel_sha256": config.panel_sha256},
        "run_identity": base["run_identity"],
        "schema_version": "2.0",
    }
    _require(all(value[key] == expected for key, expected in common.items()), "receipt identities differ")
    if value["status"] == "failed":
        _require(value == _receipt(config, base), "failed receipt differs")
    else:
        _require(value["status"] == "completed", "receipt status differs")
        _validate_summary(value["completion_summary"], value["first_failure_origin_by_candidate"])
        _require(
            type(value["ledger_bytes"]) is int and value["ledger_bytes"] > 0
            and _valid_hash(value["ledger_sha256"])
            and value["written_path_records"] == executor.EXPECTED_PATH_RECORDS,
            "completed receipt ledger identity differs",
        )


def _validate_state(state: Any, config: RunnerConfig, base: Mapping[str, Any]) -> None:
    _require(type(state) is dict and all(state.get(key) == value for key, value in base.items()), "state identities differ")
    name = state.get("state")
    expected = {
        "STARTED": _BASE_KEYS,
        "LEDGER_PENDING": _LEDGER_KEYS,
        "LEDGER_COMPLETE": _LEDGER_KEYS,
        "RECEIPT_PENDING": _RECEIPT_PENDING_KEYS,
        "PUBLIC_COMPLETE": _TERMINAL_COMPLETE_KEYS,
        "PUBLIC_FAILED": _TERMINAL_FAILED_KEYS,
    }.get(name)
    _require(expected is not None and set(state) == expected, "state schema differs")
    if name in ("LEDGER_PENDING", "LEDGER_COMPLETE"):
        _validate_summary(state["completion_summary"], state["first_failure_origin_by_candidate"])
        _require(type(state["ledger_bytes"]) is int and state["ledger_bytes"] > 0 and _valid_hash(state["ledger_sha256"]) and state["written_path_records"] == executor.EXPECTED_PATH_RECORDS, "ledger state differs")
    elif name == "RECEIPT_PENDING":
        _validate_receipt(state["expected_receipt"], config, base)
        _require(state["expected_receipt_sha256"] == _sha(_canonical(state["expected_receipt"])), "embedded receipt hash differs")
    elif name == "PUBLIC_COMPLETE":
        _require(type(state["ledger_bytes"]) is int and state["ledger_bytes"] > 0 and _valid_hash(state["ledger_sha256"]) and state["written_path_records"] == executor.EXPECTED_PATH_RECORDS, "terminal ledger state differs")


def _read_state(config: RunnerConfig, base: Mapping[str, Any], path: Path) -> dict[str, Any]:
    state = _parse(_read(path, mode=True), "state is not canonical")
    _validate_state(state, config, base)
    return state


def _transition(
    config: RunnerConfig, base: Mapping[str, Any], current: Mapping[str, Any], successor: dict[str, Any], operations: Operations,
) -> dict[str, Any]:
    _validate_state(successor, config, base)
    _require(successor["state"] in _TRANSITIONS[current["state"]], "transition differs")
    final, next_path = _path(config, config.state_final), _path(config, config.state_next)
    current_raw = _canonical(current)
    _require(_read(final, mode=True) == current_raw, "authoritative state changed")
    _write(next_path, _canonical(successor))
    operations.checkpoint(f"state_next_written:{successor['state']}")
    _require(_read(final, mode=True) == current_raw, "authoritative state changed before CAS")
    os.replace(next_path, final)
    _fsync_parent(final)
    operations.checkpoint(f"state_adopted:{successor['state']}")
    return successor


def _reconcile_next(
    config: RunnerConfig, base: Mapping[str, Any], state: dict[str, Any], operations: Operations,
) -> dict[str, Any]:
    next_path = _path(config, config.state_next)
    if not (next_path.exists() or next_path.is_symlink()):
        return state
    try:
        successor = _read_state(config, base, next_path)
        _require(successor["state"] in _TRANSITIONS.get(state["state"], set()), "stale successor")
        _require(_read(_path(config, config.state_final), mode=True) == _canonical(state), "authoritative state changed")
        os.replace(next_path, _path(config, config.state_final))
        _fsync_parent(_path(config, config.state_final))
        operations.checkpoint(f"state_next_recovered:{successor['state']}")
        return successor
    except CanonicalStrategicStaticOptimizerRunnerV2Error:
        _unlink(next_path)
        return state


def _ledger_details(raw: bytes, operations: Operations) -> tuple[Any, Any, Any]:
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
        "ledger_sha256": _sha(raw),
        "state": name,
        "written_path_records": executor.EXPECTED_PATH_RECORDS,
    }


def _receipt_state(base: Mapping[str, Any], receipt: dict[str, Any]) -> dict[str, Any]:
    return {
        **base,
        "expected_receipt": receipt,
        "expected_receipt_sha256": _sha(_canonical(receipt)),
        "state": "RECEIPT_PENDING",
    }


def _prepare_receipt(
    config: RunnerConfig, base: Mapping[str, Any], state: dict[str, Any], receipt: dict[str, Any], operations: Operations,
) -> dict[str, Any]:
    _replace_pending(_path(config, config.receipt_pending), _canonical(receipt))
    operations.checkpoint("receipt_pending_written")
    return _transition(config, base, state, _receipt_state(base, receipt), operations)


def _finish_receipt(
    config: RunnerConfig, base: Mapping[str, Any], state: dict[str, Any], operations: Operations,
) -> dict[str, Any]:
    receipt, pending = state["expected_receipt"], _path(config, config.receipt_pending)
    raw = _canonical(receipt)
    matches = False
    if pending.exists() and not pending.is_symlink():
        try:
            matches = _read(pending, mode=True) == raw
        except CanonicalStrategicStaticOptimizerRunnerV2Error:
            matches = False
    if not matches:
        _replace_pending(pending, raw)
    _publish(pending, _path(config, config.receipt_final), raw)
    operations.checkpoint("receipt_published")
    if receipt["status"] == "completed":
        terminal = {
            **base,
            "ledger_bytes": receipt["ledger_bytes"],
            "ledger_sha256": receipt["ledger_sha256"],
            "public_receipt_sha256": _sha(raw),
            "state": "PUBLIC_COMPLETE",
            "written_path_records": executor.EXPECTED_PATH_RECORDS,
        }
    else:
        terminal = {**base, "public_receipt_sha256": _sha(raw), "state": "PUBLIC_FAILED"}
    state = _transition(config, base, state, terminal, operations)
    operations.checkpoint("terminal_state")
    return state


def _start_failure(
    config: RunnerConfig, base: Mapping[str, Any], state: dict[str, Any], operations: Operations,
) -> dict[str, Any]:
    _require(state["state"] == "STARTED", "only STARTED may publish failure")
    _unlink(_path(config, config.ledger_pending))
    _unlink(_path(config, config.receipt_pending))
    final = _path(config, config.receipt_final)
    _require(not (final.exists() or final.is_symlink()), "receipt final conflicts")
    return _prepare_receipt(config, base, state, _receipt(config, base), operations)


def _recover(config: RunnerConfig, base: dict[str, Any], operations: Operations) -> dict[str, Any]:
    state = _read_state(config, base, _path(config, config.state_final))
    state = _reconcile_next(config, base, state, operations)
    while True:
        name = state["state"]
        if name == "STARTED":
            receipt_final = _path(config, config.receipt_final)
            _require(
                not (receipt_final.exists() or receipt_final.is_symlink()),
                "receipt final conflicts before receipt state",
            )
            pending = _path(config, config.ledger_pending)
            if pending.exists() and not pending.is_symlink():
                try:
                    raw = _read(pending, mode=True)
                    _, summary, failures = _ledger_details(raw, operations)
                except Exception:
                    _unlink(pending)
                else:
                    state = _transition(config, base, state, _ledger_state(base, raw, summary, failures, "LEDGER_PENDING"), operations)
                    continue
            state = _start_failure(config, base, state, operations)
            continue
        if name == "LEDGER_PENDING":
            pending, final = _path(config, config.ledger_pending), _path(config, config.ledger_final)
            pending_raw = _read(pending, mode=True) if pending.exists() and not pending.is_symlink() else None
            final_raw = _read(final, mode=True) if final.exists() and not final.is_symlink() else None
            for raw in (pending_raw, final_raw):
                if raw is not None:
                    _require(len(raw) == state["ledger_bytes"] and _sha(raw) == state["ledger_sha256"], "ledger conflicts with state")
                    _, summary, failures = _ledger_details(raw, operations)
                    _require(summary == state["completion_summary"] and failures == state["first_failure_origin_by_candidate"], "ledger summary conflicts")
            _require(pending_raw is not None or final_raw is not None, "authenticated ledger is absent")
            if pending_raw is not None:
                _publish(pending, final, pending_raw)
            _unlink(_path(config, config.receipt_pending))
            operations.checkpoint("ledger_published")
            state = _transition(config, base, state, {**state, "state": "LEDGER_COMPLETE"}, operations)
            continue
        if name == "LEDGER_COMPLETE":
            raw = _read(_path(config, config.ledger_final), mode=True)
            _require(len(raw) == state["ledger_bytes"] and _sha(raw) == state["ledger_sha256"], "completed ledger differs")
            _, summary, failures = _ledger_details(raw, operations)
            _require(summary == state["completion_summary"] and failures == state["first_failure_origin_by_candidate"], "completed ledger summary differs")
            pending = _path(config, config.ledger_pending)
            if pending.exists() or pending.is_symlink():
                _require(not pending.is_symlink() and _read(pending, mode=True) == raw, "leftover ledger conflicts")
                _unlink(pending)
            _unlink(_path(config, config.receipt_pending))
            state = _prepare_receipt(config, base, state, _receipt(config, base, ledger=raw, summary=summary, failures=failures), operations)
            continue
        if name == "RECEIPT_PENDING":
            return _finish_receipt(config, base, state, operations)
        if name in ("PUBLIC_COMPLETE", "PUBLIC_FAILED"):
            receipt_raw = _read(_path(config, config.receipt_final), mode=True)
            _require(_sha(receipt_raw) == state["public_receipt_sha256"], "terminal receipt differs")
            receipt = _parse(receipt_raw, "terminal receipt is not canonical")
            _validate_receipt(receipt, config, base)
            _require((name == "PUBLIC_COMPLETE" and receipt["status"] == "completed") or (name == "PUBLIC_FAILED" and receipt["status"] == "failed"), "terminal status differs")
            if name == "PUBLIC_COMPLETE":
                ledger_raw = _read(_path(config, config.ledger_final), mode=True)
                _require(
                    len(ledger_raw) == state["ledger_bytes"]
                    and _sha(ledger_raw) == state["ledger_sha256"]
                    and receipt["ledger_bytes"] == state["ledger_bytes"]
                    and receipt["ledger_sha256"] == state["ledger_sha256"],
                    "terminal ledger differs",
                )
                _ledger_details(ledger_raw, operations)
            else:
                ledger_final = _path(config, config.ledger_final)
                _require(not (ledger_final.exists() or ledger_final.is_symlink()), "failed V2 terminal contains ledger")
            for pending_relative, final_relative in (
                (config.ledger_pending, config.ledger_final),
                (config.receipt_pending, config.receipt_final),
            ):
                pending = _path(config, pending_relative)
                if pending.exists() or pending.is_symlink():
                    _require(not pending.is_symlink() and _read(pending, mode=True) == _read(_path(config, final_relative), mode=True), "terminal pending conflicts")
                    _unlink(pending)
            initial = _path(config, config.state_initial_pending)
            if initial.exists() or initial.is_symlink():
                _require(not initial.is_symlink() and _read(initial, mode=True) == _canonical({**base, "state": "STARTED"}), "terminal initial state conflicts")
                _unlink(initial)
            return state
        raise CanonicalStrategicStaticOptimizerRunnerV2Error("unknown state")


def _fresh(config: RunnerConfig, base: dict[str, Any], operations: Operations) -> dict[str, Any]:
    paths = (
        config.ledger_final, config.ledger_pending, config.receipt_final,
        config.receipt_pending, config.state_final, config.state_initial_pending,
        config.state_next,
    )
    _require(all(not (_path(config, item).exists() or _path(config, item).is_symlink()) for item in paths), "V2 output paths are not absent")
    started = {**base, "state": "STARTED"}
    initial, final = _path(config, config.state_initial_pending), _path(config, config.state_final)
    started_raw = _canonical(started)
    _write(initial, started_raw)
    operations.checkpoint("initial_pending_written")
    _publish(initial, final, started_raw)
    operations.checkpoint("started_published")
    complete_ledger = False
    try:
        lineage = _read(_path(config, config.lineage_path), mode=True)
        _require(len(lineage) == config.lineage_bytes and _sha(lineage) == config.lineage_sha256, "lineage identity differs")
        operations.checkpoint("private_lineage_read")
        panel = _read(_path(config, config.panel_path), mode=True)
        _require(len(panel) == config.panel_bytes and _sha(panel) == config.panel_sha256, "panel identity differs")
        operations.checkpoint("private_panel_read")
        ledger = operations.execute(operations.adapt(panel, lineage))
        raw = operations.serialize(ledger)
        parsed, summary, failures = _ledger_details(raw, operations)
        _require(operations.serialize(parsed) == raw, "V2 ledger roundtrip differs")
        _write(_path(config, config.ledger_pending), raw)
        complete_ledger = True
        operations.checkpoint("ledger_pending_written")
        _transition(config, base, started, _ledger_state(base, raw, summary, failures, "LEDGER_PENDING"), operations)
    except Exception:
        if complete_ledger:
            return _recover(config, base, operations)
        return _finish_receipt(config, base, _start_failure(config, base, started, operations), operations)
    return _recover(config, base, operations)


def run(config: RunnerConfig = PRODUCTION_CONFIG, operations: Operations = Operations()) -> dict[str, Any]:
    """Perform exactly one fresh V2 execution or deterministic recovery."""

    identities = _governance_gate(config)
    base = _base(config, identities)
    final, initial = _path(config, config.state_final), _path(config, config.state_initial_pending)
    if not (final.exists() or final.is_symlink()):
        if initial.exists() or initial.is_symlink():
            raw = _canonical({**base, "state": "STARTED"})
            if initial.is_symlink() or _read(initial, mode=True) != raw:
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
