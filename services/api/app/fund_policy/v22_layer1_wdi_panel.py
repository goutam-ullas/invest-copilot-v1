"""V22 Layer 1 World Bank WDI panel receipt validation.

The WDI panel is current-vintage macro research input for mechanism priors.
It is not point-in-time evidence and cannot admit candidates or capital.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy import v22_layer1_data_bed as data_bed


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_SPEC_PATH = (
    REPO_ROOT / "services/api/config/fund_research/v22_layer1_wdi_indicator_spec_v1.json"
)
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT / "docs/fund/v22-layer1-wdi-panel-public-receipt-2026-08-19.json"
)

SCHEMA_VERSION = "1.0"
SPEC_ARTIFACT = "v22_layer1_wdi_indicator_spec"
RECEIPT_ARTIFACT = "v22_layer1_wdi_panel_public_receipt"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
SOURCE_ID = "world_bank_wdi"
SOURCE_REFERENCE = "https://api.worldbank.org/v2/"
VINTAGE_CLASS = "current_vintage_history_only_not_point_in_time"
RECEIPT_STATUS = "completed_current_vintage_research_panel"
START_YEAR = 1960
END_YEAR = 2025

AUTHORITY = {
    "source_census": True,
    "network_acquisition": True,
    "research_data_materialization": True,
    "mechanism_prior_input": True,
    "forecast_skill_claim": False,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "risk_point_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

SPEC_TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "source_id",
    "provider",
    "source_api_base",
    "source_api_documentation",
    "years",
    "country_filter",
    "data_vintage_classification",
    "authority",
    "prohibited_use",
    "indicators",
}

INDICATOR_SPEC_KEYS = {"indicator_id", "data_family", "expected_name", "role"}
RECEIPT_TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "status",
    "source_id",
    "source_reference",
    "indicator_spec_reference",
    "indicator_spec_sha256",
    "data_vintage_classification",
    "years_requested",
    "country_filter",
    "data_families",
    "retrieval",
    "raw_sources",
    "normalized_panel",
    "indicator_summaries",
    "quality_controls",
    "authority",
}

RAW_SOURCE_KEYS = {
    "source_part",
    "requested_url",
    "final_url",
    "http_status",
    "retrieved_at",
    "content_type",
    "bytes",
    "sha256",
    "path",
}

PANEL_KEYS = {
    "path",
    "bytes",
    "sha256",
    "row_count",
    "non_null_value_count",
    "country_count",
    "indicator_count",
    "year_count",
    "minimum_year",
    "maximum_year",
}

SUMMARY_KEYS = {
    "indicator_id",
    "indicator_name",
    "data_family",
    "api_lastupdated",
    "api_total",
    "rows",
    "non_null_values",
    "countries_with_any_value",
    "first_year_with_value",
    "last_year_with_value",
}

QUALITY_CONTROL_KEYS = {
    "country_codes_are_iso3",
    "aggregates_excluded",
    "full_country_year_indicator_grid_materialized",
    "missing_values_visible",
    "provider_lastupdated_recorded",
    "source_hashes_recorded",
    "current_vintage_not_point_in_time",
    "no_candidate_backtest_or_allocation_computed",
}

CAPITAL_AUTHORITY_KEYS = {
    "forecast_skill_claim",
    "candidate_admission",
    "learning_pilot_authorization",
    "production_admission",
    "risk_point_selection",
    "allocation",
    "deployment",
    "orders",
    "trades",
}

ID_RE = re.compile(r"^[A-Z0-9][A-Z0-9.]*[A-Z0-9]$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ISO3_RE = re.compile(r"^[A-Z]{3}$")


def canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(
        payload,
        allow_nan=False,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("ascii")


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _append_schema_issues(
    issues: list[str],
    *,
    label: str,
    actual: set[str],
    required: set[str],
) -> None:
    missing = sorted(required - actual)
    extra = sorted(actual - required)
    if missing:
        issues.append(f"{label}_missing_keys:{','.join(missing)}")
    if extra:
        issues.append(f"{label}_unexpected_keys:{','.join(extra)}")


def _safe_relative_path(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


def _valid_url(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("https://")


def _valid_sha256(value: Any) -> bool:
    return isinstance(value, str) and bool(SHA256_RE.fullmatch(value))


def _valid_positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _load_json(path: Path) -> Mapping[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError("json_payload_object_required")
    return payload


def validate_wdi_indicator_spec(payload: Mapping[str, Any]) -> tuple[str, ...]:
    """Return structural and authority issues for the WDI indicator spec."""
    issues: list[str] = []
    if not isinstance(payload, Mapping):
        return ("indicator_spec_object_required",)

    _append_schema_issues(
        issues, label="indicator_spec", actual=set(payload), required=SPEC_TOP_LEVEL_KEYS
    )
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("indicator_spec_schema_version_differs")
    if payload.get("artifact") != SPEC_ARTIFACT:
        issues.append("indicator_spec_artifact_differs")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("indicator_spec_owner_profile_differs")
    if payload.get("source_id") != SOURCE_ID:
        issues.append("indicator_spec_source_id_differs")
    if payload.get("source_api_base") != SOURCE_REFERENCE:
        issues.append("indicator_spec_source_reference_differs")
    if not _valid_url(payload.get("source_api_documentation")):
        issues.append("indicator_spec_source_documentation_url_invalid")
    if payload.get("data_vintage_classification") != VINTAGE_CLASS:
        issues.append("indicator_spec_vintage_classification_differs")
    if payload.get("authority") != AUTHORITY:
        issues.append("indicator_spec_authority_widened_or_changed")

    years = payload.get("years")
    if years != {"start": START_YEAR, "end": END_YEAR}:
        issues.append("indicator_spec_years_differs")

    prohibited = payload.get("prohibited_use")
    if not isinstance(prohibited, list) or not prohibited:
        issues.append("indicator_spec_prohibited_use_nonempty_list_required")
    elif "allocation" not in prohibited or "forecast skill" not in prohibited:
        issues.append("indicator_spec_prohibited_use_missing_core_limits")

    indicators = payload.get("indicators")
    if not isinstance(indicators, list) or not indicators:
        issues.append("indicator_spec_indicators_nonempty_list_required")
        return tuple(issues)

    family_ids = {
        family["family_id"]
        for family in data_bed.load_layer1_data_bed_manifest()["data_families"]
    }
    indicator_ids: set[str] = set()
    for index, indicator in enumerate(indicators):
        prefix = f"indicator_spec_{index}"
        if not isinstance(indicator, Mapping):
            issues.append(f"{prefix}_object_required")
            continue
        _append_schema_issues(
            issues,
            label=prefix,
            actual=set(indicator),
            required=INDICATOR_SPEC_KEYS,
        )
        indicator_id = indicator.get("indicator_id")
        if not isinstance(indicator_id, str) or not ID_RE.fullmatch(indicator_id):
            issues.append(f"{prefix}_indicator_id_invalid")
        elif indicator_id in indicator_ids:
            issues.append(f"duplicate_indicator_id:{indicator_id}")
        else:
            indicator_ids.add(indicator_id)
        if indicator.get("data_family") not in family_ids:
            issues.append(f"{prefix}_unknown_data_family")
        for field in ("expected_name", "role"):
            if not isinstance(indicator.get(field), str) or not indicator[field].strip():
                issues.append(f"{prefix}_{field}_required")

    return tuple(issues)


def load_wdi_indicator_spec(path: Path = DEFAULT_SPEC_PATH) -> Mapping[str, Any]:
    payload = _load_json(path)
    issues = validate_wdi_indicator_spec(payload)
    if issues:
        raise ValueError("; ".join(issues))
    return payload


def validate_wdi_panel_receipt(
    payload: Mapping[str, Any],
    *,
    require_local_files: bool = False,
) -> tuple[str, ...]:
    """Return structural and authority issues for the WDI public receipt."""
    issues: list[str] = []
    if not isinstance(payload, Mapping):
        return ("wdi_receipt_object_required",)

    _append_schema_issues(
        issues, label="wdi_receipt", actual=set(payload), required=RECEIPT_TOP_LEVEL_KEYS
    )
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("wdi_receipt_schema_version_differs")
    if payload.get("artifact") != RECEIPT_ARTIFACT:
        issues.append("wdi_receipt_artifact_differs")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("wdi_receipt_owner_profile_differs")
    if payload.get("status") != RECEIPT_STATUS:
        issues.append("wdi_receipt_status_differs")
    if payload.get("source_id") != SOURCE_ID:
        issues.append("wdi_receipt_source_id_differs")
    if payload.get("source_reference") != SOURCE_REFERENCE:
        issues.append("wdi_receipt_source_reference_differs")
    if payload.get("data_vintage_classification") != VINTAGE_CLASS:
        issues.append("wdi_receipt_vintage_classification_differs")
    if payload.get("authority") != AUTHORITY:
        issues.append("wdi_receipt_authority_widened_or_changed")

    if not _safe_relative_path(payload.get("indicator_spec_reference")):
        issues.append("wdi_receipt_indicator_spec_reference_invalid")
    elif file_sha256(REPO_ROOT / str(payload["indicator_spec_reference"])) != payload.get(
        "indicator_spec_sha256"
    ):
        issues.append("wdi_receipt_indicator_spec_hash_differs")
    if not _valid_sha256(payload.get("indicator_spec_sha256")):
        issues.append("wdi_receipt_indicator_spec_sha256_invalid")

    years = payload.get("years_requested")
    if years != {"start": START_YEAR, "end": END_YEAR}:
        issues.append("wdi_receipt_years_differs")

    country_filter = payload.get("country_filter")
    if not isinstance(country_filter, Mapping):
        issues.append("wdi_receipt_country_filter_object_required")
    else:
        if country_filter.get("rule") != "world_bank_country_metadata_region_not_aggregates":
            issues.append("wdi_receipt_country_filter_rule_differs")
        if not _valid_positive_int(country_filter.get("country_count")):
            issues.append("wdi_receipt_country_count_invalid")
        excluded = country_filter.get("aggregate_country_codes_excluded")
        if not isinstance(excluded, list) or len(excluded) < 20:
            issues.append("wdi_receipt_aggregate_exclusions_incomplete")
        elif any(not isinstance(code, str) or not ISO3_RE.fullmatch(code) for code in excluded):
            issues.append("wdi_receipt_aggregate_exclusion_code_invalid")

    spec: Mapping[str, Any] | None = None
    try:
        spec = load_wdi_indicator_spec()
    except Exception as exc:
        issues.append(f"wdi_receipt_indicator_spec_invalid:{type(exc).__name__}")

    expected_ids: set[str] = set()
    expected_families: set[str] = set()
    if spec is not None:
        expected_ids = {str(item["indicator_id"]) for item in spec["indicators"]}
        expected_families = {str(item["data_family"]) for item in spec["indicators"]}

    data_families = payload.get("data_families")
    if sorted(data_families or []) != sorted(expected_families):
        issues.append("wdi_receipt_data_families_differ_from_spec")

    retrieval = payload.get("retrieval")
    if not isinstance(retrieval, Mapping):
        issues.append("wdi_receipt_retrieval_object_required")
    else:
        for field in ("started_at", "completed_at", "user_agent", "api_documentation"):
            if not isinstance(retrieval.get(field), str) or not retrieval[field].strip():
                issues.append(f"wdi_receipt_retrieval_{field}_required")
        if not _valid_url(retrieval.get("api_documentation")):
            issues.append("wdi_receipt_retrieval_api_documentation_invalid")

    raw_sources = payload.get("raw_sources")
    if not isinstance(raw_sources, list) or not raw_sources:
        issues.append("wdi_receipt_raw_sources_nonempty_list_required")
    else:
        source_parts: set[str] = set()
        for index, source in enumerate(raw_sources):
            prefix = f"raw_source_{index}"
            if not isinstance(source, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues, label=prefix, actual=set(source), required=RAW_SOURCE_KEYS
            )
            part = source.get("source_part")
            if not isinstance(part, str) or not part:
                issues.append(f"{prefix}_source_part_required")
            elif part in source_parts:
                issues.append(f"duplicate_raw_source_part:{part}")
            else:
                source_parts.add(part)
            if not _valid_url(source.get("requested_url")) or not _valid_url(
                source.get("final_url")
            ):
                issues.append(f"{prefix}_url_invalid")
            if source.get("http_status") != 200:
                issues.append(f"{prefix}_http_status_not_200")
            if not _valid_positive_int(source.get("bytes")):
                issues.append(f"{prefix}_bytes_invalid")
            if not _valid_sha256(source.get("sha256")):
                issues.append(f"{prefix}_sha256_invalid")
            if not _safe_relative_path(source.get("path")):
                issues.append(f"{prefix}_path_invalid")
            elif require_local_files:
                path = REPO_ROOT / str(source["path"])
                if not path.is_file():
                    issues.append(f"{prefix}_local_file_missing")
                elif path.stat().st_size != source.get("bytes") or file_sha256(path) != source.get("sha256"):
                    issues.append(f"{prefix}_local_file_binding_differs")

    panel = payload.get("normalized_panel")
    if not isinstance(panel, Mapping):
        issues.append("wdi_receipt_normalized_panel_object_required")
    else:
        _append_schema_issues(
            issues, label="normalized_panel", actual=set(panel), required=PANEL_KEYS
        )
        if not _safe_relative_path(panel.get("path")):
            issues.append("normalized_panel_path_invalid")
        elif require_local_files:
            path = REPO_ROOT / str(panel["path"])
            if not path.is_file():
                issues.append("normalized_panel_local_file_missing")
            elif path.stat().st_size != panel.get("bytes") or file_sha256(path) != panel.get("sha256"):
                issues.append("normalized_panel_local_file_binding_differs")
        for field in (
            "bytes",
            "row_count",
            "non_null_value_count",
            "country_count",
            "indicator_count",
            "year_count",
        ):
            if not _valid_positive_int(panel.get(field)):
                issues.append(f"normalized_panel_{field}_invalid")
        if not _valid_sha256(panel.get("sha256")):
            issues.append("normalized_panel_sha256_invalid")
        if panel.get("minimum_year") != START_YEAR or panel.get("maximum_year") != END_YEAR:
            issues.append("normalized_panel_year_range_differs")
        if (
            isinstance(country_filter, Mapping)
            and isinstance(panel.get("country_count"), int)
            and panel.get("country_count") != country_filter.get("country_count")
        ):
            issues.append("normalized_panel_country_count_differs")
        if expected_ids and panel.get("indicator_count") != len(expected_ids):
            issues.append("normalized_panel_indicator_count_differs")
        if panel.get("year_count") != END_YEAR - START_YEAR + 1:
            issues.append("normalized_panel_year_count_differs")
        if (
            isinstance(panel.get("country_count"), int)
            and isinstance(panel.get("indicator_count"), int)
            and isinstance(panel.get("year_count"), int)
            and panel.get("row_count")
            != panel["country_count"] * panel["indicator_count"] * panel["year_count"]
        ):
            issues.append("normalized_panel_full_grid_count_differs")

    summaries = payload.get("indicator_summaries")
    if not isinstance(summaries, list) or not summaries:
        issues.append("wdi_receipt_indicator_summaries_nonempty_list_required")
    else:
        summary_ids: set[str] = set()
        summary_family_by_id: dict[str, str] = {}
        expected_family_by_id = {
            str(item["indicator_id"]): str(item["data_family"])
            for item in (spec or {}).get("indicators", [])
            if isinstance(item, Mapping)
        }
        for index, summary in enumerate(summaries):
            prefix = f"indicator_summary_{index}"
            if not isinstance(summary, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues, label=prefix, actual=set(summary), required=SUMMARY_KEYS
            )
            indicator_id = summary.get("indicator_id")
            if not isinstance(indicator_id, str) or indicator_id not in expected_ids:
                issues.append(f"{prefix}_indicator_id_unknown")
            elif indicator_id in summary_ids:
                issues.append(f"duplicate_indicator_summary:{indicator_id}")
            else:
                summary_ids.add(indicator_id)
            family = summary.get("data_family")
            summary_family_by_id[str(indicator_id)] = str(family)
            if expected_family_by_id.get(str(indicator_id)) != family:
                issues.append(f"{prefix}_data_family_differs_from_spec")
            for field in ("indicator_name", "api_lastupdated"):
                if not isinstance(summary.get(field), str) or not summary[field].strip():
                    issues.append(f"{prefix}_{field}_required")
            for field in ("api_total", "rows", "non_null_values", "countries_with_any_value"):
                if not isinstance(summary.get(field), int) or isinstance(summary.get(field), bool):
                    issues.append(f"{prefix}_{field}_invalid")
            for field in ("first_year_with_value", "last_year_with_value"):
                value = summary.get(field)
                if value is not None and not isinstance(value, int):
                    issues.append(f"{prefix}_{field}_invalid")
        if expected_ids and summary_ids != expected_ids:
            missing = ",".join(sorted(expected_ids - summary_ids))
            extra = ",".join(sorted(summary_ids - expected_ids))
            issues.append(f"wdi_receipt_indicator_summary_set_differs:{missing}:{extra}")

    controls = payload.get("quality_controls")
    if not isinstance(controls, Mapping):
        issues.append("wdi_receipt_quality_controls_object_required")
    else:
        _append_schema_issues(
            issues,
            label="quality_controls",
            actual=set(controls),
            required=QUALITY_CONTROL_KEYS,
        )
        for key in QUALITY_CONTROL_KEYS:
            if controls.get(key) is not True:
                issues.append(f"quality_control_{key}_must_be_true")

    for key in CAPITAL_AUTHORITY_KEYS:
        if isinstance(payload.get("authority"), Mapping) and payload["authority"].get(key) is not False:
            issues.append(f"wdi_receipt_{key}_must_be_false")

    return tuple(issues)


def load_wdi_panel_receipt(
    path: Path = DEFAULT_RECEIPT_PATH,
    *,
    require_local_files: bool = False,
) -> Mapping[str, Any]:
    payload = _load_json(path)
    issues = validate_wdi_panel_receipt(
        payload, require_local_files=require_local_files
    )
    if issues:
        raise ValueError("; ".join(issues))
    return payload


def summarize_wdi_panel_receipt(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    issues = validate_wdi_panel_receipt(payload)
    summaries = payload.get("indicator_summaries") if isinstance(payload, Mapping) else []
    if not isinstance(summaries, list):
        summaries = []
    panel = payload.get("normalized_panel") if isinstance(payload, Mapping) else {}
    if not isinstance(panel, Mapping):
        panel = {}

    family_counts = Counter(
        summary.get("data_family")
        for summary in summaries
        if isinstance(summary, Mapping) and isinstance(summary.get("data_family"), str)
    )
    return {
        "valid": not issues,
        "status": payload.get("status"),
        "source_id": payload.get("source_id"),
        "data_vintage_classification": payload.get("data_vintage_classification"),
        "indicator_count": panel.get("indicator_count", 0),
        "country_count": panel.get("country_count", 0),
        "year_count": panel.get("year_count", 0),
        "row_count": panel.get("row_count", 0),
        "non_null_value_count": panel.get("non_null_value_count", 0),
        "data_family_counts": dict(family_counts),
        "capital_authority_present": any(
            payload.get("authority", {}).get(key) is True
            for key in CAPITAL_AUTHORITY_KEYS
            if isinstance(payload.get("authority"), Mapping)
        ),
        "issues": issues,
    }


__all__ = [
    "AUTHORITY",
    "DEFAULT_RECEIPT_PATH",
    "DEFAULT_SPEC_PATH",
    "END_YEAR",
    "OWNER_PROFILE_ID",
    "RECEIPT_STATUS",
    "SOURCE_ID",
    "START_YEAR",
    "VINTAGE_CLASS",
    "canonical_json_bytes",
    "file_sha256",
    "load_wdi_indicator_spec",
    "load_wdi_panel_receipt",
    "summarize_wdi_panel_receipt",
    "validate_wdi_indicator_spec",
    "validate_wdi_panel_receipt",
]
