"""V22 Layer 1 integrated data-quality and regime-map validation.

This artifact sits one level above the acquired WDI, IMF WEO and BIS panels.
It validates the derived coverage, country readiness and descriptive regime
labels used for mechanism-prior research and candidate origination.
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
DEFAULT_ARTIFACT_PATH = (
    REPO_ROOT
    / "docs/fund/mechanism-atlas/"
    / "v22-layer1-integrated-quality-regime-map-v1-2026-08-19.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_integrated_quality_regime_map"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "installed_current_vintage_quality_and_regime_map_no_capital_authority"

AUTHORITY = {
    "source_integration": True,
    "data_quality_scoring": True,
    "descriptive_regime_labeling": True,
    "mechanism_prior_input": True,
    "candidate_origination_input": True,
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

POLICY = {
    "current_vintage_only_not_point_in_time": True,
    "regime_labels_are_descriptive_not_forecast_skill": True,
    "missing_values_remain_visible": True,
    "no_silent_imputation": True,
    "unsupported_regimes_remain_unresolved": True,
    "source_hashes_are_binding": True,
    "capital_authority_forbidden": True,
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "status",
    "authority",
    "policy",
    "input_references",
    "source_panel_summaries",
    "family_coverage",
    "country_quality_summary",
    "integrated_country_year_panel",
    "regime_label_results",
    "quality_controls",
    "open_blockers",
}

REFERENCE_KEYS = {"path", "sha256", "role"}
SOURCE_SUMMARY_KEYS = {
    "source_id",
    "grain",
    "row_count",
    "non_null_value_count",
    "coverage_ratio",
    "entity_count",
    "period_count",
}
FAMILY_COVERAGE_KEYS = {
    "source_id",
    "data_family",
    "row_count",
    "non_null_value_count",
    "coverage_ratio",
    "entity_count",
    "entities_with_any_value",
    "first_period_with_value",
    "last_period_with_value",
}
COUNTRY_QUALITY_KEYS = {
    "country_count",
    "tier_counts",
    "quality_score_basis",
    "top_ready_countries",
    "thin_country_sample",
}
COUNTRY_SCORE_KEYS = {
    "country_iso3",
    "country_name",
    "quality_tier",
    "coverage_ratio",
    "covered_family_count",
    "core_decade_count",
}
INTEGRATED_PANEL_KEYS = {
    "path",
    "bytes",
    "sha256",
    "row_count",
    "country_count",
    "year_count",
    "minimum_year",
    "maximum_year",
    "label_columns",
    "quality_tier_counts",
}
REGIME_RESULT_KEYS = {
    "regime_label",
    "support_status",
    "definition",
    "source_ids",
    "annual_country_year_event_count",
    "annual_country_count",
    "first_annual_year",
    "last_annual_year",
    "supplemental_event_count",
    "supplemental_entity_count",
    "limitations",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "derived_panel_hash_recorded",
    "country_year_grid_preserved",
    "missing_values_not_imputed",
    "regime_thresholds_predeclared_in_builder",
    "unsupported_regime_labels_explicitly_unresolved",
    "no_candidate_backtest_or_allocation_computed",
    "capital_authority_absent",
}

REQUIRED_INPUT_REFERENCES = {
    "data_bed_manifest",
    "wdi_public_receipt",
    "wdi_normalized_panel",
    "imf_weo_public_receipt",
    "imf_weo_normalized_panel",
    "bis_public_receipt",
    "bis_normalized_panel",
}

REQUIRED_SOURCE_IDS = {"world_bank_wdi", "imf_weo_sdmx", "bis_data_portal"}
REQUIRED_PUBLIC_FAMILIES = {
    "macro_growth",
    "demographics_productivity",
    "inflation",
    "rates",
    "credit_and_leverage",
    "fiscal",
    "external_balance",
    "real_assets",
    "liquidity_and_structure",
}
REGIME_LABELS = set(data_bed.load_layer1_data_bed_manifest()["regime_labels"])

SUPPORT_STATUSES = {
    "MEASURED_CURRENT_VINTAGE",
    "MEASURED_THIN_CURRENT_VINTAGE_PROXY",
    "UNRESOLVED_UNSUPPORTED_IN_INSTALLED_PANEL",
}
QUALITY_TIERS = {"high", "medium", "low", "sparse"}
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

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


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


def _is_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_nonnegative_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_ratio(value: Any) -> bool:
    return isinstance(value, (float, int)) and not isinstance(value, bool) and 0 <= value <= 1


def _safe_relative_path(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_reference(issues: list[str], name: str, ref: Any) -> None:
    if not isinstance(ref, Mapping):
        issues.append(f"input_reference_{name}_object_required")
        return
    _append_schema_issues(
        issues,
        label=f"input_reference_{name}",
        actual=set(ref),
        required=REFERENCE_KEYS,
    )
    if not _is_nonempty_text(ref.get("role")):
        issues.append(f"input_reference_{name}_role_required")
    path_value = ref.get("path")
    if not _safe_relative_path(path_value):
        issues.append(f"input_reference_{name}_path_must_be_safe_relative")
        return
    if not isinstance(ref.get("sha256"), str) or not SHA256_RE.fullmatch(
        str(ref.get("sha256"))
    ):
        issues.append(f"input_reference_{name}_sha256_invalid")
        return
    path = REPO_ROOT / str(path_value)
    if not path.exists():
        issues.append(f"input_reference_{name}_path_missing")
        return
    if _sha256(path) != ref.get("sha256"):
        issues.append(f"input_reference_{name}_sha256_mismatch")


def _validate_country_score(issues: list[str], prefix: str, row: Any) -> None:
    if not isinstance(row, Mapping):
        issues.append(f"{prefix}_object_required")
        return
    _append_schema_issues(
        issues, label=prefix, actual=set(row), required=COUNTRY_SCORE_KEYS
    )
    if not _is_nonempty_text(row.get("country_iso3")):
        issues.append(f"{prefix}_country_iso3_required")
    if not _is_nonempty_text(row.get("country_name")):
        issues.append(f"{prefix}_country_name_required")
    if row.get("quality_tier") not in QUALITY_TIERS:
        issues.append(f"{prefix}_invalid_quality_tier")
    if not _is_ratio(row.get("coverage_ratio")):
        issues.append(f"{prefix}_coverage_ratio_invalid")
    if not _is_nonnegative_int(row.get("covered_family_count")):
        issues.append(f"{prefix}_covered_family_count_invalid")
    if not _is_nonnegative_int(row.get("core_decade_count")):
        issues.append(f"{prefix}_core_decade_count_invalid")


def validate_integrated_quality_regime_map(
    payload: Mapping[str, Any],
) -> tuple[str, ...]:
    """Return structural and authority issues for the integrated map."""
    issues: list[str] = []
    if not isinstance(payload, Mapping):
        return ("integrated_quality_regime_map_object_required",)

    _append_schema_issues(
        issues, label="artifact", actual=set(payload), required=TOP_LEVEL_KEYS
    )
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("unsupported_schema_version")
    if payload.get("artifact") != ARTIFACT:
        issues.append("artifact_identity_differs")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("owner_profile_id_differs")
    if payload.get("status") != STATUS:
        issues.append("status_differs")
    if payload.get("authority") != AUTHORITY:
        issues.append("authority_widened_or_changed")
    if payload.get("policy") != POLICY:
        issues.append("policy_widened_or_changed")
    if any(bool(payload.get("authority", {}).get(key)) for key in CAPITAL_AUTHORITY_KEYS):
        issues.append("capital_authority_present")

    references = payload.get("input_references")
    if not isinstance(references, Mapping):
        issues.append("input_references_object_required")
    else:
        missing_refs = sorted(REQUIRED_INPUT_REFERENCES - set(references))
        if missing_refs:
            issues.append(f"input_references_missing:{','.join(missing_refs)}")
        for name, ref in references.items():
            _validate_reference(issues, str(name), ref)

    source_summaries = payload.get("source_panel_summaries")
    source_ids: set[str] = set()
    if not isinstance(source_summaries, list) or not source_summaries:
        issues.append("source_panel_summaries_nonempty_list_required")
    else:
        for index, source in enumerate(source_summaries):
            prefix = f"source_panel_summary_{index}"
            if not isinstance(source, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues, label=prefix, actual=set(source), required=SOURCE_SUMMARY_KEYS
            )
            source_id = source.get("source_id")
            if not _is_nonempty_text(source_id):
                issues.append(f"{prefix}_source_id_required")
            else:
                source_ids.add(str(source_id))
            for field in ("grain",):
                if not _is_nonempty_text(source.get(field)):
                    issues.append(f"{prefix}_{field}_required")
            for field in (
                "row_count",
                "non_null_value_count",
                "entity_count",
                "period_count",
            ):
                if not _is_nonnegative_int(source.get(field)):
                    issues.append(f"{prefix}_{field}_invalid")
            if not _is_ratio(source.get("coverage_ratio")):
                issues.append(f"{prefix}_coverage_ratio_invalid")
    missing_sources = sorted(REQUIRED_SOURCE_IDS - source_ids)
    if missing_sources:
        issues.append(f"source_panel_summaries_missing:{','.join(missing_sources)}")

    family_coverage = payload.get("family_coverage")
    family_ids: set[str] = set()
    if not isinstance(family_coverage, list) or not family_coverage:
        issues.append("family_coverage_nonempty_list_required")
    else:
        for index, item in enumerate(family_coverage):
            prefix = f"family_coverage_{index}"
            if not isinstance(item, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues, label=prefix, actual=set(item), required=FAMILY_COVERAGE_KEYS
            )
            family = item.get("data_family")
            if not _is_nonempty_text(family):
                issues.append(f"{prefix}_data_family_required")
            else:
                family_ids.add(str(family))
            if not _is_nonempty_text(item.get("source_id")):
                issues.append(f"{prefix}_source_id_required")
            for field in (
                "row_count",
                "non_null_value_count",
                "entity_count",
                "entities_with_any_value",
            ):
                if not _is_nonnegative_int(item.get(field)):
                    issues.append(f"{prefix}_{field}_invalid")
            if not _is_ratio(item.get("coverage_ratio")):
                issues.append(f"{prefix}_coverage_ratio_invalid")
            for field in ("first_period_with_value", "last_period_with_value"):
                value = item.get(field)
                if value is not None and not _is_nonempty_text(value):
                    issues.append(f"{prefix}_{field}_invalid")
    missing_families = sorted(REQUIRED_PUBLIC_FAMILIES - family_ids)
    if missing_families:
        issues.append(f"family_coverage_missing:{','.join(missing_families)}")

    country_summary = payload.get("country_quality_summary")
    if not isinstance(country_summary, Mapping):
        issues.append("country_quality_summary_object_required")
    else:
        _append_schema_issues(
            issues,
            label="country_quality_summary",
            actual=set(country_summary),
            required=COUNTRY_QUALITY_KEYS,
        )
        if not _is_nonnegative_int(country_summary.get("country_count")):
            issues.append("country_quality_summary_country_count_invalid")
        tier_counts = country_summary.get("tier_counts")
        if not isinstance(tier_counts, Mapping) or set(tier_counts) != QUALITY_TIERS:
            issues.append("country_quality_summary_tier_counts_invalid")
        elif any(not _is_nonnegative_int(value) for value in tier_counts.values()):
            issues.append("country_quality_summary_tier_counts_values_invalid")
        if not _is_nonempty_text(country_summary.get("quality_score_basis")):
            issues.append("country_quality_summary_score_basis_required")
        for list_name in ("top_ready_countries", "thin_country_sample"):
            rows = country_summary.get(list_name)
            if not isinstance(rows, list):
                issues.append(f"country_quality_summary_{list_name}_list_required")
                continue
            for index, row in enumerate(rows):
                _validate_country_score(
                    issues,
                    f"country_quality_summary_{list_name}_{index}",
                    row,
                )

    integrated_panel = payload.get("integrated_country_year_panel")
    if not isinstance(integrated_panel, Mapping):
        issues.append("integrated_country_year_panel_object_required")
    else:
        _append_schema_issues(
            issues,
            label="integrated_country_year_panel",
            actual=set(integrated_panel),
            required=INTEGRATED_PANEL_KEYS,
        )
        if not _safe_relative_path(integrated_panel.get("path")):
            issues.append("integrated_country_year_panel_path_must_be_safe_relative")
        else:
            panel_path = REPO_ROOT / str(integrated_panel.get("path"))
            if not panel_path.exists():
                issues.append("integrated_country_year_panel_path_missing")
            elif _sha256(panel_path) != integrated_panel.get("sha256"):
                issues.append("integrated_country_year_panel_sha256_mismatch")
        if not isinstance(integrated_panel.get("sha256"), str) or not SHA256_RE.fullmatch(
            str(integrated_panel.get("sha256"))
        ):
            issues.append("integrated_country_year_panel_sha256_invalid")
        for field in (
            "bytes",
            "row_count",
            "country_count",
            "year_count",
            "minimum_year",
            "maximum_year",
        ):
            if not _is_nonnegative_int(integrated_panel.get(field)):
                issues.append(f"integrated_country_year_panel_{field}_invalid")
        labels = integrated_panel.get("label_columns")
        if not isinstance(labels, list) or set(labels) != REGIME_LABELS:
            issues.append("integrated_country_year_panel_label_columns_mismatch")
        tier_counts = integrated_panel.get("quality_tier_counts")
        if not isinstance(tier_counts, Mapping) or set(tier_counts) != QUALITY_TIERS:
            issues.append("integrated_country_year_panel_tier_counts_invalid")

    regime_results = payload.get("regime_label_results")
    regime_labels: set[str] = set()
    if not isinstance(regime_results, list) or not regime_results:
        issues.append("regime_label_results_nonempty_list_required")
    else:
        for index, result in enumerate(regime_results):
            prefix = f"regime_label_result_{index}"
            if not isinstance(result, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues, label=prefix, actual=set(result), required=REGIME_RESULT_KEYS
            )
            label = result.get("regime_label")
            if label not in REGIME_LABELS:
                issues.append(f"{prefix}_invalid_regime_label")
            else:
                regime_labels.add(str(label))
            if result.get("support_status") not in SUPPORT_STATUSES:
                issues.append(f"{prefix}_invalid_support_status")
            if not _is_nonempty_text(result.get("definition")):
                issues.append(f"{prefix}_definition_required")
            if not isinstance(result.get("source_ids"), list):
                issues.append(f"{prefix}_source_ids_list_required")
            if not isinstance(result.get("limitations"), list):
                issues.append(f"{prefix}_limitations_list_required")
            for field in (
                "annual_country_year_event_count",
                "annual_country_count",
                "supplemental_event_count",
                "supplemental_entity_count",
            ):
                if not _is_nonnegative_int(result.get(field)):
                    issues.append(f"{prefix}_{field}_invalid")
            for field in ("first_annual_year", "last_annual_year"):
                value = result.get(field)
                if value is not None and not _is_nonnegative_int(value):
                    issues.append(f"{prefix}_{field}_invalid")
    missing_regimes = sorted(REGIME_LABELS - regime_labels)
    if missing_regimes:
        issues.append(f"regime_label_results_missing:{','.join(missing_regimes)}")

    controls = payload.get("quality_controls")
    if not isinstance(controls, Mapping) or set(controls) != QUALITY_CONTROL_KEYS:
        issues.append("quality_controls_mismatch")
    elif any(value is not True for value in controls.values()):
        issues.append("quality_controls_must_all_be_true")

    blockers = payload.get("open_blockers")
    if not isinstance(blockers, list) or not blockers:
        issues.append("open_blockers_nonempty_list_required")
    elif any(not _is_nonempty_text(item) for item in blockers):
        issues.append("open_blockers_must_be_text")

    return tuple(issues)


def load_integrated_quality_regime_map(
    path: Path = DEFAULT_ARTIFACT_PATH,
) -> Mapping[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_integrated_quality_regime_map(payload)
    if issues:
        raise ValueError("; ".join(issues))
    return payload


def validate_integrated_quality_regime_map_file(
    path: Path = DEFAULT_ARTIFACT_PATH,
) -> list[str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ["integrated_quality_regime_map_file_missing"]
    if not isinstance(payload, Mapping):
        return ["integrated_quality_regime_map_object_required"]
    return list(validate_integrated_quality_regime_map(payload))


def summarize_integrated_quality_regime_map(
    path: Path = DEFAULT_ARTIFACT_PATH,
) -> Mapping[str, Any]:
    payload = load_integrated_quality_regime_map(path)
    country_summary = payload["country_quality_summary"]
    measured_regimes = [
        result["regime_label"]
        for result in payload["regime_label_results"]
        if result["support_status"] != "UNRESOLVED_UNSUPPORTED_IN_INSTALLED_PANEL"
    ]
    unresolved_regimes = [
        result["regime_label"]
        for result in payload["regime_label_results"]
        if result["support_status"] == "UNRESOLVED_UNSUPPORTED_IN_INSTALLED_PANEL"
    ]
    return {
        "status": payload["status"],
        "source_count": len(payload["source_panel_summaries"]),
        "country_count": country_summary["country_count"],
        "quality_tier_counts": country_summary["tier_counts"],
        "measured_regime_count": len(measured_regimes),
        "unresolved_regime_count": len(unresolved_regimes),
        "capital_authority_present": any(
            bool(payload["authority"].get(key)) for key in CAPITAL_AUTHORITY_KEYS
        ),
        "open_blockers": payload["open_blockers"],
    }


__all__ = [
    "ARTIFACT",
    "AUTHORITY",
    "DEFAULT_ARTIFACT_PATH",
    "OWNER_PROFILE_ID",
    "POLICY",
    "SCHEMA_VERSION",
    "STATUS",
    "load_integrated_quality_regime_map",
    "summarize_integrated_quality_regime_map",
    "validate_integrated_quality_regime_map",
    "validate_integrated_quality_regime_map_file",
]
