"""Deterministically export the accepted Netherlands HICP measurement panel."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import defaultdict
from datetime import date, datetime
from typing import Any, Mapping, Sequence


PROFILE_ID = "pilot_project_owner_personal_fund_measurement"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
GEOGRAPHY_CODE = "NL"
SERIES_ID = "prc_hicp_midx:NL:CP00"
FIRST_MONTH = "2015-11"
LAST_MONTH = "2026-07"
EXPECTED_MONTHS = 129
RELEASE_TYPES = ("first_release", "revised")


class HICPPanelExportError(ValueError):
    pass


def canonical_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, allow_nan=False, ensure_ascii=True, indent=2, sort_keys=True)
        + "\n"
    ).encode("ascii")


def _month_number(month: str) -> int:
    try:
        parsed = date.fromisoformat(month + "-01")
    except ValueError as exc:
        raise HICPPanelExportError("inflation month is invalid") from exc
    return parsed.year * 12 + parsed.month


def _row_value(row: Mapping[str, Any], key: str) -> str:
    value = row.get(key)
    if value is None or not str(value).strip():
        raise HICPPanelExportError(f"inflation {key} is missing")
    return str(value)


def build_panel(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    if len(rows) != EXPECTED_MONTHS * len(RELEASE_TYPES):
        raise HICPPanelExportError("inflation row count differs")
    grouped: defaultdict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in rows:
        release_type = _row_value(row, "release_type")
        month = _row_value(row, "observation_month")
        if not re.fullmatch(r"\d{4}-\d{2}", month):
            raise HICPPanelExportError("inflation month is invalid")
        if release_type not in RELEASE_TYPES or release_type in grouped[month]:
            raise HICPPanelExportError("inflation release identity differs")
        value = row.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or float(value) <= 0:
            raise HICPPanelExportError("inflation value is invalid")
        content_hash = _row_value(row, "content_hash")
        if not re.fullmatch(r"[0-9a-f]{64}", content_hash):
            raise HICPPanelExportError("inflation lineage hash is invalid")
        published_at = _row_value(row, "published_at")
        try:
            published = datetime.fromisoformat(published_at)
        except ValueError as exc:
            raise HICPPanelExportError("inflation publication timestamp is invalid") from exc
        if published.tzinfo is None or published.date() < date.fromisoformat(month + "-01"):
            raise HICPPanelExportError("inflation publication chronology is invalid")
        grouped[month][release_type] = {
            "value": float(value),
            "published_at": published_at,
            "source_vintage": _row_value(row, "source_vintage"),
            "content_hash": content_hash,
        }
    months = sorted(grouped, key=_month_number)
    if (
        len(months) != EXPECTED_MONTHS
        or months[0] != FIRST_MONTH
        or months[-1] != LAST_MONTH
        or any(_month_number(right) != _month_number(left) + 1 for left, right in zip(months, months[1:]))
        or any(set(grouped[month]) != set(RELEASE_TYPES) for month in months)
    ):
        raise HICPPanelExportError("inflation month coverage differs")
    for month in months:
        first_published = datetime.fromisoformat(grouped[month]["first_release"]["published_at"])
        revised_published = datetime.fromisoformat(grouped[month]["revised"]["published_at"])
        if revised_published < first_published:
            raise HICPPanelExportError("inflation release chronology is invalid")
    observations = [
        {
            "observation_month": month,
            "first_release": grouped[month]["first_release"],
            "revised": grouped[month]["revised"],
        }
        for month in months
    ]
    return {
        "schema_version": "1.0",
        "artifact": "stage4_netherlands_hicp_panel_export_v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": OWNER_PROFILE_ID,
        "measurement_profile_id": PROFILE_ID,
        "geography_code": GEOGRAPHY_CODE,
        "series_id": SERIES_ID,
        "release_types": list(RELEASE_TYPES),
        "observation_count_per_release": EXPECTED_MONTHS,
        "first_month": FIRST_MONTH,
        "last_month": LAST_MONTH,
        "observations": observations,
        "authority": {
            "real_return_research_input": True,
            "candidate_selection_authorized": False,
            "allocation_or_deployment_authorized": False,
            "orders_or_trades_authorized": False,
        },
    }


def panel_sha256(panel: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_bytes(panel)).hexdigest()
