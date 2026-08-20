"""Validation for V22 AVWC direct factor-field source census.

This census records what AVWC fields are directly available from already
hash-bound public sources. It is deliberately narrower than a fidelity test:
it cannot acquire new data, infer missing fields into existence, admit a
candidate, authorize a pilot, allocate, place orders, or trade.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-avwc-direct-factor-field-source-census-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_avwc_direct_factor_field_source_census"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "source_census_complete_direct_factor_fields_unresolved_no_capital_authority"

AUTHORITY = {
    "source_census": True,
    "field_availability_classification": True,
    "source_candidate_recording": True,
    "issuer_contact_preparation": True,
    "vendor_decision_preparation": True,
    "overlap_inference_research_classification": True,
    "network_acquisition_authorized": False,
    "issuer_contact_sent": False,
    "vendor_purchase_authorized": False,
    "account_connection_authorized": False,
    "account_mutation_authorized": False,
    "historical_return_analysis": False,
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
    "public_holdings_identity_and_weight_are_not_factor_fidelity": True,
    "explicit_null_country_sector_fields_must_remain_unresolved": True,
    "portfolio_level_characteristics_cannot_replace_security_level_fields": True,
    "overlap_inference_allowed_for_research_only": True,
    "direct_fields_required_before_portfolio_utility_or_pilot_review": True,
    "paid_or_issuer_enriched_fields_require_owner_decision": True,
    "capital_authority_forbidden": True,
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "candidate_id",
    "registry_idea_id",
    "l1d7_gap_id",
    "status",
    "authority",
    "policy",
    "input_references",
    "source_role_boundary",
    "source_documents_reviewed",
    "required_field_census",
    "portfolio_level_characteristics",
    "source_candidate_routes",
    "owner_decision_queue",
    "aggregate_results",
    "quality_controls",
    "next_actions",
}

REFERENCE_KEYS = {"path", "sha256", "role"}
SOURCE_DOCUMENT_KEYS = {
    "source_id",
    "source_kind",
    "source_url",
    "source_hash",
    "source_private_path",
    "review_result",
    "observed_fields",
    "direct_security_level_factor_fields_found",
    "direct_security_level_country_sector_fields_found",
    "limitations",
}
FIELD_CENSUS_KEYS = {
    "field_group",
    "required_for",
    "needed_grain",
    "current_status",
    "direct_avwc_field_available",
    "direct_public_source_ids",
    "inference_allowed_currently",
    "admitted_current_use",
    "blocker_if_absent",
}
PORTFOLIO_CHARACTERISTIC_KEYS = {
    "metric",
    "fund_value",
    "benchmark_value",
    "as_of",
    "source_id",
    "admitted_use",
    "not_admitted_as",
}
SOURCE_ROUTE_KEYS = {
    "route_id",
    "provider",
    "source_url",
    "access_class",
    "expected_grain",
    "fields_sought",
    "current_handling",
    "owner_decision_required",
}
OWNER_DECISION_KEYS = {
    "decision_id",
    "decision_needed",
    "why_owner_needed",
    "default_without_approval",
    "candidate_routes",
}
AGGREGATE_KEYS = {
    "source_document_count",
    "required_field_group_count",
    "direct_identity_weight_available",
    "direct_avwc_country_available",
    "direct_avwc_sector_available",
    "direct_security_valuation_available",
    "direct_security_profitability_available",
    "direct_security_size_available",
    "portfolio_level_characteristics_available",
    "overlap_inference_available_for_research_only",
    "owner_decision_required",
    "ready_for_portfolio_utility",
    "ready_for_learning_pilot_review",
    "capital_authority_present",
    "overall_status",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "official_avwc_holdings_hash_verified",
    "holdings_feed_null_country_sector_recorded",
    "portfolio_level_not_misclassified_as_security_level",
    "overlap_inference_kept_research_only",
    "owner_purchase_authority_absent",
    "no_network_acquisition_performed",
    "no_return_analysis_performed",
    "capital_authority_absent",
}

REQUIRED_INPUT_REFERENCES = {
    "candidate_origination_slate_v1",
    "selected_research_artifacts_v1",
    "source_expansion_register_v1",
    "avwc_spyi_fidelity_refresh_v1",
}
REQUIRED_SOURCE_DOCUMENTS = {
    "avwc_official_total_holdings",
    "avwc_official_product_page",
    "avwc_official_fact_sheet",
    "spyi_official_full_holdings",
}
REQUIRED_FIELD_GROUPS = {
    "security_identity_and_weight",
    "country",
    "sector_or_industry",
    "valuation",
    "profitability_or_quality",
    "size_or_company_market_cap",
    "benchmark_control_comparability",
    "source_date_and_lineage",
}
FIELD_STATUSES = {
    "DIRECT_PUBLIC_SECURITY_FIELDS_AVAILABLE",
    "EXPLICIT_NULL_IN_PUBLIC_HOLDINGS_FEED",
    "ABSENT_FROM_SECURITY_HOLDINGS_FEED_PORTFOLIO_LEVEL_ONLY",
    "MARKET_VALUE_ONLY_NO_COMPANY_MARKET_CAP_FIELD",
    "CONTROL_FIELDS_AVAILABLE_ONLY_BY_OVERLAP_INFERENCE",
    "HASH_BOUND_SOURCE_LINEAGE_AVAILABLE",
}
ACCESS_CLASSES = {
    "issuer_public_current_feed",
    "issuer_request",
    "paid_or_specialist_vendor",
    "control_holdings_feed",
}
CAPITAL_AUTHORITY_KEYS = {
    "network_acquisition_authorized",
    "issuer_contact_sent",
    "vendor_purchase_authorized",
    "account_connection_authorized",
    "account_mutation_authorized",
    "historical_return_analysis",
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


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def _schema_issues(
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


def _is_text_list(value: Any, *, allow_empty: bool = False) -> bool:
    return (
        isinstance(value, list)
        and (allow_empty or bool(value))
        and all(_is_nonempty_text(item) for item in value)
    )


def _safe_relative_path(value: Any) -> Path | None:
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        return None
    return REPO_ROOT / path


def _validate_reference(issues: list[str], name: str, ref: Any) -> None:
    if not isinstance(ref, Mapping):
        issues.append(f"input_reference_{name}_object_required")
        return
    _schema_issues(
        issues,
        label=f"input_reference_{name}",
        actual=set(ref),
        required=REFERENCE_KEYS,
    )
    if not _is_nonempty_text(ref.get("role")):
        issues.append(f"input_reference_{name}_role_required")
    path = _safe_relative_path(ref.get("path"))
    if path is None:
        issues.append(f"input_reference_{name}_path_must_be_safe_relative")
        return
    if not path.exists():
        issues.append(f"input_reference_{name}_path_missing")
        return
    digest = ref.get("sha256")
    if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
        issues.append(f"input_reference_{name}_sha256_invalid")
        return
    if _sha256(path) != digest:
        issues.append(f"input_reference_{name}_sha256_mismatch")


def _validate_source_document(
    issues: list[str], document: Any, *, index: int
) -> None:
    prefix = f"source_document_{index}"
    if not isinstance(document, Mapping):
        issues.append(f"{prefix}_object_required")
        return
    _schema_issues(
        issues,
        label=prefix,
        actual=set(document),
        required=SOURCE_DOCUMENT_KEYS,
    )
    source_id = document.get("source_id")
    if source_id not in REQUIRED_SOURCE_DOCUMENTS:
        issues.append(f"{prefix}_source_id_unexpected")
    for key in ("source_kind", "review_result"):
        if not _is_nonempty_text(document.get(key)):
            issues.append(f"{prefix}_{key}_required")
    if not isinstance(document.get("source_url"), str) or not str(
        document["source_url"]
    ).startswith("https://"):
        issues.append(f"{prefix}_source_url_must_be_https")
    digest = document.get("source_hash")
    if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
        issues.append(f"{prefix}_source_hash_invalid")
    path = _safe_relative_path(document.get("source_private_path"))
    if path is None:
        issues.append(f"{prefix}_source_private_path_must_be_safe_relative")
    elif not path.exists():
        issues.append(f"{prefix}_source_private_path_missing")
    elif isinstance(digest, str) and SHA256_RE.fullmatch(digest) and _sha256(path) != digest:
        issues.append(f"{prefix}_source_hash_mismatch")
    if not _is_text_list(document.get("observed_fields")):
        issues.append(f"{prefix}_observed_fields_required")
    if not isinstance(document.get("direct_security_level_factor_fields_found"), bool):
        issues.append(f"{prefix}_factor_flag_must_be_bool")
    if not isinstance(document.get("direct_security_level_country_sector_fields_found"), bool):
        issues.append(f"{prefix}_country_sector_flag_must_be_bool")
    if not _is_text_list(document.get("limitations")):
        issues.append(f"{prefix}_limitations_required")


def _validate_field_row(issues: list[str], row: Any, *, index: int) -> None:
    prefix = f"field_census_{index}"
    if not isinstance(row, Mapping):
        issues.append(f"{prefix}_object_required")
        return
    _schema_issues(
        issues,
        label=prefix,
        actual=set(row),
        required=FIELD_CENSUS_KEYS,
    )
    if row.get("field_group") not in REQUIRED_FIELD_GROUPS:
        issues.append(f"{prefix}_field_group_unexpected")
    for key in ("required_for", "needed_grain", "admitted_current_use"):
        if not _is_nonempty_text(row.get(key)):
            issues.append(f"{prefix}_{key}_required")
    if row.get("current_status") not in FIELD_STATUSES:
        issues.append(f"{prefix}_current_status_invalid")
    if not isinstance(row.get("direct_avwc_field_available"), bool):
        issues.append(f"{prefix}_direct_flag_must_be_bool")
    if not _is_text_list(row.get("direct_public_source_ids"), allow_empty=True):
        issues.append(f"{prefix}_direct_public_source_ids_text_list_required")
    if set(row.get("direct_public_source_ids", [])) - REQUIRED_SOURCE_DOCUMENTS:
        issues.append(f"{prefix}_unknown_direct_public_source_id")
    for key in ("inference_allowed_currently", "blocker_if_absent"):
        if not isinstance(row.get(key), bool):
            issues.append(f"{prefix}_{key}_must_be_bool")


def _validate_characteristic(issues: list[str], item: Any, *, index: int) -> None:
    prefix = f"portfolio_characteristic_{index}"
    if not isinstance(item, Mapping):
        issues.append(f"{prefix}_object_required")
        return
    _schema_issues(
        issues,
        label=prefix,
        actual=set(item),
        required=PORTFOLIO_CHARACTERISTIC_KEYS,
    )
    for key in PORTFOLIO_CHARACTERISTIC_KEYS:
        if not _is_nonempty_text(item.get(key)):
            issues.append(f"{prefix}_{key}_required")
    if item.get("source_id") not in REQUIRED_SOURCE_DOCUMENTS:
        issues.append(f"{prefix}_source_id_unexpected")
    if "security-level" not in str(item.get("not_admitted_as", "")).lower():
        issues.append(f"{prefix}_must_not_be_admitted_as_security_level")


def _validate_source_route(issues: list[str], route: Any, *, index: int) -> None:
    prefix = f"source_route_{index}"
    if not isinstance(route, Mapping):
        issues.append(f"{prefix}_object_required")
        return
    _schema_issues(
        issues,
        label=prefix,
        actual=set(route),
        required=SOURCE_ROUTE_KEYS,
    )
    for key in ("route_id", "provider", "expected_grain", "current_handling"):
        if not _is_nonempty_text(route.get(key)):
            issues.append(f"{prefix}_{key}_required")
    if not isinstance(route.get("source_url"), str) or not str(
        route["source_url"]
    ).startswith("https://"):
        issues.append(f"{prefix}_source_url_must_be_https")
    if route.get("access_class") not in ACCESS_CLASSES:
        issues.append(f"{prefix}_access_class_invalid")
    if not _is_text_list(route.get("fields_sought")):
        issues.append(f"{prefix}_fields_sought_required")
    if not isinstance(route.get("owner_decision_required"), bool):
        issues.append(f"{prefix}_owner_decision_required_must_be_bool")


def validate_avwc_direct_factor_field_source_census(
    payload_or_path: Any = DEFAULT_RECEIPT_PATH,
) -> tuple[str, ...]:
    """Return structural and authority issues for the AVWC source census."""
    issues: list[str] = []
    data = (
        _load_json(payload_or_path)
        if isinstance(payload_or_path, Path)
        else payload_or_path
    )
    if not isinstance(data, Mapping):
        return ("census_object_required",)

    _schema_issues(
        issues, label="top_level", actual=set(data), required=TOP_LEVEL_KEYS
    )
    if data.get("schema_version") != SCHEMA_VERSION:
        issues.append("schema_version_differs")
    if data.get("artifact") != ARTIFACT:
        issues.append("artifact_differs")
    if data.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("owner_profile_id_differs")
    if data.get("candidate_id") != "slate-v1-avwc-spyi-qv-fidelity":
        issues.append("candidate_id_differs")
    if data.get("registry_idea_id") != "v22-avwc-spyi-challenger":
        issues.append("registry_idea_id_differs")
    if data.get("l1d7_gap_id") != "l1d7_avwc_direct_factor_fidelity":
        issues.append("l1d7_gap_id_differs")
    if data.get("status") != STATUS:
        issues.append("status_differs")
    authority = data.get("authority")
    if authority != AUTHORITY:
        issues.append("authority_widened_or_changed")
    if isinstance(authority, Mapping) and any(
        authority.get(key) is True for key in CAPITAL_AUTHORITY_KEYS
    ):
        issues.append("capital_or_external_authority_present")
    if data.get("policy") != POLICY:
        issues.append("policy_differs")
    if not _is_nonempty_text(data.get("source_role_boundary")):
        issues.append("source_role_boundary_required")

    refs = data.get("input_references")
    if not isinstance(refs, Mapping):
        issues.append("input_references_object_required")
    else:
        missing_refs = sorted(REQUIRED_INPUT_REFERENCES - set(refs))
        extra_refs = sorted(set(refs) - REQUIRED_INPUT_REFERENCES)
        if missing_refs:
            issues.append(f"input_references_missing:{','.join(missing_refs)}")
        if extra_refs:
            issues.append(f"input_references_unexpected:{','.join(extra_refs)}")
        for name, ref in refs.items():
            _validate_reference(issues, str(name), ref)

    documents = data.get("source_documents_reviewed")
    document_ids: set[str] = set()
    if not isinstance(documents, list) or len(documents) != len(REQUIRED_SOURCE_DOCUMENTS):
        issues.append("source_documents_reviewed_count_differs")
        documents = []
    for index, document in enumerate(documents):
        if isinstance(document, Mapping) and isinstance(document.get("source_id"), str):
            document_ids.add(document["source_id"])
        _validate_source_document(issues, document, index=index)
    if document_ids != REQUIRED_SOURCE_DOCUMENTS:
        issues.append("source_documents_reviewed_set_differs")

    fields = data.get("required_field_census")
    field_groups: set[str] = set()
    if not isinstance(fields, list) or len(fields) != len(REQUIRED_FIELD_GROUPS):
        issues.append("required_field_census_count_differs")
        fields = []
    for index, row in enumerate(fields):
        if isinstance(row, Mapping) and isinstance(row.get("field_group"), str):
            field_groups.add(row["field_group"])
        _validate_field_row(issues, row, index=index)
    if field_groups != REQUIRED_FIELD_GROUPS:
        issues.append("required_field_census_set_differs")

    characteristics = data.get("portfolio_level_characteristics")
    if not isinstance(characteristics, list) or len(characteristics) < 3:
        issues.append("portfolio_level_characteristics_minimum_count_required")
        characteristics = []
    for index, item in enumerate(characteristics):
        _validate_characteristic(issues, item, index=index)

    routes = data.get("source_candidate_routes")
    route_ids: set[str] = set()
    if not isinstance(routes, list) or len(routes) < 3:
        issues.append("source_candidate_routes_minimum_count_required")
        routes = []
    for index, route in enumerate(routes):
        if isinstance(route, Mapping) and isinstance(route.get("route_id"), str):
            route_ids.add(route["route_id"])
        _validate_source_route(issues, route, index=index)

    owner_queue = data.get("owner_decision_queue")
    if not isinstance(owner_queue, list) or len(owner_queue) != 1:
        issues.append("owner_decision_queue_single_item_required")
        owner_queue = []
    for index, item in enumerate(owner_queue):
        prefix = f"owner_decision_{index}"
        if not isinstance(item, Mapping):
            issues.append(f"{prefix}_object_required")
            continue
        _schema_issues(
            issues,
            label=prefix,
            actual=set(item),
            required=OWNER_DECISION_KEYS,
        )
        for key in ("decision_id", "decision_needed", "why_owner_needed", "default_without_approval"):
            if not _is_nonempty_text(item.get(key)):
                issues.append(f"{prefix}_{key}_required")
        if not _is_text_list(item.get("candidate_routes")):
            issues.append(f"{prefix}_candidate_routes_required")
        elif set(item.get("candidate_routes", [])) - route_ids:
            issues.append(f"{prefix}_candidate_routes_unknown")

    aggregate = data.get("aggregate_results")
    if not isinstance(aggregate, Mapping):
        issues.append("aggregate_results_object_required")
    else:
        _schema_issues(
            issues,
            label="aggregate_results",
            actual=set(aggregate),
            required=AGGREGATE_KEYS,
        )
        expected = {
            "source_document_count": len(document_ids),
            "required_field_group_count": len(field_groups),
            "direct_identity_weight_available": True,
            "direct_avwc_country_available": False,
            "direct_avwc_sector_available": False,
            "direct_security_valuation_available": False,
            "direct_security_profitability_available": False,
            "direct_security_size_available": False,
            "portfolio_level_characteristics_available": True,
            "overlap_inference_available_for_research_only": True,
            "owner_decision_required": True,
            "ready_for_portfolio_utility": False,
            "ready_for_learning_pilot_review": False,
            "capital_authority_present": False,
            "overall_status": "DIRECT_FIELD_CENSUS_DONE_NEXT_ISSUER_OR_VENDOR_DECISION",
        }
        for key, expected_value in expected.items():
            if aggregate.get(key) != expected_value:
                issues.append(f"aggregate_results_{key}_differs")

    controls = data.get("quality_controls")
    if not isinstance(controls, Mapping) or set(controls) != QUALITY_CONTROL_KEYS:
        issues.append("quality_controls_mismatch")
    elif any(value is not True for value in controls.values()):
        issues.append("quality_controls_must_all_be_true")

    if not _is_text_list(data.get("next_actions")):
        issues.append("next_actions_nonempty_text_list_required")

    return tuple(issues)


def load_avwc_direct_factor_field_source_census(
    path: Path = DEFAULT_RECEIPT_PATH,
) -> Mapping[str, Any]:
    payload = _load_json(path)
    issues = validate_avwc_direct_factor_field_source_census(payload)
    if issues:
        raise ValueError("; ".join(issues))
    return payload


def validate_avwc_direct_factor_field_source_census_file(
    path: Path = DEFAULT_RECEIPT_PATH,
) -> list[str]:
    try:
        payload = _load_json(path)
    except FileNotFoundError:
        return ["avwc_direct_factor_field_source_census_file_missing"]
    return list(validate_avwc_direct_factor_field_source_census(payload))


def summarize_avwc_direct_factor_field_source_census(
    path: Path = DEFAULT_RECEIPT_PATH,
) -> Mapping[str, Any]:
    payload = load_avwc_direct_factor_field_source_census(path)
    aggregate = payload["aggregate_results"]
    return {
        "status": payload["status"],
        "direct_identity_weight_available": aggregate["direct_identity_weight_available"],
        "direct_avwc_country_available": aggregate["direct_avwc_country_available"],
        "direct_avwc_sector_available": aggregate["direct_avwc_sector_available"],
        "direct_security_valuation_available": aggregate["direct_security_valuation_available"],
        "direct_security_profitability_available": aggregate[
            "direct_security_profitability_available"
        ],
        "portfolio_level_characteristics_available": aggregate[
            "portfolio_level_characteristics_available"
        ],
        "owner_decision_required": aggregate["owner_decision_required"],
        "ready_for_learning_pilot_review": aggregate["ready_for_learning_pilot_review"],
        "capital_authority_present": aggregate["capital_authority_present"],
    }


__all__ = [
    "ARTIFACT",
    "AUTHORITY",
    "DEFAULT_RECEIPT_PATH",
    "OWNER_PROFILE_ID",
    "POLICY",
    "REQUIRED_FIELD_GROUPS",
    "REQUIRED_INPUT_REFERENCES",
    "REQUIRED_SOURCE_DOCUMENTS",
    "SCHEMA_VERSION",
    "STATUS",
    "load_avwc_direct_factor_field_source_census",
    "summarize_avwc_direct_factor_field_source_census",
    "validate_avwc_direct_factor_field_source_census",
    "validate_avwc_direct_factor_field_source_census_file",
]
