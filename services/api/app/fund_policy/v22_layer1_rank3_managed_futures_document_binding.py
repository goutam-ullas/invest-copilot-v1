"""Validation for V22 Layer 1 Rank 3 managed-futures official documents.

This receipt binds current issuer and exchange document bytes for the
managed-futures due-diligence lane. It is evidence capture only: it cannot
select a product, admit a candidate, allocate capital, or authorize orders.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-layer1-rank3-managed-futures-official-document-binding-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_managed_futures_official_document_binding"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "official_document_binding_installed_with_mfeh_english_kid_blocker_no_product_selection"

AUTHORITY = {
    "current_official_document_retrieval": True,
    "official_document_byte_binding": True,
    "issuer_exchange_source_availability_check": True,
    "raw_document_text_publication": False,
    "semantic_product_review_conclusion": False,
    "historical_performance_claim": False,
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
    "only_current_official_issuer_and_exchange_sources": True,
    "public_receipt_contains_hashes_and_statuses_not_document_text": True,
    "issuer_advertised_links_are_not_assumed_available_without_http_200": True,
    "shared_prospectus_bound_once_and_referenced_by_subjects": True,
    "non_english_kid_can_support_document_continuity_but_not_replace_english_review": True,
    "document_binding_is_prerequisite_not_exact_product_selection": True,
    "mfeh_english_kid_missing_blocks_exact_selection": True,
    "raw_ibkr_rows_remain_private": True,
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
    "source_universe",
    "document_bindings",
    "status_summary",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "rank3_managed_futures_intake",
    "funded_managed_futures_declaration",
    "d5_product_feasibility_disposition",
}
SOURCE_UNIVERSE_KEYS = {
    "subjects",
    "official_source_types",
    "document_target_count",
    "retrieval_boundary",
}
SUBJECT_KEYS = {
    "subject_id",
    "isin",
    "symbol",
    "con_id",
    "currency",
    "primary_exchange",
    "standing",
}
DOCUMENT_KEYS = {
    "document_id",
    "subject_ids",
    "role",
    "source_type",
    "source_priority",
    "url",
    "final_url",
    "retrieval_method",
    "retrieved_at",
    "http_status",
    "status",
    "content_type",
    "content_length_bytes",
    "sha256",
    "private_archive",
    "required_for_gate",
    "gate_relevance",
    "notes",
}
PRIVATE_ARCHIVE_KEYS = {"path", "mode", "bytes", "sha256"}
STATUS_SUMMARY_KEYS = {
    "total_document_targets",
    "bound_document_count",
    "missing_current_http_error_count",
    "required_for_gate_count",
    "required_for_gate_bound_count",
    "subjects",
}
SUBJECT_SUMMARY_KEYS = {
    "subject_id",
    "required_document_targets",
    "required_document_targets_bound",
    "english_kid_status",
    "alternate_non_english_kid_bound",
    "document_gate_status",
}
INTERPRETATION_KEYS = {
    "result_label",
    "research_lane_advanced",
    "exact_product_selected",
    "candidate_admission_granted",
    "capital_authority_present",
    "primary_takeaways",
    "remaining_blockers",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "current_official_retrieval_attempted",
    "successful_raw_bytes_archived_private",
    "public_receipt_contains_raw_document_text",
    "public_receipt_contains_raw_ibkr_rows",
    "mfeh_english_kid_404_recorded",
    "dbmfe_core_issuer_documents_bound",
    "mfeh_alternate_non_english_kid_bound",
    "both_subjects_remain_unselected",
    "no_semantic_product_selection_made",
    "no_candidate_admission_or_allocation",
    "capital_authority_absent",
}
CAPITAL_AUTHORITY_KEYS = {
    "raw_document_text_publication",
    "semantic_product_review_conclusion",
    "historical_performance_claim",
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
DOCUMENT_STATUSES = {"BOUND", "MISSING_CURRENT_HTTP_404"}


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


def _non_negative_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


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


def _validate_source_universe(issues: list[str], value: Any, expected_count: int) -> None:
    if not isinstance(value, Mapping):
        issues.append("source_universe_object_required")
        return
    _schema_issues(issues, label="source_universe", actual=set(value), required=SOURCE_UNIVERSE_KEYS)
    subjects = value.get("subjects")
    if not isinstance(subjects, list) or len(subjects) != 2:
        issues.append("source_universe_subject_count_invalid")
    else:
        subject_ids = set()
        for index, subject in enumerate(subjects):
            if not isinstance(subject, Mapping):
                issues.append(f"source_universe_subject_{index}_object_required")
                continue
            _schema_issues(issues, label=f"source_universe_subject_{index}", actual=set(subject), required=SUBJECT_KEYS)
            subject_ids.add(subject.get("subject_id"))
            if subject.get("standing") != "unselected_due_diligence_subject":
                issues.append(f"source_universe_subject_{index}_standing_invalid")
        if subject_ids != {"managed-futures-imgp-r-eur", "managed-futures-imgp-mfeh"}:
            issues.append("source_universe_subject_ids_invalid")
    if value.get("document_target_count") != expected_count:
        issues.append("source_universe_document_target_count_mismatch")
    if not isinstance(value.get("official_source_types"), list) or set(value["official_source_types"]) != {"issuer", "exchange"}:
        issues.append("source_universe_official_source_types_invalid")
    if not _text(value.get("retrieval_boundary")):
        issues.append("source_universe_retrieval_boundary_required")


def _validate_private_archive(issues: list[str], label: str, value: Any, expected_sha: str, expected_bytes: int) -> None:
    if not isinstance(value, Mapping):
        issues.append(f"{label}_private_archive_object_required")
        return
    _schema_issues(issues, label=f"{label}_private_archive", actual=set(value), required=PRIVATE_ARCHIVE_KEYS)
    if not _safe_relative_path(value.get("path")):
        issues.append(f"{label}_private_archive_path_invalid")
    if value.get("mode") != "0600":
        issues.append(f"{label}_private_archive_mode_invalid")
    if value.get("bytes") != expected_bytes:
        issues.append(f"{label}_private_archive_bytes_mismatch")
    if value.get("sha256") != expected_sha:
        issues.append(f"{label}_private_archive_sha_mismatch")


def _validate_document_bindings(issues: list[str], records: Any) -> None:
    if not isinstance(records, list) or len(records) < 10:
        issues.append("document_bindings_count_invalid")
        return
    ids: set[str] = set()
    found_mfeh_english_404 = False
    found_mfeh_non_english_kid = False
    found_dbmfe_english_kid = False
    for index, record in enumerate(records):
        label = f"document_binding_{index}"
        if not isinstance(record, Mapping):
            issues.append(f"{label}_object_required")
            continue
        _schema_issues(issues, label=label, actual=set(record), required=DOCUMENT_KEYS)
        document_id = record.get("document_id")
        if not _text(document_id):
            issues.append(f"{label}_document_id_required")
        elif document_id in ids:
            issues.append(f"{label}_document_id_duplicate")
        else:
            ids.add(str(document_id))
        subjects = record.get("subject_ids")
        if not isinstance(subjects, list) or not subjects or not set(subjects) <= {"managed-futures-imgp-r-eur", "managed-futures-imgp-mfeh"}:
            issues.append(f"{label}_subject_ids_invalid")
        if record.get("source_type") not in {"issuer", "exchange"}:
            issues.append(f"{label}_source_type_invalid")
        if record.get("source_priority") not in {"primary", "secondary"}:
            issues.append(f"{label}_source_priority_invalid")
        for key in ("role", "url", "final_url", "retrieval_method", "retrieved_at", "gate_relevance", "notes"):
            if not _text(record.get(key)):
                issues.append(f"{label}_{key}_required")
        if not isinstance(record.get("required_for_gate"), bool):
            issues.append(f"{label}_required_for_gate_bool_required")
        status = record.get("status")
        if status not in DOCUMENT_STATUSES:
            issues.append(f"{label}_status_invalid")
            continue
        if status == "BOUND":
            if record.get("http_status") != 200:
                issues.append(f"{label}_bound_http_status_invalid")
            if not _text(record.get("content_type")):
                issues.append(f"{label}_content_type_required")
            if not _non_negative_int(record.get("content_length_bytes")) or record.get("content_length_bytes") <= 0:
                issues.append(f"{label}_content_length_invalid")
            if not _sha(record.get("sha256")):
                issues.append(f"{label}_sha256_invalid")
            else:
                _validate_private_archive(
                    issues,
                    label,
                    record.get("private_archive"),
                    str(record["sha256"]),
                    int(record["content_length_bytes"]),
                )
        if status == "MISSING_CURRENT_HTTP_404":
            if record.get("http_status") != 404:
                issues.append(f"{label}_missing_http_status_invalid")
            if record.get("sha256") is not None:
                issues.append(f"{label}_missing_sha_must_be_null")
            if record.get("private_archive") is not None:
                issues.append(f"{label}_missing_private_archive_must_be_null")
        if document_id == "mfeh_kid_en_issuer_advertised_current_404" and status == "MISSING_CURRENT_HTTP_404":
            found_mfeh_english_404 = True
        if document_id == "mfeh_kid_de_issuer_pdf" and status == "BOUND":
            found_mfeh_non_english_kid = True
        if document_id == "dbmfe_kid_en_issuer_pdf" and status == "BOUND":
            found_dbmfe_english_kid = True
    if not found_mfeh_english_404:
        issues.append("mfeh_english_kid_404_record_missing")
    if not found_mfeh_non_english_kid:
        issues.append("mfeh_alternate_non_english_kid_missing")
    if not found_dbmfe_english_kid:
        issues.append("dbmfe_english_kid_missing")


def _validate_status_summary(issues: list[str], value: Any, records: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("status_summary_object_required")
        return
    _schema_issues(issues, label="status_summary", actual=set(value), required=STATUS_SUMMARY_KEYS)
    if not isinstance(records, list):
        return
    total = len(records)
    bound = sum(1 for item in records if isinstance(item, Mapping) and item.get("status") == "BOUND")
    missing = sum(1 for item in records if isinstance(item, Mapping) and item.get("status") == "MISSING_CURRENT_HTTP_404")
    required = sum(1 for item in records if isinstance(item, Mapping) and item.get("required_for_gate") is True)
    required_bound = sum(
        1
        for item in records
        if isinstance(item, Mapping) and item.get("required_for_gate") is True and item.get("status") == "BOUND"
    )
    expected = {
        "total_document_targets": total,
        "bound_document_count": bound,
        "missing_current_http_error_count": missing,
        "required_for_gate_count": required,
        "required_for_gate_bound_count": required_bound,
    }
    for key, expected_value in expected.items():
        if value.get(key) != expected_value:
            issues.append(f"status_summary_{key}_mismatch")
    subjects = value.get("subjects")
    if not isinstance(subjects, list) or len(subjects) != 2:
        issues.append("status_summary_subjects_count_invalid")
        return
    for index, subject in enumerate(subjects):
        if not isinstance(subject, Mapping):
            issues.append(f"status_summary_subject_{index}_object_required")
            continue
        _schema_issues(issues, label=f"status_summary_subject_{index}", actual=set(subject), required=SUBJECT_SUMMARY_KEYS)
        if subject.get("subject_id") == "managed-futures-imgp-mfeh":
            if subject.get("english_kid_status") != "MISSING_CURRENT_HTTP_404":
                issues.append("status_summary_mfeh_english_kid_status_invalid")
            if subject.get("alternate_non_english_kid_bound") is not True:
                issues.append("status_summary_mfeh_alternate_kid_missing")
            if subject.get("document_gate_status") != "BLOCKED_PENDING_ENGLISH_KID_OR_OWNER_APPROVED_TRANSLATION_REVIEW":
                issues.append("status_summary_mfeh_document_gate_status_invalid")
        if subject.get("subject_id") == "managed-futures-imgp-r-eur":
            if subject.get("english_kid_status") != "BOUND":
                issues.append("status_summary_dbmfe_english_kid_status_invalid")
            if subject.get("document_gate_status") != "DOCUMENTS_BOUND_READY_FOR_SEMANTIC_REVIEW_NOT_SELECTION":
                issues.append("status_summary_dbmfe_document_gate_status_invalid")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "OFFICIAL_DOCUMENT_BINDING_ONLY_NOT_PRODUCT_SELECTION":
        issues.append("interpretation_result_label_invalid")
    if value.get("research_lane_advanced") != "d5_funded_managed_futures_successor:v1":
        issues.append("interpretation_research_lane_invalid")
    for key in ("exact_product_selected", "candidate_admission_granted", "capital_authority_present"):
        if value.get(key) is not False:
            issues.append(f"interpretation_{key}_must_be_false")
    if not isinstance(value.get("primary_takeaways"), list) or len(value.get("primary_takeaways")) < 3:
        issues.append("interpretation_primary_takeaways_insufficient")
    if not isinstance(value.get("remaining_blockers"), list) or len(value.get("remaining_blockers")) < 4:
        issues.append("interpretation_remaining_blockers_insufficient")


def _validate_quality(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("quality_controls_object_required")
        return
    _schema_issues(issues, label="quality_controls", actual=set(value), required=QUALITY_CONTROL_KEYS)
    for key in QUALITY_CONTROL_KEYS:
        expected = False if key in {"public_receipt_contains_raw_document_text", "public_receipt_contains_raw_ibkr_rows"} else True
        if value.get(key) is not expected:
            issues.append(f"quality_control_{key}_invalid")


def validate_document_binding(payload: Mapping[str, Any]) -> tuple[str, ...]:
    issues: list[str] = []
    _schema_issues(issues, label="top_level", actual=set(payload), required=TOP_LEVEL_KEYS)
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("schema_version_mismatch")
    if payload.get("artifact") != ARTIFACT:
        issues.append("artifact_mismatch")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("owner_profile_id_mismatch")
    if payload.get("status") != STATUS:
        issues.append("status_mismatch")
    if payload.get("policy") != POLICY:
        issues.append("policy_changed")
    _validate_authority(issues, payload)
    refs = payload.get("input_references")
    if not isinstance(refs, Mapping):
        issues.append("input_references_object_required")
    else:
        if set(refs) != REQUIRED_INPUT_REFERENCES:
            issues.append("input_references_set_mismatch")
        for name, value in refs.items():
            _validate_reference(issues, str(name), value)
    records = payload.get("document_bindings")
    _validate_source_universe(issues, payload.get("source_universe"), len(records) if isinstance(records, list) else -1)
    _validate_document_bindings(issues, records)
    _validate_status_summary(issues, payload.get("status_summary"), records)
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    if not isinstance(payload.get("next_actions"), list) or not payload.get("next_actions"):
        issues.append("next_actions_required")
    return tuple(sorted(set(issues)))


def load_document_binding(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("V22 Rank 3 document-binding receipt must be a JSON object")
    return payload


def summarize_document_binding(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_document_binding(path)
    issues = validate_document_binding(payload)
    if issues:
        raise ValueError("; ".join(issues))
    summary = payload["status_summary"]
    return {
        "status": payload["status"],
        "total_document_targets": summary["total_document_targets"],
        "bound_document_count": summary["bound_document_count"],
        "missing_current_http_error_count": summary["missing_current_http_error_count"],
        "required_for_gate_bound_count": summary["required_for_gate_bound_count"],
        "exact_product_selected": payload["interpretation"]["exact_product_selected"],
        "candidate_admission_granted": payload["interpretation"]["candidate_admission_granted"],
        "capital_authority_present": payload["interpretation"]["capital_authority_present"],
        "mfeh_document_gate_status": next(
            item["document_gate_status"]
            for item in summary["subjects"]
            if item["subject_id"] == "managed-futures-imgp-mfeh"
        ),
    }
