"""Reusable qualitative owner balance-sheet overlay for fund diversification research."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Mapping


SCHEMA_VERSION = 1
CATEGORIES = {"real_estate", "private_business", "pension", "debt", "future_liability"}
LIQUIDITY = {"daily", "monthly", "quarterly", "annual", "illiquid", "not_applicable"}
RATE_TYPES = {"fixed", "floating", "mixed", "none", "unknown"}
STATUSES = {"not_supplied", "confirmed_none", "confirmed_material_exposures"}
EXPOSURE_KEYS = {
    "exposure_id", "category", "country_code", "currency", "gross_value",
    "linked_debt", "debt_rate_type", "use", "net_income_annual", "liquidity", "notes",
}


def _number(value: Any, *, minimum: float = 0.0) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= minimum
    )


def validate_owner_balance_sheet(payload: Mapping[str, Any]) -> tuple[str, ...]:
    issues: list[str] = []
    expected = {
        "schema_version", "owner_profile_id", "as_of", "reporting_currency",
        "status", "exposures", "controls",
    }
    if set(payload) != expected:
        issues.append("top_level_schema_invalid")
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("schema_version_invalid")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,63}", str(payload.get("owner_profile_id") or "")):
        issues.append("owner_profile_id_invalid")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(payload.get("as_of") or "")):
        issues.append("as_of_invalid")
    if not re.fullmatch(r"[A-Z]{3}", str(payload.get("reporting_currency") or "")):
        issues.append("reporting_currency_invalid")
    status = payload.get("status")
    if status not in STATUSES:
        issues.append("status_invalid")
    exposures = payload.get("exposures")
    if not isinstance(exposures, list):
        issues.append("exposures_list_required")
        exposures = []
    if status in {"not_supplied", "confirmed_none"} and exposures:
        issues.append("empty_status_cannot_have_exposures")
    if status == "confirmed_material_exposures" and not exposures:
        issues.append("material_status_requires_exposures")
    identifiers = []
    for index, item in enumerate(exposures):
        label = f"exposure_{index}"
        if not isinstance(item, Mapping) or set(item) != EXPOSURE_KEYS:
            issues.append(f"{label}_schema_invalid")
            continue
        exposure_id = str(item.get("exposure_id") or "")
        identifiers.append(exposure_id)
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,63}", exposure_id):
            issues.append(f"{label}_id_invalid")
        if item.get("category") not in CATEGORIES:
            issues.append(f"{label}_category_invalid")
        if not re.fullmatch(r"[A-Z]{2}", str(item.get("country_code") or "")):
            issues.append(f"{label}_country_invalid")
        if not re.fullmatch(r"[A-Z]{3}", str(item.get("currency") or "")):
            issues.append(f"{label}_currency_invalid")
        for field in ("gross_value", "linked_debt"):
            if not _number(item.get(field)):
                issues.append(f"{label}_{field}_invalid")
        income = item.get("net_income_annual")
        if not isinstance(income, (int, float)) or isinstance(income, bool) or not math.isfinite(income):
            issues.append(f"{label}_net_income_invalid")
        if item.get("debt_rate_type") not in RATE_TYPES:
            issues.append(f"{label}_debt_rate_type_invalid")
        if item.get("liquidity") not in LIQUIDITY:
            issues.append(f"{label}_liquidity_invalid")
        if not isinstance(item.get("use"), str) or not isinstance(item.get("notes"), str):
            issues.append(f"{label}_text_invalid")
    if len(identifiers) != len(set(identifiers)):
        issues.append("exposure_ids_must_be_unique")
    controls = payload.get("controls")
    if controls != {
        "external_assets_are_not_fund_holdings": True,
        "precise_monthly_returns_fabricated": False,
        "allocation_authorized": False,
        "orders_authorized": False,
        "trades_authorized": False,
    }:
        issues.append("controls_invalid")
    return tuple(issues)


def load_owner_balance_sheet(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_owner_balance_sheet(payload)
    if issues:
        raise ValueError(f"invalid owner balance sheet: {issues}")
    return payload


def qualitative_exposure_map(payload: Mapping[str, Any]) -> dict[str, Any]:
    issues = validate_owner_balance_sheet(payload)
    if issues:
        raise ValueError(f"invalid owner balance sheet: {issues}")
    rows = []
    for item in payload["exposures"]:
        category = item["category"]
        drivers = {
            "real_estate": ["growth", "inflation", "interest_rates", "currency", "leverage"],
            "private_business": ["growth", "profit_margins", "liquidity", "country", "currency"],
            "pension": ["duration", "inflation", "sponsor_or_provider", "currency"],
            "debt": ["interest_rates", "refinancing", "currency", "leverage"],
            "future_liability": ["inflation", "duration", "currency", "liquidity"],
        }[category]
        rows.append({
            "exposure_id": item["exposure_id"],
            "category": category,
            "economic_drivers": drivers,
            "linked_debt_ratio": (
                item["linked_debt"] / item["gross_value"] if item["gross_value"] else None
            ),
            "fund_interpretation": "qualitative_diversification_context_only",
        })
    return {
        "owner_profile_id": payload["owner_profile_id"],
        "as_of": payload["as_of"],
        "status": payload["status"],
        "exposure_count": len(rows),
        "exposures": rows,
        "boundary": "external assets are not fund holdings and create no trade",
    }
