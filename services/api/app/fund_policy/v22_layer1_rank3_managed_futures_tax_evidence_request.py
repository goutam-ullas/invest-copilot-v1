"""Validation for the V22 Rank 3 managed-futures Dutch tax evidence request.

The artifact turns the DBMFE/MFEH vehicle-specific tax blocker into a precise
specialist evidence request. It is not tax advice and cannot rank, select, admit,
allocate, order, or trade.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-layer1-rank3-managed-futures-tax-evidence-request-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_managed_futures_tax_evidence_request"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "managed_futures_vehicle_tax_evidence_request_ready_no_tax_advice_no_selection"

AUTHORITY = {
    "vehicle_specific_tax_evidence_request": True,
    "tax_blocker_mapping": True,
    "specialist_question_framing": True,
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
    "model_may_not_infer_tax_law": True,
    "specialist_confirmation_required_before_after_tax_ranking": True,
    "vehicle_specific_tax_admission_blocked": True,
    "provisional_box3_measurement_may_remain_labeled_sensitivity": True,
    "managed_futures_tax_request_is_not_tax_advice": True,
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
    "tax_gate_status",
    "subject_tax_profiles",
    "specialist_evidence_request",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "stage2_dutch_tax_evidence_status",
    "stage2_dutch_tax_measurement_status",
    "stage2_dutch_tax_measurement_owner_acceptance",
    "existing_specialist_request",
    "official_document_binding",
    "semantic_review",
    "currency_policy_decision_memo",
}
TAX_GATE_STATUS_KEYS = {
    "specialist_confirmed",
    "qualified_tax_advice_claimed",
    "after_tax_candidate_ranking_authorized",
    "vehicle_specific_tax_admission_authorized",
    "allowed_until_confirmation",
    "blocked_until_confirmation",
}
SUBJECT_KEYS = {
    "subject_id",
    "isin",
    "share_class_name",
    "legal_structure",
    "dividend_policy",
    "share_currency",
    "fund_accounting_currency",
    "currency_hedge_status",
    "strategy_vehicle_features",
    "specific_tax_questions",
}
SPECIALIST_REQUEST_KEYS = {
    "request_purpose",
    "owner_and_account_scope",
    "requested_effective_period",
    "required_response_metadata",
    "cross_vehicle_questions",
    "managed_futures_specific_questions",
    "evidence_sources_to_consider",
    "unacceptable_outputs",
}
INTERPRETATION_KEYS = {
    "result_label",
    "after_tax_candidate_ranking_made",
    "tax_advice_claimed",
    "exact_product_selected",
    "candidate_admission_granted",
    "learning_pilot_authorized",
    "capital_authority_present",
    "primary_takeaways",
    "remaining_blockers",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "prior_tax_boundary_preserved",
    "subject_vehicle_fields_bound_to_semantic_review",
    "specialist_evidence_requested",
    "tax_advice_claimed",
    "after_tax_candidate_ranking_made",
    "vehicle_specific_tax_admission_authorized",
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


def _validate_tax_gate_status(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("tax_gate_status_object_required")
        return
    _schema_issues(issues, label="tax_gate_status", actual=set(value), required=TAX_GATE_STATUS_KEYS)
    for key in (
        "specialist_confirmed",
        "qualified_tax_advice_claimed",
        "after_tax_candidate_ranking_authorized",
        "vehicle_specific_tax_admission_authorized",
    ):
        if value.get(key) is not False:
            issues.append(f"tax_gate_status_{key}_must_be_false")
    if not isinstance(value.get("allowed_until_confirmation"), list) or "pre_tax_reporting" not in value["allowed_until_confirmation"]:
        issues.append("tax_gate_allowed_until_confirmation_invalid")
    blocked = value.get("blocked_until_confirmation")
    if not isinstance(blocked, list) or "after_tax_candidate_ranking" not in blocked or "vehicle_specific_tax_admission" not in blocked:
        issues.append("tax_gate_blocked_until_confirmation_invalid")


def _validate_subjects(issues: list[str], value: Any) -> None:
    if not isinstance(value, list) or len(value) != 2:
        issues.append("subject_tax_profiles_count_invalid")
        return
    ids = set()
    for index, subject in enumerate(value):
        if not isinstance(subject, Mapping):
            issues.append(f"subject_tax_profile_{index}_object_required")
            continue
        _schema_issues(issues, label=f"subject_tax_profile_{index}", actual=set(subject), required=SUBJECT_KEYS)
        ids.add(subject.get("subject_id"))
        for key in (
            "subject_id",
            "isin",
            "share_class_name",
            "legal_structure",
            "dividend_policy",
            "share_currency",
            "fund_accounting_currency",
            "currency_hedge_status",
        ):
            if not _text(subject.get(key)):
                issues.append(f"subject_tax_profile_{index}_{key}_required")
        for key in ("strategy_vehicle_features", "specific_tax_questions"):
            if not isinstance(subject.get(key), list) or not subject[key] or any(not _text(item) for item in subject[key]):
                issues.append(f"subject_tax_profile_{index}_{key}_invalid")
    if ids != {"managed-futures-imgp-r-eur", "managed-futures-imgp-mfeh"}:
        issues.append("subject_tax_profile_ids_invalid")


def _validate_specialist_request(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("specialist_evidence_request_object_required")
        return
    _schema_issues(issues, label="specialist_evidence_request", actual=set(value), required=SPECIALIST_REQUEST_KEYS)
    for key in ("request_purpose", "owner_and_account_scope", "requested_effective_period"):
        if not _text(value.get(key)):
            issues.append(f"specialist_request_{key}_required")
    for key in (
        "required_response_metadata",
        "cross_vehicle_questions",
        "managed_futures_specific_questions",
        "evidence_sources_to_consider",
        "unacceptable_outputs",
    ):
        if not isinstance(value.get(key), list) or not value[key] or any(not _text(item) for item in value[key]):
            issues.append(f"specialist_request_{key}_invalid")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "TAX_EVIDENCE_REQUEST_ONLY_NOT_TAX_ADVICE_OR_SELECTION":
        issues.append("interpretation_result_label_invalid")
    for key in (
        "after_tax_candidate_ranking_made",
        "tax_advice_claimed",
        "exact_product_selected",
        "candidate_admission_granted",
        "learning_pilot_authorized",
        "capital_authority_present",
    ):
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
        "prior_tax_boundary_preserved",
        "subject_vehicle_fields_bound_to_semantic_review",
        "specialist_evidence_requested",
        "capital_authority_absent",
    }
    expected_false = {
        "tax_advice_claimed",
        "after_tax_candidate_ranking_made",
        "vehicle_specific_tax_admission_authorized",
        "candidate_admission_or_allocation",
    }
    for key in expected_true:
        if value.get(key) is not True:
            issues.append(f"quality_control_{key}_should_be_true")
    for key in expected_false:
        if value.get(key) is not False:
            issues.append(f"quality_control_{key}_should_be_false")


def validate_tax_evidence_request(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
    _validate_tax_gate_status(issues, payload.get("tax_gate_status"))
    _validate_subjects(issues, payload.get("subject_tax_profiles"))
    _validate_specialist_request(issues, payload.get("specialist_evidence_request"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    next_actions = payload.get("next_actions")
    if not isinstance(next_actions, list) or len(next_actions) < 3 or any(not _text(item) for item in next_actions):
        issues.append("next_actions_invalid")
    return tuple(issues)


def load_tax_evidence_request(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_tax_evidence_request(payload)
    if issues:
        raise ValueError(f"invalid managed-futures tax evidence request: {issues}")
    return payload


def summarize_tax_evidence_request(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_tax_evidence_request(path)
    status = payload["tax_gate_status"]
    interpretation = payload["interpretation"]
    return {
        "status": payload["status"],
        "specialist_confirmed": status["specialist_confirmed"],
        "after_tax_candidate_ranking_authorized": status["after_tax_candidate_ranking_authorized"],
        "vehicle_specific_tax_admission_authorized": status["vehicle_specific_tax_admission_authorized"],
        "exact_product_selected": interpretation["exact_product_selected"],
        "candidate_admission_granted": interpretation["candidate_admission_granted"],
        "capital_authority_present": interpretation["capital_authority_present"],
    }
