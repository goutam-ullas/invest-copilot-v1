"""Deterministic exact-instrument monthly EUR outcome panel construction."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping

from app.fund_policy.issuer_measurement import build_policy_currency_series


METHODOLOGY_VERSION = "exact_instrument_monthly_eur_v1"


def read_level_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows or set(rows[0]) < {"date", "value"}:
        raise ValueError(f"level CSV is empty or malformed: {path}")
    return rows


def verify_file(path: Path, expected_sha256: str) -> None:
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected_sha256:
        raise ValueError(f"source hash mismatch: {path}")


def monthly_last(rows: Iterable[Mapping[str, Any]]) -> dict[str, tuple[date, float]]:
    result: dict[str, tuple[date, float]] = {}
    seen_dates: set[date] = set()
    for row in rows:
        observed = date.fromisoformat(str(row["date"]))
        if observed in seen_dates:
            raise ValueError("source dates must be unique")
        seen_dates.add(observed)
        value = float(row["value"])
        if not math.isfinite(value) or value <= 0:
            raise ValueError("source levels must be finite and positive")
        month = observed.strftime("%Y-%m")
        prior = result.get(month)
        if prior is None or observed > prior[0]:
            result[month] = (observed, value)
    if not result:
        raise ValueError("monthly source is empty")
    return result


def build_common_monthly_returns(
    series: Mapping[str, Iterable[Mapping[str, Any]]],
) -> list[dict[str, str]]:
    if len(series) < 2:
        raise ValueError("at least two sleeves are required")
    daily: dict[str, dict[date, float]] = {}
    for sleeve, rows in series.items():
        parsed: dict[date, float] = {}
        for row in rows:
            observed = date.fromisoformat(str(row["date"]))
            value = float(row["value"])
            if observed in parsed:
                raise ValueError("source dates must be unique")
            if not math.isfinite(value) or value <= 0:
                raise ValueError("source levels must be finite and positive")
            parsed[observed] = value
        if not parsed:
            raise ValueError("daily source is empty")
        daily[sleeve] = parsed
    common_dates = sorted(set.intersection(*(set(rows) for rows in daily.values())))
    monthly_dates: dict[str, date] = {}
    for observed in common_dates:
        monthly_dates[observed.strftime("%Y-%m")] = observed
    common = sorted(monthly_dates)
    if len(common) < 2:
        raise ValueError("fewer than two common months")
    output: list[dict[str, str]] = []
    sleeves = sorted(daily)
    for previous_month, month in zip(common, common[1:]):
        previous_date = monthly_dates[previous_month]
        current_date = monthly_dates[month]
        row = {"month": month}
        for sleeve in sleeves:
            value = daily[sleeve][current_date] / daily[sleeve][previous_date] - 1.0
            if not math.isfinite(value):
                raise ValueError("monthly return is not finite")
            row[f"return_{sleeve}"] = f"{value:.12g}"
            row[f"source_date_{sleeve}"] = current_date.isoformat()
        output.append(row)
    return output


def policy_currency_rows(
    issuer_rows: Iterable[Mapping[str, Any]],
    *,
    source_currency: str,
    fx_rows: Iterable[Mapping[str, Any]],
) -> list[dict[str, str]]:
    issuer = list(issuer_rows)
    fx = list(fx_rows)
    if source_currency.upper() != "EUR":
        if not fx:
            raise ValueError("FX rows are required for non-EUR sources")
        fx_last = max(date.fromisoformat(str(row["date"])) for row in fx)
        issuer = [
            row for row in issuer
            if date.fromisoformat(str(row["date"])) <= fx_last
        ]
    return build_policy_currency_series(
        issuer,
        source_currency=source_currency,
        policy_currency="EUR",
        fx_rows=fx,
    )


def write_private_panel(
    output_path: Path,
    rows: list[dict[str, str]],
    *,
    owner_profile_id: str,
    source_bindings: Mapping[str, Mapping[str, str]],
    fx_binding: Mapping[str, str],
    output_reference: str | None = None,
    dependency_bindings: Mapping[str, Mapping[str, str]] | None = None,
) -> dict[str, Any]:
    if not rows:
        raise ValueError("panel rows are required")
    output_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(output_path.parent, 0o700)
    fieldnames = list(rows[0])
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)
    _atomic_write(output_path, buffer.getvalue().encode("utf-8"))
    return {
        "schema_version": "1.0",
        "artifact": "private_exact_instrument_monthly_EUR_outcome_panel",
        "owner_profile_id": owner_profile_id,
        "methodology_version": METHODOLOGY_VERSION,
        "output_path": output_reference or str(output_path),
        "output_sha256": hashlib.sha256(output_path.read_bytes()).hexdigest(),
        "row_count": len(rows),
        "first_month": rows[0]["month"],
        "last_month": rows[-1]["month"],
        "sleeves": sorted(source_bindings),
        "source_bindings": dict(source_bindings),
        "fx_binding": dict(fx_binding),
        "dependency_bindings": dict(dependency_bindings or {}),
        "alignment": "last_exact_common_observation_date_in_each_calendar_month",
        "controls": {
            "contains_private_observations": True,
            "public_values_emitted": False,
            "database_writes": False,
            "provider_calls": False,
            "historical_signal_PIT_claimed": False,
            "candidate_admitted": False,
            "allocation_authorized": False,
            "deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }


def write_manifest(path: Path, manifest: Mapping[str, Any]) -> None:
    _atomic_write(path, (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def _atomic_write(path: Path, payload: bytes) -> None:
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
