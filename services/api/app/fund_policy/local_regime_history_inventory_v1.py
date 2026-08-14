"""Classify existing macro histories without reading economic values."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping, Sequence


MINIMUM_PIT_MONTHS = 120
AS_OF_DATE = date(2026, 8, 8)

SERIES_CONTRACTS: dict[tuple[str, str], dict[str, Any]] = {
    ("fred_alfred", "A091RC1Q027SBEA"): {"geography": "US", "concept": "government_spending", "frequency": "quarterly", "lag_days": 120},
    ("fred_alfred", "BAA10Y"): {"geography": "US", "concept": "credit_spreads", "frequency": "daily", "lag_days": 10},
    ("fred_alfred", "BAMLH0A0HYM2"): {"geography": "US", "concept": "high_yield_spreads", "frequency": "daily", "lag_days": 10},
    ("fred_alfred", "CPIAUCSL"): {"geography": "US", "concept": "inflation", "frequency": "monthly", "lag_days": 62},
    ("fred_alfred", "DEXUSEU"): {"geography": "EUR_US", "concept": "fx", "frequency": "daily", "lag_days": 10},
    ("fred_alfred", "DGS10"): {"geography": "US", "concept": "nominal_yield", "frequency": "daily", "lag_days": 10},
    ("fred_alfred", "FEDFUNDS"): {"geography": "US", "concept": "policy_rate", "frequency": "monthly", "lag_days": 62},
    ("fred_alfred", "GDP"): {"geography": "US", "concept": "growth", "frequency": "quarterly", "lag_days": 120},
    ("fred_alfred", "GFDEBTN"): {"geography": "US", "concept": "government_debt", "frequency": "quarterly", "lag_days": 120},
    ("fred_alfred", "INDPRO"): {"geography": "US", "concept": "growth", "frequency": "monthly", "lag_days": 62},
    ("fred_alfred", "MTSDS133FMS"): {"geography": "US", "concept": "fiscal_balance", "frequency": "monthly", "lag_days": 62},
    ("fred_alfred", "MTSR133FMS"): {"geography": "US", "concept": "government_revenue", "frequency": "monthly", "lag_days": 62},
    ("fred_alfred", "STLFSI4"): {"geography": "US", "concept": "financial_stress", "frequency": "weekly", "lag_days": 14},
    ("fred_alfred", "T10Y2Y"): {"geography": "US", "concept": "yield_curve", "frequency": "daily", "lag_days": 10},
    ("fred_alfred", "T10YIE"): {"geography": "US", "concept": "breakeven_inflation", "frequency": "daily", "lag_days": 10},
    ("fred_alfred", "VIXCLS"): {"geography": "US", "concept": "equity_volatility", "frequency": "daily", "lag_days": 10},
    ("ecb_data_portal", "EST.B.EU000A2QQF08.CI"): {"geography": "EUR", "concept": "cash_rate", "frequency": "daily", "lag_days": 10},
    ("ecb_data_portal", "HICP.M.NL.N.000000.4D0.INX"): {"geography": "NL", "concept": "inflation", "frequency": "monthly", "lag_days": 62},
    ("ecb_data_portal", "ICP.M.NL.N.000000.4.ANR"): {"geography": "NL", "concept": "inflation", "frequency": "monthly", "lag_days": 62},
    ("ecb_data_portal", "ICP.M.NL.N.000000.4.INX"): {"geography": "NL", "concept": "inflation", "frequency": "monthly", "lag_days": 62},
    ("ecb_data_portal", "IRS.M.DE.L.L40.CI.0000.EUR.N.Z"): {"geography": "DE", "concept": "nominal_yield", "frequency": "monthly", "lag_days": 62},
    ("ecb_data_portal", "IRS.M.IT.L.L40.CI.0000.EUR.N.Z"): {"geography": "IT", "concept": "nominal_yield", "frequency": "monthly", "lag_days": 62},
    ("ecb_data_portal", "IRS.M.NL.L.L40.CI.0000.EUR.N.Z"): {"geography": "NL", "concept": "nominal_yield", "frequency": "monthly", "lag_days": 62},
}


class LocalRegimeHistoryInventoryError(ValueError):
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
        raise LocalRegimeHistoryInventoryError(f"{label} is invalid") from exc


def _as_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value))
        except ValueError as exc:
            raise LocalRegimeHistoryInventoryError("available timestamp is invalid") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _series_row(
    key: tuple[str, str], rows: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    contract = SERIES_CONTRACTS.get(key)
    if contract is None:
        raise LocalRegimeHistoryInventoryError(f"unmapped series {key[0]}:{key[1]}")
    observations: defaultdict[date, list[datetime]] = defaultdict(list)
    lineage_complete = True
    for row in rows:
        observed = _as_date(row.get("observation_date"), "observation date")
        available = _as_datetime(row.get("available_at"))
        observations[observed].append(available)
        source_hash = str(row.get("source_payload_hash") or "")
        lineage_complete &= bool(re.fullmatch(r"[0-9a-f]{64}", source_hash))
    ordered = sorted(observations)
    contemporaneous = []
    for observed in ordered:
        deadline = observed + timedelta(days=int(contract["lag_days"]))
        eligible = [available for available in observations[observed] if observed <= available.date() <= deadline]
        if eligible:
            contemporaneous.append((observed, min(eligible)))
    observation_months = {item.strftime("%Y-%m") for item in ordered}
    contemporaneous_months = {item[0].strftime("%Y-%m") for item in contemporaneous}
    if len(contemporaneous_months) >= MINIMUM_PIT_MONTHS:
        authority = "strict_point_in_time_candidate"
    elif contemporaneous_months:
        authority = "strict_point_in_time_insufficient_length"
    elif len(observation_months) >= MINIMUM_PIT_MONTHS:
        authority = "current_or_backfilled_history_descriptive_only"
    else:
        authority = "insufficient_history"
    return {
        "source_id": key[0],
        "series_id": key[1],
        **contract,
        "row_count": len(rows),
        "observation_count": len(ordered),
        "observation_month_count": len(observation_months),
        "observation_start": ordered[0].isoformat(),
        "observation_end": ordered[-1].isoformat(),
        "contemporaneous_observation_count": len(contemporaneous),
        "contemporaneous_month_count": len(contemporaneous_months),
        "contemporaneous_start": contemporaneous[0][0].isoformat() if contemporaneous else None,
        "contemporaneous_end": contemporaneous[-1][0].isoformat() if contemporaneous else None,
        "lineage_hashes_complete": lineage_complete,
        "vintage_authority": authority,
        "timing_calibration_eligible": authority == "strict_point_in_time_candidate" and lineage_complete,
        "descriptive_regime_context_eligible": len(observation_months) >= MINIMUM_PIT_MONTHS and lineage_complete,
        "economic_values_accessed": False,
    }


def build_inventory(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    grouped: defaultdict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        key = (str(row.get("source_id") or ""), str(row.get("series_id") or ""))
        grouped[key].append(row)
    if not grouped:
        raise LocalRegimeHistoryInventoryError("macro metadata is empty")
    series = [_series_row(key, grouped[key]) for key in sorted(grouped)]
    pit = [row for row in series if row["timing_calibration_eligible"]]
    eur = [row for row in series if row["geography"] in {"EUR", "EUR_US", "NL", "DE", "IT"}]
    eur_pit_concepts = sorted({row["concept"] for row in eur if row["timing_calibration_eligible"]})
    us_pit_concept_set = {row["concept"] for row in pit if row["geography"] == "US"}
    derived_concepts = []
    if {"nominal_yield", "breakeven_inflation"}.issubset(us_pit_concept_set):
        us_pit_concept_set.add("real_yield")
        derived_concepts.append(
            {
                "geography": "US",
                "concept": "real_yield",
                "formula": "DGS10_minus_T10YIE",
                "component_series": ["DGS10", "T10YIE"],
                "timing_calibration_eligible": True,
            }
        )
    us_pit_concepts = sorted(us_pit_concept_set)
    required_regime_concepts = {"growth", "inflation", "credit_spreads", "real_yield"}
    return {
        "schema_version": "1.0",
        "artifact": "stage4_local_regime_history_inventory_v1",
        "as_of_date": AS_OF_DATE.isoformat(),
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "existing_entitlement_metadata_reconciled_values_unread",
        "method": {
            "economic_values_accessed": False,
            "contemporaneous_rule": "earliest available_at must be on or after observation_date and within the series frequency lag ceiling",
            "minimum_point_in_time_months": MINIMUM_PIT_MONTHS,
            "observation_history_never_substitutes_for_vintage_history": True,
        },
        "series": series,
        "derived_concepts": derived_concepts,
        "summary": {
            "series_count": len(series),
            "strict_point_in_time_candidate_count": len(pit),
            "descriptive_context_candidate_count": sum(row["descriptive_regime_context_eligible"] for row in series),
            "US_point_in_time_concepts": us_pit_concepts,
            "EUR_relevant_point_in_time_concepts": eur_pit_concepts,
            "required_regime_concepts": sorted(required_regime_concepts),
            "US_required_regime_concepts_complete": required_regime_concepts.issubset(us_pit_concepts),
            "EUR_required_regime_concepts_complete": required_regime_concepts.issubset(eur_pit_concepts),
        },
        "use_disposition": {
            "current_regime_monitoring": "partial_existing_foundation",
            "US_historical_regime_timing_research": "partial_candidate_requires_method_and_outcome_gates",
            "EUR_historical_regime_timing_research": "blocked_missing_complete_growth_credit_and_real_yield_PIT_set",
            "long_run_regime_description": "permitted_only_as_current_or_reconstructed_context_by_series_authority",
            "cross_country_inference": "blocked_no_country_local_outcome_panel_or_cluster_design",
            "owner_sleeve_return_extension": "not_supplied_by_macro_metadata_inventory",
        },
        "residual_gaps": [
            "EUR_or_Netherlands_point_in_time_growth_history",
            "EUR_point_in_time_credit_spread_and_real_yield_history",
            "long_history_total_returns_for_all_six_sleeves_in_a_common_EUR_real_basis",
            "country_local_outcomes_and_frozen_country_and_global_episode_clusters",
            "owner_instrument_bridge_for_long_history_proxies",
            "license_compatibility_for_any_external_long_outcome_dataset",
        ],
        "authority": {
            "existing_metadata_reconciliation_complete": True,
            "economic_value_access_or_calibration_authorized": False,
            "regime_timing_rule_authorized": False,
            "candidate_ranking_or_selection_authorized": False,
            "allocation_or_deployment_authorized": False,
            "orders_or_trades_authorized": False,
        },
    }


def inventory_sha256(inventory: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_bytes(inventory)).hexdigest()
