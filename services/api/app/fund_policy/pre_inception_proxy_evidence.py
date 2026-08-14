"""Validation and serialization for immutable pre-inception proxy extracts."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import shutil
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


MARKET_SYMBOLS = ("EEM", "EFA", "GLD", "SPY")
ECB_SERIES = (
    "IRS.M.DE.L.L40.CI.0000.EUR.N.Z",
    "IRS.M.IT.L.L40.CI.0000.EUR.N.Z",
    "IRS.M.NL.L.L40.CI.0000.EUR.N.Z",
)


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _text(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def canonical_csv_bytes(rows: Sequence[Mapping[str, Any]], fields: Sequence[str]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=list(fields), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({field: _text(row[field]) for field in fields})
    return buffer.getvalue().encode("utf-8")


def validate_market_rows(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for original in rows:
        row = dict(original)
        symbol = _text(row["symbol"]).upper()
        observed = date.fromisoformat(_text(row["ts"])[:10])
        value = float(row["close_tr"])
        source = _text(row["source"]).casefold()
        source_row_count = int(row.get("source_row_count", 1))
        key = (symbol, observed.isoformat())
        if symbol not in MARKET_SYMBOLS or source != "yfinance":
            raise ValueError("market extract contains an unexpected identity")
        if key in seen:
            raise ValueError("market extract contains a duplicate symbol-date")
        if not math.isfinite(value) or value <= 0:
            raise ValueError("market total-return levels must be finite and positive")
        if source_row_count < 1:
            raise ValueError("market source row count must be positive")
        if not date(2007, 8, 1) <= observed <= date(2011, 5, 31):
            raise ValueError("market extract date is outside the frozen window")
        if symbol == "GLD" and observed > date(2011, 4, 30):
            raise ValueError("GLD extract exceeds its frozen window")
        seen.add(key)
        output.append({"symbol": symbol, "ts": observed.isoformat(), "close_tr": row["close_tr"], "source": source, "source_row_count": source_row_count})
    if {row["symbol"] for row in output} != set(MARKET_SYMBOLS):
        raise ValueError("market extract does not contain every required symbol")
    return sorted(output, key=lambda row: (row["symbol"], row["ts"]))


def validate_macro_rows(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    registry_by_series: defaultdict[str, set[str]] = defaultdict(set)
    for original in rows:
        row = dict(original)
        series = _text(row["series_id"])
        observed = date.fromisoformat(_text(row["observation_date"])[:10])
        value = float(row["value"])
        source = _text(row["source_id"])
        revision = _text(row["revision_id"])
        key = (series, observed.isoformat(), revision)
        if series not in ECB_SERIES or source != "ecb_data_portal":
            raise ValueError("macro extract contains an unexpected identity")
        if key in seen:
            raise ValueError("macro extract contains a duplicate revision key")
        if not math.isfinite(value):
            raise ValueError("macro values must be finite")
        if not date(2007, 8, 1) <= observed <= date(2009, 4, 30):
            raise ValueError("macro extract date is outside the frozen window")
        registry_by_series[series].add(_text(row["source_registry_hash"]))
        if len(_text(row["source_registry_hash"])) != 64 or len(_text(row["source_payload_hash"])) != 64:
            raise ValueError("macro hashes must be exact SHA-256 text")
        seen.add(key)
        output.append(row)
    if set(registry_by_series) != set(ECB_SERIES):
        raise ValueError("macro extract does not contain every required series")
    if any(len(hashes) != 1 for hashes in registry_by_series.values()):
        raise ValueError("each ECB series must bind exactly one source registry")
    fields = ("series_id", "observation_date", "available_at", "retrieved_at", "release_id", "revision_id", "source_registry_hash", "source_payload_hash")
    return sorted(output, key=lambda row: tuple(_text(row[field]) for field in fields))


def coverage(rows: Sequence[Mapping[str, Any]], identity_field: str, date_field: str) -> dict[str, Any]:
    grouped: defaultdict[str, list[str]] = defaultdict(list)
    for row in rows:
        grouped[_text(row[identity_field])].append(_text(row[date_field])[:10])
    return {
        identity: {"row_count": len(dates), "first_date": min(dates), "last_date": max(dates)}
        for identity, dates in sorted(grouped.items())
    }


def write_once(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    if path.exists():
        raise FileExistsError(f"one-shot output already exists: {path}")
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    descriptor = None
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb", closefd=True) as handle:
            descriptor = None
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if temporary.exists():
            temporary.unlink()


def publish_private_directory(
    final_directory: Path, files: Mapping[str, bytes]
) -> None:
    if final_directory.exists():
        raise FileExistsError(f"private output directory already exists: {final_directory}")
    final_directory.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(final_directory.parent, 0o700)
    staging = final_directory.with_name(f".{final_directory.name}.{os.getpid()}.staging")
    if staging.exists():
        raise FileExistsError(f"staging directory already exists: {staging}")
    staging.mkdir(mode=0o700)
    try:
        for name, payload in files.items():
            if Path(name).name != name:
                raise ValueError("private bundle names must be basenames")
            write_once(staging / name, payload)
        os.rename(staging, final_directory)
        directory_fd = os.open(final_directory.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
