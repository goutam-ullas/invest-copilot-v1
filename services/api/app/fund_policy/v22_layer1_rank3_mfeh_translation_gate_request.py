"""Validation for the V22 Rank 3 MFEH translation-review gate request."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT / "docs/fund/v22-layer1-rank3-mfeh-translation-gate-request-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_mfeh_translation_gate_request"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "mfeh_translation_gate_owner_approval_required_no_product_selection"

AUTHORITY = {
    "mfeh_english_kid_recheck": True,
    "translation_gate_design": True,
    "owner_decision_request": True,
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
    "english_kid_missing_blocks_silent_mfeh_review": True,
    "bound_german_kid_can_only_be_used_after_owner_translation_gate_approval": True,
    "machine_translation_is_supporting_review_not_legal_equivalence": True,
    "mfeh_remains_hard_blocked_until_gate_approved_and_reviewed": True,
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
    "english_kid_recheck",
    "translation_gate_request",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "official_document_binding",
    "semantic_review",
    "exact_selection_rubric",
}
RECHECK_KEYS = {"checked_at", "url", "http_status", "final_url", "content_type", "content_length_bytes", "sha256"}
REQUEST_KEYS = {
    "decision_status",
    "allowed_owner_responses",
    "default_until_owner_decision",
    "proposed_translation_workflow",
    "required_review_checks",
    "forbidden_uses",
}
INTERPRETATION_KEYS = {
    "result_label",
    "mfeh_document_gate_passed",
    "exact_product_selected",
    "candidate_admission_granted",
    "learning_pilot_authorized",
    "capital_authority_present",
    "primary_takeaways",
    "remaining_blockers",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "english_kid_rechecked",
    "english_kid_still_missing",
    "german_kid_bound_as_source",
    "owner_translation_gate_approved",
    "mfeh_document_gate_passed",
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


def _schema_issues(issues: list[str], *, label: str, actual: set[str], required: set[str]) -> None:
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


def _validate_recheck(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("english_kid_recheck_object_required")
        return
    _schema_issues(issues, label="english_kid_recheck", actual=set(value), required=RECHECK_KEYS)
    if value.get("http_status") != 404:
        issues.append("english_kid_recheck_status_not_404")
    if value.get("content_length_bytes") != 0:
        issues.append("english_kid_recheck_unexpected_content")
    if value.get("sha256") is not None:
        issues.append("english_kid_recheck_sha256_should_be_null")
    for key in ("checked_at", "url", "final_url", "content_type"):
        if not _text(value.get(key)):
            issues.append(f"english_kid_recheck_{key}_required")


def _validate_request(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("translation_gate_request_object_required")
        return
    _schema_issues(issues, label="translation_gate_request", actual=set(value), required=REQUEST_KEYS)
    if value.get("decision_status") != "OWNER_DECISION_REQUIRED_NOT_RECORDED":
        issues.append("translation_gate_decision_status_invalid")
    if value.get("allowed_owner_responses") != ["APPROVE_TRANSLATION_REVIEW_GATE", "REJECT_TRANSLATION_REVIEW_GATE"]:
        issues.append("translation_gate_allowed_responses_invalid")
    if value.get("default_until_owner_decision") != "MFEH_REMAINS_HARD_BLOCKED":
        issues.append("translation_gate_default_invalid")
    for key in ("proposed_translation_workflow", "required_review_checks", "forbidden_uses"):
        if not isinstance(value.get(key), list) or not value[key] or any(not _text(item) for item in value[key]):
            issues.append(f"translation_gate_{key}_invalid")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "TRANSLATION_GATE_REQUEST_ONLY_NOT_MFEH_DOCUMENT_PASS":
        issues.append("interpretation_result_label_invalid")
    for key in ("mfeh_document_gate_passed", "exact_product_selected", "candidate_admission_granted", "learning_pilot_authorized", "capital_authority_present"):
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
        "english_kid_rechecked",
        "english_kid_still_missing",
        "german_kid_bound_as_source",
        "capital_authority_absent",
    }
    expected_false = {
        "owner_translation_gate_approved",
        "mfeh_document_gate_passed",
        "candidate_admission_or_allocation",
    }
    for key in expected_true:
        if value.get(key) is not True:
            issues.append(f"quality_control_{key}_should_be_true")
    for key in expected_false:
        if value.get(key) is not False:
            issues.append(f"quality_control_{key}_should_be_false")


def validate_translation_gate_request(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
            _schema_issues(issues, label="input_references", actual=set(refs), required=REQUIRED_INPUT_REFERENCES)
        for name, ref in refs.items():
            _validate_reference(issues, str(name), ref)
    _validate_recheck(issues, payload.get("english_kid_recheck"))
    _validate_request(issues, payload.get("translation_gate_request"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    next_actions = payload.get("next_actions")
    if not isinstance(next_actions, list) or len(next_actions) < 3 or any(not _text(item) for item in next_actions):
        issues.append("next_actions_invalid")
    return tuple(issues)


def load_translation_gate_request(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_translation_gate_request(payload)
    if issues:
        raise ValueError(f"invalid MFEH translation gate request: {issues}")
    return payload


def summarize_translation_gate_request(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_translation_gate_request(path)
    request = payload["translation_gate_request"]
    interpretation = payload["interpretation"]
    return {
        "status": payload["status"],
        "english_kid_http_status": payload["english_kid_recheck"]["http_status"],
        "decision_status": request["decision_status"],
        "mfeh_document_gate_passed": interpretation["mfeh_document_gate_passed"],
        "exact_product_selected": interpretation["exact_product_selected"],
        "candidate_admission_granted": interpretation["candidate_admission_granted"],
        "capital_authority_present": interpretation["capital_authority_present"],
    }
