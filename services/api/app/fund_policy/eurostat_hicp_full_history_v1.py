"""Pure parsing and admission helpers for Eurostat NL HICP full history."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from typing import Any, Mapping

import requests


FPD_URL = (
    "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
    "prc_hicp_fpd?lang=en&freq=M&unit=I15&coicop18=TOTAL&release=FIN&geo=NL"
)
CURRENT_URL = (
    "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
    "prc_hicp_midx?lang=en&freq=M&unit=I15&coicop=CP00&geo=NL"
)
FPD_EXPECTED = {
    "ids": ["freq", "unit", "coicop18", "release", "geo", "time"],
    "categories": {
        "freq": "M", "unit": "I15", "coicop18": "TOTAL",
        "release": "FIN", "geo": "NL",
    },
}
CURRENT_EXPECTED = {
    "ids": ["freq", "unit", "coicop", "geo", "time"],
    "categories": {"freq": "M", "unit": "I15", "coicop": "CP00", "geo": "NL"},
}


def fetch_payload(url: str, *, timeout: int = 30) -> bytes:
    response = requests.get(url, timeout=timeout)
    response.raise_for_status()
    if not response.content or len(response.content) > 5_000_000:
        raise ValueError("Eurostat response is empty or oversized")
    return response.content


def parse_monthly_singleton_cube(
    raw: bytes, *, expected_ids: list[str], expected_categories: Mapping[str, str]
) -> tuple[list[tuple[str, float]], dict[str, Any]]:
    payload = json.loads(raw)
    if payload.get("class") != "dataset" or payload.get("source") != "ESTAT":
        raise ValueError("Eurostat dataset identity mismatch")
    if payload.get("id") != expected_ids:
        raise ValueError("Eurostat dimension identity mismatch")
    size = payload.get("size")
    dimensions = payload.get("dimension") or {}
    if not isinstance(size, list) or len(size) != len(expected_ids):
        raise ValueError("Eurostat cube size metadata is invalid")
    for offset, (dimension, category) in enumerate(expected_categories.items()):
        indexes = ((dimensions.get(dimension) or {}).get("category") or {}).get("index") or {}
        if size[offset] != 1 or indexes != {category: 0}:
            raise ValueError(f"Eurostat singleton category mismatch: {dimension}")
    time_index = ((dimensions.get("time") or {}).get("category") or {}).get("index") or {}
    if size[-1] != len(time_index) or set(time_index.values()) != set(range(size[-1])):
        raise ValueError("Eurostat time dimension is not contiguous")
    values = payload.get("value") or {}
    rows = []
    for month, position in sorted(time_index.items(), key=lambda item: item[1]):
        value = values.get(str(position))
        if value is None or not math.isfinite(float(value)) or float(value) <= 0:
            raise ValueError(f"Eurostat missing or invalid monthly value: {month}")
        rows.append((month, float(value)))
    if len(rows) < 300:
        raise ValueError("Eurostat full-history response is unexpectedly short")
    for (left, _), (right, _) in zip(rows, rows[1:]):
        left_year, left_month = map(int, left.split("-"))
        expected_year = left_year + (left_month == 12)
        expected_month = 1 if left_month == 12 else left_month + 1
        if right != f"{expected_year:04d}-{expected_month:02d}":
            raise ValueError(f"Eurostat monthly sequence is not contiguous after {left}")
    metadata = {
        "label": payload.get("label"),
        "updated": payload.get("updated"),
        "raw_sha256": hashlib.sha256(raw).hexdigest(),
        "row_count": len(rows),
        "first_month": rows[0][0],
        "last_month": rows[-1][0],
    }
    return rows, metadata


def conservative_available_at(month: str) -> str:
    """Use month+2 start as a disclosed no-leakage availability bound."""
    year, number = map(int, month.split("-"))
    number += 2
    year += (number - 1) // 12
    number = (number - 1) % 12 + 1
    return datetime(year, number, 1, tzinfo=timezone.utc).isoformat()


def normalize_full_history(
    fpd_raw: bytes, current_raw: bytes, *, retrieved_at: str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    fpd_rows, fpd_meta = parse_monthly_singleton_cube(
        fpd_raw,
        expected_ids=FPD_EXPECTED["ids"],
        expected_categories=FPD_EXPECTED["categories"],
    )
    current_rows, current_meta = parse_monthly_singleton_cube(
        current_raw,
        expected_ids=CURRENT_EXPECTED["ids"],
        expected_categories=CURRENT_EXPECTED["categories"],
    )
    current = dict(current_rows)
    normalized = []
    for month, first_value in fpd_rows:
        normalized.append({
            "observation_month": month,
            "first_release_level": first_value,
            "first_release_available_at": conservative_available_at(month),
            "first_release_availability_semantics": "conservative_month_plus_2_start_not_exact_release_time",
            "revised_level": current.get(month, first_value),
            "revised_value_semantics": (
                "current_prc_hicp_midx_snapshot" if month in current
                else "fpd_latest_value_fallback_after_current_series_end"
            ),
            "revised_snapshot_at": retrieved_at,
        })
    common = sorted(set(dict(fpd_rows)) & set(current))
    differences = [dict(fpd_rows)[month] - current[month] for month in common]
    summary = {
        "fpd": fpd_meta,
        "current": current_meta,
        "common_months": len(common),
        "common_nonzero_revision_months": sum(abs(value) > 1e-12 for value in differences),
        "common_max_absolute_level_revision": max((abs(value) for value in differences), default=0.0),
        "fallback_months_after_current_series_end": sum(month not in current for month, _ in fpd_rows),
        "availability_rule": "observation month plus two months at 00:00 UTC",
    }
    return normalized, summary


def content_sanity(rows: list[Mapping[str, Any]], *, n: int = 3) -> dict[str, Any]:
    first = [dict(row) for row in rows[:n]]
    last = [dict(row) for row in rows[-n:]]
    first_values = [float(row["first_release_level"]) for row in rows]
    revised_values = [float(row["revised_level"]) for row in rows]
    monthly_changes = [right / left - 1 for left, right in zip(first_values, first_values[1:])]
    return {
        "first_observations": first,
        "last_observations": last,
        "row_count": len(rows),
        "missingness": 0,
        "first_release_minimum": min(first_values),
        "first_release_maximum": max(first_values),
        "revised_minimum": min(revised_values),
        "revised_maximum": max(revised_values),
        "monthly_change_minimum": min(monthly_changes),
        "monthly_change_maximum": max(monthly_changes),
        "monthly_change_sign_distribution": {
            "negative": sum(value < 0 for value in monthly_changes),
            "zero": sum(value == 0 for value in monthly_changes),
            "positive": sum(value > 0 for value in monthly_changes),
        },
        "units_interpretation": "HICP index level, 2015=100; monthly inflation is adjacent-level percentage change",
    }


__all__ = (
    "CURRENT_URL", "FPD_URL", "conservative_available_at", "content_sanity",
    "fetch_payload", "normalize_full_history", "parse_monthly_singleton_cube",
)
