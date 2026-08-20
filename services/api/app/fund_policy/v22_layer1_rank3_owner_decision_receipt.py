"""Validation for the V22 Rank 3 owner-decision receipt.

This receipt records the owner's plain-English answers for DBMFE currency fit,
MFEH translation review, and tax-specialist follow-up. It opens only the named
research gates and cannot select a product, admit a candidate, allocate capital,
place orders, or authorize trades.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT / "docs/fund/v22-layer1-rank3-owner-decision-receipt-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_owner_decision_receipt"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "owner_decisions_recorded_research_gates_only_no_selection"

AUTHORITY = {
    "owner_decision_recording": True,
    "dbmfe_currency_gate_decision_recording": True,
    "mfeh_translation_gate_approval_recording": True,
    "tax_specialist_action_acknowledgement_recording": True,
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
    "owner_decisions_apply_to_research_gates_only": True,
    "dbmfe_unhedged_fit_acceptance_is_not_product_selection": True,
    "mfeh_translation_approval_is_not_legal_document_equivalence": True,
    "tax_action_acknowledgement_is_not_tax_advice": True,
    "all_other_gates_remain_required": True,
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
    "owner_responses",
    "gate_effects",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "dbmfe_currency_policy_decision_memo",
    "mfeh_translation_gate_request",
    "managed_futures_tax_evidence_request",
}
OWNER_RESPONSE_KEYS = {
    "recorded_from_plain_english_chat",
    "dbmfe_currency_policy_response",
    "mfeh_translation_gate_response",
    "tax_specialist_action_response",
}
GATE_EFFECT_KEYS = {
    "dbmfe_currency_gate_effect",
    "mfeh_translation_gate_effect",
    "tax_gate_effect",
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
    "owner_decisions_recorded",
    "dbmfe_unhedged_fit_accepted_for_future_consideration",
    "mfeh_translation_review_approved",
    "tax_specialist_action_acknowledged",
    "all_other_gates_preserved",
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


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _safe_relative_path(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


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


def _validate_owner_responses(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("owner_responses_object_required")
        return
    _schema_issues(issues, label="owner_responses", actual=set(value), required=OWNER_RESPONSE_KEYS)
    if value.get("recorded_from_plain_english_chat") is not True:
        issues.append("owner_responses_plain_english_chat_invalid")
    if value.get("dbmfe_currency_policy_response") != "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE":
        issues.append("dbmfe_currency_policy_response_invalid")
    if value.get("mfeh_translation_gate_response") != "APPROVE_TRANSLATION_REVIEW_GATE":
        issues.append("mfeh_translation_gate_response_invalid")
    if value.get("tax_specialist_action_response") != "OWNER_ACKNOWLEDGES_TAX_SPECIALIST_ACTION_REQUIRED":
        issues.append("tax_specialist_action_response_invalid")


def _validate_gate_effects(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("gate_effects_object_required")
        return
    _schema_issues(issues, label="gate_effects", actual=set(value), required=GATE_EFFECT_KEYS)
    expected = {
        "dbmfe_currency_gate_effect": "MAY_PASS_CURRENCY_FIT_IN_DOWNSTREAM_GATE_NO_SELECTION",
        "mfeh_translation_gate_effect": "MAY_BUILD_CONTROLLED_TRANSLATION_REVIEW_NO_LEGAL_EQUIVALENCE",
        "tax_gate_effect": "SPECIALIST_REQUEST_ACTION_ACKNOWLEDGED_TAX_GATE_STILL_BLOCKED",
    }
    for key, expected_value in expected.items():
        if value.get(key) != expected_value:
            issues.append(f"{key}_invalid")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "OWNER_DECISIONS_RECORDED_RESEARCH_GATE_EFFECTS_ONLY":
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
        "owner_decisions_recorded",
        "dbmfe_unhedged_fit_accepted_for_future_consideration",
        "mfeh_translation_review_approved",
        "tax_specialist_action_acknowledged",
        "all_other_gates_preserved",
        "capital_authority_absent",
    }
    expected_false = {"candidate_admission_or_allocation"}
    for key in expected_true:
        if value.get(key) is not True:
            issues.append(f"quality_control_{key}_should_be_true")
    for key in expected_false:
        if value.get(key) is not False:
            issues.append(f"quality_control_{key}_should_be_false")


def validate_owner_decision_receipt(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
    _validate_owner_responses(issues, payload.get("owner_responses"))
    _validate_gate_effects(issues, payload.get("gate_effects"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    next_actions = payload.get("next_actions")
    if not isinstance(next_actions, list) or len(next_actions) < 3 or any(not _text(item) for item in next_actions):
        issues.append("next_actions_invalid")
    return tuple(issues)


def load_owner_decision_receipt(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_owner_decision_receipt(payload)
    if issues:
        raise ValueError(f"invalid owner decision receipt: {issues}")
    return payload


def summarize_owner_decision_receipt(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_owner_decision_receipt(path)
    responses = payload["owner_responses"]
    interpretation = payload["interpretation"]
    return {
        "status": payload["status"],
        "dbmfe_currency_policy_response": responses["dbmfe_currency_policy_response"],
        "mfeh_translation_gate_response": responses["mfeh_translation_gate_response"],
        "tax_specialist_action_response": responses["tax_specialist_action_response"],
        "exact_product_selected": interpretation["exact_product_selected"],
        "candidate_admission_granted": interpretation["candidate_admission_granted"],
        "capital_authority_present": interpretation["capital_authority_present"],
    }
