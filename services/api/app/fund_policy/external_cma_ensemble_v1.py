"""Validation and summaries for the V14 external CMA reference set."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
import hashlib
import math
from typing import Any, Mapping, Sequence


REQUIRED_FIELDS = {
    "provider", "as_of_date", "horizon_years_min", "horizon_years_max",
    "source_asset", "target_sleeve", "mapping_grade", "mapping_notes",
    "hedge_convention", "return_value", "return_type", "currency",
    "inflation_convention", "provider_fee_basis", "fund_overlay",
    "tax_convention", "source_locator", "source_id", "source_sha256",
    "direct_or_derived",
}


def validate_source_content(content: bytes, expected_sha256: str) -> str:
    if not content.startswith(b"%PDF"):
        raise ValueError("official CMA source is not a PDF")
    actual = hashlib.sha256(content).hexdigest()
    if actual != expected_sha256:
        raise ValueError(f"official CMA source hash changed: {actual}")
    return actual


def validate_observations(observations: Sequence[Mapping[str, Any]]) -> None:
    if not observations:
        raise ValueError("at least one CMA observation is required")
    seen = set()
    for row in observations:
        missing = REQUIRED_FIELDS - set(row)
        if missing:
            raise ValueError(f"CMA observation is missing fields: {sorted(missing)}")
        key = (row["provider"], row["source_asset"])
        if key in seen:
            raise ValueError(f"duplicate provider-source-asset observation: {key}")
        seen.add(key)
        date.fromisoformat(str(row["as_of_date"]))
        low, high = int(row["horizon_years_min"]), int(row["horizon_years_max"])
        if low <= 0 or high < low:
            raise ValueError("CMA horizon is invalid")
        value = float(row["return_value"])
        if not math.isfinite(value) or value <= -1 or value >= 1:
            raise ValueError("CMA return is invalid")
        if row["direct_or_derived"] != "DIRECT_SOURCE_CELL":
            raise ValueError("derived CMA value is not admitted")
        if row["return_type"] != "annualized_geometric_total_return":
            raise ValueError("CMA return convention is not comparable")
        if row["currency"] != "EUR" or row["inflation_convention"] != "nominal":
            raise ValueError("CMA currency or inflation convention differs")
        if row["mapping_grade"] not in {"CONCEPTUAL_SLEEVE_REFERENCE", "CLOSE_ASSET_CLASS_PROXY"}:
            raise ValueError("mapping grade is invalid")
        if not row["source_locator"] or not row["mapping_notes"] or not row["hedge_convention"]:
            raise ValueError("source or mapping semantics are incomplete")
        if len(str(row["source_sha256"])) != 64:
            raise ValueError("source hash is invalid")


def summarize_reference_set(observations: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    validate_observations(observations)
    grouped: defaultdict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in observations:
        grouped[str(row["target_sleeve"])].append(row)
    output = {}
    for sleeve, rows in sorted(grouped.items()):
        values = sorted(float(row["return_value"]) for row in rows)
        targets = sorted({(str(row["as_of_date"]), int(row["horizon_years_min"]), int(row["horizon_years_max"])) for row in rows})
        output[sleeve] = {
            "reference_count": len(rows),
            "providers": sorted(str(row["provider"]) for row in rows),
            "minimum": round(values[0], 12), "maximum": round(values[-1], 12),
            "target_count": len(targets),
            "claim_label": "MIXED_HORIZON_REFERENCE_SPAN_NOT_ENSEMBLE" if len(targets) > 1 else "SINGLE_TARGET_EXTERNAL_REFERENCE",
        }
    return output


__all__ = ("summarize_reference_set", "validate_observations", "validate_source_content")
