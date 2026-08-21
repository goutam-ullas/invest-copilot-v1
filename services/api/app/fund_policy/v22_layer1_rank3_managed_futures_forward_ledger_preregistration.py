"""Validation for the V22 Rank 3 managed-futures forward-ledger preregistration.

The artifact freezes the benchmark, funding, cost, maturity and
course-correction rules that would govern a future learning pilot. It does not
start a ledger, select a product, admit a candidate, allocate, order or trade.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-layer1-rank3-managed-futures-forward-ledger-preregistration-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_managed_futures_forward_ledger_preregistration"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "managed_futures_forward_ledger_rules_preregistered_no_pilot_no_selection"

AUTHORITY = {
    "forward_ledger_rule_preregistration": True,
    "benchmark_rule_design": True,
    "funding_cost_course_correction_rule_design": True,
    "pilot_readiness_blocker_reduction": True,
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
    "ledger_starts_only_after_exact_selection_and_owner_pilot_authorization": True,
    "prospective_hash_bound_evidence_required": True,
    "no_historical_backtest_admission": True,
    "tax_confirmation_required_before_after_tax_measurement": True,
    "execution_gate_required_before_pilot": True,
    "benchmark_funding_cost_rules_frozen_before_outcome_access": True,
    "course_correction_uses_objective_triggers_not_panic": True,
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
    "candidate_scope",
    "activation_requirements",
    "benchmark_protocol",
    "funding_and_sizing_protocol",
    "cost_and_tax_protocol",
    "measurement_schedule",
    "course_correction_protocol",
    "falsification_and_stop_review_protocol",
    "publication_and_privacy",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "exact_selection_rubric",
    "owner_decision_receipt",
    "dbmfe_execution_nav_deviation_plan",
    "mfeh_execution_nav_deviation_plan",
    "mfeh_schedule_activation_owner_authorization",
    "managed_futures_tax_evidence_request",
    "execution_evidence_schedule",
    "fund_market_data_registry",
}
CANDIDATE_SCOPE_KEYS = {
    "scope_status",
    "subjects",
    "exact_product_selected",
    "candidate_admission_granted",
    "learning_pilot_authorized",
}
SUBJECT_KEYS = {
    "subject_id",
    "symbol",
    "isin",
    "share_class",
    "currency_and_hedge_status",
    "research_standing",
}
ACTIVATION_KEYS = {
    "current_state",
    "required_before_ledger_start",
    "forbidden_before_activation",
}
CURRENT_STATE_KEYS = {
    "exact_product_selected",
    "owner_learning_pilot_authorized",
    "capital_amount_or_risk_point_approved",
    "tax_gate_confirmed",
    "execution_gate_satisfied",
    "forward_ledger_rules_sealed",
}
BENCHMARK_KEYS = {
    "primary_benchmark_rule",
    "context_benchmarks",
    "relative_measurement_rule",
    "freeze_timing",
    "outcome_access_boundary",
}
FUNDING_KEYS = {
    "initial_weight_rule",
    "funding_source_rule",
    "sizing_rule",
    "cash_drag_rule",
    "owner_reapproval_required_for",
}
COST_TAX_KEYS = {
    "cost_fields",
    "execution_cost_rule",
    "tax_measurement_rule",
    "blocked_until_tax_confirmation",
    "allowed_before_tax_confirmation",
}
MEASUREMENT_KEYS = {
    "pre_pilot_inputs",
    "pilot_ledger_fields",
    "cadence",
    "maturity_labels",
    "forward_evidence_use",
}
MATURITY_LABEL_KEYS = {"label", "requirements", "admission_effect"}
COURSE_KEYS = {
    "review_cadence",
    "objective_review_triggers",
    "forbidden_triggers",
    "allowed_decisions",
    "change_control",
}
FALSIFICATION_KEYS = {
    "hard_process_failures",
    "research_kill_or_pause_conditions",
    "pilot_stop_or_reduce_conditions",
    "review_disposition_rule",
}
PUBLICATION_KEYS = {
    "private_inputs",
    "public_outputs",
    "raw_private_rows_published",
    "performance_publication_before_pilot",
}
INTERPRETATION_KEYS = {
    "result_label",
    "forward_ledger_rules_sealed",
    "ledger_activated",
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
    "exact_product_selected",
    "candidate_admission_or_allocation",
    "benchmark_rule_bound",
    "funding_rule_bound",
    "cost_tax_rule_bound",
    "course_correction_rule_bound",
    "tax_gate_still_blocked",
    "execution_gate_still_blocked",
    "ledger_activation_authority_absent",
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


def _validate_candidate_scope(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("candidate_scope_object_required")
        return
    _schema_issues(issues, label="candidate_scope", actual=set(value), required=CANDIDATE_SCOPE_KEYS)
    if value.get("scope_status") != "two_unselected_due_diligence_subjects":
        issues.append("candidate_scope_status_invalid")
    for key in ("exact_product_selected", "candidate_admission_granted", "learning_pilot_authorized"):
        if value.get(key) is not False:
            issues.append(f"candidate_scope_{key}_must_be_false")
    subjects = value.get("subjects")
    if not isinstance(subjects, list) or len(subjects) != 2:
        issues.append("candidate_scope_subject_count_invalid")
        return
    subject_ids = set()
    for index, subject in enumerate(subjects):
        if not isinstance(subject, Mapping):
            issues.append(f"candidate_scope_subject_{index}_object_required")
            continue
        _schema_issues(issues, label=f"candidate_scope_subject_{index}", actual=set(subject), required=SUBJECT_KEYS)
        subject_ids.add(subject.get("subject_id"))
        if subject.get("research_standing") != "active_research_not_selected":
            issues.append(f"candidate_scope_subject_{index}_standing_invalid")
    if subject_ids != {"managed-futures-imgp-r-eur", "managed-futures-imgp-mfeh"}:
        issues.append("candidate_scope_subject_ids_invalid")


def _validate_activation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("activation_requirements_object_required")
        return
    _schema_issues(issues, label="activation_requirements", actual=set(value), required=ACTIVATION_KEYS)
    state = value.get("current_state")
    if not isinstance(state, Mapping):
        issues.append("activation_current_state_object_required")
    else:
        _schema_issues(issues, label="activation_current_state", actual=set(state), required=CURRENT_STATE_KEYS)
        for key in CURRENT_STATE_KEYS - {"forward_ledger_rules_sealed"}:
            if state.get(key) is not False:
                issues.append(f"activation_current_state_{key}_must_be_false")
        if state.get("forward_ledger_rules_sealed") is not True:
            issues.append("activation_current_state_forward_ledger_rules_sealed_must_be_true")
    required = value.get("required_before_ledger_start")
    required_items = {
        "exact_product_selection",
        "explicit_owner_learning_pilot_authorization",
        "owner_capital_amount_or_risk_point",
        "authenticated_vehicle_specific_tax_review",
        "execution_nav_deviation_gate_review",
    }
    if not isinstance(required, list) or not required_items <= set(required):
        issues.append("activation_required_before_ledger_start_invalid")
    forbidden = value.get("forbidden_before_activation")
    forbidden_items = {"allocation", "deployment", "orders", "trades"}
    if not isinstance(forbidden, list) or not forbidden_items <= set(forbidden):
        issues.append("activation_forbidden_before_activation_invalid")


def _validate_list_of_text(issues: list[str], label: str, value: Any, *, minimum: int = 1) -> None:
    if not isinstance(value, list) or len(value) < minimum or any(not _text(item) for item in value):
        issues.append(f"{label}_invalid")


def _validate_protocols(payload: Mapping[str, Any], issues: list[str]) -> None:
    benchmark = payload.get("benchmark_protocol")
    if not isinstance(benchmark, Mapping):
        issues.append("benchmark_protocol_object_required")
    else:
        _schema_issues(issues, label="benchmark_protocol", actual=set(benchmark), required=BENCHMARK_KEYS)
        if "owner-selected V22 base frontier point" not in str(benchmark.get("primary_benchmark_rule")):
            issues.append("benchmark_primary_rule_invalid")
        _validate_list_of_text(issues, "benchmark_context_benchmarks", benchmark.get("context_benchmarks"), minimum=2)
        for key in ("relative_measurement_rule", "freeze_timing", "outcome_access_boundary"):
            if not _text(benchmark.get(key)):
                issues.append(f"benchmark_{key}_required")

    funding = payload.get("funding_and_sizing_protocol")
    if not isinstance(funding, Mapping):
        issues.append("funding_and_sizing_protocol_object_required")
    else:
        _schema_issues(issues, label="funding_and_sizing_protocol", actual=set(funding), required=FUNDING_KEYS)
        for key in ("initial_weight_rule", "funding_source_rule", "sizing_rule", "cash_drag_rule"):
            if not _text(funding.get(key)):
                issues.append(f"funding_{key}_required")
        _validate_list_of_text(issues, "funding_owner_reapproval_required_for", funding.get("owner_reapproval_required_for"), minimum=3)

    cost_tax = payload.get("cost_and_tax_protocol")
    if not isinstance(cost_tax, Mapping):
        issues.append("cost_and_tax_protocol_object_required")
    else:
        _schema_issues(issues, label="cost_and_tax_protocol", actual=set(cost_tax), required=COST_TAX_KEYS)
        _validate_list_of_text(issues, "cost_tax_cost_fields", cost_tax.get("cost_fields"), minimum=6)
        _validate_list_of_text(issues, "cost_tax_blocked_until_tax_confirmation", cost_tax.get("blocked_until_tax_confirmation"), minimum=2)
        _validate_list_of_text(issues, "cost_tax_allowed_before_tax_confirmation", cost_tax.get("allowed_before_tax_confirmation"), minimum=1)
        for key in ("execution_cost_rule", "tax_measurement_rule"):
            if not _text(cost_tax.get(key)):
                issues.append(f"cost_tax_{key}_required")


def _validate_measurement(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("measurement_schedule_object_required")
        return
    _schema_issues(issues, label="measurement_schedule", actual=set(value), required=MEASUREMENT_KEYS)
    _validate_list_of_text(issues, "measurement_pre_pilot_inputs", value.get("pre_pilot_inputs"), minimum=3)
    _validate_list_of_text(issues, "measurement_pilot_ledger_fields", value.get("pilot_ledger_fields"), minimum=8)
    if not _text(value.get("cadence")):
        issues.append("measurement_cadence_required")
    if not _text(value.get("forward_evidence_use")):
        issues.append("measurement_forward_evidence_use_required")
    labels = value.get("maturity_labels")
    if not isinstance(labels, list) or len(labels) < 4:
        issues.append("measurement_maturity_labels_invalid")
        return
    seen = set()
    for index, label in enumerate(labels):
        if not isinstance(label, Mapping):
            issues.append(f"measurement_maturity_label_{index}_object_required")
            continue
        _schema_issues(issues, label=f"measurement_maturity_label_{index}", actual=set(label), required=MATURITY_LABEL_KEYS)
        seen.add(label.get("label"))
        if label.get("admission_effect") != "none":
            issues.append(f"measurement_maturity_label_{index}_admission_effect_must_be_none")
    required_labels = {
        "pre_pilot_design_only",
        "early_pilot_monitoring",
        "provisional_operating_evidence",
        "annual_context",
    }
    if not required_labels <= seen:
        issues.append("measurement_required_maturity_labels_missing")


def _validate_course_and_falsification(payload: Mapping[str, Any], issues: list[str]) -> None:
    course = payload.get("course_correction_protocol")
    if not isinstance(course, Mapping):
        issues.append("course_correction_protocol_object_required")
    else:
        _schema_issues(issues, label="course_correction_protocol", actual=set(course), required=COURSE_KEYS)
        if not _text(course.get("review_cadence")):
            issues.append("course_review_cadence_required")
        _validate_list_of_text(issues, "course_objective_review_triggers", course.get("objective_review_triggers"), minimum=5)
        _validate_list_of_text(issues, "course_forbidden_triggers", course.get("forbidden_triggers"), minimum=3)
        _validate_list_of_text(issues, "course_allowed_decisions", course.get("allowed_decisions"), minimum=4)
        if not _text(course.get("change_control")):
            issues.append("course_change_control_required")

    falsification = payload.get("falsification_and_stop_review_protocol")
    if not isinstance(falsification, Mapping):
        issues.append("falsification_and_stop_review_protocol_object_required")
    else:
        _schema_issues(issues, label="falsification_and_stop_review_protocol", actual=set(falsification), required=FALSIFICATION_KEYS)
        for key in FALSIFICATION_KEYS:
            _validate_list_of_text(issues, f"falsification_{key}", falsification.get(key), minimum=2)


def _validate_publication(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("publication_and_privacy_object_required")
        return
    _schema_issues(issues, label="publication_and_privacy", actual=set(value), required=PUBLICATION_KEYS)
    _validate_list_of_text(issues, "publication_private_inputs", value.get("private_inputs"), minimum=2)
    _validate_list_of_text(issues, "publication_public_outputs", value.get("public_outputs"), minimum=3)
    if value.get("raw_private_rows_published") is not False:
        issues.append("publication_raw_private_rows_published_must_be_false")
    if value.get("performance_publication_before_pilot") is not False:
        issues.append("publication_performance_before_pilot_must_be_false")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "FORWARD_LEDGER_RULES_SEALED_NOT_LEDGER_ACTIVATION":
        issues.append("interpretation_result_label_invalid")
    if value.get("forward_ledger_rules_sealed") is not True:
        issues.append("interpretation_forward_ledger_rules_sealed_must_be_true")
    for key in (
        "ledger_activated",
        "exact_product_selected",
        "candidate_admission_granted",
        "learning_pilot_authorized",
        "capital_authority_present",
    ):
        if value.get(key) is not False:
            issues.append(f"interpretation_{key}_must_be_false")
    for key in ("primary_takeaways", "remaining_blockers"):
        _validate_list_of_text(issues, f"interpretation_{key}", value.get(key), minimum=3)


def _validate_quality(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("quality_controls_object_required")
        return
    _schema_issues(issues, label="quality_controls", actual=set(value), required=QUALITY_CONTROL_KEYS)
    expected_true = {
        "input_hashes_recorded",
        "benchmark_rule_bound",
        "funding_rule_bound",
        "cost_tax_rule_bound",
        "course_correction_rule_bound",
        "tax_gate_still_blocked",
        "execution_gate_still_blocked",
        "ledger_activation_authority_absent",
        "capital_authority_absent",
    }
    for key in expected_true:
        if value.get(key) is not True:
            issues.append(f"quality_control_{key}_should_be_true")
    expected_false = {
        "performance_or_return_inputs_used",
        "exact_product_selected",
        "candidate_admission_or_allocation",
    }
    for key in expected_false:
        if value.get(key) is not False:
            issues.append(f"quality_control_{key}_should_be_false")


def validate_forward_ledger_preregistration(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
    _validate_candidate_scope(issues, payload.get("candidate_scope"))
    _validate_activation(issues, payload.get("activation_requirements"))
    _validate_protocols(payload, issues)
    _validate_measurement(issues, payload.get("measurement_schedule"))
    _validate_course_and_falsification(payload, issues)
    _validate_publication(issues, payload.get("publication_and_privacy"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    next_actions = payload.get("next_actions")
    if not isinstance(next_actions, list) or len(next_actions) < 3 or any(not _text(item) for item in next_actions):
        issues.append("next_actions_invalid")
    return tuple(issues)


def load_forward_ledger_preregistration(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_forward_ledger_preregistration(payload)
    if issues:
        raise ValueError(f"invalid managed-futures forward-ledger preregistration: {issues}")
    return payload


def summarize_forward_ledger_preregistration(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_forward_ledger_preregistration(path)
    return {
        "status": payload["status"],
        "forward_ledger_rules_sealed": payload["interpretation"]["forward_ledger_rules_sealed"],
        "ledger_activated": payload["interpretation"]["ledger_activated"],
        "exact_product_selected": payload["interpretation"]["exact_product_selected"],
        "capital_authority_present": payload["interpretation"]["capital_authority_present"],
    }
