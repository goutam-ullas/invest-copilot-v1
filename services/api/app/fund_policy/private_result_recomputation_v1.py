"""Independently recompute and compare a quarantined result without publishing values."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from app.fund_policy import lower_data_ten_candidate_kernel_v5_neutral as kernel
from app.fund_policy import private_evidence_parser_v5 as parser


class PrivateResultRecomputationError(ValueError):
    pass


def _canonical(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")


def _read_regular(path: Path, *, exact_bytes: int | None = None, maximum_bytes: int = 20_000_000) -> bytes:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0))
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > maximum_bytes or (exact_bytes is not None and metadata.st_size != exact_bytes):
            raise PrivateResultRecomputationError("input descriptor differs")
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
            raise PrivateResultRecomputationError("input changed during read")
        return raw
    finally:
        os.close(descriptor)


def verify_exact_result(*, input_path: Path, result_path: Path, result_schema_path: Path) -> dict[str, Any]:
    input_raw = _read_regular(input_path, exact_bytes=parser.PRIVATE_BYTES)
    if hashlib.sha256(input_raw).hexdigest() != parser.PRIVATE_SHA256:
        raise PrivateResultRecomputationError("exact input identity differs")
    result_raw = _read_regular(result_path)
    schema_raw = _read_regular(result_schema_path, maximum_bytes=2_000_000)
    try:
        observed = json.loads(result_raw.decode("ascii"))
        schema = json.loads(schema_raw.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PrivateResultRecomputationError("strict result JSON differs") from exc
    if list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(observed)):
        raise PrivateResultRecomputationError("observed result schema differs")
    panel = parser.parse_exact_private_buffer(input_raw)
    fixture = {
        "dataset_kind": "synthetic_fixture",
        "dataset_id": "synthetic_lower_data_ten_candidate_v3_exact_transport",
        "month_ends": list(panel.month_ends),
        "sleeves": list(kernel.SLEEVES),
        "synthetic_returns": panel.returns.tolist(),
    }
    expected = dict(kernel.execute_public_synthetic_equivalence(fixture))
    expected["dataset_id"] = panel.dataset_id
    expected["source_kind"] = "exact_reviewed_private_evidence"
    expected["authority"] = {
        "private_execution_performed": True,
        "result_use_authorized": False,
        "selection_authorized": False,
        "Pareto_authorized": False,
        "trades_authorized": False,
    }
    expected_raw = _canonical(expected)
    if expected_raw != result_raw:
        raise PrivateResultRecomputationError("independent recomputation differs")
    return {
        "artifact": "stage4_private_result_recomputation_v1",
        "input_SHA256": hashlib.sha256(input_raw).hexdigest(),
        "observed_result_SHA256": hashlib.sha256(result_raw).hexdigest(),
        "recomputed_result_SHA256": hashlib.sha256(expected_raw).hexdigest(),
        "exact_match": True,
        "authority": {
            "recomputation_complete": True,
            "result_use_authorized": False,
            "selection_authorized": False,
            "trades_authorized": False,
        },
    }


__all__ = ["verify_exact_result"]
