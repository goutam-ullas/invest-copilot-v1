"""Build the Netherlands HICP first-release/revised measurement panel."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import datetime
from typing import Any, Mapping, Sequence

from sqlalchemy import bindparam, text

from .account_independent_foundation import _contemporaneously_available


NL_HICP_SERIES = (
    "ICP.M.NL.N.000000.4.INX",
    "HICP.M.NL.N.000000.4D0.INX",
)


def _hash(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"), default=str
    ).encode()).hexdigest()


def build_nl_hicp_vintages(
    conn, *, measurement_profile_id: str, research_profile_id: str,
    required_start_month: str = "1996-01",
    series_ids: Sequence[str] = NL_HICP_SERIES,
) -> dict[str, Any]:
    rows = conn.execute(text("""
        SELECT series_id, observation_date AS observed_at, available_at,
               value, source_payload_hash
        FROM fund_macro_source_vintages
        WHERE research_profile_id=:research_profile_id
          AND source_id='ecb_data_portal' AND series_id IN :series_ids
        ORDER BY series_id, observation_date, available_at
    """).bindparams(bindparam("series_ids", expanding=True)), {
        "research_profile_id": research_profile_id,
        "series_ids": list(series_ids),
    }).mappings().all()
    grouped: defaultdict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[(str(row["series_id"]), str(row["observed_at"])[:7])].append(row)

    output_rows: list[dict[str, Any]] = []
    series_summary: dict[str, Any] = {}
    all_initial_months: set[str] = set()
    all_revised_months: set[str] = set()
    for series_id in series_ids:
        months = sorted(month for candidate, month in grouped if candidate == series_id)
        all_revised_months.update(months)
        initial_months: list[str] = []
        for month in months:
            versions = grouped[(series_id, month)]
            eligible = [row for row in versions if _contemporaneously_available(row)]
            if eligible:
                initial = eligible[0]
                initial_months.append(month)
                all_initial_months.add(month)
                output_rows.append(_panel_row(
                    measurement_profile_id, series_id, month, "initial_release", initial
                ))
            revised = versions[-1]
            output_rows.append(_panel_row(
                measurement_profile_id, series_id, month, "revised_latest", revised
            ))
        series_summary[series_id] = {
            "revised_month_count": len(months),
            "initial_release_month_count": len(initial_months),
            "first_revised_month": months[0] if months else None,
            "last_revised_month": months[-1] if months else None,
            "first_initial_release_month": initial_months[0] if initial_months else None,
            "last_initial_release_month": initial_months[-1] if initial_months else None,
        }

    statement = text("""
        INSERT INTO fund_inflation_vintages (
          measurement_profile_id, geography_code, series_id, observation_month,
          value, release_type, published_at, source_vintage, content_hash
        ) VALUES (
          :measurement_profile_id, 'NL', :series_id, :observation_month,
          :value, :release_type, :published_at, :source_vintage, :content_hash
        )
        ON CONFLICT (
          measurement_profile_id, geography_code, series_id,
          observation_month, release_type
        ) DO UPDATE SET
          value=excluded.value, published_at=excluded.published_at,
          source_vintage=excluded.source_vintage, content_hash=excluded.content_hash
    """)
    if output_rows:
        conn.execute(statement, output_rows)

    latest_month = max(all_revised_months) if all_revised_months else None
    required_months = set(_month_range(required_start_month, latest_month))
    missing_initial_months = sorted(required_months - all_initial_months)
    result = {
        "measurement_profile_id": measurement_profile_id,
        "research_profile_id": research_profile_id,
        "geography_code": "NL",
        "required_start_month": required_start_month,
        "series": series_summary,
        "stored_rows": len(output_rows),
        "first_release_history_complete": bool(required_months) and not missing_initial_months,
        "missing_initial_release_month_count": len(missing_initial_months),
        "first_missing_initial_release_months": missing_initial_months[:24],
        "methodology_transition_requires_validation": True,
        "acceptance_complete": False,
        "blockers": [
            "first_release_history_does_not_reach_required_1996_start",
            "legacy_to_2026_hicp_methodology_transition_not_validated",
        ],
    }
    result["content_hash"] = _hash(result)
    return result


def _panel_row(
    profile_id: str, series_id: str, month: str,
    release_type: str, row: Mapping[str, Any],
) -> dict[str, Any]:
    payload = {
        "series_id": series_id, "observation_month": month,
        "release_type": release_type, "published_at": str(row["available_at"]),
        "value": float(row["value"]),
        "source_payload_hash": str(row["source_payload_hash"]),
    }
    return {
        "measurement_profile_id": profile_id,
        "series_id": series_id,
        "observation_month": month,
        "value": float(row["value"]),
        "release_type": release_type,
        "published_at": row["available_at"],
        "source_vintage": f"ecb_valid_from:{row['available_at']}",
        "content_hash": _hash(payload),
    }


def _month_range(first: str | None, last: str | None) -> list[str]:
    if not first or not last:
        return []
    current = datetime.strptime(first, "%Y-%m")
    end = datetime.strptime(last, "%Y-%m")
    months = []
    while current <= end:
        months.append(current.strftime("%Y-%m"))
        current = current.replace(
            year=current.year + (1 if current.month == 12 else 0),
            month=1 if current.month == 12 else current.month + 1,
        )
    return months
