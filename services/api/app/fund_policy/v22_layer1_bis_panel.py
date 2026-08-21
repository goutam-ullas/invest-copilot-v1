"""V22 Layer 1 BIS selected-series panel receipt validation."""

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
    REPO_ROOT / "services/api/config/fund_research/v22_layer1_bis_selected_series_spec_v1.json"
)
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT / "docs/fund/v22-layer1-bis-selected-panel-public-receipt-2026-08-19.json"
)

SCHEMA_VERSION = "1.0"
SPEC_ARTIFACT = "v22_layer1_bis_selected_series_spec"
RECEIPT_ARTIFACT = "v22_layer1_bis_selected_panel_public_receipt"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
SOURCE_ID = "bis_data_portal"
SOURCE_REFERENCE = "https://stats.bis.org/api/v1/"
API_DOCUMENTATION = "https://stats.bis.org/api-doc/v2/"
VINTAGE_CLASS = "current_vintage_history_only_not_point_in_time"
RECEIPT_STATUS = "completed_current_vintage_research_panel"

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
    "data_vintage_classification",
    "reference_area_filter",
    "authority",
    "prohibited_use",
    "selected_series",
}

SERIES_SPEC_KEYS = {
    "selected_series_id",
    "dataflow_id",
    "frequency",
    "key",
    "reference_area_dimension",
    "start_period",
    "end_period",
    "data_family",
    "series_label",
    "unit",
}

RECEIPT_TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "status",
    "source_id",
    "source_reference",
    "api_documentation",
    "selected_series_spec_reference",
    "selected_series_spec_sha256",
    "data_vintage_classification",
    "reference_area_filter",
    "data_families",
    "retrieval",
    "raw_sources",
    "normalized_panel",
    "selected_series_summaries",
    "quality_controls",
    "authority",
}

RAW_SOURCE_KEYS = {
    "source_part",
    "requested_url",
    "final_url",
    "http_status",
    "content_type",
    "retrieved_at",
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
    "selected_series_count",
    "distinct_reference_area_count",
    "frequency_counts",
}

SUMMARY_KEYS = {
    "selected_series_id",
    "dataflow_id",
    "frequency",
    "data_family",
    "series_label",
    "unit",
    "series_count_in_response",
    "reference_area_count",
    "excluded_reference_area_count",
    "period_count",
    "rows",
    "non_null_values",
    "first_period_with_value",
    "last_period_with_value",
}

QUALITY_CONTROL_KEYS = {
    "sdmx_dataflows_recorded",
    "reference_area_codes_preserved",
    "aggregate_groups_excluded_where_identified",
    "full_reference_area_period_grid_materialized_per_selected_series",
    "missing_values_visible",
    "source_hashes_recorded",
    "current_vintage_not_point_in_time",
    "mixed_frequencies_not_force_converted",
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

SOURCE_DATAFLOW_IDS = {
    "WS_TC",
    "WS_CREDIT_GAP",
    "WS_DSR",
    "WS_SPP",
    "WS_EER",
}

ID_RE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")
DATAFLOW_RE = re.compile(r"^WS_[A-Z0-9_]+$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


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


def _valid_nonnegative_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _valid_positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _load_json(path: Path) -> Mapping[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError("json_payload_object_required")
    return payload


def validate_bis_selected_series_spec(payload: Mapping[str, Any]) -> tuple[str, ...]:
    """Return structural and authority issues for the BIS selected-series spec."""
    issues: list[str] = []
    if not isinstance(payload, Mapping):
        return ("bis_selected_series_spec_object_required",)

    _append_schema_issues(
        issues,
        label="bis_selected_series_spec",
        actual=set(payload),
        required=SPEC_TOP_LEVEL_KEYS,
    )
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("bis_selected_series_spec_schema_version_differs")
    if payload.get("artifact") != SPEC_ARTIFACT:
        issues.append("bis_selected_series_spec_artifact_differs")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("bis_selected_series_spec_owner_profile_differs")
    if payload.get("source_id") != SOURCE_ID:
        issues.append("bis_selected_series_spec_source_id_differs")
    if payload.get("source_api_base") != SOURCE_REFERENCE:
        issues.append("bis_selected_series_spec_source_reference_differs")
    if payload.get("source_api_documentation") != API_DOCUMENTATION:
        issues.append("bis_selected_series_spec_documentation_differs")
    if payload.get("data_vintage_classification") != VINTAGE_CLASS:
        issues.append("bis_selected_series_spec_vintage_classification_differs")
    if payload.get("reference_area_filter") != "bis_reference_area_codes_excluding_obvious_aggregate_groups":
        issues.append("bis_selected_series_spec_reference_area_filter_differs")
    if payload.get("authority") != AUTHORITY:
        issues.append("bis_selected_series_spec_authority_widened_or_changed")

    prohibited = payload.get("prohibited_use")
    if not isinstance(prohibited, list) or not prohibited:
        issues.append("bis_selected_series_spec_prohibited_use_required")
    elif "forecast skill" not in prohibited or "allocation" not in prohibited:
        issues.append("bis_selected_series_spec_prohibited_use_missing_core_limits")

    selected = payload.get("selected_series")
    if not isinstance(selected, list) or not selected:
        issues.append("bis_selected_series_spec_series_required")
        return tuple(issues)

    family_ids = {
        family["family_id"]
        for family in data_bed.load_layer1_data_bed_manifest()["data_families"]
    }
    ids: set[str] = set()
    has_quarterly = False
    has_monthly = False
    for index, series in enumerate(selected):
        prefix = f"bis_selected_series_{index}"
        if not isinstance(series, Mapping):
            issues.append(f"{prefix}_object_required")
            continue
        _append_schema_issues(
            issues,
            label=prefix,
            actual=set(series),
            required=SERIES_SPEC_KEYS,
        )
        series_id = series.get("selected_series_id")
        if not isinstance(series_id, str) or not ID_RE.fullmatch(series_id):
            issues.append(f"{prefix}_selected_series_id_invalid")
        elif series_id in ids:
            issues.append(f"duplicate_bis_selected_series_id:{series_id}")
        else:
            ids.add(series_id)
        if series.get("dataflow_id") not in SOURCE_DATAFLOW_IDS:
            issues.append(f"{prefix}_dataflow_id_invalid")
        if series.get("frequency") == "Q":
            has_quarterly = True
        elif series.get("frequency") == "M":
            has_monthly = True
        else:
            issues.append(f"{prefix}_frequency_invalid")
        if not isinstance(series.get("key"), str) or not series["key"]:
            issues.append(f"{prefix}_key_required")
        if series.get("reference_area_dimension") not in {"BORROWERS_CTY", "REF_AREA"}:
            issues.append(f"{prefix}_reference_area_dimension_invalid")
        if series.get("data_family") not in family_ids:
            issues.append(f"{prefix}_unknown_data_family")
        for field in ("start_period", "end_period", "series_label", "unit"):
            if not isinstance(series.get(field), str) or not series[field].strip():
                issues.append(f"{prefix}_{field}_required")
    if not has_quarterly or not has_monthly:
        issues.append("bis_selected_series_spec_must_include_quarterly_and_monthly")

    return tuple(issues)


def load_bis_selected_series_spec(path: Path = DEFAULT_SPEC_PATH) -> Mapping[str, Any]:
    payload = _load_json(path)
    issues = validate_bis_selected_series_spec(payload)
    if issues:
        raise ValueError("; ".join(issues))
    return payload


def validate_bis_selected_panel_receipt(
    payload: Mapping[str, Any],
    *,
    require_local_files: bool = False,
) -> tuple[str, ...]:
    """Return structural and authority issues for the BIS selected panel receipt."""
    issues: list[str] = []
    if not isinstance(payload, Mapping):
        return ("bis_selected_panel_receipt_object_required",)

    _append_schema_issues(
        issues,
        label="bis_selected_panel_receipt",
        actual=set(payload),
        required=RECEIPT_TOP_LEVEL_KEYS,
    )
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("bis_selected_panel_receipt_schema_version_differs")
    if payload.get("artifact") != RECEIPT_ARTIFACT:
        issues.append("bis_selected_panel_receipt_artifact_differs")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("bis_selected_panel_receipt_owner_profile_differs")
    if payload.get("status") != RECEIPT_STATUS:
        issues.append("bis_selected_panel_receipt_status_differs")
    if payload.get("source_id") != SOURCE_ID:
        issues.append("bis_selected_panel_receipt_source_id_differs")
    if payload.get("source_reference") != SOURCE_REFERENCE:
        issues.append("bis_selected_panel_receipt_source_reference_differs")
    if payload.get("api_documentation") != API_DOCUMENTATION:
        issues.append("bis_selected_panel_receipt_documentation_differs")
    if payload.get("data_vintage_classification") != VINTAGE_CLASS:
        issues.append("bis_selected_panel_receipt_vintage_classification_differs")
    if payload.get("reference_area_filter") != "bis_reference_area_codes_excluding_obvious_aggregate_groups":
        issues.append("bis_selected_panel_receipt_reference_area_filter_differs")
    if payload.get("authority") != AUTHORITY:
        issues.append("bis_selected_panel_receipt_authority_widened_or_changed")

    if not _safe_relative_path(payload.get("selected_series_spec_reference")):
        issues.append("bis_selected_panel_receipt_spec_reference_invalid")
    elif file_sha256(REPO_ROOT / str(payload["selected_series_spec_reference"])) != payload.get(
        "selected_series_spec_sha256"
    ):
        issues.append("bis_selected_panel_receipt_spec_hash_differs")
    if not _valid_sha256(payload.get("selected_series_spec_sha256")):
        issues.append("bis_selected_panel_receipt_spec_sha256_invalid")

    spec: Mapping[str, Any] | None = None
    try:
        spec = load_bis_selected_series_spec()
    except Exception as exc:
        issues.append(f"bis_selected_panel_receipt_spec_invalid:{type(exc).__name__}")
    expected_ids: set[str] = set()
    expected_families: set[str] = set()
    if spec is not None:
        expected_ids = {str(item["selected_series_id"]) for item in spec["selected_series"]}
        expected_families = {str(item["data_family"]) for item in spec["selected_series"]}

    if sorted(payload.get("data_families") or []) != sorted(expected_families):
        issues.append("bis_selected_panel_receipt_data_families_differ_from_spec")

    retrieval = payload.get("retrieval")
    if not isinstance(retrieval, Mapping):
        issues.append("bis_selected_panel_receipt_retrieval_object_required")
    else:
        for field in ("started_at", "completed_at", "user_agent", "accept_header"):
            if not isinstance(retrieval.get(field), str) or not retrieval[field].strip():
                issues.append(f"bis_selected_panel_receipt_retrieval_{field}_required")

    raw_sources = payload.get("raw_sources")
    if not isinstance(raw_sources, list) or not raw_sources:
        issues.append("bis_selected_panel_receipt_raw_sources_required")
    else:
        source_parts: set[str] = set()
        for index, source in enumerate(raw_sources):
            prefix = f"bis_raw_source_{index}"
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
                issues.append(f"duplicate_bis_raw_source_part:{part}")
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
        issues.append("bis_selected_panel_receipt_normalized_panel_object_required")
    else:
        _append_schema_issues(
            issues, label="bis_normalized_panel", actual=set(panel), required=PANEL_KEYS
        )
        if not _safe_relative_path(panel.get("path")):
            issues.append("bis_normalized_panel_path_invalid")
        elif require_local_files:
            path = REPO_ROOT / str(panel["path"])
            if not path.is_file():
                issues.append("bis_normalized_panel_local_file_missing")
            elif path.stat().st_size != panel.get("bytes") or file_sha256(path) != panel.get("sha256"):
                issues.append("bis_normalized_panel_local_file_binding_differs")
        for field in (
            "bytes",
            "row_count",
            "non_null_value_count",
            "selected_series_count",
            "distinct_reference_area_count",
        ):
            if not _valid_positive_int(panel.get(field)):
                issues.append(f"bis_normalized_panel_{field}_invalid")
        if not _valid_sha256(panel.get("sha256")):
            issues.append("bis_normalized_panel_sha256_invalid")
        frequency_counts = panel.get("frequency_counts")
        if not isinstance(frequency_counts, Mapping):
            issues.append("bis_normalized_panel_frequency_counts_required")
        elif not all(_valid_positive_int(frequency_counts.get(key)) for key in ("M", "Q")):
            issues.append("bis_normalized_panel_frequency_counts_invalid")
        if expected_ids and panel.get("selected_series_count") != len(expected_ids):
            issues.append("bis_normalized_panel_selected_series_count_differs")

    summaries = payload.get("selected_series_summaries")
    total_rows = 0
    total_non_null = 0
    if not isinstance(summaries, list) or not summaries:
        issues.append("bis_selected_panel_receipt_series_summaries_required")
    else:
        summary_ids: set[str] = set()
        expected_family_by_id = {
            str(item["selected_series_id"]): str(item["data_family"])
            for item in (spec or {}).get("selected_series", [])
            if isinstance(item, Mapping)
        }
        for index, summary in enumerate(summaries):
            prefix = f"bis_selected_series_summary_{index}"
            if not isinstance(summary, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues, label=prefix, actual=set(summary), required=SUMMARY_KEYS
            )
            series_id = summary.get("selected_series_id")
            if not isinstance(series_id, str) or series_id not in expected_ids:
                issues.append(f"{prefix}_selected_series_id_unknown")
            elif series_id in summary_ids:
                issues.append(f"duplicate_bis_selected_series_summary:{series_id}")
            else:
                summary_ids.add(series_id)
            if expected_family_by_id.get(str(series_id)) != summary.get("data_family"):
                issues.append(f"{prefix}_data_family_differs_from_spec")
            for field in ("dataflow_id", "frequency", "series_label", "unit"):
                if not isinstance(summary.get(field), str) or not summary[field].strip():
                    issues.append(f"{prefix}_{field}_required")
            for field in (
                "series_count_in_response",
                "reference_area_count",
                "excluded_reference_area_count",
                "period_count",
                "rows",
                "non_null_values",
            ):
                if not _valid_nonnegative_int(summary.get(field)):
                    issues.append(f"{prefix}_{field}_invalid")
            if (
                isinstance(summary.get("reference_area_count"), int)
                and isinstance(summary.get("period_count"), int)
                and summary.get("rows")
                != summary["reference_area_count"] * summary["period_count"]
            ):
                issues.append(f"{prefix}_grid_count_differs")
            if isinstance(summary.get("rows"), int):
                total_rows += summary["rows"]
            if isinstance(summary.get("non_null_values"), int):
                total_non_null += summary["non_null_values"]
            for field in ("first_period_with_value", "last_period_with_value"):
                value = summary.get(field)
                if value is not None and not isinstance(value, str):
                    issues.append(f"{prefix}_{field}_invalid")
        if expected_ids and summary_ids != expected_ids:
            missing = ",".join(sorted(expected_ids - summary_ids))
            extra = ",".join(sorted(summary_ids - expected_ids))
            issues.append(f"bis_selected_panel_receipt_summary_set_differs:{missing}:{extra}")

    if isinstance(panel, Mapping):
        if total_rows and panel.get("row_count") != total_rows:
            issues.append("bis_normalized_panel_row_count_differs_from_summaries")
        if total_non_null and panel.get("non_null_value_count") != total_non_null:
            issues.append("bis_normalized_panel_non_null_count_differs_from_summaries")

    controls = payload.get("quality_controls")
    if not isinstance(controls, Mapping):
        issues.append("bis_selected_panel_receipt_quality_controls_object_required")
    else:
        _append_schema_issues(
            issues,
            label="bis_quality_controls",
            actual=set(controls),
            required=QUALITY_CONTROL_KEYS,
        )
        for key in QUALITY_CONTROL_KEYS:
            if controls.get(key) is not True:
                issues.append(f"bis_quality_control_{key}_must_be_true")

    for key in CAPITAL_AUTHORITY_KEYS:
        if isinstance(payload.get("authority"), Mapping) and payload["authority"].get(key) is not False:
            issues.append(f"bis_selected_panel_receipt_{key}_must_be_false")

    return tuple(issues)


def load_bis_selected_panel_receipt(
    path: Path = DEFAULT_RECEIPT_PATH,
    *,
    require_local_files: bool = False,
) -> Mapping[str, Any]:
    payload = _load_json(path)
    issues = validate_bis_selected_panel_receipt(
        payload, require_local_files=require_local_files
    )
    if issues:
        raise ValueError("; ".join(issues))
    return payload


def summarize_bis_selected_panel_receipt(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    issues = validate_bis_selected_panel_receipt(payload)
    summaries = payload.get("selected_series_summaries") if isinstance(payload, Mapping) else []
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
        "selected_series_count": panel.get("selected_series_count", 0),
        "distinct_reference_area_count": panel.get("distinct_reference_area_count", 0),
        "row_count": panel.get("row_count", 0),
        "non_null_value_count": panel.get("non_null_value_count", 0),
        "frequency_counts": dict(panel.get("frequency_counts", {})),
        "data_family_counts": dict(family_counts),
        "capital_authority_present": any(
            payload.get("authority", {}).get(key) is True
            for key in CAPITAL_AUTHORITY_KEYS
            if isinstance(payload.get("authority"), Mapping)
        ),
        "issues": issues,
    }


__all__ = [
    "API_DOCUMENTATION",
    "AUTHORITY",
    "DEFAULT_RECEIPT_PATH",
    "DEFAULT_SPEC_PATH",
    "OWNER_PROFILE_ID",
    "RECEIPT_STATUS",
    "SOURCE_ID",
    "SOURCE_REFERENCE",
    "VINTAGE_CLASS",
    "canonical_json_bytes",
    "file_sha256",
    "load_bis_selected_panel_receipt",
    "load_bis_selected_series_spec",
    "summarize_bis_selected_panel_receipt",
    "validate_bis_selected_panel_receipt",
    "validate_bis_selected_series_spec",
]
