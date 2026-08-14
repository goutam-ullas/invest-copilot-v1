#!/usr/bin/env python3
"""Governed retryable runner for the managed-futures mechanism proxy V1."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Mapping

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.fund_policy import canonical_managed_futures_proxy_executor_v1 as executor
from app.fund_policy import canonical_strategic_private_adapter_v1 as private_adapter


class CanonicalManagedFuturesProxyRunnerV1Error(RuntimeError):
    """A governance, compatibility, publication, or recovery invariant failed."""


class _FreshExecutionRequired(CanonicalManagedFuturesProxyRunnerV1Error):
    pass


CONTRACT_SHA256 = "6261c58be58487ac3f60946fd7fffc9c5193f8a6084452e12a3f9cc90b8acbb3"
CONTRACT_REVIEW_SHA256 = "c73d2d918c3e26a6467a6a04c51ecd1695cffcddd092711b6689d750ff1576ea"
COMPARISON_PREREG_SHA256 = "5744b05bd2a3296fb08ac507ef1dddc8cc4ae3266b992bb275f5d47c9254629d"
COMPARISON_PREREG_REVIEW_SHA256 = "5929cf1aeace8592f92ee808460dcd0f1a19a2576ec0c4fbcb91782fa8ea40b7"

IMPLEMENTATION_PATHS = (
    "services/api/app/__init__.py",
    "services/api/app/fund_policy/__init__.py",
    "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
    "services/api/app/fund_policy/canonical_strategic_private_adapter_v1.py",
    "services/api/app/fund_policy/canonical_managed_futures_proxy_executor_v1.py",
    "services/api/scripts/run_canonical_managed_futures_proxy_v1.py",
    "services/api/tests/test_canonical_managed_futures_proxy_executor_v1.py",
    "services/api/tests/test_run_canonical_managed_futures_proxy_v1.py",
)
GOVERNANCE_BINDINGS = MappingProxyType({
    "docs/fund/pilot-project_owner-standing-research-and-construction-authorization-2026-08-10.json": "b962883fb9cbf17ab5172778f112428277bb0b2605198be55651869a39b1b1cf",
    "docs/fund/stage4-hybrid-risk-frontier-prereg-v2-2026-08-08.json": "414f7150bc7b7ce4f6e1297c961dc546bd4b0fa7cdbb416a3f824132e744d004",
    "docs/fund/stage4-hybrid-risk-frontier-prereg-v2-independent-review-2026-08-08.json": "46c9295973dda3df9fb0d6ca9b9764424c7e317e1a8d865dcb57955bd0f32456",
    "docs/fund/stage4-dormant-active-gates-contract-v1-2026-08-08.json": "f6520094a1c2ada404ca4e1643440f8ca4f08633a834c716576a26f231f47210",
    "docs/fund/stage2-managed-futures-paper-only-evidence-refresh-owner-acceptance-2026-08-05.json": "c46cf2561ea790cf46db4630e70c101968c4e5ffc2eabbed244dc88e9509e3d9",
    "docs/fund/stage2-managed-futures-paper-only-evidence-refresh-acceptance-independent-review-2026-08-05.json": "37a08fcd90e74aadb4fc7cdbc5b01a58f4cdfff89921c0a4732af8bf99ca1667",
    "docs/fund/canonical-strategic-private-panel-validation-v2-public-receipt-2026-08-11.json": "eed940803eb8042bfdfcf59a1be49252c834b7924927370a053be47f820f458e",
    "docs/fund/canonical-strategic-private-panel-validation-v2-terminal-independent-review-2026-08-11.json": "dd61b0158dad95a224dd8de87e8225c62a87ef9aba70548ccb67448f8ccf1e17",
    "services/api/app/fund_policy/canonical_strategic_runtime_v5.py": "84a337e1f21067d88b8c738336aa53640f14d1eb23c2ee1ba17959a9e1ec7e28",
    "services/api/app/fund_policy/canonical_strategic_private_adapter_v1.py": "02f6dccf2b85cbcb870be5c3d6465077d8a80f2c2b7f3b77ac4554d0144ae457",
    "docs/fund/canonical-strategic-private-panel-adapter-v3-implementation-independent-review-2026-08-11.json": "d5b68ff623ae41fa59268079a51f5e8ecca988cda20e1f210719630c7a2ace10",
    "docs/fund/canonical-strategic-static-optimizer-v2-public-receipt-2026-08-11.json": "3ca339aa7c73461903c4d7f9673305089b8afccf5c9f39fdf6180ba3d4f83ea1",
    "docs/fund/canonical-strategic-static-optimizer-v2-terminal-independent-review-2026-08-11.json": "783afd6b9c9cfa81d0e5fdfc7b26e92862cc55a3186597e442aea50544799590",
})

COMPATIBILITY_FINGERPRINT = MappingProxyType({
    "python_implementation": "CPython",
    "python_version": "3.12.13",
    "python_executable_path": "/opt/homebrew/Cellar/python@3.12/3.12.13/Frameworks/Python.framework/Versions/3.12/bin/python3.12",
    "python_executable_sha256": "31b9c9a8d50289f3a13f014b3efd8ea3534fc3eea7ca7d9809e166139910b805",
    "platform": "darwin",
    "machine": "arm64",
    "float_radix": 2,
    "float_mant_dig": 53,
    "math_extension_path": "/opt/homebrew/Cellar/python@3.12/3.12.13/Frameworks/Python.framework/Versions/3.12/lib/python3.12/lib-dynload/math.cpython-312-darwin.so",
    "math_extension_sha256": "9e66f43574ae40fb361b243c4288c841398999db8198895ec0d06be7f9273a8a",
    "math_sqrt_2_hex": "0x1.6a09e667f3bcdp+0",
    "numpy_version": "2.1.3",
    "numpy_multiarray_umath_sha256": "4ad68a3d55b0908358198af681039c43d6430a30e755496b7717146cfe32e67e",
    "numpy_umath_linalg_sha256": "6e179e6ee3dcf808950090ab04d0cb74d115ff871407cc8dae95b22840ecac6e",
})

AUTHORITY = MappingProxyType({
    "sealed_method_private_proxy_research": True,
    "comparison_execution": False,
    "candidate_admission": False,
    "managed_futures_weight": False,
    "funded_vehicle_selection": False,
    "derivatives_approval": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
})
_RECEIPT_KEYS = {
    "artifact", "authority", "completion_summary", "comparison_prereg_review_sha256",
    "comparison_prereg_sha256", "contract_review_sha256", "contract_sha256",
    "expected_path_records", "first_failure_origin_by_candidate",
    "implementation_review_sha256", "implementation_sha256", "input_hashes",
    "ledger_bytes", "ledger_sha256", "run_identity", "schema_version", "status",
    "written_path_records",
}
_SHA_RE = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class RunnerConfig:
    root: Path
    governance_bindings: Mapping[str, str]
    contract_path: str
    contract_sha256: str
    contract_review_path: str
    contract_review_sha256: str
    comparison_prereg_path: str
    comparison_prereg_sha256: str
    comparison_prereg_review_path: str
    comparison_prereg_review_sha256: str
    implementation_paths: tuple[str, ...]
    implementation_review_path: str
    compatibility_fingerprint: Mapping[str, Any]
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


@dataclass(frozen=True)
class Operations:
    adapt: Callable[[bytes, bytes], Any] = private_adapter.adapt_authenticated_private_panel
    execute: Callable[[Any], Any] = executor.execute_managed_futures_proxy
    serialize: Callable[[Any], bytes] = executor.canonical_ledger_bytes
    parse: Callable[[bytes], Any] = executor.parse_canonical_ledger_bytes
    summarize: Callable[[Any], tuple[dict[str, dict[str, int]], dict[str, str | None]]] = executor.completion_summary
    checkpoint: Callable[[str], None] = lambda _name: None


PRODUCTION_CONFIG = RunnerConfig(
    root=ROOT,
    governance_bindings=GOVERNANCE_BINDINGS,
    contract_path="docs/fund/canonical-strategic-managed-futures-research-contract-v6-final-binding-2026-08-11.json",
    contract_sha256=CONTRACT_SHA256,
    contract_review_path="docs/fund/canonical-strategic-managed-futures-research-contract-v6-independent-review-2026-08-11.json",
    contract_review_sha256=CONTRACT_REVIEW_SHA256,
    comparison_prereg_path="docs/fund/canonical-strategic-managed-futures-matched-risk-comparison-prereg-v1-2026-08-11.json",
    comparison_prereg_sha256=COMPARISON_PREREG_SHA256,
    comparison_prereg_review_path="docs/fund/canonical-strategic-managed-futures-matched-risk-comparison-prereg-v1-independent-review-2026-08-11.json",
    comparison_prereg_review_sha256=COMPARISON_PREREG_REVIEW_SHA256,
    implementation_paths=IMPLEMENTATION_PATHS,
    implementation_review_path="docs/fund/canonical-strategic-managed-futures-proxy-v1-implementation-independent-review-2026-08-11.json",
    compatibility_fingerprint=COMPATIBILITY_FINGERPRINT,
    lineage_path="services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/lineage.json",
    lineage_sha256="48ba25321f3867940dee0e14aa80c3d3e9db57842d04d2410494dae5a8cafc5e",
    lineage_bytes=35618,
    panel_path="services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/extended-panels.csv",
    panel_sha256="ddf3f06fd1f23f86062887966963aca27e8d0d3caa1fe98c03cf58f52f29343e",
    panel_bytes=8561659,
    ledger_final="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-managed-futures-proxy-v1-ledger.jsonl",
    ledger_pending="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-managed-futures-proxy-v1-ledger.jsonl.pending",
    receipt_final="docs/fund/canonical-strategic-managed-futures-proxy-v1-public-receipt-2026-08-11.json",
    receipt_pending="docs/fund/canonical-strategic-managed-futures-proxy-v1-public-receipt-2026-08-11.json.pending",
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CanonicalManagedFuturesProxyRunnerV1Error(message)


def _path(config: RunnerConfig, relative: str) -> Path:
    value = config.root / relative
    _require(value.is_absolute(), "configured path is not absolute")
    return value


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise CanonicalManagedFuturesProxyRunnerV1Error("canonical JSON failed") from exc


def _parse(raw: bytes, message: str, *, canonical: bool = True) -> dict[str, Any]:
    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            _require(key not in result, message)
            result[key] = value
        return result

    try:
        value = json.loads(
            raw,
            object_pairs_hook=unique_object,
            parse_constant=lambda _value: (_ for _ in ()).throw(ValueError(message)),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise CanonicalManagedFuturesProxyRunnerV1Error(message) from exc
    _require(type(value) is dict, message)
    if canonical:
        _require(raw == _canonical(value), message)
    return value


def _read(path: Path, *, mode_0600: bool = False) -> bytes:
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise CanonicalManagedFuturesProxyRunnerV1Error(f"cannot open {path}") from exc
    try:
        metadata = os.fstat(descriptor)
        _require(stat.S_ISREG(metadata.st_mode), f"{path} is not regular")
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
            written = os.write(descriptor, raw[offset:])
            _require(written > 0, "pending write made no progress")
            offset += written
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    _fsync_parent(path)


def _unlink(path: Path) -> None:
    os.unlink(path)
    _fsync_parent(path)


def _entry(path: Path) -> os.stat_result | None:
    try:
        metadata = os.lstat(path)
    except FileNotFoundError:
        return None
    _require(stat.S_ISREG(metadata.st_mode) and not stat.S_ISLNK(metadata.st_mode), f"output path type conflicts: {path}")
    _require(stat.S_IMODE(metadata.st_mode) == 0o600, f"output path mode conflicts: {path}")
    return metadata


def _publish(pending: Path, final: Path, raw: bytes, operations: Operations, label: str) -> None:
    _require(_read(pending, mode_0600=True) == raw, f"{label} pending bytes differ")
    _require(_entry(final) is None, f"{label} final already exists")
    try:
        os.link(pending, final, follow_symlinks=False)
    except OSError as exc:
        raise CanonicalManagedFuturesProxyRunnerV1Error(f"{label} no-replace publication failed") from exc
    _fsync_parent(final)
    operations.checkpoint(f"{label}_final_linked")
    _unlink(pending)
    operations.checkpoint(f"{label}_pending_unlinked")


def _valid_hash(value: Any) -> bool:
    return type(value) is str and _SHA_RE.fullmatch(value) is not None


def _runtime_fingerprint() -> dict[str, Any]:
    executable = Path(sys.executable).resolve(strict=True)
    math_path = Path(math.__file__)
    multiarray_path = Path(np._core._multiarray_umath.__file__)
    linalg_path = Path(np.linalg._umath_linalg.__file__)
    return {
        "python_implementation": platform.python_implementation(),
        "python_version": platform.python_version(),
        "python_executable_path": str(executable),
        "python_executable_sha256": _sha(_read(executable)),
        "platform": sys.platform,
        "machine": platform.machine(),
        "float_radix": sys.float_info.radix,
        "float_mant_dig": sys.float_info.mant_dig,
        "math_extension_path": str(math_path),
        "math_extension_sha256": _sha(_read(math_path)),
        "math_sqrt_2_hex": math.sqrt(2.0).hex(),
        "numpy_version": np.__version__,
        "numpy_multiarray_umath_sha256": _sha(_read(multiarray_path)),
        "numpy_umath_linalg_sha256": _sha(_read(linalg_path)),
    }


def _review(artifact: str, path: str, sha256: str) -> dict[str, Any]:
    return {
        "artifact": artifact,
        "findings": [],
        "reviewed_contract": {"path": path, "sha256": sha256},
        "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
    }


def _governance_gate(config: RunnerConfig) -> dict[str, str]:
    if config.root == ROOT:
        _require(config.contract_sha256 == CONTRACT_SHA256, "production contract hash differs")
        _require(config.contract_review_sha256 == CONTRACT_REVIEW_SHA256, "production contract review hash differs")
        _require(config.comparison_prereg_sha256 == COMPARISON_PREREG_SHA256, "production comparison hash differs")
        _require(config.comparison_prereg_review_sha256 == COMPARISON_PREREG_REVIEW_SHA256, "production comparison review hash differs")

    contract_raw = _read(_path(config, config.contract_path))
    _require(_sha(contract_raw) == config.contract_sha256, "contract hash differs")
    contract = _parse(contract_raw, "contract is not valid JSON", canonical=False)
    _require(contract.get("artifact") == "canonical_strategic_managed_futures_research_contract_v6_final_binding", "contract artifact differs")
    review_raw = _read(_path(config, config.contract_review_path))
    _require(_sha(review_raw) == config.contract_review_sha256, "contract review hash differs")
    _require(
        _parse(review_raw, "contract review is not canonical")
        == _review(
            "canonical_strategic_managed_futures_research_contract_v6_independent_review",
            config.contract_path,
            config.contract_sha256,
        ),
        "contract review schema differs",
    )

    for relative, expected in config.governance_bindings.items():
        raw = _read(_path(config, relative))
        _require(_sha(raw) == expected, f"governance binding differs: {relative}")
        if relative.endswith(".json"):
            value = _parse(raw, f"governance binding is not JSON: {relative}", canonical=False)
            _require(type(value.get("artifact")) is str and bool(value["artifact"]), f"governance artifact differs: {relative}")

    comparison_raw = _read(_path(config, config.comparison_prereg_path))
    _require(_sha(comparison_raw) == config.comparison_prereg_sha256, "comparison prereg hash differs")
    comparison = _parse(comparison_raw, "comparison prereg is not JSON", canonical=False)
    _require(comparison.get("artifact") == "canonical_strategic_managed_futures_matched_risk_comparison_prereg_v1", "comparison prereg artifact differs")
    comparison_review_raw = _read(_path(config, config.comparison_prereg_review_path))
    _require(_sha(comparison_review_raw) == config.comparison_prereg_review_sha256, "comparison review hash differs")
    _require(
        _parse(comparison_review_raw, "comparison review is not canonical")
        == _review(
            "canonical_strategic_managed_futures_matched_risk_comparison_prereg_v1_independent_review",
            config.comparison_prereg_path,
            config.comparison_prereg_sha256,
        ),
        "comparison review schema differs",
    )

    _require(_runtime_fingerprint() == dict(config.compatibility_fingerprint), "compatibility fingerprint differs")
    _require(len(config.implementation_paths) == 8 and len(set(config.implementation_paths)) == 8, "implementation path set differs")
    file_hashes = {relative: _sha(_read(_path(config, relative))) for relative in sorted(config.implementation_paths)}
    review_bytes = _read(_path(config, config.implementation_review_path))
    expected_review = {
        "artifact": "canonical_strategic_managed_futures_proxy_v1_implementation_independent_review",
        "comparison_prereg_review_sha256": config.comparison_prereg_review_sha256,
        "comparison_prereg_sha256": config.comparison_prereg_sha256,
        "contract_review_sha256": config.contract_review_sha256,
        "contract_sha256": config.contract_sha256,
        "findings": [],
        "reviewed_files": file_hashes,
        "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
    }
    _require(_parse(review_bytes, "implementation review is not canonical") == expected_review, "implementation review differs")
    return {
        "implementation_review_sha256": _sha(review_bytes),
        "implementation_sha256": _sha(_canonical(file_hashes)),
    }


def _base(config: RunnerConfig, identities: Mapping[str, str]) -> dict[str, str]:
    preimage = {
        "comparison_prereg_review_sha256": config.comparison_prereg_review_sha256,
        "comparison_prereg_sha256": config.comparison_prereg_sha256,
        "contract_review_sha256": config.contract_review_sha256,
        "contract_sha256": config.contract_sha256,
        "implementation_review_sha256": identities["implementation_review_sha256"],
        "implementation_sha256": identities["implementation_sha256"],
        "lineage_sha256": config.lineage_sha256,
        "panel_sha256": config.panel_sha256,
    }
    return {**preimage, "run_identity": _sha(_canonical(preimage))}


def _validate_summary(summary: Any, failures: Any) -> None:
    _require(type(summary) is dict and set(summary) == set(executor.CANDIDATE_IDS), "summary candidates differ")
    _require(type(failures) is dict and set(failures) == set(executor.CANDIDATE_IDS), "failure candidates differ")
    for candidate_id in executor.CANDIDATE_IDS:
        item = summary[candidate_id]
        _require(
            type(item) is dict and set(item) == {"complete", "ineligible"}
            and type(item["complete"]) is int and type(item["ineligible"]) is int
            and item["complete"] >= 0 and item["ineligible"] >= 0
            and item["complete"] + item["ineligible"] == 135,
            "summary counts differ",
        )
        failure = failures[candidate_id]
        _require(
            (failure is None and item["ineligible"] == 0)
            or (type(failure) is str and failure in executor.ORIGINS and item["ineligible"] > 0),
            "failure summary differs",
        )


def _ledger_details(raw: bytes, operations: Operations) -> tuple[Any, Any, Any]:
    ledger = operations.parse(raw)
    summary, failures = operations.summarize(ledger)
    _validate_summary(summary, failures)
    _require(operations.serialize(ledger) == raw, "ledger roundtrip differs")
    return ledger, summary, failures


def _receipt(config: RunnerConfig, base: Mapping[str, str], ledger_raw: bytes, summary: Any, failures: Any) -> dict[str, Any]:
    _validate_summary(summary, failures)
    return {
        "artifact": "canonical_strategic_managed_futures_proxy_v1_public_receipt",
        "authority": dict(AUTHORITY),
        "completion_summary": summary,
        "comparison_prereg_review_sha256": config.comparison_prereg_review_sha256,
        "comparison_prereg_sha256": config.comparison_prereg_sha256,
        "contract_review_sha256": config.contract_review_sha256,
        "contract_sha256": config.contract_sha256,
        "expected_path_records": executor.EXPECTED_PATH_RECORDS,
        "first_failure_origin_by_candidate": failures,
        "implementation_review_sha256": base["implementation_review_sha256"],
        "implementation_sha256": base["implementation_sha256"],
        "input_hashes": {"lineage_sha256": config.lineage_sha256, "panel_sha256": config.panel_sha256},
        "ledger_bytes": len(ledger_raw),
        "ledger_sha256": _sha(ledger_raw),
        "run_identity": base["run_identity"],
        "schema_version": "1.0",
        "status": "completed",
        "written_path_records": executor.EXPECTED_PATH_RECORDS,
    }


def _validate_receipt(value: Any, config: RunnerConfig, base: Mapping[str, str], ledger_raw: bytes, summary: Any, failures: Any) -> None:
    _require(type(value) is dict and set(value) == _RECEIPT_KEYS, "receipt schema differs")
    _require(value == _receipt(config, base, ledger_raw, summary, failures), "receipt identities or values differ")
    _require(type(value["ledger_bytes"]) is int and value["ledger_bytes"] > 0 and _valid_hash(value["ledger_sha256"]), "receipt ledger identity differs")


def _publish_receipt(config: RunnerConfig, base: Mapping[str, str], ledger_raw: bytes, summary: Any, failures: Any, operations: Operations) -> dict[str, Any]:
    receipt = _receipt(config, base, ledger_raw, summary, failures)
    raw = _canonical(receipt)
    pending = _path(config, config.receipt_pending)
    _write_exclusive(pending, raw)
    operations.checkpoint("receipt_pending_written")
    _publish(pending, _path(config, config.receipt_final), raw, operations, "receipt")
    return receipt


def _receipt_branch(config: RunnerConfig, base: Mapping[str, str], ledger_raw: bytes, summary: Any, failures: Any, operations: Operations) -> dict[str, Any]:
    receipt_final = _path(config, config.receipt_final)
    receipt_pending = _path(config, config.receipt_pending)
    if _entry(receipt_final) is not None:
        final_raw = _read(receipt_final, mode_0600=True)
        final_value = _parse(final_raw, "final receipt is not canonical")
        _validate_receipt(final_value, config, base, ledger_raw, summary, failures)
        if _entry(receipt_pending) is not None:
            pending_raw = _read(receipt_pending, mode_0600=True)
            _require(pending_raw == final_raw, "receipt pending conflicts with final")
            _unlink(receipt_pending)
        return final_value
    if _entry(receipt_pending) is not None:
        pending_raw = _read(receipt_pending, mode_0600=True)
        try:
            pending_value = _parse(pending_raw, "pending receipt is not canonical")
            _validate_receipt(pending_value, config, base, ledger_raw, summary, failures)
        except CanonicalManagedFuturesProxyRunnerV1Error:
            _unlink(receipt_pending)
        else:
            _publish(receipt_pending, receipt_final, pending_raw, operations, "receipt")
            return pending_value
    return _publish_receipt(config, base, ledger_raw, summary, failures, operations)


def _ledger_final_branch(config: RunnerConfig, base: Mapping[str, str], operations: Operations) -> dict[str, Any]:
    ledger_final = _path(config, config.ledger_final)
    ledger_pending = _path(config, config.ledger_pending)
    final_raw = _read(ledger_final, mode_0600=True)
    _, summary, failures = _ledger_details(final_raw, operations)
    if _entry(ledger_pending) is not None:
        pending_raw = _read(ledger_pending, mode_0600=True)
        try:
            _ledger_details(pending_raw, operations)
        except Exception as exc:
            raise CanonicalManagedFuturesProxyRunnerV1Error("ledger pending conflicts with final") from exc
        _require(pending_raw == final_raw, "ledger pending conflicts with final")
        _unlink(ledger_pending)
    return _receipt_branch(config, base, final_raw, summary, failures, operations)


def _recover(config: RunnerConfig, base: Mapping[str, str], operations: Operations, *, allow_fresh: bool) -> dict[str, Any]:
    ledger_final = _path(config, config.ledger_final)
    ledger_pending = _path(config, config.ledger_pending)
    receipt_final = _path(config, config.receipt_final)
    receipt_pending = _path(config, config.receipt_pending)
    states = tuple(_entry(path) for path in (ledger_final, ledger_pending, receipt_final, receipt_pending))

    if states[0] is not None:
        return _ledger_final_branch(config, base, operations)
    if states[1] is not None:
        pending_raw = _read(ledger_pending, mode_0600=True)
        try:
            _ledger_details(pending_raw, operations)
        except Exception:
            _unlink(ledger_pending)
            if states[2] is not None:
                raise CanonicalManagedFuturesProxyRunnerV1Error("final receipt exists without final ledger")
            if states[3] is not None:
                _unlink(receipt_pending)
            if allow_fresh:
                return _fresh(config, base, operations)
            raise _FreshExecutionRequired("invalid pending evidence was removed")
        _publish(ledger_pending, ledger_final, pending_raw, operations, "ledger")
        return _ledger_final_branch(config, base, operations)
    if states[2] is not None:
        raise CanonicalManagedFuturesProxyRunnerV1Error("final receipt exists without final ledger")
    if states[3] is not None:
        _unlink(receipt_pending)
    if allow_fresh:
        return _fresh(config, base, operations)
    raise _FreshExecutionRequired("fresh execution is required")


def _fresh(config: RunnerConfig, base: Mapping[str, str], operations: Operations) -> dict[str, Any]:
    try:
        lineage = _read(_path(config, config.lineage_path), mode_0600=True)
        _require(len(lineage) == config.lineage_bytes and _sha(lineage) == config.lineage_sha256, "lineage identity differs")
        operations.checkpoint("private_lineage_read")
        panel = _read(_path(config, config.panel_path), mode_0600=True)
        _require(len(panel) == config.panel_bytes and _sha(panel) == config.panel_sha256, "panel identity differs")
        operations.checkpoint("private_panel_read")
        ledger = operations.execute(operations.adapt(panel, lineage))
        raw = operations.serialize(ledger)
        parsed, _, _ = _ledger_details(raw, operations)
        _require(operations.serialize(parsed) == raw, "fresh ledger roundtrip differs")
        pending = _path(config, config.ledger_pending)
        _write_exclusive(pending, raw)
        operations.checkpoint("ledger_pending_written")
        _publish(pending, _path(config, config.ledger_final), raw, operations, "ledger")
        return _ledger_final_branch(config, base, operations)
    except Exception as original:
        try:
            return _recover(config, base, operations, allow_fresh=False)
        except _FreshExecutionRequired:
            raise original


def _run_bound(config: RunnerConfig, operations: Operations) -> dict[str, Any]:
    identities = _governance_gate(config)
    base = _base(config, identities)
    return _recover(config, base, operations, allow_fresh=True)


def run() -> dict[str, Any]:
    """Validate every production gate, then recover or execute the sealed method once."""

    return _run_bound(PRODUCTION_CONFIG, Operations())


def _run_synthetic(config: RunnerConfig, operations: Operations) -> dict[str, Any]:
    """Exercise the state machine with synthetic inputs outside the production root."""

    _require(config.root.resolve() != ROOT.resolve(), "synthetic runner rejects the production root")
    return _run_bound(config, operations)


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    receipt = run()
    print(json.dumps({"run_identity": receipt["run_identity"], "status": receipt["status"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
