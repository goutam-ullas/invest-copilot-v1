"""Validation for the V22 Rank 3 DBMFE currency-policy decision memo.

The memo frames the owner decision created by DBMFE's unhedged EUR share
class of a USD-accounting-currency fund. It can request a decision and keep
read-only evidence work moving, but it cannot accept the decision, select a
product, admit a candidate, allocate capital, or authorize trades.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-layer1-rank3-dbmfe-currency-policy-decision-memo-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_dbmfe_currency_policy_decision_memo"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "owner_currency_policy_decision_required_no_product_selection"

AUTHORITY = {
    "currency_policy_decision_request": True,
    "non_return_due_diligence_continuation_recommendation": True,
    "owner_decision_recording": False,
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
    "dbmfe_unhedged_status_must_be_owner_accepted_before_exact_selection": True,
    "eur_share_currency_not_equivalent_to_eur_hedging": True,
    "prior_fx_policy_supports_eur_measurement_not_unhedged_product_acceptance": True,
    "read_only_evidence_work_may_continue_without_currency_acceptance": True,
    "no_owner_decision_inferred_from_this_memo": True,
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
    "currency_facts",
    "decision_options",
    "recommended_process_position",
    "owner_decision_request",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "semantic_review",
    "exact_selection_rubric",
    "dbmfe_identity_reconciliation",
    "outcome_fx_policy_v3_owner_acceptance",
    "outcome_fx_policy_v3_proposal",
}
CURRENCY_FACT_KEYS = {
    "owner_reporting_currency",
    "fund_accounting_currency",
    "share_currency",
    "issuer_currency_hedged_flag",
    "share_class_hedge_indicator",
    "problem_statement",
    "decision_needed",
}
OPTION_KEYS = {
    "option_id",
    "label",
    "decision",
    "when_reasonable",
    "tradeoff",
    "effect_on_rank3",
    "capital_authority_created",
}
PROCESS_POSITION_KEYS = {
    "position",
    "reason",
    "allowed_now",
    "forbidden_until_owner_acceptance",
}
OWNER_REQUEST_KEYS = {
    "decision_status",
    "allowed_owner_responses",
    "default_until_owner_decision",
    "required_owner_statement_template",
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
    "prior_fx_policy_bound",
    "dbmfe_unhedged_caveat_preserved",
    "owner_decision_recorded",
    "performance_or_return_inputs_used",
    "after_tax_candidate_ranking_made",
    "no_candidate_admission_or_allocation",
    "capital_authority_absent",
}
CAPITAL_AUTHORITY_KEYS = {
    "owner_decision_recording",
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


def _validate_currency_facts(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("currency_facts_object_required")
        return
    _schema_issues(issues, label="currency_facts", actual=set(value), required=CURRENCY_FACT_KEYS)
    if value.get("owner_reporting_currency") != "EUR":
        issues.append("currency_owner_reporting_currency_invalid")
    if value.get("fund_accounting_currency") != "USD":
        issues.append("currency_fund_accounting_currency_invalid")
    if value.get("share_currency") != "EUR":
        issues.append("currency_share_currency_invalid")
    if value.get("issuer_currency_hedged_flag") is not False:
        issues.append("currency_issuer_hedged_flag_invalid")
    for key in ("share_class_hedge_indicator", "problem_statement", "decision_needed"):
        if not _text(value.get(key)):
            issues.append(f"currency_{key}_required")


def _validate_options(issues: list[str], value: Any) -> None:
    if not isinstance(value, list) or len(value) != 3:
        issues.append("decision_options_count_invalid")
        return
    ids = set()
    for index, option in enumerate(value):
        if not isinstance(option, Mapping):
            issues.append(f"decision_option_{index}_object_required")
            continue
        _schema_issues(issues, label=f"decision_option_{index}", actual=set(option), required=OPTION_KEYS)
        ids.add(option.get("option_id"))
        if option.get("capital_authority_created") is not False:
            issues.append(f"decision_option_{index}_capital_authority_created")
        for key in ("option_id", "label", "decision", "when_reasonable", "tradeoff", "effect_on_rank3"):
            if not _text(option.get(key)):
                issues.append(f"decision_option_{index}_{key}_required")
    if ids != {"A_REJECT_UNHEDGED_DBMFE", "B_CONTINUE_READ_ONLY_GATES_NO_SELECTION", "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE"}:
        issues.append("decision_option_ids_invalid")


def _validate_process_position(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("recommended_process_position_object_required")
        return
    _schema_issues(issues, label="recommended_process_position", actual=set(value), required=PROCESS_POSITION_KEYS)
    if value.get("position") != "CONTINUE_READ_ONLY_NONRETURN_GATES_WHILE_OWNER_DECIDES":
        issues.append("recommended_process_position_invalid")
    if not isinstance(value.get("allowed_now"), list) or not value["allowed_now"]:
        issues.append("recommended_process_allowed_now_required")
    forbidden = value.get("forbidden_until_owner_acceptance")
    if not isinstance(forbidden, list) or "exact_product_selection" not in forbidden or "learning_pilot_authorization" not in forbidden:
        issues.append("recommended_process_forbidden_items_invalid")
    if not _text(value.get("reason")):
        issues.append("recommended_process_reason_required")


def _validate_owner_request(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("owner_decision_request_object_required")
        return
    _schema_issues(issues, label="owner_decision_request", actual=set(value), required=OWNER_REQUEST_KEYS)
    if value.get("decision_status") != "OWNER_DECISION_REQUIRED_NOT_RECORDED":
        issues.append("owner_decision_status_invalid")
    allowed = value.get("allowed_owner_responses")
    if not isinstance(allowed, list) or set(allowed) != {"A_REJECT_UNHEDGED_DBMFE", "B_CONTINUE_READ_ONLY_GATES_NO_SELECTION", "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE"}:
        issues.append("owner_allowed_responses_invalid")
    if value.get("default_until_owner_decision") != "NO_EXACT_SELECTION_NO_ADMISSION_NO_CAPITAL":
        issues.append("owner_default_invalid")
    if not _text(value.get("required_owner_statement_template")):
        issues.append("owner_statement_template_required")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "CURRENCY_POLICY_DECISION_REQUEST_ONLY":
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
    false_keys = {
        "owner_decision_recorded",
        "performance_or_return_inputs_used",
        "after_tax_candidate_ranking_made",
    }
    for key in QUALITY_CONTROL_KEYS:
        expected = False if key in false_keys else True
        if value.get(key) is not expected:
            issues.append(f"quality_control_{key}_invalid")


def validate_currency_policy_memo(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
    _validate_currency_facts(issues, payload.get("currency_facts"))
    _validate_options(issues, payload.get("decision_options"))
    _validate_process_position(issues, payload.get("recommended_process_position"))
    _validate_owner_request(issues, payload.get("owner_decision_request"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    if not isinstance(payload.get("next_actions"), list) or not payload.get("next_actions"):
        issues.append("next_actions_required")
    return tuple(sorted(set(issues)))


def load_currency_policy_memo(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("V22 DBMFE currency policy memo must be a JSON object")
    return payload


def summarize_currency_policy_memo(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_currency_policy_memo(path)
    issues = validate_currency_policy_memo(payload)
    if issues:
        raise ValueError("; ".join(issues))
    return {
        "status": payload["status"],
        "decision_status": payload["owner_decision_request"]["decision_status"],
        "recommended_process_position": payload["recommended_process_position"]["position"],
        "exact_product_selected": payload["interpretation"]["exact_product_selected"],
        "candidate_admission_granted": payload["interpretation"]["candidate_admission_granted"],
        "capital_authority_present": payload["interpretation"]["capital_authority_present"],
    }
