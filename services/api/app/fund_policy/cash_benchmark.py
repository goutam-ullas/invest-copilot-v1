"""Build the governed EUR overnight benchmark from official ECB rates."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping


METHODOLOGY_VERSION = "synthetic_eonia_estr_85_act360_v2"
SPLICE_DATE = date(2019, 10, 1)


def parse_ecb_rates(rows: Iterable[Mapping[str, Any]]) -> list[tuple[date, float]]:
    parsed: dict[date, float] = {}
    for row in rows:
        raw_date, raw_value = row.get("TIME_PERIOD"), row.get("OBS_VALUE")
        if not raw_date or raw_value in {None, "", "."}:
            continue
        observed, value = date.fromisoformat(str(raw_date)), float(raw_value)
        if observed in parsed:
            raise ValueError("ECB rate dates must be unique")
        if not math.isfinite(value) or not -10 < value < 20:
            raise ValueError("ECB rate is outside the validation range")
        parsed[observed] = value
    if not parsed:
        raise ValueError("ECB rate history is empty")
    return sorted(parsed.items())


def build_cash_benchmark(
    eonia_rows: Iterable[Mapping[str, Any]],
    estr_rows: Iterable[Mapping[str, Any]],
    *,
    as_of_date: date,
) -> list[dict[str, str]]:
    eonia = [(d, r) for d, r in parse_ecb_rates(eonia_rows) if d < SPLICE_DATE]
    estr = [(d, r + 0.085) for d, r in parse_ecb_rates(estr_rows) if d >= SPLICE_DATE]
    if not eonia or eonia[0][0] > date(2007, 5, 25) + timedelta(days=7):
        raise ValueError("EONIA history does not cover the XEON inception window")
    if not estr or estr[0][0] != SPLICE_DATE:
        raise ValueError("€STR history does not begin on the governed splice date")
    rates = eonia + estr
    if any((later[0] - earlier[0]).days > 7 for earlier, later in zip(rates, rates[1:])):
        raise ValueError("cash benchmark rates contain an unexplained long gap")
    expected_weekdays = sum(
        (eonia[0][0] + timedelta(days=offset)).weekday() < 5
        for offset in range((rates[-1][0] - eonia[0][0]).days + 1)
    )
    observed_weekdays = sum(observed.weekday() < 5 for observed, _ in rates)
    if observed_weekdays / expected_weekdays < 0.95:
        raise ValueError("cash benchmark has insufficient ECB business-date coverage")
    if rates[-1][0] < as_of_date - timedelta(days=7):
        raise ValueError("cash benchmark source history is stale")
    level = 100.0
    result = [{"date": rates[0][0].isoformat(), "value": "100"}]
    for (observed, rate), (next_date, _) in zip(rates, rates[1:]):
        level *= 1.0 + (rate / 100.0) * ((next_date - observed).days / 360.0)
        if not math.isfinite(level) or level <= 0:
            raise ValueError("cash benchmark produced an invalid level")
        result.append({"date": next_date.isoformat(), "value": f"{level:.12g}"})
    return result


def write_private_cash_benchmark(
    private_root: Path,
    *,
    rows: list[dict[str, str]],
    eonia_raw: bytes,
    estr_raw: bytes,
) -> dict[str, Any]:
    private_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(private_root, 0o700)
    target = private_root / "ecb-eonia-estr-85-cash-benchmark.csv"
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=("date", "value"))
        writer.writeheader()
        writer.writerows(rows)
    os.chmod(target, 0o600)
    manifest = {
        "schema_version": "1.0",
        "artifact": "private_synthetic_eonia_estr_cash_hurdle_candidate",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "policy_currency": "EUR",
        "methodology_version": METHODOLOGY_VERSION,
        "formula": "ACT/360 compound EONIA before 2019-10-01; €STR + 0.085% thereafter",
        "official_ecb_compounded_estr_index": False,
        "row_count": len(rows),
        "first_date": rows[0]["date"],
        "last_date": rows[-1]["date"],
        "eonia_raw_sha256": hashlib.sha256(eonia_raw).hexdigest(),
        "estr_raw_sha256": hashlib.sha256(estr_raw).hexdigest(),
        "normalized_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "contains_observations": False,
        "controls": {
            "cash_hurdle_candidate_only": True,
            "xeon_nav_series": False,
            "methodology_accepted": False,
            "canonical_database_mutation_performed": False,
            "capital_deployment_authorized": False,
        },
    }
    manifest_path = private_root / "ecb-eonia-estr-85-cash-benchmark-lineage.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    os.chmod(manifest_path, 0o600)
    return manifest
