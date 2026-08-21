"""Validation for the V22 Rank 3 managed-futures tax-deferral direction.

The owner direction defers specialist tax review so research can continue on
pre-tax execution evidence. It does not create tax advice, after-tax ranking,
vehicle-specific admission, product selection, allocation, orders or trades.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-layer1-rank3-managed-futures-tax-deferral-owner-direction-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_managed_futures_tax_deferral_owner_direction"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "tax_specialist_review_deferred_pre_tax_research_only_no_selection"

AUTHORITY = {
    "owner_tax_deferral_direction_recording": True,
    "active_workstream_reprioritization": True,
    "pre_tax_research_continuation": True,
    "historical_performance_claim": False,
    "return_ranking": False,
    "after_tax_candidate_ranking": False,
    "tax_advice_claim": False,
    "tax_gate_pass": False,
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
    "tax_specialist_review_deferred_not_waived": True,
    "tax_gate_remains_unsatisfied": True,
    "pre_tax_and_clearly_labeled_provisional_sensitivity_only": True,
    "after_tax_ranking_blocked": True,
    "vehicle_specific_tax_admission_blocked": True,
    "execution_evidence_may_continue": True,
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
    "owner_direction",
    "tax_boundary",
    "workstream_effect",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "managed_futures_tax_evidence_request",
    "owner_decision_receipt",
    "managed_futures_forward_ledger_preregistration",
    "execution_evidence_schedule",
}
OWNER_DIRECTION_KEYS = {
    "recorded_from_plain_english_chat",
    "owner_instruction",
    "specialist_review_deferred",
    "deferred_not_cancelled",
    "assumption_scope",
}
TAX_BOUNDARY_KEYS = {
    "specialist_confirmed",
    "tax_advice_claimed",
    "after_tax_candidate_ranking_authorized",
    "vehicle_specific_tax_admission_authorized",
    "tax_gate_passed",
    "allowed_while_deferred",
    "blocked_while_deferred",
    "reopen_triggers",
}
WORKSTREAM_KEYS = {
    "active_priority",
    "inactive_priority",
    "allowed_next_work",
    "forbidden_next_work",
}
INTERPRETATION_KEYS = {
    "result_label",
    "tax_specialist_review_deferred",
    "tax_gate_satisfied",
    "after_tax_candidate_ranking_made",
    "exact_product_selected",
    "candidate_admission_granted",
    "learning_pilot_authorized",
    "capital_authority_present",
    "primary_takeaways",
    "remaining_blockers",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "owner_direction_recorded",
    "tax_specialist_review_deferred",
    "tax_advice_claimed",
    "tax_gate_passed",
    "after_tax_candidate_ranking_made",
    "vehicle_specific_tax_admission_authorized",
    "candidate_admission_or_allocation",
    "execution_evidence_work_may_continue",
    "capital_authority_absent",
}
CAPITAL_AUTHORITY_KEYS = {
    "historical_performance_claim",
    "return_ranking",
    "after_tax_candidate_ranking",
    "tax_advice_claim",
    "tax_gate_pass",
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


def _validate_text_list(issues: list[str], label: str, value: Any, *, minimum: int = 1) -> None:
    if not isinstance(value, list) or len(value) < minimum or any(not _text(item) for item in value):
        issues.append(f"{label}_invalid")


def _validate_owner_direction(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("owner_direction_object_required")
        return
    _schema_issues(issues, label="owner_direction", actual=set(value), required=OWNER_DIRECTION_KEYS)
    if value.get("recorded_from_plain_english_chat") is not True:
        issues.append("owner_direction_plain_english_chat_invalid")
    if value.get("owner_instruction") != "DEFER_SPECIALIST_TAX_REVIEW_AND_CONTINUE_PRE_TAX_RESEARCH":
        issues.append("owner_instruction_invalid")
    if value.get("specialist_review_deferred") is not True:
        issues.append("owner_direction_specialist_review_deferred_must_be_true")
    if value.get("deferred_not_cancelled") is not True:
        issues.append("owner_direction_deferred_not_cancelled_must_be_true")
    if not _text(value.get("assumption_scope")):
        issues.append("owner_direction_assumption_scope_required")


def _validate_tax_boundary(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("tax_boundary_object_required")
        return
    _schema_issues(issues, label="tax_boundary", actual=set(value), required=TAX_BOUNDARY_KEYS)
    for key in (
        "specialist_confirmed",
        "tax_advice_claimed",
        "after_tax_candidate_ranking_authorized",
        "vehicle_specific_tax_admission_authorized",
        "tax_gate_passed",
    ):
        if value.get(key) is not False:
            issues.append(f"tax_boundary_{key}_must_be_false")
    allowed = value.get("allowed_while_deferred")
    if not isinstance(allowed, list) or "pre_tax_research_reporting" not in allowed:
        issues.append("tax_boundary_allowed_while_deferred_invalid")
    blocked = value.get("blocked_while_deferred")
    required_blocked = {
        "after_tax_candidate_ranking",
        "vehicle_specific_tax_admission",
        "tax_advice_claims",
    }
    if not isinstance(blocked, list) or not required_blocked <= set(blocked):
        issues.append("tax_boundary_blocked_while_deferred_invalid")
    _validate_text_list(issues, "tax_boundary_reopen_triggers", value.get("reopen_triggers"), minimum=3)


def _validate_workstream_effect(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("workstream_effect_object_required")
        return
    _schema_issues(issues, label="workstream_effect", actual=set(value), required=WORKSTREAM_KEYS)
    if value.get("active_priority") != "MANAGED_FUTURES_EXECUTION_EVIDENCE_TAX_REVIEW_DEFERRED":
        issues.append("workstream_active_priority_invalid")
    if value.get("inactive_priority") != "SPECIALIST_TAX_REVIEW_UNTIL_OWNER_REOPENS":
        issues.append("workstream_inactive_priority_invalid")
    _validate_text_list(issues, "workstream_allowed_next_work", value.get("allowed_next_work"), minimum=2)
    forbidden = value.get("forbidden_next_work")
    required_forbidden = {"after_tax_ranking", "exact_product_selection", "allocation", "orders", "trades"}
    if not isinstance(forbidden, list) or not required_forbidden <= set(forbidden):
        issues.append("workstream_forbidden_next_work_invalid")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "TAX_REVIEW_DEFERRED_PRE_TAX_RESEARCH_CONTINUES":
        issues.append("interpretation_result_label_invalid")
    if value.get("tax_specialist_review_deferred") is not True:
        issues.append("interpretation_tax_specialist_review_deferred_must_be_true")
    for key in (
        "tax_gate_satisfied",
        "after_tax_candidate_ranking_made",
        "exact_product_selected",
        "candidate_admission_granted",
        "learning_pilot_authorized",
        "capital_authority_present",
    ):
        if value.get(key) is not False:
            issues.append(f"interpretation_{key}_must_be_false")
    for key in ("primary_takeaways", "remaining_blockers"):
        _validate_text_list(issues, f"interpretation_{key}", value.get(key), minimum=3)


def _validate_quality(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("quality_controls_object_required")
        return
    _schema_issues(issues, label="quality_controls", actual=set(value), required=QUALITY_CONTROL_KEYS)
    expected_true = {
        "input_hashes_recorded",
        "owner_direction_recorded",
        "tax_specialist_review_deferred",
        "execution_evidence_work_may_continue",
        "capital_authority_absent",
    }
    expected_false = {
        "tax_advice_claimed",
        "tax_gate_passed",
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


def validate_tax_deferral_owner_direction(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
    if payload.get("policy") != POLICY:
        issues.append("policy_changed")
    _validate_authority(issues, payload)
    refs = payload.get("input_references")
    if not isinstance(refs, Mapping):
        issues.append("input_references_object_required")
    else:
        if set(refs) != REQUIRED_INPUT_REFERENCES:
            _schema_issues(issues, label="input_references", actual=set(refs), required=REQUIRED_INPUT_REFERENCES)
        for name, ref in refs.items():
            _validate_reference(issues, str(name), ref)
    _validate_owner_direction(issues, payload.get("owner_direction"))
    _validate_tax_boundary(issues, payload.get("tax_boundary"))
    _validate_workstream_effect(issues, payload.get("workstream_effect"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    next_actions = payload.get("next_actions")
    if not isinstance(next_actions, list) or len(next_actions) < 3 or any(not _text(item) for item in next_actions):
        issues.append("next_actions_invalid")
    return tuple(issues)


def load_tax_deferral_owner_direction(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_tax_deferral_owner_direction(payload)
    if issues:
        raise ValueError(f"invalid managed-futures tax-deferral owner direction: {issues}")
    return payload


def summarize_tax_deferral_owner_direction(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_tax_deferral_owner_direction(path)
    return {
        "status": payload["status"],
        "active_priority": payload["workstream_effect"]["active_priority"],
        "tax_specialist_review_deferred": payload["interpretation"]["tax_specialist_review_deferred"],
        "tax_gate_satisfied": payload["interpretation"]["tax_gate_satisfied"],
        "exact_product_selected": payload["interpretation"]["exact_product_selected"],
        "capital_authority_present": payload["interpretation"]["capital_authority_present"],
    }
