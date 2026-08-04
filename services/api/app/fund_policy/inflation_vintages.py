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
TARGET_SERIES_ID = "prc_hicp_midx:NL:CP00"
LEGACY_SERIES_ID = NL_HICP_SERIES[0]
CURRENT_SERIES_ID = NL_HICP_SERIES[1]
METHODOLOGY_TRANSITION_MONTH = "2026-01"


def _hash(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"), default=str
    ).encode()).hexdigest()


def build_nl_hicp_vintages(
    conn, *, measurement_profile_id: str, research_profile_id: str,
    required_start_month: str = "2015-11",
    series_ids: Sequence[str] = NL_HICP_SERIES,
    target_series_id: str = TARGET_SERIES_ID,
    first_release_overrides: Sequence[Mapping[str, Any]] = (),
    persist: bool = True,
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

    transition_legacy = grouped.get((LEGACY_SERIES_ID, "2025-12"), [])
    transition_current = grouped.get((CURRENT_SERIES_ID, "2025-12"), [])
    transition_first_link_factor = None
    transition_revised_link_factor = None
    transition_first_available_at = None
    transition_revised_available_at = None
    transition_first_source_hashes: tuple[str, ...] = ()
    transition_revised_source_hashes: tuple[str, ...] = ()
    if transition_legacy and transition_current:
        legacy_first = next(
            (row for row in transition_legacy if _contemporaneously_available(row)), None
        )
        current_first = next(
            (row for row in transition_current if _contemporaneously_available(row)), None
        )
        if legacy_first and current_first:
            transition_first_link_factor = (
                float(legacy_first["value"]) / float(current_first["value"])
            )
            transition_first_available_at = max(
                str(legacy_first["available_at"]), str(current_first["available_at"])
            )
            transition_first_source_hashes = tuple(sorted({
                str(legacy_first["source_payload_hash"]),
                str(current_first["source_payload_hash"]),
            }))
        transition_revised_link_factor = (
            float(transition_legacy[-1]["value"]) / float(transition_current[-1]["value"])
        )
        transition_revised_available_at = max(
            str(transition_legacy[-1]["available_at"]),
            str(transition_current[-1]["available_at"]),
        )
        transition_revised_source_hashes = tuple(sorted({
            str(transition_legacy[-1]["source_payload_hash"]),
            str(transition_current[-1]["source_payload_hash"]),
        }))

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
                if month >= required_start_month and _is_governed_source_month(series_id, month):
                    output_rows.append(_panel_row(
                        measurement_profile_id, target_series_id, series_id,
                        month, "first_release", initial,
                        value_multiplier=(
                            transition_first_link_factor if series_id == CURRENT_SERIES_ID else 1.0
                        ),
                        link_available_at=(
                            transition_first_available_at if series_id == CURRENT_SERIES_ID else None
                        ),
                        link_source_hashes=(
                            transition_first_source_hashes if series_id == CURRENT_SERIES_ID else ()
                        ),
                    ))
            revised = versions[-1]
            if month >= required_start_month and _is_governed_source_month(series_id, month):
                output_rows.append(_panel_row(
                    measurement_profile_id, target_series_id, series_id,
                    month, "revised", revised,
                    value_multiplier=(
                        transition_revised_link_factor if series_id == CURRENT_SERIES_ID else 1.0
                    ),
                    link_available_at=(
                        transition_revised_available_at if series_id == CURRENT_SERIES_ID else None
                    ),
                    link_source_hashes=(
                        transition_revised_source_hashes if series_id == CURRENT_SERIES_ID else ()
                    ),
                ))
        series_summary[series_id] = {
            "revised_month_count": len(months),
            "initial_release_month_count": len(initial_months),
            "first_revised_month": months[0] if months else None,
            "last_revised_month": months[-1] if months else None,
            "first_initial_release_month": initial_months[0] if initial_months else None,
            "last_initial_release_month": initial_months[-1] if initial_months else None,
        }

    existing_first_release_months = {
        row["observation_month"] for row in output_rows if row["release_type"] == "first_release"
    }
    recovered_months = []
    revised_source_conflicts = []
    for override in first_release_overrides:
        month = str(override.get("observation_month") or "")
        if month in existing_first_release_months or month < required_start_month:
            continue
        if (
            month >= METHODOLOGY_TRANSITION_MONTH
            or override.get("source_vintage") != "eurostat:prc_hicp_fpd:FIN:I15:NL:TOTAL"
            or not str(override.get("source_payload_hash") or "")
            or not str(override.get("available_at") or "")
        ):
            raise ValueError("invalid Eurostat first-release override")
        output_rows.append(_eurostat_override_panel_row(
            measurement_profile_id, target_series_id, override
        ))
        prior_revised = next((
            row for row in output_rows
            if row["observation_month"] == month and row["release_type"] == "revised"
        ), None)
        revised_value = float(override.get("revised_value"))
        if prior_revised and abs(float(prior_revised["value"]) - revised_value) > 1e-12:
            revised_source_conflicts.append({
                "observation_month": month,
                "ecb_value": float(prior_revised["value"]),
                "governed_eurostat_value": revised_value,
                "disposition": "eurostat_current_snapshot_authoritative_per_measurement_contract",
            })
        output_rows = [
            row for row in output_rows
            if not (row["observation_month"] == month and row["release_type"] == "revised")
        ]
        output_rows.append(_eurostat_revised_override_panel_row(
            measurement_profile_id, target_series_id, override
        ))
        existing_first_release_months.add(month)
        recovered_months.append(month)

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
    if output_rows and persist:
        conn.execute(statement, output_rows)

    governed_initial_months = {
        row["observation_month"] for row in output_rows
        if row["release_type"] == "first_release"
    }
    governed_revised_months = {
        row["observation_month"] for row in output_rows
        if row["release_type"] == "revised"
    }
    latest_month = max(governed_revised_months) if governed_revised_months else None
    required_months = set(_month_range(required_start_month, latest_month))
    missing_initial_months = sorted(required_months - governed_initial_months)
    missing_revised_months = sorted(required_months - governed_revised_months)
    transition_validated = (
        (LEGACY_SERIES_ID, "2025-12") in grouped
        and (CURRENT_SERIES_ID, "2025-12") in grouped
        and (CURRENT_SERIES_ID, METHODOLOGY_TRANSITION_MONTH) in grouped
        and transition_first_link_factor is not None
        and transition_first_link_factor > 0
        and transition_revised_link_factor is not None
        and transition_revised_link_factor > 0
    )
    acceptance_complete = bool(required_months) and not (
        missing_initial_months or missing_revised_months
    ) and transition_validated
    blockers = []
    if missing_initial_months:
        blockers.append("first_release_history_has_remaining_gaps")
    if missing_revised_months:
        blockers.append("revised_history_has_gaps")
    if not transition_validated:
        blockers.append("legacy_to_2026_hicp_methodology_transition_not_validated")
    result = {
        "measurement_profile_id": measurement_profile_id,
        "research_profile_id": research_profile_id,
        "geography_code": "NL",
        "target_series_id": target_series_id,
        "required_start_month": required_start_month,
        "governed_transition": {
            "legacy_series_id": LEGACY_SERIES_ID,
            "legacy_last_month": "2025-12",
            "current_series_id": CURRENT_SERIES_ID,
            "current_first_month": METHODOLOGY_TRANSITION_MONTH,
            "structural_continuity_validated": transition_validated,
            "chain_link_month": "2025-12",
            "first_release_chain_link_factor": transition_first_link_factor,
            "first_release_chain_link_available_at": transition_first_available_at,
            "revised_chain_link_factor": transition_revised_link_factor,
            "revised_chain_link_available_at": transition_revised_available_at,
        },
        "series": series_summary,
        "stored_rows": len(output_rows),
        "persistence_performed": persist,
        "first_release_history_complete": bool(required_months) and not missing_initial_months,
        "missing_initial_release_month_count": len(missing_initial_months),
        "first_missing_initial_release_months": missing_initial_months[:24],
        "eurostat_first_published_recovered_months": sorted(recovered_months),
        "revised_source_conflicts_dispositioned": revised_source_conflicts,
        "missing_revised_month_count": len(missing_revised_months),
        "first_missing_revised_months": missing_revised_months[:24],
        "methodology_transition_requires_validation": not transition_validated,
        "acceptance_complete": acceptance_complete,
        "blockers": blockers,
    }
    result["content_hash"] = _hash(result)
    return result


def _eurostat_override_panel_row(
    profile_id: str, target_series_id: str, row: Mapping[str, Any]
) -> dict[str, Any]:
    payload = {
        "series_id": target_series_id,
        "source_series_id": "prc_hicp_fpd",
        "observation_month": row["observation_month"],
        "release_type": "first_release",
        "published_at": row["available_at"],
        "value": float(row["value"]),
        "source_payload_hash": row["source_payload_hash"],
        "source_vintage": row["source_vintage"],
    }
    return {
        "measurement_profile_id": profile_id,
        "series_id": target_series_id,
        "observation_month": row["observation_month"],
        "value": float(row["value"]),
        "release_type": "first_release",
        "published_at": row["available_at"],
        "source_vintage": row["source_vintage"] + ":payload:" + row["source_payload_hash"],
        "content_hash": _hash(payload),
    }


def _eurostat_revised_override_panel_row(
    profile_id: str, target_series_id: str, row: Mapping[str, Any]
) -> dict[str, Any]:
    required = (
        "revised_value", "revised_available_at", "revised_source_payload_hash",
        "revised_source_vintage",
    )
    if any(not str(row.get(key) or "") for key in required):
        raise ValueError("Eurostat revised snapshot evidence is incomplete")
    payload = {
        "series_id": target_series_id,
        "source_series_id": "prc_hicp_midx",
        "observation_month": row["observation_month"],
        "release_type": "revised",
        "published_at": row["revised_available_at"],
        "value": float(row["revised_value"]),
        "source_payload_hash": row["revised_source_payload_hash"],
        "source_vintage": row["revised_source_vintage"],
    }
    return {
        "measurement_profile_id": profile_id,
        "series_id": target_series_id,
        "observation_month": row["observation_month"],
        "value": float(row["revised_value"]),
        "release_type": "revised",
        "published_at": row["revised_available_at"],
        "source_vintage": row["revised_source_vintage"] + ":payload:" + row["revised_source_payload_hash"],
        "content_hash": _hash(payload),
    }
def _panel_row(
    profile_id: str, target_series_id: str, source_series_id: str, month: str,
    release_type: str, row: Mapping[str, Any],
    *, value_multiplier: float | None,
    link_available_at: str | None,
    link_source_hashes: Sequence[str],
) -> dict[str, Any]:
    if value_multiplier is None or value_multiplier <= 0:
        raise ValueError("positive HICP transition multiplier required")
    linked_value = float(row["value"]) * value_multiplier
    published_at = max(str(row["available_at"]), str(link_available_at or row["available_at"]))
    payload = {
        "series_id": target_series_id, "source_series_id": source_series_id,
        "observation_month": month,
        "release_type": release_type, "published_at": published_at,
        "value": linked_value,
        "source_payload_hash": str(row["source_payload_hash"]),
        "chain_link_factor": value_multiplier,
        "chain_link_available_at": link_available_at,
        "chain_link_source_hashes": list(link_source_hashes),
    }
    return {
        "measurement_profile_id": profile_id,
        "series_id": target_series_id,
        "observation_month": month,
        "value": linked_value,
        "release_type": release_type,
        "published_at": published_at,
        "source_vintage": (
            f"ecb:{source_series_id}:valid_from:{row['available_at']}:"
            f"link_factor:{value_multiplier}:link_available:{link_available_at or 'not_applicable'}:"
            f"link_hashes:{','.join(link_source_hashes) or 'not_applicable'}"
        ),
        "content_hash": _hash(payload),
    }


def _is_governed_source_month(series_id: str, month: str) -> bool:
    if month < METHODOLOGY_TRANSITION_MONTH:
        return series_id == LEGACY_SERIES_ID
    return series_id == CURRENT_SERIES_ID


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
