"""Validation for the V22 Rank 3 DBMFE official NAV snapshot receipt.

The receipt binds one official issuer NAV snapshot for DBMFE. It can prove that
the NAV collector and parser captured a current public NAV fact, but it cannot
complete the NAV-deviation gate without paired read-only quote/depth evidence.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT / "docs/fund/v22-layer1-rank3-dbmfe-nav-snapshot-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_dbmfe_nav_snapshot"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "dbmfe_official_nav_snapshot_bound_no_selection"
SOURCE_URL = "https://www.imgp.com/fund/LU2951555403/"

AUTHORITY = {
    "official_nav_snapshot_retrieval": True,
    "nav_parser_implementation": True,
    "nav_fact_publication": True,
    "historical_performance_claim": False,
    "return_ranking": False,
    "after_tax_candidate_ranking": False,
    "tax_advice_claim": False,
    "exact_product_selection": False,
    "product_admission": False,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

POLICY = {
    "official_issuer_source_required": True,
    "private_raw_html_archive_required": True,
    "raw_html_not_published": True,
    "nav_fact_is_not_return_or_performance_claim": True,
    "paired_quote_depth_required_for_nav_deviation_gate": True,
    "currency_policy_decision_still_required": True,
    "capital_authority_forbidden": True,
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "generated_at",
    "owner_profile_id",
    "status",
    "authority",
    "policy",
    "input_references",
    "source_retrieval",
    "nav_fact",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "execution_nav_deviation_plan",
    "official_document_binding",
    "currency_policy_decision_memo",
}
SOURCE_RETRIEVAL_KEYS = {
    "url",
    "final_url",
    "http_status",
    "content_type",
    "content_length_bytes",
    "retrieved_at",
    "retrieval_method",
    "private_archive",
}
PRIVATE_ARCHIVE_KEYS = {"path", "sha256", "bytes", "mode"}
NAV_FACT_KEYS = {
    "instrument_id",
    "isin",
    "source_label",
    "fact_status",
    "nav_currency",
    "nav_value",
    "nav_as_of_date",
}
INTERPRETATION_KEYS = {
    "result_label",
    "exact_product_selected",
    "candidate_admission_granted",
    "learning_pilot_authorized",
    "capital_authority_present",
    "primary_takeaways",
    "remaining_blockers",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "official_source_retrieved",
    "private_archive_hash_recorded",
    "nav_fact_parsed",
    "raw_html_published",
    "performance_or_return_inputs_used",
    "nav_deviation_gate_completed",
    "candidate_admission_or_allocation",
    "capital_authority_absent",
}
CAPITAL_AUTHORITY_KEYS = {
    "historical_performance_claim",
    "return_ranking",
    "after_tax_candidate_ranking",
    "tax_advice_claim",
    "exact_product_selection",
    "product_admission",
    "candidate_admission",
    "learning_pilot_authorization",
    "allocation",
    "deployment",
    "orders",
    "trades",
}

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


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


def _safe_relative_path(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _sha(value: Any) -> bool:
    return isinstance(value, str) and bool(SHA256_RE.fullmatch(value))


def _positive_number(value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    number = float(value)
    return number == number and abs(number) != float("inf") and number > 0


def _validate_reference(issues: list[str], name: str, value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append(f"input_reference_{name}_object_required")
        return
    _schema_issues(issues, label=f"input_reference_{name}", actual=set(value), required=REFERENCE_KEYS)
    if not _safe_relative_path(value.get("path")):
        issues.append(f"input_reference_{name}_path_invalid")
    if not _sha(value.get("sha256")):
        issues.append(f"input_reference_{name}_sha256_invalid")
    if not _text(value.get("role")):
        issues.append(f"input_reference_{name}_role_required")


def _validate_authority(issues: list[str], payload: Mapping[str, Any]) -> None:
    if payload.get("authority") != AUTHORITY:
        issues.append("authority_widened_or_changed")
    authority = payload.get("authority") or {}
    if any(authority.get(key) is not False for key in CAPITAL_AUTHORITY_KEYS):
        issues.append("capital_or_selection_authority_present")


def _validate_source(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("source_retrieval_object_required")
        return
    _schema_issues(issues, label="source_retrieval", actual=set(value), required=SOURCE_RETRIEVAL_KEYS)
    if value.get("url") != SOURCE_URL:
        issues.append("source_url_invalid")
    if not _text(value.get("final_url")) or "imgp.com" not in value.get("final_url", ""):
        issues.append("source_final_url_invalid")
    if value.get("http_status") != 200:
        issues.append("source_http_status_invalid")
    if not _text(value.get("content_type")):
        issues.append("source_content_type_required")
    if not isinstance(value.get("content_length_bytes"), int) or value["content_length_bytes"] <= 0:
        issues.append("source_content_length_invalid")
    if not _text(value.get("retrieved_at")):
        issues.append("source_retrieved_at_required")
    if not _text(value.get("retrieval_method")):
        issues.append("source_retrieval_method_required")
    archive = value.get("private_archive")
    if not isinstance(archive, Mapping):
        issues.append("private_archive_object_required")
    else:
        _schema_issues(issues, label="private_archive", actual=set(archive), required=PRIVATE_ARCHIVE_KEYS)
        if not _safe_relative_path(archive.get("path")):
            issues.append("private_archive_path_invalid")
        if not _sha(archive.get("sha256")):
            issues.append("private_archive_sha256_invalid")
        if archive.get("bytes") != value.get("content_length_bytes"):
            issues.append("private_archive_byte_count_mismatch")
        if archive.get("mode") != "0600":
            issues.append("private_archive_mode_invalid")


def _validate_nav_fact(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("nav_fact_object_required")
        return
    _schema_issues(issues, label="nav_fact", actual=set(value), required=NAV_FACT_KEYS)
    expected = {
        "instrument_id": "managed-futures-imgp-r-eur",
        "isin": "LU2951555403",
        "source_label": "issuer_product_page_net_asset_value",
        "fact_status": "PARSED_FROM_ISSUER_HTML",
        "nav_currency": "EUR",
    }
    for key, expected_value in expected.items():
        if value.get(key) != expected_value:
            issues.append(f"nav_fact_{key}_invalid")
    if not _positive_number(value.get("nav_value")):
        issues.append("nav_fact_value_invalid")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value.get("nav_as_of_date") or "")):
        issues.append("nav_fact_as_of_date_invalid")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "OFFICIAL_NAV_SNAPSHOT_ONLY_NOT_NAV_DEVIATION_GATE":
        issues.append("interpretation_result_label_invalid")
    for key in ("exact_product_selected", "candidate_admission_granted", "learning_pilot_authorized", "capital_authority_present"):
        if value.get(key) is not False:
            issues.append(f"interpretation_{key}_must_be_false")
    for key in ("primary_takeaways", "remaining_blockers"):
        if not isinstance(value.get(key), list) or not value[key] or any(not _text(item) for item in value[key]):
            issues.append(f"interpretation_{key}_invalid")


def _validate_quality(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("quality_controls_object_required")
        return
    _schema_issues(issues, label="quality_controls", actual=set(value), required=QUALITY_CONTROL_KEYS)
    expected_true = {
        "input_hashes_recorded",
        "official_source_retrieved",
        "private_archive_hash_recorded",
        "nav_fact_parsed",
        "capital_authority_absent",
    }
    expected_false = {
        "raw_html_published",
        "performance_or_return_inputs_used",
        "nav_deviation_gate_completed",
        "candidate_admission_or_allocation",
    }
    for key in expected_true:
        if value.get(key) is not True:
            issues.append(f"quality_control_{key}_should_be_true")
    for key in expected_false:
        if value.get(key) is not False:
            issues.append(f"quality_control_{key}_should_be_false")


def validate_nav_snapshot(payload: Mapping[str, Any]) -> tuple[str, ...]:
    issues: list[str] = []
    _schema_issues(issues, label="top_level", actual=set(payload), required=TOP_LEVEL_KEYS)
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("schema_version_invalid")
    if payload.get("artifact") != ARTIFACT:
        issues.append("artifact_invalid")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("owner_profile_id_invalid")
    if payload.get("status") != STATUS:
        issues.append("status_invalid")
    _validate_authority(issues, payload)
    if payload.get("policy") != POLICY:
        issues.append("policy_changed")
    refs = payload.get("input_references")
    if not isinstance(refs, Mapping):
        issues.append("input_references_object_required")
    else:
        if set(refs) != REQUIRED_INPUT_REFERENCES:
            _schema_issues(
                issues,
                label="input_references",
                actual=set(refs),
                required=REQUIRED_INPUT_REFERENCES,
            )
        for name, ref in refs.items():
            _validate_reference(issues, str(name), ref)
    _validate_source(issues, payload.get("source_retrieval"))
    _validate_nav_fact(issues, payload.get("nav_fact"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    next_actions = payload.get("next_actions")
    if not isinstance(next_actions, list) or len(next_actions) < 3 or any(not _text(item) for item in next_actions):
        issues.append("next_actions_invalid")
    return tuple(issues)


def load_nav_snapshot(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_nav_snapshot(payload)
    if issues:
        raise ValueError(f"invalid DBMFE NAV snapshot: {issues}")
    return payload


def summarize_nav_snapshot(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_nav_snapshot(path)
    nav = payload["nav_fact"]
    interpretation = payload["interpretation"]
    return {
        "status": payload["status"],
        "nav_currency": nav["nav_currency"],
        "nav_value": nav["nav_value"],
        "nav_as_of_date": nav["nav_as_of_date"],
        "exact_product_selected": interpretation["exact_product_selected"],
        "candidate_admission_granted": interpretation["candidate_admission_granted"],
        "capital_authority_present": interpretation["capital_authority_present"],
    }
