"""Validation for the V22 Rank 3 MFEH controlled translation review."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT / "docs/fund/v22-layer1-rank3-mfeh-controlled-translation-review-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_mfeh_controlled_translation_review"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "mfeh_controlled_translation_review_completed_no_selection"

AUTHORITY = {
    "owner_approved_translation_review": True,
    "german_kid_working_translation_review": True,
    "document_gate_blocker_reduction_for_research": True,
    "historical_performance_claim": False,
    "return_ranking": False,
    "after_tax_candidate_ranking": False,
    "tax_advice_claim": False,
    "legal_document_equivalence_claim": False,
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
    "bound_german_kid_is_legal_source": True,
    "working_translation_is_not_legal_equivalence": True,
    "performance_scenarios_not_used": True,
    "translation_review_can_reduce_document_blocker_for_research_only": True,
    "identity_tax_execution_forward_gates_remain_required": True,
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
    "source_documents",
    "translated_working_facts",
    "cross_checks",
    "translation_review_result",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "owner_decision_receipt",
    "mfeh_translation_gate_request",
    "official_document_binding",
    "semantic_review",
}
SOURCE_DOCUMENTS_KEYS = {
    "german_kid_document_id",
    "german_kid_sha256",
    "english_kid_http_status",
    "english_kid_url",
}
FACTS_KEYS = {
    "identity",
    "document_metadata",
    "currency_and_hedge",
    "risk",
    "costs",
    "strategy",
    "forbidden_extractions",
}
RESULT_KEYS = {
    "owner_approved",
    "german_kid_hash_bound",
    "english_kid_missing_recorded",
    "translation_completed",
    "document_gate_status_after_review",
    "legal_equivalence_claimed",
    "exact_product_selected",
    "candidate_admission_granted",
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
    "owner_translation_gate_approval_bound",
    "german_kid_hash_bound",
    "english_kid_still_missing",
    "performance_or_return_inputs_used",
    "legal_equivalence_claimed",
    "document_gate_hard_block_reduced_for_research",
    "candidate_admission_or_allocation",
    "capital_authority_absent",
}
CAPITAL_AUTHORITY_KEYS = {
    "historical_performance_claim",
    "return_ranking",
    "after_tax_candidate_ranking",
    "tax_advice_claim",
    "legal_document_equivalence_claim",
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


def _validate_source_documents(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("source_documents_object_required")
        return
    _schema_issues(issues, label="source_documents", actual=set(value), required=SOURCE_DOCUMENTS_KEYS)
    if value.get("german_kid_document_id") != "mfeh_kid_de_issuer_pdf":
        issues.append("source_documents_german_kid_document_id_invalid")
    if not _sha(value.get("german_kid_sha256")):
        issues.append("source_documents_german_kid_sha256_invalid")
    if value.get("english_kid_http_status") != 404:
        issues.append("source_documents_english_kid_http_status_invalid")
    if not _text(value.get("english_kid_url")):
        issues.append("source_documents_english_kid_url_required")


def _validate_facts(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("translated_working_facts_object_required")
        return
    _schema_issues(issues, label="translated_working_facts", actual=set(value), required=FACTS_KEYS)
    identity = value.get("identity")
    if not isinstance(identity, Mapping):
        issues.append("facts_identity_object_required")
    else:
        if identity.get("isin") != "LU3359622902":
            issues.append("facts_identity_isin_invalid")
        if identity.get("share_class_name") != "iMGP DBi Managed Futures Fund R EUR HP UCITS ETF":
            issues.append("facts_identity_share_class_invalid")
    document = value.get("document_metadata")
    if not isinstance(document, Mapping):
        issues.append("facts_document_metadata_object_required")
    else:
        if document.get("kid_language") != "DE":
            issues.append("facts_document_language_invalid")
        if document.get("document_valid_at") != "2026-04-29":
            issues.append("facts_document_valid_at_invalid")
    currency = value.get("currency_and_hedge")
    if not isinstance(currency, Mapping):
        issues.append("facts_currency_object_required")
    else:
        if currency.get("share_currency") != "EUR" or currency.get("fund_accounting_currency") != "USD":
            issues.append("facts_currency_fields_invalid")
        if currency.get("kid_states_currency_risk_hedged_to_base_currency") is not True:
            issues.append("facts_currency_hedge_statement_invalid")
    risk = value.get("risk")
    if not isinstance(risk, Mapping):
        issues.append("facts_risk_object_required")
    else:
        if risk.get("summary_risk_indicator_1_to_7") != 4 or risk.get("recommended_holding_years") != 4:
            issues.append("facts_risk_fields_invalid")
    costs = value.get("costs")
    if not isinstance(costs, Mapping):
        issues.append("facts_costs_object_required")
    else:
        expected = {
            "entry_fee_percent": 0.0,
            "exit_fee_max_percent": 1.0,
            "conversion_fee_max_percent": 1.0,
            "ongoing_costs_percent": 0.75,
            "transaction_costs_percent": 0.08,
        }
        for key, expected_value in expected.items():
            if costs.get(key) != expected_value:
                issues.append(f"facts_costs_{key}_invalid")
    forbidden = value.get("forbidden_extractions")
    if not isinstance(forbidden, Mapping):
        issues.append("facts_forbidden_extractions_object_required")
    else:
        if forbidden.get("performance_scenarios_extracted") is not False:
            issues.append("facts_performance_scenarios_extracted_invalid")
        if forbidden.get("return_ranking_made") is not False:
            issues.append("facts_return_ranking_made_invalid")


def _validate_result(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("translation_review_result_object_required")
        return
    _schema_issues(issues, label="translation_review_result", actual=set(value), required=RESULT_KEYS)
    expected_true = {
        "owner_approved",
        "german_kid_hash_bound",
        "english_kid_missing_recorded",
        "translation_completed",
    }
    expected_false = {
        "legal_equivalence_claimed",
        "exact_product_selected",
        "candidate_admission_granted",
        "capital_authority_created",
    }
    for key in expected_true:
        if value.get(key) is not True:
            issues.append(f"translation_review_result_{key}_should_be_true")
    for key in expected_false:
        if value.get(key) is not False:
            issues.append(f"translation_review_result_{key}_should_be_false")
    if value.get("document_gate_status_after_review") != "CONTROLLED_TRANSLATION_REVIEW_REDUCES_DOCUMENT_BLOCKER_FOR_RESEARCH_ONLY":
        issues.append("translation_review_result_document_gate_status_invalid")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "MFEH_TRANSLATION_REVIEW_COMPLETED_NOT_SELECTION":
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
        "owner_translation_gate_approval_bound",
        "german_kid_hash_bound",
        "english_kid_still_missing",
        "document_gate_hard_block_reduced_for_research",
        "capital_authority_absent",
    }
    expected_false = {
        "performance_or_return_inputs_used",
        "legal_equivalence_claimed",
        "candidate_admission_or_allocation",
    }
    for key in expected_true:
        if value.get(key) is not True:
            issues.append(f"quality_control_{key}_should_be_true")
    for key in expected_false:
        if value.get(key) is not False:
            issues.append(f"quality_control_{key}_should_be_false")


def validate_controlled_translation_review(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
    _validate_source_documents(issues, payload.get("source_documents"))
    _validate_facts(issues, payload.get("translated_working_facts"))
    cross_checks = payload.get("cross_checks")
    if not isinstance(cross_checks, list) or len(cross_checks) < 4 or any(not _text(item) for item in cross_checks):
        issues.append("cross_checks_invalid")
    _validate_result(issues, payload.get("translation_review_result"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    next_actions = payload.get("next_actions")
    if not isinstance(next_actions, list) or len(next_actions) < 3 or any(not _text(item) for item in next_actions):
        issues.append("next_actions_invalid")
    return tuple(issues)


def load_controlled_translation_review(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_controlled_translation_review(payload)
    if issues:
        raise ValueError(f"invalid MFEH controlled translation review: {issues}")
    return payload


def summarize_controlled_translation_review(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_controlled_translation_review(path)
    result = payload["translation_review_result"]
    interpretation = payload["interpretation"]
    return {
        "status": payload["status"],
        "document_gate_status_after_review": result["document_gate_status_after_review"],
        "legal_equivalence_claimed": result["legal_equivalence_claimed"],
        "exact_product_selected": interpretation["exact_product_selected"],
        "candidate_admission_granted": interpretation["candidate_admission_granted"],
        "capital_authority_present": interpretation["capital_authority_present"],
    }
