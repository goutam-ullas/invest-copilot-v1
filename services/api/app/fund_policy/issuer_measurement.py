"""Build private policy-currency candidates from verified issuer histories."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping


METHODOLOGY_VERSION = "issuer_policy_currency_v1"


def validate_issuer_history_lineage(
    history_path: Path,
    lineage: Mapping[str, Any],
    *,
    instrument_id: str,
    isin: str,
    currency: str,
    series_semantics: str,
) -> None:
    """Fail closed unless a private history exactly matches its issuer lineage."""
    instrument = lineage.get("instrument") or {}
    expected_identity = {
        "instrument_id": instrument_id,
        "isin": isin,
        "currency": currency,
        "series_semantics": series_semantics,
    }
    actual_identity = {key: instrument.get(key) for key in expected_identity}
    if actual_identity != expected_identity:
        raise ValueError("issuer lineage identity does not match the configured source")
    actual_hash = hashlib.sha256(history_path.read_bytes()).hexdigest()
    if actual_hash != lineage.get("normalized_sha256"):
        raise ValueError("issuer history hash does not match its lineage")
    if not (lineage.get("controls") or {}).get("official_source_identity_verified"):
        raise ValueError("issuer lineage has not verified official source identity")


def _validated_levels(rows: Iterable[Mapping[str, Any]]) -> list[tuple[date, float]]:
    parsed: dict[date, float] = {}
    for row in rows:
        observed = date.fromisoformat(str(row.get("date") or ""))
        value = float(row.get("value"))
        if not math.isfinite(value) or value <= 0:
            raise ValueError("measurement levels must be finite and positive")
        if observed in parsed:
            raise ValueError("measurement dates must be unique")
        parsed[observed] = value
    if not parsed:
        raise ValueError("measurement history is empty")
    return sorted(parsed.items())


def build_policy_currency_series(
    issuer_rows: Iterable[Mapping[str, Any]],
    *,
    source_currency: str,
    policy_currency: str,
    fx_rows: Iterable[Mapping[str, Any]] = (),
    fx_convention: str = "USD_per_EUR",
) -> list[dict[str, str]]:
    """Rebase issuer levels after exact-date policy-currency translation."""
    issuer = _validated_levels(issuer_rows)
    source_currency = source_currency.upper()
    policy_currency = policy_currency.upper()
    if source_currency == policy_currency:
        translated = issuer
    elif (source_currency, policy_currency, fx_convention) == (
        "USD",
        "EUR",
        "USD_per_EUR",
    ):
        fx = dict(_validated_levels(fx_rows))
        translated = [(observed, value / fx[observed]) for observed, value in issuer if observed in fx]
        if not translated:
            raise ValueError("issuer and FX histories do not overlap")
        if translated[0][0] > issuer[0][0] + timedelta(days=7):
            raise ValueError("policy-currency history does not begin near issuer inception")
        if translated[-1][0] < issuer[-1][0] - timedelta(days=7):
            raise ValueError("policy-currency history is stale")
        issuer_weekdays = sum(observed.weekday() < 5 for observed, _ in issuer)
        translated_weekdays = sum(observed.weekday() < 5 for observed, _ in translated)
        if translated_weekdays / issuer_weekdays < 0.90:
            raise ValueError("policy-currency history has insufficient exact-date FX coverage")
    else:
        raise ValueError("unsupported policy-currency translation")
    base = translated[0][1]
    return [
        {"date": observed.isoformat(), "value": f"{100.0 * value / base:.12g}"}
        for observed, value in translated
    ]


def write_private_policy_series(
    private_root: Path,
    *,
    instrument_id: str,
    sleeve: str,
    source_currency: str,
    policy_currency: str,
    issuer_lineage_sha256: str,
    rows: list[dict[str, str]],
    fx_lineage_sha256: str | None,
) -> dict[str, Any]:
    if not rows:
        raise ValueError("non-empty policy series required")
    private_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(private_root, 0o700)
    target = private_root / f"{instrument_id}-policy-{policy_currency.lower()}.csv"
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=("date", "value"))
        writer.writeheader()
        writer.writerows(rows)
    os.chmod(target, 0o600)
    manifest = {
        "schema_version": "1.0",
        "artifact": "private_issuer_policy_currency_candidate",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "instrument_id": instrument_id,
        "sleeve": sleeve,
        "source_currency": source_currency,
        "policy_currency": policy_currency,
        "value_type": "total_return_index_candidate",
        "methodology_version": METHODOLOGY_VERSION,
        "translation_formula": (
            "rebase(issuer_level)"
            if source_currency == policy_currency
            else "rebase(issuer_level / USD_per_EUR)"
        ),
        "fx_alignment_rule": (
            None
            if source_currency == policy_currency
            else "issuer_valuation_calendar_date_join_to_fred_h10_dexuseu"
        ),
        "issuer_lineage_sha256": issuer_lineage_sha256,
        "fx_lineage_sha256": fx_lineage_sha256,
        "normalized_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "row_count": len(rows),
        "first_date": rows[0]["date"],
        "last_date": rows[-1]["date"],
        "contains_observations": False,
        "controls": {
            "private_observations": True,
            "canonical_database_mutation_performed": False,
            "methodology_accepted": False,
            "same_valuation_timestamp_verified": source_currency == policy_currency,
            "candidate_admitted": False,
            "capital_deployment_authorized": False,
        },
    }
    manifest_path = private_root / f"{instrument_id}-policy-lineage.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    os.chmod(manifest_path, 0o600)
    return manifest
