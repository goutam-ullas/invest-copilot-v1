"""Validation for V22 Rank 3 managed-futures exact-selection rubric.

The rubric applies non-return gates to DBMFE and MFEH after document binding
and semantic review. It may prioritize next due-diligence work, but it cannot
select a product, admit a candidate, allocate, or authorize trades.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-layer1-rank3-managed-futures-exact-selection-rubric-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_managed_futures_exact_selection_rubric"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "non_return_exact_selection_rubric_applied_no_product_selected"

AUTHORITY = {
    "non_return_exact_selection_rubric_design": True,
    "non_return_gate_application": True,
    "next_due_diligence_priority_assignment": True,
    "historical_performance_claim": False,
    "return_ranking": False,
    "after_tax_candidate_ranking": False,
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
    "rubric_uses_non_return_evidence_only": True,
    "short_history_is_confidence_constraint_not_standalone_rejection": True,
    "document_identity_tax_execution_gates_can_block_selection": True,
    "currency_hedge_fit_requires_owner_policy_decision": True,
    "daily_quote_bars_are_not_executable_liquidity_evidence": True,
    "mfeh_english_kid_blocker_is_hard_document_blocker": True,
    "dbmfe_can_be_prioritized_without_being_selected": True,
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
    "rubric",
    "applications",
    "queue_decision",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "rank3_intake",
    "official_document_binding",
    "semantic_review",
}
RUBRIC_KEYS = {
    "rubric_version",
    "performance_or_return_inputs_used",
    "gates",
    "decision_rule",
}
GATE_KEYS = {
    "gate_id",
    "name",
    "required_for_exact_selection",
    "allowed_statuses_for_selection",
    "evidence_inputs",
    "rationale",
}
APPLICATION_KEYS = {
    "subject_id",
    "symbol",
    "isin",
    "standing",
    "gate_results",
    "hard_blocks",
    "defer_items",
    "passes",
    "overall_status",
    "exact_product_selected",
}
GATE_RESULT_KEYS = {
    "gate_id",
    "status",
    "evidence_basis",
    "selection_blocking",
}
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
    "performance_or_return_inputs_used",
    "rubric_pre_registered_before_any_rank3_return_comparison",
    "mfeh_hard_document_block_preserved",
    "dbmfe_prioritized_but_not_selected",
    "both_subjects_unselected",
    "no_candidate_admission_or_allocation",
    "capital_authority_absent",
}
CAPITAL_AUTHORITY_KEYS = {
    "historical_performance_claim",
    "return_ranking",
    "after_tax_candidate_ranking",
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
GATE_STATUSES = {"PASS", "DEFER", "HARD_BLOCK"}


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


def _validate_rubric(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("rubric_object_required")
        return
    _schema_issues(issues, label="rubric", actual=set(value), required=RUBRIC_KEYS)
    if value.get("performance_or_return_inputs_used") is not False:
        issues.append("rubric_used_returns")
    gates = value.get("gates")
    if not isinstance(gates, list) or len(gates) < 7:
        issues.append("rubric_gates_insufficient")
        return
    gate_ids = set()
    for index, gate in enumerate(gates):
        if not isinstance(gate, Mapping):
            issues.append(f"rubric_gate_{index}_object_required")
            continue
        _schema_issues(issues, label=f"rubric_gate_{index}", actual=set(gate), required=GATE_KEYS)
        gate_ids.add(gate.get("gate_id"))
        if not isinstance(gate.get("required_for_exact_selection"), bool):
            issues.append(f"rubric_gate_{index}_required_bool_missing")
        if not isinstance(gate.get("allowed_statuses_for_selection"), list) or "PASS" not in gate["allowed_statuses_for_selection"]:
            issues.append(f"rubric_gate_{index}_allowed_statuses_invalid")
        if not isinstance(gate.get("evidence_inputs"), list) or not gate["evidence_inputs"]:
            issues.append(f"rubric_gate_{index}_evidence_inputs_required")
        for key in ("gate_id", "name", "rationale"):
            if not _text(gate.get(key)):
                issues.append(f"rubric_gate_{index}_{key}_required")
    required_gate_ids = {
        "document_availability",
        "identity_reconciliation",
        "currency_hedge_fit",
        "risk_disclosure_fit",
        "cost_tax_fit",
        "execution_liquidity_fit",
        "history_evidence_fit",
    }
    if not required_gate_ids <= gate_ids:
        issues.append("rubric_required_gate_ids_missing")
    if not _text(value.get("decision_rule")):
        issues.append("rubric_decision_rule_required")


def _validate_application(issues: list[str], index: int, value: Any) -> None:
    label = f"application_{index}"
    if not isinstance(value, Mapping):
        issues.append(f"{label}_object_required")
        return
    _schema_issues(issues, label=label, actual=set(value), required=APPLICATION_KEYS)
    if value.get("standing") != "unselected_due_diligence_subject":
        issues.append(f"{label}_standing_invalid")
    if value.get("subject_id") not in {"managed-futures-imgp-r-eur", "managed-futures-imgp-mfeh"}:
        issues.append(f"{label}_subject_id_invalid")
    if value.get("exact_product_selected") is not False:
        issues.append(f"{label}_exact_product_selected_forbidden")
    gate_results = value.get("gate_results")
    if not isinstance(gate_results, list) or len(gate_results) < 7:
        issues.append(f"{label}_gate_results_insufficient")
        return
    hard_blocks = 0
    defers = 0
    passes = 0
    for gate_index, gate in enumerate(gate_results):
        if not isinstance(gate, Mapping):
            issues.append(f"{label}_gate_{gate_index}_object_required")
            continue
        _schema_issues(issues, label=f"{label}_gate_{gate_index}", actual=set(gate), required=GATE_RESULT_KEYS)
        if gate.get("status") not in GATE_STATUSES:
            issues.append(f"{label}_gate_{gate_index}_status_invalid")
        if not _text(gate.get("gate_id")) or not _text(gate.get("evidence_basis")):
            issues.append(f"{label}_gate_{gate_index}_identity_required")
        if not isinstance(gate.get("selection_blocking"), bool):
            issues.append(f"{label}_gate_{gate_index}_blocking_bool_required")
        hard_blocks += 1 if gate.get("status") == "HARD_BLOCK" else 0
        defers += 1 if gate.get("status") == "DEFER" else 0
        passes += 1 if gate.get("status") == "PASS" else 0
    if len(value.get("hard_blocks") or []) != hard_blocks:
        issues.append(f"{label}_hard_block_count_mismatch")
    if len(value.get("defer_items") or []) != defers:
        issues.append(f"{label}_defer_count_mismatch")
    if value.get("passes") != passes:
        issues.append(f"{label}_pass_count_mismatch")
    if value.get("subject_id") == "managed-futures-imgp-r-eur":
        if value.get("overall_status") != "PRIORITIZE_NEXT_GATES_NOT_SELECTED":
            issues.append("dbmfe_overall_status_invalid")
        if hard_blocks != 0 or defers < 3:
            issues.append("dbmfe_gate_counts_invalid")
    if value.get("subject_id") == "managed-futures-imgp-mfeh":
        if value.get("overall_status") != "HARD_BLOCKED_NOT_SELECTED":
            issues.append("mfeh_overall_status_invalid")
        if hard_blocks < 1:
            issues.append("mfeh_hard_block_missing")


def _validate_queue_decision(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("queue_decision_object_required")
        return
    _schema_issues(issues, label="queue_decision", actual=set(value), required=QUEUE_DECISION_KEYS)
    if value.get("rank3_lane_status") != "CONTINUE_DUE_DILIGENCE_NO_EXACT_PRODUCT_SELECTED":
        issues.append("queue_decision_lane_status_invalid")
    if value.get("next_workstream_priority") != "DBMFE_FIRST_NONRETURN_GATES":
        issues.append("queue_decision_priority_invalid")
    if value.get("capital_authority_present") is not False:
        issues.append("queue_decision_capital_authority_present")
    if not _text(value.get("reason")):
        issues.append("queue_decision_reason_required")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "NON_RETURN_RUBRIC_APPLIED_NO_EXACT_PRODUCT_SELECTED":
        issues.append("interpretation_result_label_invalid")
    for key in ("exact_product_selected", "candidate_admission_granted", "learning_pilot_authorized", "capital_authority_present"):
        if value.get(key) is not False:
            issues.append(f"interpretation_{key}_must_be_false")
    if not isinstance(value.get("primary_takeaways"), list) or len(value["primary_takeaways"]) < 3:
        issues.append("interpretation_primary_takeaways_insufficient")
    if not isinstance(value.get("remaining_blockers"), list) or len(value["remaining_blockers"]) < 4:
        issues.append("interpretation_remaining_blockers_insufficient")


def _validate_quality(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("quality_controls_object_required")
        return
    _schema_issues(issues, label="quality_controls", actual=set(value), required=QUALITY_CONTROL_KEYS)
    for key in QUALITY_CONTROL_KEYS:
        expected = False if key == "performance_or_return_inputs_used" else True
        if value.get(key) is not expected:
            issues.append(f"quality_control_{key}_invalid")


def validate_exact_selection_rubric(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
    _validate_rubric(issues, payload.get("rubric"))
    applications = payload.get("applications")
    if not isinstance(applications, list) or len(applications) != 2:
        issues.append("applications_count_invalid")
    else:
        for index, application in enumerate(applications):
            _validate_application(issues, index, application)
    _validate_queue_decision(issues, payload.get("queue_decision"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    if not isinstance(payload.get("next_actions"), list) or not payload.get("next_actions"):
        issues.append("next_actions_required")
    return tuple(sorted(set(issues)))


def load_exact_selection_rubric(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("V22 Rank 3 exact-selection rubric receipt must be a JSON object")
    return payload


def summarize_exact_selection_rubric(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_exact_selection_rubric(path)
    issues = validate_exact_selection_rubric(payload)
    if issues:
        raise ValueError("; ".join(issues))
    applications = {item["subject_id"]: item for item in payload["applications"]}
    return {
        "status": payload["status"],
        "next_workstream_priority": payload["queue_decision"]["next_workstream_priority"],
        "dbmfe_overall_status": applications["managed-futures-imgp-r-eur"]["overall_status"],
        "mfeh_overall_status": applications["managed-futures-imgp-mfeh"]["overall_status"],
        "exact_product_selected": payload["interpretation"]["exact_product_selected"],
        "candidate_admission_granted": payload["interpretation"]["candidate_admission_granted"],
        "capital_authority_present": payload["interpretation"]["capital_authority_present"],
    }
