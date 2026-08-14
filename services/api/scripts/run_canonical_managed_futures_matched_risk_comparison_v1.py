#!/usr/bin/env python3
"""Immutable governed runner for matched-risk comparison V1."""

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

from app.fund_policy import canonical_managed_futures_matched_risk_comparison_executor_v1 as executor
from app.fund_policy import canonical_managed_futures_proxy_executor_v1 as proxy_executor
from app.fund_policy import canonical_strategic_private_adapter_v1 as private_adapter
from app.fund_policy import canonical_strategic_static_optimizer_executor_v2 as static_executor


class CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error(RuntimeError):
    """A gate, source, state, publication, or receipt invariant failed."""


class _FreshExecutionRequired(CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error):
    pass


CONTRACT_PATH = "docs/fund/canonical-strategic-managed-futures-matched-risk-comparison-execution-contract-v4-binary64-closure-2026-08-11.json"
CONTRACT_SHA256 = "b8312b53a89c45b28b85cb2ec0590efc6ba966535e55332a971ec47d3a317618"
REQUEST_PATH = "docs/fund/canonical-strategic-managed-futures-matched-risk-comparison-execution-contract-v4-independent-review-request-2026-08-11.json"
REQUEST_SHA256 = "38ac54aed7a0ec276b8e3ddcf4045ba7c63aa4e29116f3ab9cf1f1852ec786c3"
CONTRACT_REVIEW_PATH = "docs/fund/canonical-strategic-managed-futures-matched-risk-comparison-execution-contract-v4-independent-review-2026-08-11.json"
CONTRACT_REVIEW_SHA256 = "113e853bf46b817c1b3bafb8cabd3846808607fb70562c52ac0de584c2ce4464"
PREREGISTRATION_PATH = "docs/fund/canonical-strategic-managed-futures-matched-risk-comparison-prereg-v1-2026-08-11.json"
PREREGISTRATION_SHA256 = executor.PREREGISTRATION_SHA256
PREREGISTRATION_REVIEW_PATH = "docs/fund/canonical-strategic-managed-futures-matched-risk-comparison-prereg-v1-independent-review-2026-08-11.json"
PREREGISTRATION_REVIEW_SHA256 = executor.PREREGISTRATION_REVIEW_SHA256

IMPLEMENTATION_PATHS = (
    "services/api/app/__init__.py",
    "services/api/app/fund_policy/__init__.py",
    "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
    "services/api/app/fund_policy/canonical_strategic_private_adapter_v1.py",
    "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v1.py",
    "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v2.py",
    "services/api/app/fund_policy/canonical_managed_futures_proxy_executor_v1.py",
    "services/api/app/fund_policy/canonical_managed_futures_matched_risk_comparison_executor_v1.py",
    "services/api/scripts/run_canonical_managed_futures_matched_risk_comparison_v1.py",
    "services/api/tests/test_canonical_managed_futures_matched_risk_comparison_executor_v1.py",
    "services/api/tests/test_run_canonical_managed_futures_matched_risk_comparison_v1.py",
)
PREDECESSOR_BINDINGS = (
    ("docs/fund/canonical-strategic-managed-futures-matched-risk-comparison-execution-contract-v1-2026-08-11.json", "4e6c20a55c74364c84c53816aa6db980753c2802adc22723da8fb32cafe63511"),
    ("docs/fund/canonical-strategic-managed-futures-matched-risk-comparison-execution-contract-v2-remediation-2026-08-11.json", "07fd59bab5d16a66763fbf5c0ff8625719939fcc6d326987bdb436fb1f9a0624"),
    ("docs/fund/canonical-strategic-managed-futures-matched-risk-comparison-execution-contract-v3-final-closure-2026-08-11.json", "3220234481da4d3b238164ecc0e29a571f54c0f4ad64fdcdd16107b6cde6ce03"),
)
PUBLIC_BINDINGS = (
    ("docs/fund/pilot-project_owner-standing-research-and-construction-authorization-2026-08-10.json", "b962883fb9cbf17ab5172778f112428277bb0b2605198be55651869a39b1b1cf"),
    ("docs/fund/stage4-hybrid-risk-frontier-prereg-v2-2026-08-08.json", "414f7150bc7b7ce4f6e1297c961dc546bd4b0fa7cdbb416a3f824132e744d004"),
    ("docs/fund/stage2-dutch-tax-measurement-owner-acceptance-2026-08-06.json", "5d8cf0ec415b89b62dbba36d628ec9cdd75906be2bb9e5959c3326397d74cdf4"),
    ("docs/fund/canonical-strategic-managed-futures-research-contract-v6-final-binding-2026-08-11.json", "6261c58be58487ac3f60946fd7fffc9c5193f8a6084452e12a3f9cc90b8acbb3"),
    ("docs/fund/canonical-strategic-managed-futures-research-contract-v6-independent-review-2026-08-11.json", "c73d2d918c3e26a6467a6a04c51ecd1695cffcddd092711b6689d750ff1576ea"),
    ("docs/fund/canonical-strategic-static-optimizer-v2-public-receipt-2026-08-11.json", "3ca339aa7c73461903c4d7f9673305089b8afccf5c9f39fdf6180ba3d4f83ea1"),
    ("docs/fund/canonical-strategic-static-optimizer-v2-terminal-independent-review-2026-08-11.json", "783afd6b9c9cfa81d0e5fdfc7b26e92862cc55a3186597e442aea50544799590"),
    ("docs/fund/canonical-strategic-managed-futures-proxy-v1-public-receipt-2026-08-11.json", "b43813e801b718d7d800e06fbcd37423b97e3c0b16ffdce9e105406e703df00b"),
    ("docs/fund/canonical-strategic-managed-futures-proxy-v1-terminal-independent-review-2026-08-11.json", "e3840f6e10627aa66e4f8f6ac8beae26d7b13857cfe2f9a05a7e4842ee2bbf2d"),
    ("docs/fund/canonical-strategic-private-panel-validation-v2-public-receipt-2026-08-11.json", "eed940803eb8042bfdfcf59a1be49252c834b7924927370a053be47f820f458e"),
    ("docs/fund/canonical-strategic-private-panel-validation-v2-terminal-independent-review-2026-08-11.json", "dd61b0158dad95a224dd8de87e8225c62a87ef9aba70548ccb67448f8ccf1e17"),
)

BOUND_PUBLIC_HASHES = MappingProxyType({
    "static_receipt_sha256": "3ca339aa7c73461903c4d7f9673305089b8afccf5c9f39fdf6180ba3d4f83ea1",
    "static_terminal_review_sha256": "783afd6b9c9cfa81d0e5fdfc7b26e92862cc55a3186597e442aea50544799590",
    "proxy_receipt_sha256": "b43813e801b718d7d800e06fbcd37423b97e3c0b16ffdce9e105406e703df00b",
    "proxy_terminal_review_sha256": "e3840f6e10627aa66e4f8f6ac8beae26d7b13857cfe2f9a05a7e4842ee2bbf2d",
    "panel_authentication_receipt_sha256": "eed940803eb8042bfdfcf59a1be49252c834b7924927370a053be47f820f458e",
    "panel_authentication_review_sha256": "dd61b0158dad95a224dd8de87e8225c62a87ef9aba70548ccb67448f8ccf1e17",
})
AUTHORITY = MappingProxyType({
    "historical_mechanism_diagnostic_completed": True,
    "evidentiary_support_is_action_authority": False,
    "funded_vehicle_selection": False,
    "candidate_admission": False,
    "owner_options": False,
    "policy_weight": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
})
COMPATIBILITY_FINGERPRINT = MappingProxyType({
    "python_implementation": "CPython",
    "python_version": "3.12.13",
    "python_executable_path": "/opt/homebrew/Cellar/python@3.12/3.12.13/Frameworks/Python.framework/Versions/3.12/bin/python3.12",
    "python_executable_sha256": "31b9c9a8d50289f3a13f014b3efd8ea3534fc3eea7ca7d9809e166139910b805",
    "platform": "darwin", "machine": "arm64", "float_radix": 2, "float_mant_dig": 53,
    "math_extension_path": "/opt/homebrew/Cellar/python@3.12/3.12.13/Frameworks/Python.framework/Versions/3.12/lib/python3.12/lib-dynload/math.cpython-312-darwin.so",
    "math_extension_sha256": "9e66f43574ae40fb361b243c4288c841398999db8198895ec0d06be7f9273a8a",
    "math_sqrt_2_hex": "0x1.6a09e667f3bcdp+0", "numpy_version": "2.1.3",
    "numpy_multiarray_umath_sha256": "4ad68a3d55b0908358198af681039c43d6430a30e755496b7717146cfe32e67e",
    "numpy_umath_linalg_sha256": "6e179e6ee3dcf808950090ab04d0cb74d115ff871407cc8dae95b22840ecac6e",
})
_SHA_RE = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class _SourceSpec:
    name: str
    path: str
    sha256: str
    bytes: int


@dataclass(frozen=True)
class SyntheticRunnerConfig:
    root: Path
    contract_path: str
    contract_sha256: str
    request_path: str
    request_sha256: str
    contract_review_path: str
    contract_review_sha256: str
    preregistration_path: str
    preregistration_sha256: str
    preregistration_review_path: str
    preregistration_review_sha256: str
    predecessor_bindings: tuple[tuple[str, str], ...]
    public_bindings: tuple[tuple[str, str], ...]
    implementation_paths: tuple[str, ...]
    implementation_review_path: str
    compatibility_fingerprint: Mapping[str, Any]
    sources: tuple[_SourceSpec, ...]
    bound_public_hashes: Mapping[str, str]
    ledger_final: str
    ledger_pending: str
    receipt_final: str
    receipt_pending: str


@dataclass(frozen=True)
class SyntheticOperations:
    parse_static: Callable[[bytes], Any]
    serialize_static: Callable[[Any], bytes]
    parse_proxy: Callable[[bytes], Any]
    serialize_proxy: Callable[[Any], bytes]
    adapt_panel: Callable[[bytes, bytes], Any]
    execute: Callable[[Any, Any, Any, executor.ComparisonIdentity], Any]
    serialize_comparison: Callable[[Any, executor.ComparisonIdentity], bytes]
    parse_comparison: Callable[[bytes, executor.ComparisonIdentity], Any]
    checkpoint: Callable[[str], None] = lambda _name: None


_RunConfig = SyntheticRunnerConfig
_Operations = SyntheticOperations


def _production_config() -> _RunConfig:
    return _RunConfig(
        root=ROOT, contract_path=CONTRACT_PATH, contract_sha256=CONTRACT_SHA256,
        request_path=REQUEST_PATH, request_sha256=REQUEST_SHA256,
        contract_review_path=CONTRACT_REVIEW_PATH, contract_review_sha256=CONTRACT_REVIEW_SHA256,
        preregistration_path=PREREGISTRATION_PATH, preregistration_sha256=PREREGISTRATION_SHA256,
        preregistration_review_path=PREREGISTRATION_REVIEW_PATH,
        preregistration_review_sha256=PREREGISTRATION_REVIEW_SHA256,
        predecessor_bindings=PREDECESSOR_BINDINGS, public_bindings=PUBLIC_BINDINGS,
        implementation_paths=IMPLEMENTATION_PATHS,
        implementation_review_path="docs/fund/canonical-strategic-managed-futures-matched-risk-comparison-v1-implementation-independent-review-2026-08-11.json",
        compatibility_fingerprint=COMPATIBILITY_FINGERPRINT,
        sources=(
            _SourceSpec("static_optimizer_ledger", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-primary-ledger-v2.jsonl", "43c340273778796e5c46add34bf86a93899972bf4d8356745b6898db87c7e4b3", 35528734),
            _SourceSpec("managed_futures_proxy_ledger", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-managed-futures-proxy-v1-ledger.jsonl", "a7828d5b0305b0aa5bf54125f78085511b4fef1aa9bfa6b0fd063db006fae6fa", 23480259),
            _SourceSpec("authenticated_panel", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/extended-panels.csv", "ddf3f06fd1f23f86062887966963aca27e8d0d3caa1fe98c03cf58f52f29343e", 8561659),
            _SourceSpec("authenticated_lineage", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/lineage.json", "48ba25321f3867940dee0e14aa80c3d3e9db57842d04d2410494dae5a8cafc5e", 35618),
        ),
        bound_public_hashes=BOUND_PUBLIC_HASHES,
        ledger_final="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-managed-futures-matched-risk-comparison-v1-ledger.jsonl",
        ledger_pending="services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-managed-futures-matched-risk-comparison-v1-ledger.jsonl.pending",
        receipt_final="docs/fund/canonical-strategic-managed-futures-matched-risk-comparison-v1-public-receipt-2026-08-11.json",
        receipt_pending="docs/fund/canonical-strategic-managed-futures-matched-risk-comparison-v1-public-receipt-2026-08-11.json.pending",
    )


def _production_operations() -> _Operations:
    return _Operations(
        parse_static=static_executor.parse_canonical_ledger_bytes,
        serialize_static=static_executor.canonical_ledger_bytes,
        parse_proxy=proxy_executor.parse_canonical_ledger_bytes,
        serialize_proxy=proxy_executor.canonical_ledger_bytes,
        adapt_panel=private_adapter.adapt_authenticated_private_panel,
        execute=executor.execute_matched_risk_comparison,
        serialize_comparison=executor.canonical_ledger_bytes,
        parse_comparison=executor.parse_canonical_ledger_bytes,
    )


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error(message)


def _path(config: _RunConfig, relative: str) -> Path:
    result = config.root / relative
    _require(result.is_absolute(), "configured path is not absolute")
    return result


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error("canonical JSON failed") from exc


def _parse(raw: bytes, message: str, *, canonical: bool = True) -> dict[str, Any]:
    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        output: dict[str, Any] = {}
        for key, value in pairs:
            _require(key not in output, message)
            output[key] = value
        return output
    try:
        value = json.loads(raw, object_pairs_hook=unique_object, parse_constant=lambda _value: (_ for _ in ()).throw(ValueError(message)))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error(message) from exc
    _require(type(value) is dict, message)
    if canonical:
        _require(raw == _canonical(value), message)
    return value


def _read(path: Path, *, mode_0600: bool = False) -> bytes:
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error(f"cannot open {path}") from exc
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


def _unlink(path: Path) -> None:
    os.unlink(path)
    _fsync_parent(path)


def _write_exclusive(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        offset = 0
        while offset < len(raw):
            written = os.write(descriptor, raw[offset:])
            _require(written > 0, "write made no progress")
            offset += written
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    _fsync_parent(path)


def _runtime_fingerprint() -> dict[str, Any]:
    executable = Path(sys.executable).resolve(strict=True)
    math_path = Path(math.__file__)
    multiarray_path = Path(np._core._multiarray_umath.__file__)
    linalg_path = Path(np.linalg._umath_linalg.__file__)
    return {
        "python_implementation": platform.python_implementation(), "python_version": platform.python_version(),
        "python_executable_path": str(executable), "python_executable_sha256": _sha(_read(executable)),
        "platform": sys.platform, "machine": platform.machine(), "float_radix": sys.float_info.radix,
        "float_mant_dig": sys.float_info.mant_dig, "math_extension_path": str(math_path),
        "math_extension_sha256": _sha(_read(math_path)), "math_sqrt_2_hex": math.sqrt(2.0).hex(),
        "numpy_version": np.__version__, "numpy_multiarray_umath_sha256": _sha(_read(multiarray_path)),
        "numpy_umath_linalg_sha256": _sha(_read(linalg_path)),
    }


def _review(artifact: str, path: str, sha256: str) -> dict[str, Any]:
    return {
        "artifact": artifact, "findings": [], "reviewed_contract": {"path": path, "sha256": sha256},
        "schema_version": "1.0", "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0}, "verdict": "pass",
    }


def _gate(config: _RunConfig) -> tuple[executor.ComparisonIdentity, dict[str, Any]]:
    contract_raw = _read(_path(config, config.contract_path))
    _require(_sha(contract_raw) == config.contract_sha256, "contract hash differs")
    contract = _parse(contract_raw, "contract is not JSON", canonical=False)
    _require(contract.get("artifact") == "canonical_strategic_managed_futures_matched_risk_comparison_execution_contract_v4_binary64_closure", "contract artifact differs")
    for relative, expected in config.predecessor_bindings:
        raw = _read(_path(config, relative))
        _require(_sha(raw) == expected, f"predecessor hash differs: {relative}")
        value = _parse(raw, "predecessor is not JSON", canonical=False)
        predecessor = value.get("composition", {}).get("predecessor")
        if predecessor is not None:
            _require(predecessor.get("status") == "never_activated_replaced", "predecessor status differs")

    request_raw = _read(_path(config, config.request_path))
    _require(_sha(request_raw) == config.request_sha256, "review request hash differs")
    request = _parse(request_raw, "review request is not canonical")
    expected_request = {
        "artifact": "canonical_strategic_managed_futures_matched_risk_comparison_execution_contract_v4_independent_review_request",
        "authority": {"allocation": False, "comparison_execution": False, "deployment": False, "independent_contract_review": True, "orders": False, "private_read": False, "trades": False},
        "required_review": {"artifact": "canonical_strategic_managed_futures_matched_risk_comparison_execution_contract_v4_independent_review", "findings": [], "schema_version": "1.0", "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0}, "verdict": "pass"},
        "review_target": {"path": config.contract_path, "sha256": config.contract_sha256},
        "schema_version": "1.0",
    }
    _require(request == expected_request, "review request schema differs")
    review_raw = _read(_path(config, config.contract_review_path))
    _require(_sha(review_raw) == config.contract_review_sha256, "contract review hash differs")
    _require(_parse(review_raw, "contract review is not canonical") == _review("canonical_strategic_managed_futures_matched_risk_comparison_execution_contract_v4_independent_review", config.contract_path, config.contract_sha256), "contract review differs")

    prereg_raw = _read(_path(config, config.preregistration_path))
    _require(_sha(prereg_raw) == config.preregistration_sha256, "preregistration hash differs")
    prereg = _parse(prereg_raw, "preregistration is not JSON", canonical=False)
    _require(prereg.get("artifact") == "canonical_strategic_managed_futures_matched_risk_comparison_prereg_v1", "preregistration artifact differs")
    prereg_review_raw = _read(_path(config, config.preregistration_review_path))
    _require(_sha(prereg_review_raw) == config.preregistration_review_sha256, "preregistration review hash differs")
    _require(_parse(prereg_review_raw, "preregistration review is not canonical") == _review("canonical_strategic_managed_futures_matched_risk_comparison_prereg_v1_independent_review", config.preregistration_path, config.preregistration_sha256), "preregistration review differs")
    for relative, expected in config.public_bindings:
        raw = _read(_path(config, relative))
        _require(_sha(raw) == expected, f"public binding differs: {relative}")
        value = _parse(raw, f"public binding is not JSON: {relative}", canonical=False)
        _require(type(value.get("artifact")) is str and bool(value["artifact"]), f"public artifact differs: {relative}")

    _require(len(config.implementation_paths) == 11 and len(set(config.implementation_paths)) == 11, "implementation path set differs")
    reviewed_files = {relative: _sha(_read(_path(config, relative))) for relative in sorted(config.implementation_paths)}
    implementation_review_raw = _read(_path(config, config.implementation_review_path))
    expected_implementation_review = {
        "artifact": "canonical_strategic_managed_futures_matched_risk_comparison_v1_implementation_independent_review",
        "contract_review_sha256": config.contract_review_sha256, "contract_sha256": config.contract_sha256,
        "findings": [], "preregistration_review_sha256": config.preregistration_review_sha256,
        "preregistration_sha256": config.preregistration_sha256, "reviewed_files": reviewed_files,
        "schema_version": "1.0", "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0}, "verdict": "pass",
    }
    _require(_parse(implementation_review_raw, "implementation review is not canonical") == expected_implementation_review, "implementation review differs")
    implementation_sha = _sha(_canonical({"reviewed_files": reviewed_files}))
    runtime_fingerprint = _runtime_fingerprint()
    _require(runtime_fingerprint == dict(config.compatibility_fingerprint), "runtime fingerprint differs")

    input_hashes = {
        "static_ledger_sha256": config.sources[0].sha256,
        "proxy_ledger_sha256": config.sources[1].sha256,
        "panel_sha256": config.sources[2].sha256,
        "lineage_sha256": config.sources[3].sha256,
    }
    preimage = {
        "artifact": "canonical_strategic_managed_futures_matched_risk_comparison_v1_run_preimage",
        "bound_public_hashes": dict(config.bound_public_hashes),
        "contract_review_sha256": config.contract_review_sha256, "contract_sha256": config.contract_sha256,
        "implementation_review_sha256": _sha(implementation_review_raw), "implementation_sha256": implementation_sha,
        "input_bytes": {
            "static_ledger_bytes": config.sources[0].bytes, "proxy_ledger_bytes": config.sources[1].bytes,
            "panel_bytes": config.sources[2].bytes, "lineage_bytes": config.sources[3].bytes,
        },
        "input_hashes": input_hashes, "preregistration_review_sha256": config.preregistration_review_sha256,
        "preregistration_sha256": config.preregistration_sha256, "runtime_fingerprint": runtime_fingerprint,
    }
    identity = executor.ComparisonIdentity(implementation_sha, _sha(implementation_review_raw), _sha(_canonical(preimage)), input_hashes)
    return identity, preimage


def _output_paths(config: _RunConfig) -> tuple[Path, Path, Path, Path]:
    return tuple(_path(config, value) for value in (config.ledger_final, config.ledger_pending, config.receipt_final, config.receipt_pending))  # type: ignore[return-value]


def _classify(config: _RunConfig) -> tuple[str, tuple[os.stat_result | None, ...]]:
    paths = _output_paths(config)
    metadata: list[os.stat_result | None] = []
    for path in paths:
        try:
            item = os.lstat(path)
        except FileNotFoundError:
            metadata.append(None)
            continue
        _require(stat.S_ISREG(item.st_mode) and not stat.S_ISLNK(item.st_mode), f"output type differs: {path}")
        _require(stat.S_IMODE(item.st_mode) == 0o600, f"output mode differs: {path}")
        metadata.append(item)
    for left in (0, 1):
        for right in (2, 3):
            if metadata[left] is not None and metadata[right] is not None:
                _require((metadata[left].st_dev, metadata[left].st_ino) != (metadata[right].st_dev, metadata[right].st_ino), "cross-artifact inode alias")
    for final_index, pending_index in ((0, 1), (2, 3)):
        final, pending = metadata[final_index], metadata[pending_index]
        if final is not None and pending is not None:
            _require((final.st_dev, final.st_ino) == (pending.st_dev, pending.st_ino) and final.st_nlink == pending.st_nlink == 2, "coexisting outputs are not the exact hard-link pair")
        elif final is not None:
            _require(final.st_nlink == 1, "lone final link count differs")
        elif pending is not None:
            _require(pending.st_nlink == 1, "lone pending link count differs")
    return "".join("1" if item is not None else "0" for item in metadata), tuple(metadata)


def _read_sources(config: _RunConfig, operations: _Operations) -> tuple[Any, Any, Any]:
    raw: list[bytes] = []
    for spec in config.sources:
        value = _read(_path(config, spec.path), mode_0600=True)
        _require(len(value) == spec.bytes and _sha(value) == spec.sha256, f"private source identity differs: {spec.name}")
        raw.append(value)
        operations.checkpoint(f"source_read:{spec.name}")
    static = operations.parse_static(raw[0])
    _require(operations.serialize_static(static) == raw[0], "static source roundtrip differs")
    proxy = operations.parse_proxy(raw[1])
    _require(operations.serialize_proxy(proxy) == raw[1], "proxy source roundtrip differs")
    panel = operations.adapt_panel(raw[2], raw[3])
    return static, proxy, panel


def _expected_ledger(config: _RunConfig, operations: _Operations, identity: executor.ComparisonIdentity) -> tuple[bytes, dict[str, Any]]:
    static, proxy, panel = _read_sources(config, operations)
    ledger = operations.execute(static, proxy, panel, identity)
    raw = operations.serialize_comparison(ledger, identity)
    parsed = operations.parse_comparison(raw, identity)
    _require(operations.serialize_comparison(parsed, identity) == raw, "comparison source recomputation roundtrip differs")
    return raw, parsed.terminal_record


def _completion_summary() -> dict[str, int]:
    return {
        "base_candidates": 9, "trend_candidates": 6, "overlay_weights": 3, "variants": 135,
        "origins": 167, "evaluation_origins": 131, "complete_path_records": 21870,
        "ineligible_path_records": 0,
    }


def _receipt(config: _RunConfig, identity: executor.ComparisonIdentity, ledger_raw: bytes, terminal: Mapping[str, Any]) -> dict[str, Any]:
    evidence = {key: terminal[key] for key in (
        "mechanism_priority_disposition", "balanced_gate", "static_frontier_pass_count",
        "frontier_breadth_gate", "optimizer_pass_count", "sensitivity_veto",
        "funded_vehicle_diligence_supported", "prospective_shadow_supported",
    )}
    return {
        "artifact": "canonical_strategic_managed_futures_matched_risk_comparison_v1_public_receipt",
        "authority": dict(AUTHORITY), "completion_summary": _completion_summary(),
        "contract_review_sha256": config.contract_review_sha256, "contract_sha256": config.contract_sha256,
        "implementation_review_sha256": identity.implementation_review_sha256,
        "implementation_sha256": identity.implementation_sha256, "input_hashes": dict(identity.input_hashes),
        "ledger_bytes": len(ledger_raw), "ledger_sha256": _sha(ledger_raw), "mechanism_evidence": evidence,
        "preregistration_review_sha256": config.preregistration_review_sha256,
        "preregistration_sha256": config.preregistration_sha256, "run_identity": identity.run_identity,
        "schema_version": "1.0", "status": "completed", "written_aggregate_records": 162,
        "written_path_records": 21870,
    }


def _validate_receipt(raw: bytes, expected: Mapping[str, Any]) -> dict[str, Any]:
    value = _parse(raw, "receipt is not canonical")
    _require(value == expected, "receipt differs from source-recomputed ledger")
    forbidden = ("return", "volatility", "drawdown", "expected_shortfall", "turnover", "cost", "scale", "rank", "optimal")
    _require(not any(token in value for token in forbidden), "receipt contains forbidden top-level field")
    return value


def _publish(pending: Path, final: Path, raw: bytes, operations: _Operations, label: str) -> None:
    _write_exclusive(pending, raw)
    operations.checkpoint(f"{label}_pending_written")
    try:
        os.link(pending, final, follow_symlinks=False)
    except OSError as exc:
        raise CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error(f"{label} no-replace publication failed") from exc
    _fsync_parent(final)
    pending_stat, final_stat = os.lstat(pending), os.lstat(final)
    _require((pending_stat.st_dev, pending_stat.st_ino) == (final_stat.st_dev, final_stat.st_ino) and pending_stat.st_nlink == final_stat.st_nlink == 2, f"{label} publication pair differs")
    operations.checkpoint(f"{label}_final_linked")
    _unlink(pending)
    _require(os.lstat(final).st_nlink == 1 and _read(final, mode_0600=True) == raw, f"{label} final differs")
    operations.checkpoint(f"{label}_pending_unlinked")


def _finish_receipt(config: _RunConfig, operations: _Operations, identity: executor.ComparisonIdentity, ledger_raw: bytes, terminal: Mapping[str, Any]) -> dict[str, Any]:
    expected = _receipt(config, identity, ledger_raw, terminal)
    expected_raw = _canonical(expected)
    _, metadata = _classify(config)
    _, _, receipt_final, receipt_pending = _output_paths(config)
    if metadata[2] is not None:
        final_raw = _read(receipt_final, mode_0600=True)
        _validate_receipt(final_raw, expected)
        if metadata[3] is not None:
            pending_raw = _read(receipt_pending, mode_0600=True)
            _require(pending_raw == final_raw, "receipt hard-link pair bytes differ")
            _unlink(receipt_pending)
        return expected
    if metadata[3] is not None:
        pending_raw = _read(receipt_pending, mode_0600=True)
        try:
            _validate_receipt(pending_raw, expected)
        except CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error:
            _unlink(receipt_pending)
        else:
            try:
                os.link(receipt_pending, receipt_final, follow_symlinks=False)
            except OSError as exc:
                raise CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error("receipt recovery publication failed") from exc
            _fsync_parent(receipt_final)
            pair_pending, pair_final = os.lstat(receipt_pending), os.lstat(receipt_final)
            _require((pair_pending.st_dev, pair_pending.st_ino) == (pair_final.st_dev, pair_final.st_ino) and pair_pending.st_nlink == 2, "receipt recovery pair differs")
            operations.checkpoint("receipt_final_linked")
            _unlink(receipt_pending)
            _require(os.lstat(receipt_final).st_nlink == 1, "receipt recovered final link count differs")
            return expected
    _publish(receipt_pending, receipt_final, expected_raw, operations, "receipt")
    return expected


def _state_action(config: _RunConfig, operations: _Operations, identity: executor.ComparisonIdentity, *, allow_fresh: bool) -> dict[str, Any]:
    state, _ = _classify(config)
    ledger_final, ledger_pending, receipt_final, receipt_pending = _output_paths(config)
    if state in ("0010", "0011"):
        raise CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error("final receipt exists without ledger evidence")
    if state == "0001":
        _unlink(receipt_pending)
        if not allow_fresh:
            raise _FreshExecutionRequired("orphan receipt pending removed")
        state = "0000"

    expected_raw, terminal = _expected_ledger(config, operations, identity)
    state, metadata = _classify(config)
    if metadata[0] is not None:
        final_raw = _read(ledger_final, mode_0600=True)
        _require(final_raw == expected_raw, "final ledger differs from source recomputation")
        if metadata[1] is not None:
            pending_raw = _read(ledger_pending, mode_0600=True)
            _require(pending_raw == final_raw, "ledger hard-link pair bytes differ")
            _unlink(ledger_pending)
    elif metadata[1] is not None:
        pending_raw = _read(ledger_pending, mode_0600=True)
        if pending_raw != expected_raw:
            if metadata[2] is not None:
                raise CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error("invalid pending ledger coexists with final receipt")
            _unlink(ledger_pending)
            if metadata[3] is not None:
                _unlink(receipt_pending)
            if not allow_fresh:
                raise _FreshExecutionRequired("invalid pending ledger removed")
            _publish(ledger_pending, ledger_final, expected_raw, operations, "ledger")
        else:
            try:
                os.link(ledger_pending, ledger_final, follow_symlinks=False)
            except OSError as exc:
                raise CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error("ledger recovery publication failed") from exc
            _fsync_parent(ledger_final)
            pair_pending, pair_final = os.lstat(ledger_pending), os.lstat(ledger_final)
            _require((pair_pending.st_dev, pair_pending.st_ino) == (pair_final.st_dev, pair_final.st_ino) and pair_pending.st_nlink == 2, "ledger recovery pair differs")
            operations.checkpoint("ledger_final_linked")
            _unlink(ledger_pending)
            _require(os.lstat(ledger_final).st_nlink == 1, "ledger recovered final link count differs")
    else:
        if not allow_fresh:
            raise _FreshExecutionRequired("fresh execution is not permitted during exception recovery")
        _publish(ledger_pending, ledger_final, expected_raw, operations, "ledger")
    _require(_read(ledger_final, mode_0600=True) == expected_raw, "published ledger differs")
    return _finish_receipt(config, operations, identity, expected_raw, terminal)


def _run(config: _RunConfig, operations: _Operations) -> dict[str, Any]:
    identity, _ = _gate(config)
    _classify(config)
    try:
        return _state_action(config, operations, identity, allow_fresh=True)
    except Exception as original:
        try:
            return _state_action(config, operations, identity, allow_fresh=False)
        except _FreshExecutionRequired:
            raise original


def run_synthetic(config: SyntheticRunnerConfig, operations: SyntheticOperations) -> dict[str, Any]:
    """Run only a synthetic harness rooted outside the production workspace."""

    _require(type(config) is SyntheticRunnerConfig and type(operations) is SyntheticOperations, "synthetic harness types differ")
    _require(config.root.resolve() != ROOT.resolve(), "synthetic harness rejects the production root")
    return _run(config, operations)


def run_production() -> dict[str, Any]:
    """Execute the immutable argument-free production configuration."""

    return _run(_production_config(), _production_operations())


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    receipt = run_production()
    print(json.dumps({"run_identity": receipt["run_identity"], "status": receipt["status"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
