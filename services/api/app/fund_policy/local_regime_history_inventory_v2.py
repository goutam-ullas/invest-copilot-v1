"""Inventory local regime-history metadata without claiming unproved PIT authority."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping, Sequence

from app.fund_policy.local_regime_history_inventory_v1 import SERIES_CONTRACTS


MINIMUM_CONSECUTIVE_MONTHS = 120
AS_OF_CUTOFF = datetime(2026, 8, 9, tzinfo=timezone.utc)
FISCAL_PIT_DENIAL_SERIES = {"MTSDS133FMS", "MTSR133FMS"}


class LocalRegimeHistoryInventoryV2Error(ValueError):
    pass


def canonical_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, allow_nan=False, ensure_ascii=True, indent=2, sort_keys=True)
        + "\n"
    ).encode("ascii")


def _as_date(value: Any, label: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise LocalRegimeHistoryInventoryV2Error(f"{label} is invalid") from exc


def _as_datetime(value: Any, label: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as exc:
            raise LocalRegimeHistoryInventoryV2Error(f"{label} is invalid") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _month_index(value: str) -> int:
    year, month = value.split("-")
    return int(year) * 12 + int(month) - 1


def _longest_consecutive_month_run(months: set[str]) -> int:
    if not months:
        return 0
    indexes = sorted({_month_index(month) for month in months})
    longest = current = 1
    for previous, value in zip(indexes, indexes[1:]):
        current = current + 1 if value == previous + 1 else 1
        longest = max(longest, current)
    return longest


def _normalise_metadata_row(row: Mapping[str, Any]) -> dict[str, Any]:
    available_at = _as_datetime(row.get("available_at"), "available_at")
    retrieved_at = _as_datetime(row.get("retrieved_at"), "retrieved_at")
    if available_at >= AS_OF_CUTOFF or retrieved_at >= AS_OF_CUTOFF:
        raise LocalRegimeHistoryInventoryV2Error("metadata row exceeds the as-of cutoff")
    source_payload_hash = str(row.get("source_payload_hash") or "")
    source_registry_hash = str(row.get("source_registry_hash") or "")
    return {
        "source_id": str(row.get("source_id") or ""),
        "series_id": str(row.get("series_id") or ""),
        "observation_date": _as_date(row.get("observation_date"), "observation_date").isoformat(),
        "available_at": available_at.isoformat(),
        "retrieved_at": retrieved_at.isoformat(),
        "release_id": None if row.get("release_id") is None else str(row.get("release_id")),
        "revision_id": None if row.get("revision_id") is None else str(row.get("revision_id")),
        "source_registry_hash": source_registry_hash,
        "source_payload_hash": source_payload_hash,
    }


def _authority_disposition(source_id: str, series_id: str) -> str:
    if source_id == "fred_alfred" and series_id in FISCAL_PIT_DENIAL_SERIES:
        return "explicit_historical_pit_denial"
    return "unverified_release_semantics_or_raw_archive"


def _series_row(
    key: tuple[str, str], rows: Sequence[Mapping[str, Any]]
) -> tuple[dict[str, Any], set[date]]:
    contract = SERIES_CONTRACTS.get(key)
    if contract is None:
        raise LocalRegimeHistoryInventoryV2Error(f"unmapped series {key[0]}:{key[1]}")

    observations: defaultdict[date, list[datetime]] = defaultdict(list)
    payload_hash_format_complete = True
    registry_hash_format_complete = True
    release_ids_present = True
    revision_ids_present = True
    registry_hashes: set[str] = set()
    for row in rows:
        observed = _as_date(row["observation_date"], "observation_date")
        available = _as_datetime(row["available_at"], "available_at")
        observations[observed].append(available)
        payload_hash = str(row.get("source_payload_hash") or "")
        registry_hash = str(row.get("source_registry_hash") or "")
        payload_hash_format_complete &= bool(re.fullmatch(r"[0-9a-f]{64}", payload_hash))
        registry_hash_format_complete &= bool(re.fullmatch(r"[0-9a-f]{64}", registry_hash))
        release_ids_present &= row.get("release_id") is not None
        revision_ids_present &= row.get("revision_id") is not None
        if registry_hash:
            registry_hashes.add(registry_hash)

    ordered = sorted(observations)
    timestamp_window_dates: set[date] = set()
    for observed in ordered:
        deadline = observed + timedelta(days=int(contract["lag_days"]))
        if any(observed <= available.date() <= deadline for available in observations[observed]):
            timestamp_window_dates.add(observed)

    observation_months = {item.strftime("%Y-%m") for item in ordered}
    timestamp_window_months = {item.strftime("%Y-%m") for item in timestamp_window_dates}
    observation_run = _longest_consecutive_month_run(observation_months)
    timestamp_run = _longest_consecutive_month_run(timestamp_window_months)
    metadata_candidate = timestamp_run >= MINIMUM_CONSECUTIVE_MONTHS
    authority = _authority_disposition(*key)
    descriptive = observation_run >= MINIMUM_CONSECUTIVE_MONTHS and payload_hash_format_complete
    return (
        {
            "source_id": key[0],
            "series_id": key[1],
            **contract,
            "row_count": len(rows),
            "observation_count": len(ordered),
            "observation_month_count": len(observation_months),
            "observation_start": ordered[0].isoformat(),
            "observation_end": ordered[-1].isoformat(),
            "longest_consecutive_observation_months": observation_run,
            "timestamp_window_observation_count": len(timestamp_window_dates),
            "timestamp_window_month_count": len(timestamp_window_months),
            "timestamp_window_start": min(timestamp_window_dates).isoformat() if timestamp_window_dates else None,
            "timestamp_window_end": max(timestamp_window_dates).isoformat() if timestamp_window_dates else None,
            "longest_consecutive_timestamp_window_months": timestamp_run,
            "payload_hash_format_complete": payload_hash_format_complete,
            "registry_hash_format_complete": registry_hash_format_complete,
            "source_registry_hashes": sorted(registry_hashes),
            "release_ids_complete": release_ids_present,
            "revision_ids_complete": revision_ids_present,
            "metadata_timestamp_window_candidate": metadata_candidate,
            "source_authority_disposition": authority,
            "verified_historical_pit_candidate": False,
            "timing_calibration_eligible": False,
            "descriptive_regime_context_eligible": descriptive,
            "economic_values_accessed": False,
        },
        timestamp_window_dates,
    )


def build_inventory(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    normalised = [_normalise_metadata_row(row) for row in rows]
    if not normalised:
        raise LocalRegimeHistoryInventoryV2Error("macro metadata is empty")
    normalised.sort(
        key=lambda row: (
            row["source_id"], row["series_id"], row["observation_date"],
            row["available_at"], row["retrieved_at"], row["release_id"] or "",
            row["revision_id"] or "", row["source_registry_hash"], row["source_payload_hash"],
        )
    )
    grouped: defaultdict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for row in normalised:
        grouped[(row["source_id"], row["series_id"])].append(row)

    series: list[dict[str, Any]] = []
    timestamp_dates: dict[tuple[str, str], set[date]] = {}
    for key in sorted(grouped):
        series_row, eligible_dates = _series_row(key, grouped[key])
        series.append(series_row)
        timestamp_dates[key] = eligible_dates

    nominal_key = ("fred_alfred", "DGS10")
    breakeven_key = ("fred_alfred", "T10YIE")
    joint_dates = timestamp_dates.get(nominal_key, set()) & timestamp_dates.get(breakeven_key, set())
    joint_months = {item.strftime("%Y-%m") for item in joint_dates}
    joint_run = _longest_consecutive_month_run(joint_months)
    derived = {
        "geography": "US",
        "concept": "real_yield",
        "formula": "DGS10_minus_T10YIE",
        "component_series": ["DGS10", "T10YIE"],
        "joint_timestamp_window_observation_count": len(joint_dates),
        "joint_timestamp_window_month_count": len(joint_months),
        "longest_consecutive_joint_timestamp_window_months": joint_run,
        "metadata_feasibility": joint_run >= MINIMUM_CONSECUTIVE_MONTHS,
        "verified_historical_pit_candidate": False,
        "timing_calibration_eligible": False,
    }

    registry_groups: defaultdict[str, int] = defaultdict(int)
    for row in normalised:
        registry_groups[row["source_registry_hash"]] += 1
    metadata_candidates = [row for row in series if row["metadata_timestamp_window_candidate"]]
    us_metadata_concepts = {row["concept"] for row in metadata_candidates if row["geography"] == "US"}
    if derived["metadata_feasibility"]:
        us_metadata_concepts.add("real_yield")
    eur_metadata_concepts = {
        row["concept"] for row in metadata_candidates
        if row["geography"] in {"EUR", "EUR_US", "NL", "DE", "IT"}
    }
    required = {"growth", "inflation", "credit_spreads", "real_yield"}
    metadata_digest = hashlib.sha256(canonical_bytes(normalised)).hexdigest()

    return {
        "schema_version": "2.0",
        "artifact": "stage4_local_regime_history_inventory_v2",
        "as_of_cutoff_exclusive": AS_OF_CUTOFF.isoformat(),
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "value_blind_metadata_coverage_only_no_verified_historical_pit_authority",
        "snapshot": {
            "metadata_row_count": len(normalised),
            "metadata_rows_sha256": metadata_digest,
            "digest_fields": list(normalised[0]),
            "source_registry_groups": [
                {"source_registry_hash": key, "row_count": registry_groups[key]}
                for key in sorted(registry_groups)
            ],
        },
        "method": {
            "economic_values_accessed": False,
            "timestamp_window_rule": "available_at is on or after observation_date and within the frequency lag ceiling",
            "minimum_consecutive_months": MINIMUM_CONSECUTIVE_MONTHS,
            "timestamp_window_is_not_proof_of_historical_public_knowability": True,
            "timing_authority_requires_separate_reviewed_release_semantics_and_raw_archive_evidence": True,
        },
        "series": series,
        "derived_concepts": [derived],
        "summary": {
            "series_count": len(series),
            "metadata_timestamp_window_candidate_count": len(metadata_candidates),
            "verified_historical_pit_candidate_count": 0,
            "descriptive_context_candidate_count": sum(row["descriptive_regime_context_eligible"] for row in series),
            "US_metadata_concepts": sorted(us_metadata_concepts),
            "EUR_relevant_metadata_concepts": sorted(eur_metadata_concepts),
            "verified_historical_PIT_concepts": [],
            "required_regime_concepts": sorted(required),
            "US_metadata_required_concepts_complete": required.issubset(us_metadata_concepts),
            "EUR_metadata_required_concepts_complete": required.issubset(eur_metadata_concepts),
            "US_verified_PIT_required_concepts_complete": False,
            "EUR_verified_PIT_required_concepts_complete": False,
        },
        "source_authority_evidence": {
            "fiscal_denial": {
                "artifact": "docs/fund/stage3-fiscal-alfred-vintage-foundation-status-2026-08-06.json",
                "disposition": "raw_provider_payloads_retained_false_and_historical_pit_authority_false",
            },
            "non_fiscal_series": "unverified_release_semantics_or_raw_archive",
        },
        "use_disposition": {
            "value_blind_coverage_planning": "permitted",
            "descriptive_regime_context": "permitted_by_series_flag",
            "historical_regime_timing_calibration": "blocked_no_series_has_verified_historical_PIT_authority",
            "EUR_historical_regime_timing_research": "blocked_incomplete_metadata_concepts_and_no_verified_PIT_authority",
            "cross_country_inference": "blocked_no_country_local_outcome_panel_or_cluster_design",
            "owner_sleeve_return_extension": "not_supplied_by_macro_metadata_inventory",
        },
        "authority": {
            "economic_value_access_or_calibration_authorized": False,
            "regime_timing_rule_authorized": False,
            "candidate_ranking_or_selection_authorized": False,
            "allocation_or_deployment_authorized": False,
            "orders_or_trades_authorized": False,
        },
    }


def inventory_sha256(inventory: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_bytes(inventory)).hexdigest()
