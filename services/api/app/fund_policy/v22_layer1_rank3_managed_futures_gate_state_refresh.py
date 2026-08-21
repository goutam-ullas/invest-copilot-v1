"""Validation for the V22 Rank 3 managed-futures gate-state refresh."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT / "docs/fund/v22-layer1-rank3-managed-futures-gate-state-refresh-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_managed_futures_gate_state_refresh"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "managed_futures_rank3_gate_state_refreshed_no_selection"

AUTHORITY = {
    "gate_state_refresh": True,
    "owner_decision_integration": True,
    "next_due_diligence_priority_assignment": True,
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

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "generated_at",
    "owner_profile_id",
    "status",
    "authority",
    "input_references",
    "applications",
    "queue_decision",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "prior_exact_selection_rubric",
    "owner_decision_receipt",
    "dbmfe_currency_gate_update",
    "dbmfe_execution_nav_deviation_plan",
    "mfeh_controlled_translation_review",
    "mfeh_identity_reconciliation",
    "mfeh_execution_nav_deviation_plan",
    "mfeh_schedule_activation_owner_authorization",
    "managed_futures_tax_evidence_request",
    "managed_futures_tax_deferral_owner_direction",
    "managed_futures_forward_ledger_preregistration",
}
APPLICATION_KEYS = {
    "subject_id",
    "symbol",
    "isin",
    "gate_results",
    "blocking_open_gates",
    "overall_status",
    "exact_product_selected",
}
GATE_KEYS = {"gate_id", "status", "evidence_basis", "selection_blocking"}
QUEUE_DECISION_KEYS = {
    "rank3_lane_status",
    "next_workstream_priority",
    "reason",
    "capital_authority_present",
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
    "owner_decisions_integrated",
    "performance_or_return_inputs_used",
    "dbmfe_currency_gate_cleared",
    "mfeh_document_hard_block_reduced_for_research",
    "mfeh_identity_gate_cleared",
    "mfeh_execution_nav_plan_bound",
    "mfeh_schedule_activation_approved",
    "mfeh_registry_preflight_passed",
    "tax_gate_still_blocked",
    "tax_specialist_review_deferred_by_owner",
    "execution_gate_still_blocked",
    "forward_ledger_rules_sealed",
    "both_subjects_unselected",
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
ALLOWED_GATE_STATUSES = {"PASS", "PASS_FOR_RESEARCH_ONLY", "DEFER_BLOCKING", "DEFER_NONBLOCKING"}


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


def _validate_applications(issues: list[str], value: Any) -> None:
    if not isinstance(value, list) or len(value) != 2:
        issues.append("applications_count_invalid")
        return
    subject_ids = set()
    for index, app in enumerate(value):
        if not isinstance(app, Mapping):
            issues.append(f"application_{index}_object_required")
            continue
        _schema_issues(issues, label=f"application_{index}", actual=set(app), required=APPLICATION_KEYS)
        subject_ids.add(app.get("subject_id"))
        if app.get("exact_product_selected") is not False:
            issues.append(f"application_{index}_exact_product_selected_forbidden")
        gates = app.get("gate_results")
        if not isinstance(gates, list) or len(gates) < 7:
            issues.append(f"application_{index}_gate_count_invalid")
        else:
            gate_map: dict[Any, Mapping[str, Any]] = {}
            for gate_index, gate in enumerate(gates):
                if not isinstance(gate, Mapping):
                    issues.append(f"application_{index}_gate_{gate_index}_object_required")
                    continue
                _schema_issues(issues, label=f"application_{index}_gate_{gate_index}", actual=set(gate), required=GATE_KEYS)
                gate_map[gate.get("gate_id")] = gate
                if gate.get("status") not in ALLOWED_GATE_STATUSES:
                    issues.append(f"application_{index}_gate_{gate_index}_status_invalid")
            forward_gate = gate_map.get("forward_ledger_readiness")
            if not isinstance(forward_gate, Mapping):
                issues.append(f"application_{index}_forward_ledger_gate_missing")
            else:
                if forward_gate.get("status") != "PASS_FOR_RESEARCH_ONLY":
                    issues.append(f"application_{index}_forward_ledger_gate_status_invalid")
                if forward_gate.get("selection_blocking") is not False:
                    issues.append(f"application_{index}_forward_ledger_gate_must_not_block")
        if not isinstance(app.get("blocking_open_gates"), list) or not app["blocking_open_gates"]:
            issues.append(f"application_{index}_blocking_open_gates_invalid")
        elif "forward_ledger_readiness" in app["blocking_open_gates"]:
            issues.append(f"application_{index}_forward_ledger_blocker_should_be_cleared")
        if not _text(app.get("overall_status")):
            issues.append(f"application_{index}_overall_status_required")
    if subject_ids != {"managed-futures-imgp-r-eur", "managed-futures-imgp-mfeh"}:
        issues.append("application_subject_ids_invalid")


def _validate_queue(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("queue_decision_object_required")
        return
    _schema_issues(issues, label="queue_decision", actual=set(value), required=QUEUE_DECISION_KEYS)
    if value.get("rank3_lane_status") != "CONTINUE_DUE_DILIGENCE_NO_EXACT_PRODUCT_SELECTED":
        issues.append("queue_rank3_lane_status_invalid")
    if value.get("next_workstream_priority") != "MANAGED_FUTURES_EXECUTION_EVIDENCE_TAX_REVIEW_DEFERRED":
        issues.append("queue_next_workstream_priority_invalid")
    if value.get("capital_authority_present") is not False:
        issues.append("queue_capital_authority_present_invalid")
    if not _text(value.get("reason")):
        issues.append("queue_reason_required")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "OWNER_DECISIONS_INTEGRATED_NO_SELECTION":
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
        "owner_decisions_integrated",
        "dbmfe_currency_gate_cleared",
        "mfeh_document_hard_block_reduced_for_research",
        "mfeh_identity_gate_cleared",
        "mfeh_execution_nav_plan_bound",
        "mfeh_schedule_activation_approved",
        "mfeh_registry_preflight_passed",
        "tax_gate_still_blocked",
        "tax_specialist_review_deferred_by_owner",
        "execution_gate_still_blocked",
        "forward_ledger_rules_sealed",
        "both_subjects_unselected",
        "capital_authority_absent",
    }
    for key in expected_true:
        if value.get(key) is not True:
            issues.append(f"quality_control_{key}_should_be_true")
    if value.get("performance_or_return_inputs_used") is not False:
        issues.append("quality_control_performance_or_return_inputs_used_should_be_false")


def validate_gate_state_refresh(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
    refs = payload.get("input_references")
    if not isinstance(refs, Mapping):
        issues.append("input_references_object_required")
    else:
        if set(refs) != REQUIRED_INPUT_REFERENCES:
            _schema_issues(issues, label="input_references", actual=set(refs), required=REQUIRED_INPUT_REFERENCES)
        for name, ref in refs.items():
            _validate_reference(issues, str(name), ref)
    _validate_applications(issues, payload.get("applications"))
    _validate_queue(issues, payload.get("queue_decision"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    next_actions = payload.get("next_actions")
    if not isinstance(next_actions, list) or len(next_actions) < 3 or any(not _text(item) for item in next_actions):
        issues.append("next_actions_invalid")
    return tuple(issues)


def load_gate_state_refresh(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_gate_state_refresh(payload)
    if issues:
        raise ValueError(f"invalid managed-futures gate-state refresh: {issues}")
    return payload


def summarize_gate_state_refresh(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_gate_state_refresh(path)
    return {
        "status": payload["status"],
        "next_workstream_priority": payload["queue_decision"]["next_workstream_priority"],
        "exact_product_selected": payload["interpretation"]["exact_product_selected"],
        "candidate_admission_granted": payload["interpretation"]["candidate_admission_granted"],
        "capital_authority_present": payload["interpretation"]["capital_authority_present"],
    }
