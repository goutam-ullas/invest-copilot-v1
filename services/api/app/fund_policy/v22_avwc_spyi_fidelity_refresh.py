"""Validation for V22 AVWC/SPYI holdings-fidelity refresh."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-avwc-spyi-fidelity-refresh-result-v1-2026-08-19.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_avwc_spyi_fidelity_refresh"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "holdings_refresh_complete_fidelity_still_not_pilot_ready"

AUTHORITY = {
    "holdings_refresh": True,
    "source_binding": True,
    "structural_comparison": True,
    "partial_country_sector_attribution": True,
    "mandate_fidelity_review": True,
    "historical_return_analysis": False,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "risk_point_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "candidate_id",
    "registry_idea_id",
    "status",
    "authority",
    "source_role_boundary",
    "sources",
    "measurements",
    "aggregate_results",
    "next_actions",
}

REQUIRED_SOURCES = {
    "avwc_official_total_holdings",
    "avwc_official_product_page",
    "avwc_official_fact_sheet",
    "spyi_official_full_holdings",
}

SOURCE_KEYS = {
    "source_id",
    "role",
    "url",
    "content_type",
    "byte_count",
    "sha256",
    "private_path",
    "markers_verified",
}


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def _repo_relative(path: str) -> Path:
    candidate = Path(path)
    if candidate.is_absolute():
        raise ValueError(f"expected repo-relative path, got absolute path: {path}")
    if ".." in candidate.parts:
        raise ValueError(f"unsafe path contains '..': {path}")
    return REPO_ROOT / candidate


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validate_source(source: Any, errors: list[str]) -> None:
    if not isinstance(source, dict):
        errors.append("source must be a mapping")
        return
    missing = sorted(SOURCE_KEYS - set(source))
    extra = sorted(set(source) - SOURCE_KEYS)
    if missing:
        errors.append(f"source missing keys: {missing}")
    if extra:
        errors.append(f"source unexpected keys: {extra}")
    source_id = source.get("source_id")
    if source_id not in REQUIRED_SOURCES:
        errors.append("source_id outside required source set")
    for key in ("role", "url", "content_type", "private_path"):
        if not _is_nonempty_text(source.get(key)):
            errors.append(f"{source_id} source {key} required")
    if not str(source.get("url", "")).startswith("https://"):
        errors.append(f"{source_id} source url must be HTTPS")
    if not _is_finite_number(source.get("byte_count")) or source["byte_count"] <= 0:
        errors.append(f"{source_id} byte_count must be positive")
    if not isinstance(source.get("sha256"), str) or len(source["sha256"]) != 64:
        errors.append(f"{source_id} sha256 required")
    private_path = source.get("private_path")
    if isinstance(private_path, str) and private_path:
        actual_path = _repo_relative(private_path)
        if not actual_path.exists():
            errors.append(f"{source_id} private_path does not exist")
        elif isinstance(source.get("sha256"), str) and sha256_file(actual_path) != source["sha256"]:
            errors.append(f"{source_id} source sha256 mismatch")
    markers = source.get("markers_verified")
    if not isinstance(markers, list) or not markers or not all(
        _is_nonempty_text(marker) for marker in markers
    ):
        errors.append(f"{source_id} markers_verified must be nonempty text list")


def validate_fidelity_refresh(path: Path = DEFAULT_RECEIPT_PATH) -> list[str]:
    errors: list[str] = []
    data = _load_json(path)

    missing = sorted(TOP_LEVEL_KEYS - set(data))
    extra = sorted(set(data) - TOP_LEVEL_KEYS)
    if missing:
        errors.append(f"missing top-level keys: {missing}")
    if extra:
        errors.append(f"unexpected top-level keys: {extra}")
    if data.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION}")
    if data.get("artifact") != ARTIFACT:
        errors.append(f"artifact must be {ARTIFACT}")
    if data.get("owner_profile_id") != OWNER_PROFILE_ID:
        errors.append(f"owner_profile_id must be {OWNER_PROFILE_ID}")
    if data.get("status") != STATUS:
        errors.append(f"status must be {STATUS}")
    if data.get("authority") != AUTHORITY:
        errors.append("authority must exactly match AVWC/SPYI fidelity authority")
    if not _is_nonempty_text(data.get("source_role_boundary")):
        errors.append("source_role_boundary required")

    sources = data.get("sources")
    if not isinstance(sources, list) or len(sources) != len(REQUIRED_SOURCES):
        errors.append("sources must contain exactly four source records")
        sources = []
    source_ids = {source.get("source_id") for source in sources if isinstance(source, dict)}
    if source_ids != REQUIRED_SOURCES:
        errors.append("source set mismatch")
    for source in sources:
        _validate_source(source, errors)

    measurements = data.get("measurements")
    if not isinstance(measurements, dict):
        errors.append("measurements must be a mapping")
        measurements = {}
    holdings = measurements.get("holdings")
    if not isinstance(holdings, dict):
        errors.append("measurements.holdings required")
    else:
        if holdings.get("as_of_gap_days") != 0:
            errors.append("holdings as_of_gap_days must be zero for this refresh")
        for key in ("avwc_security_count", "spyi_security_count"):
            if not isinstance(holdings.get(key), int) or holdings[key] <= 0:
                errors.append(f"holdings {key} must be positive int")
    comparison = measurements.get("overlap_and_concentration")
    if not isinstance(comparison, dict):
        errors.append("measurements.overlap_and_concentration required")
    else:
        overlap = comparison.get("full_fund_active_share_bound_percent", {})
        if not _is_finite_number(overlap.get("lower")) or not _is_finite_number(overlap.get("upper")):
            errors.append("active-share bounds required")
    attribution = measurements.get("country_sector_attribution")
    if not isinstance(attribution, dict):
        errors.append("measurements.country_sector_attribution required")
    else:
        if attribution.get("status") != "PARTIAL_OVERLAP_INFERENCE_ONLY":
            errors.append("country_sector_attribution status mismatch")
        if not _is_finite_number(attribution.get("mapped_avwc_weight_percent")):
            errors.append("country_sector_attribution mapped weight required")
        if attribution.get("direct_avwc_country_sector_available") is not False:
            errors.append("direct AVWC country/sector availability must be false")
    mandate = measurements.get("valuation_profitability_fidelity")
    if not isinstance(mandate, dict):
        errors.append("measurements.valuation_profitability_fidelity required")
    elif mandate.get("status") != "MANDATE_LEVEL_SUPPORTED_SECURITY_LEVEL_UNMEASURED":
        errors.append("valuation_profitability_fidelity status mismatch")

    aggregate = data.get("aggregate_results")
    if not isinstance(aggregate, dict):
        errors.append("aggregate_results must be a mapping")
    else:
        if aggregate.get("pilot_readiness") != "NOT_READY_FOR_PILOT":
            errors.append("aggregate_results.pilot_readiness must be NOT_READY_FOR_PILOT")
        if aggregate.get("capital_authority_present") is not False:
            errors.append("aggregate_results.capital_authority_present must be false")
        blockers = aggregate.get("open_blockers")
        if not isinstance(blockers, list) or not blockers:
            errors.append("aggregate_results.open_blockers must be nonempty")

    next_actions = data.get("next_actions")
    if not isinstance(next_actions, list) or not next_actions:
        errors.append("next_actions must be nonempty")
    elif not all(_is_nonempty_text(action) for action in next_actions):
        errors.append("next_actions must contain nonempty text")

    return errors


def summarize_fidelity_refresh(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    data = _load_json(path)
    measurements = data.get("measurements") or {}
    aggregate = data.get("aggregate_results") or {}
    attribution = measurements.get("country_sector_attribution") or {}
    return {
        "pilot_readiness": aggregate.get("pilot_readiness"),
        "capital_authority_present": aggregate.get("capital_authority_present"),
        "mapped_avwc_weight_percent": attribution.get("mapped_avwc_weight_percent"),
        "attribution_status": attribution.get("status"),
        "open_blockers": aggregate.get("open_blockers"),
    }
