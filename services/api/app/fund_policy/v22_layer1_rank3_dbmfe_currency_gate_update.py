"""Validation for the V22 Rank 3 DBMFE currency-gate update."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT / "docs/fund/v22-layer1-rank3-dbmfe-currency-gate-update-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_dbmfe_currency_gate_update"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "dbmfe_currency_gate_passed_for_future_consideration_no_selection"

AUTHORITY = {
    "owner_decision_application": True,
    "currency_gate_status_update": True,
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
    "unhedged_currency_fit_pass_applies_only_to_future_consideration": True,
    "all_non_currency_gates_remain_required": True,
    "currency_gate_pass_is_not_exact_product_selection": True,
    "currency_gate_pass_is_not_risk_sizing_or_pilot_authority": True,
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
    "currency_gate_result",
    "remaining_gate_stack",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "dbmfe_currency_policy_decision_memo",
    "owner_decision_receipt",
    "dbmfe_identity_reconciliation",
    "execution_nav_deviation_plan",
    "managed_futures_tax_evidence_request",
}
GATE_RESULT_KEYS = {
    "subject_id",
    "symbol",
    "isin",
    "owner_response",
    "gate_id",
    "gate_status",
    "accepted_currency_risk",
    "selection_blocking_after_update",
    "capital_authority_created",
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
    "owner_currency_response_bound",
    "dbmfe_currency_gate_passed",
    "all_other_gates_preserved",
    "performance_or_return_inputs_used",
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


def _validate_gate_result(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("currency_gate_result_object_required")
        return
    _schema_issues(issues, label="currency_gate_result", actual=set(value), required=GATE_RESULT_KEYS)
    expected = {
        "subject_id": "managed-futures-imgp-r-eur",
        "symbol": "DBMFE",
        "isin": "LU2951555403",
        "owner_response": "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE",
        "gate_id": "currency_hedge_fit",
        "gate_status": "PASS_FOR_FUTURE_CONSIDERATION_ONLY",
        "accepted_currency_risk": "UNHEDGED_USD_ACCOUNTING_CURRENCY_EXPOSURE_ACCEPTED_BY_OWNER_FOR_FUTURE_CONSIDERATION",
        "selection_blocking_after_update": False,
        "capital_authority_created": False,
    }
    for key, expected_value in expected.items():
        if value.get(key) != expected_value:
            issues.append(f"currency_gate_result_{key}_invalid")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "DBMFE_CURRENCY_GATE_UPDATED_ONLY_NOT_SELECTION":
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
        "owner_currency_response_bound",
        "dbmfe_currency_gate_passed",
        "all_other_gates_preserved",
        "capital_authority_absent",
    }
    expected_false = {
        "performance_or_return_inputs_used",
        "candidate_admission_or_allocation",
    }
    for key in expected_true:
        if value.get(key) is not True:
            issues.append(f"quality_control_{key}_should_be_true")
    for key in expected_false:
        if value.get(key) is not False:
            issues.append(f"quality_control_{key}_should_be_false")


def validate_currency_gate_update(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
    _validate_gate_result(issues, payload.get("currency_gate_result"))
    remaining = payload.get("remaining_gate_stack")
    if not isinstance(remaining, list) or len(remaining) < 4 or any(not _text(item) for item in remaining):
        issues.append("remaining_gate_stack_invalid")
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    next_actions = payload.get("next_actions")
    if not isinstance(next_actions, list) or len(next_actions) < 3 or any(not _text(item) for item in next_actions):
        issues.append("next_actions_invalid")
    return tuple(issues)


def load_currency_gate_update(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_currency_gate_update(payload)
    if issues:
        raise ValueError(f"invalid DBMFE currency gate update: {issues}")
    return payload


def summarize_currency_gate_update(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_currency_gate_update(path)
    gate = payload["currency_gate_result"]
    interpretation = payload["interpretation"]
    return {
        "status": payload["status"],
        "gate_status": gate["gate_status"],
        "owner_response": gate["owner_response"],
        "exact_product_selected": interpretation["exact_product_selected"],
        "candidate_admission_granted": interpretation["candidate_admission_granted"],
        "capital_authority_present": interpretation["capital_authority_present"],
    }
