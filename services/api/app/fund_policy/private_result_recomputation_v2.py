"""Pinned, path-sanitized independent recomputation of the committed V5 result."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker


REPO_ROOT = Path(__file__).resolve().parents[4]
PARSER_PATH = REPO_ROOT / "services/api/app/fund_policy/private_evidence_parser_v5.py"
KERNEL_PATH = REPO_ROOT / "services/api/app/fund_policy/lower_data_ten_candidate_kernel_v5_neutral.py"
SCHEMA_PATH = REPO_ROOT / "docs/fund/schemas/stage4-ten-candidate-private-result-v5.schema.json"
EXPECTED_PARSER_SHA256 = "f6d970ee363ad1705b1d0f34c68dafc8819eee2c42f4caceee9231a67ea52cea"
EXPECTED_KERNEL_SHA256 = "1d36d7d2e4a005c42df0d36b9c0d2937931e9e4e933be934ebebcbce692226ed"
EXPECTED_SCHEMA_SHA256 = "83d622364fd0085db58f473776b2e371e0e9a1cd96f4d53643b9b7b05bc69acc"
EXPECTED_INPUT_SHA256 = "55b23421e81940bf6966fcc59cb9df0c36f6617c3a0e296f5d929372587fec0f"
EXPECTED_INPUT_BYTES = 63_884
EXPECTED_RESULT_SHA256 = "a7f54ac4654b706b6685098e07180904be2fa63de3e2ecde57c89272365a68a9"


class PrivateResultRecomputationV2Error(ValueError):
    pass


def _fail(message: str) -> None:
    raise PrivateResultRecomputationV2Error(message) from None


def _canonical(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")


def _read_regular(path: Path, *, exact_bytes: int | None = None, maximum_bytes: int = 20_000_000) -> bytes:
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        _fail("authorized file unavailable")
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > maximum_bytes or (exact_bytes is not None and metadata.st_size != exact_bytes):
            _fail("authorized file descriptor differs")
        chunks = []
        remaining = metadata.st_size + 1
        while remaining:
            chunk = os.read(descriptor, min(65_536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
        if len(raw) != metadata.st_size:
            _fail("authorized file changed during read")
        return raw
    except OSError:
        _fail("authorized file read failed")
    finally:
        os.close(descriptor)


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            _fail("strict result JSON differs")
        result[key] = value
    return result


def _load_frozen(name: str, path: Path, expected_sha256: str):
    source = _read_regular(path, maximum_bytes=2_000_000)
    if hashlib.sha256(source).hexdigest() != expected_sha256:
        _fail("frozen recomputation dependency differs")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        _fail("frozen recomputation dependency unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        _fail("frozen recomputation dependency failed")
    return module


def verify_exact_result(*, input_path: Path, result_path: Path) -> dict[str, Any]:
    schema_raw = _read_regular(SCHEMA_PATH, maximum_bytes=2_000_000)
    if hashlib.sha256(schema_raw).hexdigest() != EXPECTED_SCHEMA_SHA256:
        _fail("frozen result schema differs")
    parser = _load_frozen("_fund_recompute_parser_v5", PARSER_PATH, EXPECTED_PARSER_SHA256)
    kernel = _load_frozen("_fund_recompute_kernel_v5", KERNEL_PATH, EXPECTED_KERNEL_SHA256)
    input_raw = _read_regular(input_path, exact_bytes=EXPECTED_INPUT_BYTES)
    if hashlib.sha256(input_raw).hexdigest() != EXPECTED_INPUT_SHA256:
        _fail("exact input identity differs")
    result_raw = _read_regular(result_path)
    if hashlib.sha256(result_raw).hexdigest() != EXPECTED_RESULT_SHA256:
        _fail("committed result identity differs")
    try:
        observed = json.loads(result_raw.decode("ascii"), object_pairs_hook=_strict_object, parse_constant=lambda _value: _fail("strict result JSON differs"))
        schema = json.loads(schema_raw.decode("ascii"), object_pairs_hook=_strict_object, parse_constant=lambda _value: _fail("strict schema JSON differs"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        _fail("strict result JSON differs")
    if not isinstance(observed, dict) or list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(observed)):
        _fail("observed result schema differs")
    panel = parser.parse_exact_private_buffer(input_raw)
    fixture = {"dataset_kind": "synthetic_fixture", "dataset_id": "synthetic_lower_data_ten_candidate_v3_exact_transport", "month_ends": list(panel.month_ends), "sleeves": list(kernel.SLEEVES), "synthetic_returns": panel.returns.tolist()}
    expected = dict(kernel.execute_public_synthetic_equivalence(fixture))
    expected["dataset_id"] = panel.dataset_id
    expected["source_kind"] = "exact_reviewed_private_evidence"
    expected["authority"] = {"private_execution_performed": True, "result_use_authorized": False, "selection_authorized": False, "Pareto_authorized": False, "trades_authorized": False}
    expected_raw = _canonical(expected)
    if hashlib.sha256(expected_raw).hexdigest() != EXPECTED_RESULT_SHA256 or expected_raw != result_raw:
        _fail("independent recomputation differs")
    return {
        "artifact": "stage4_private_result_recomputation_v2",
        "input_SHA256": EXPECTED_INPUT_SHA256,
        "observed_result_SHA256": EXPECTED_RESULT_SHA256,
        "recomputed_result_SHA256": EXPECTED_RESULT_SHA256,
        "parser_SHA256": EXPECTED_PARSER_SHA256,
        "kernel_SHA256": EXPECTED_KERNEL_SHA256,
        "schema_SHA256": EXPECTED_SCHEMA_SHA256,
        "exact_match": True,
        "authority": {"recomputation_complete": True, "result_use_authorized": False, "selection_authorized": False, "Pareto_authorized": False, "allocation_authorized": False, "capital_deployment_authorized": False, "orders_authorized": False, "trades_authorized": False},
    }


__all__ = ["verify_exact_result"]
