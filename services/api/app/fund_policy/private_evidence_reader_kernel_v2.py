"""Constructed but authority-closed reader for the exact private evidence panel."""

from __future__ import annotations

import csv
import hashlib
import io
import os
import re
import stat
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import numpy as np

from app.fund_policy.lower_data_ten_candidate_kernel_v2 import SLEEVES


REPO_ROOT = Path(__file__).resolve().parents[4]
PRIVATE_PATH = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/stage4-canonical-evidence-v1/joint-monthly-EUR-returns.csv"
PRIVATE_SHA256 = "55b23421e81940bf6966fcc59cb9df0c36f6617c3a0e296f5d929372587fec0f"
PRIVATE_BYTES = 63_884
PRIVATE_ROWS = 182
HEADER = ("month_end", "prior_anchor_date", "current_anchor_date", *SLEEVES)
DECIMAL_PATTERN = re.compile(r"-?\d+(?:\.\d+)?\Z", re.ASCII)
PRIVATE_ACCESS_AUTHORIZED = False
PRIVATE_KERNEL_CAPABILITY_AUTHORIZED = False
AUTHORITY = {
    "reader_and_kernel_constructed": True,
    "private_path_access_authorized": False,
    "private_evidence_consumption_authorized": False,
    "real_execution_or_inference_authorized": False,
    "candidate_selection_authorized": False,
    "Pareto_owner_options_authorized": False,
    "allocation_capital_orders_or_trades_authorized": False,
}


class PrivateEvidenceReaderError(ValueError):
    pass


@dataclass(frozen=True)
class ParsedPrivatePanel:
    dataset_id: str
    month_ends: tuple[str, ...]
    returns: np.ndarray


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PrivateEvidenceReaderError(message)


def _next_month(year: int, month: int) -> tuple[int, int]:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def _parse_decimal(value: str) -> float:
    _require(value == value.strip() and DECIMAL_PATTERN.fullmatch(value) is not None, "return decimal grammar differs")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise PrivateEvidenceReaderError("invalid return decimal") from exc
    _require(number.is_finite() and number > -1, "return must be finite and greater than minus one")
    result = float(number)
    _require(np.isfinite(result), "return exceeds float64 range")
    return result


def _parse_verified_buffer(raw: bytes):
    """Parse one already identity-verified immutable buffer; performs no I/O."""
    _require(type(raw) is bytes, "immutable bytes buffer required")
    _require(raw.endswith(b"\n") and not raw.endswith(b"\n\n"), "exactly one terminal LF required")
    _require(b"\r" not in raw and b"\x00" not in raw, "only LF ASCII CSV is permitted")
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise PrivateEvidenceReaderError("strict ASCII required") from exc
    reader = csv.reader(
        io.StringIO(text, newline=""),
        delimiter=",",
        quotechar='"',
        doublequote=True,
        skipinitialspace=False,
        strict=True,
    )
    rows = list(reader)
    _require(len(rows) == PRIVATE_ROWS + 1 and tuple(rows[0]) == HEADER, "CSV header or row count differs")

    month_ends: list[str] = []
    matrix: list[list[float]] = []
    previous_current: date | None = None
    for index, row in enumerate(rows[1:]):
        _require(len(row) == len(HEADER) and all(value == value.strip() for value in row), "CSV column or whitespace differs")
        try:
            month_end = date.fromisoformat(row[0])
            prior_anchor = date.fromisoformat(row[1])
            current_anchor = date.fromisoformat(row[2])
        except ValueError as exc:
            raise PrivateEvidenceReaderError("invalid ISO date") from exc
        _require(row[0] == month_end.isoformat() and row[1] == prior_anchor.isoformat() and row[2] == current_anchor.isoformat(), "noncanonical ISO date")
        _require(current_anchor > prior_anchor and (current_anchor.year, current_anchor.month) == (month_end.year, month_end.month), "anchor month relation differs")
        prior_year, prior_month = (month_end.year - 1, 12) if month_end.month == 1 else (month_end.year, month_end.month - 1)
        _require((prior_anchor.year, prior_anchor.month) == (prior_year, prior_month), "prior anchor month differs")
        if previous_current is not None:
            _require(prior_anchor == previous_current, "anchor chain differs")
            prior_month_end = date.fromisoformat(month_ends[-1])
            _require((month_end.year, month_end.month) == _next_month(prior_month_end.year, prior_month_end.month), "month chain differs")
        previous_current = current_anchor
        month_ends.append(row[0])
        matrix.append([_parse_decimal(value) for value in row[3:]])

    _require(month_ends[0] == "2011-06-30" and month_ends[-1] == "2026-07-31", "first or last month differs")
    _require(rows[1][1] == "2011-05-31" and rows[-1][2] == "2026-07-24", "first or last anchor differs")
    values = np.array(matrix, dtype=np.float64, order="C", copy=True)
    values.setflags(write=False)
    return ParsedPrivatePanel(f"exact_reviewed_private_evidence_{PRIVATE_SHA256}", tuple(month_ends), values)


def _read_exact_single_buffer_and_compile():
    """Future gated reader. No caller can override path or identity."""
    _require(PRIVATE_ACCESS_AUTHORIZED is True, "private path access is not authorized")
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(PRIVATE_PATH, flags)
    except OSError as exc:
        raise PrivateEvidenceReaderError("no-follow private open failed") from exc
    try:
        metadata = os.fstat(descriptor)
        _require(stat.S_ISREG(metadata.st_mode) and metadata.st_size == PRIVATE_BYTES, "opened private descriptor identity differs")
        with os.fdopen(descriptor, "rb", closefd=True) as stream:
            descriptor = -1
            raw = stream.read(PRIVATE_BYTES + 1)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    _require(len(raw) == PRIVATE_BYTES, "private byte count differs")
    _require(hashlib.sha256(raw).hexdigest() == PRIVATE_SHA256, "private SHA256 differs")
    return _parse_verified_buffer(raw)


def execute_exact_reviewed_private_evidence() -> dict[str, Any]:
    """Fail before filesystem access until a separate review opens authority."""
    _require(PRIVATE_ACCESS_AUTHORIZED is True, "private evidence execution is not authorized")
    _require(PRIVATE_KERNEL_CAPABILITY_AUTHORIZED is True, "private kernel capability is not authorized")
    raise PrivateEvidenceReaderError("future accepted gate successor required")


__all__ = ["execute_exact_reviewed_private_evidence"]
