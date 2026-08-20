"""Validation for V22 Layer 1 Rank 3 managed-futures semantic review.

The review reads already hash-bound issuer documents and records product
semantics needed for exact-selection due diligence. It deliberately excludes
performance tables and cannot select products or authorize capital.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-layer1-rank3-managed-futures-semantic-review-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_managed_futures_semantic_review"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "semantic_review_installed_dbmfe_advances_to_rubric_mfeh_blocked_no_product_selection"

AUTHORITY = {
    "hash_bound_source_verification": True,
    "issuer_document_semantic_review": True,
    "identity_currency_fee_risk_classification": True,
    "exact_selection_rubric_preparation": True,
    "raw_document_text_publication": False,
    "performance_table_extraction": False,
    "historical_performance_claim": False,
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
    "source_docs_must_match_document_binding_hashes": True,
    "performance_tables_not_extracted_or_used": True,
    "issuer_page_static_fields_allowed": True,
    "kid_and_prospectus_semantics_required_before_exact_selection": True,
    "dbmfe_eur_trading_or_share_currency_not_treated_as_fx_hedging": True,
    "mfeh_hp_hedge_status_is_preliminary_until_english_kid_or_translation_gate": True,
    "costs_are_for_due_diligence_not_after_tax_ranking": True,
    "semantic_review_is_not_legal_tax_or_investment_advice": True,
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
    "extraction_controls",
    "subject_semantic_reviews",
    "cross_subject_findings",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "rank3_managed_futures_intake",
    "official_document_binding",
}
EXTRACTION_CONTROL_KEYS = {
    "pdf_extraction_engine",
    "html_extraction_method",
    "document_hashes_verified",
    "performance_tables_extracted",
    "raw_text_published",
    "review_boundary",
}
REVIEW_KEYS = {
    "subject_id",
    "symbol",
    "isin",
    "standing",
    "documents_used",
    "identity",
    "currency_and_hedge",
    "strategy_semantics",
    "risk_semantics",
    "cost_semantics",
    "implementation_semantics",
    "blockers",
    "gate_status",
}
DOCUMENT_USED_KEYS = {"document_id", "role", "sha256", "status"}
IDENTITY_KEYS = {
    "issuer_product_name",
    "share_class_name",
    "share_class_inception",
    "share_currency",
    "dividend_policy",
    "legal_structure",
    "issuer_currency_hedged_flag",
    "bloomberg_code",
    "registered_locations",
}
CURRENCY_KEYS = {
    "fund_accounting_currency",
    "share_currency",
    "share_class_hedge_indicator",
    "issuer_currency_hedged_flag",
    "prospectus_hp_definition_found",
    "conclusion",
}
STRATEGY_KEYS = {
    "ucits_managed_futures_strategy",
    "active_management",
    "sg_cta_comparison_only",
    "long_short_asset_classes",
    "primary_instruments",
    "commodity_exposure_route",
    "model_process",
    "does_not_invest_in_managed_futures_alternative_funds",
}
RISK_KEYS = {
    "summary_risk_indicator_1_to_7",
    "recommended_holding_years",
    "loss_protection",
    "derivative_leverage_risk_recorded",
    "liquidity_risk_recorded",
    "counterparty_risk_recorded",
    "credit_risk_recorded",
    "operational_risk_recorded",
}
COST_KEYS = {
    "management_fee_factsheet_percent",
    "ongoing_costs_kid_percent",
    "transaction_costs_kid_percent",
    "entry_fee_kid_percent",
    "exit_fee_max_kid_percent",
    "conversion_fee_max_kid_percent",
    "performance_fee_status",
    "prospectus_max_r_management_fee_percent",
    "ranking_use_status",
}
IMPLEMENTATION_KEYS = {
    "ucits_etf_share_class",
    "subscription_redemption_liquidity",
    "settlement_cycle",
    "exchange_listing_evidence_status",
    "portfolio_composition_bound",
    "exposure_types_in_portfolio_composition",
    "execution_evidence_required",
}
CROSS_FINDINGS_KEYS = {
    "same_sub_fund",
    "same_strategy_semantics",
    "same_portfolio_composition_hash",
    "key_difference",
    "cost_model_implication",
    "selection_implication",
}
INTERPRETATION_KEYS = {
    "result_label",
    "dbmfe_gate_status",
    "mfeh_gate_status",
    "exact_product_selected",
    "candidate_admission_granted",
    "capital_authority_present",
    "primary_takeaways",
    "remaining_blockers",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "document_hashes_verified_against_binding",
    "performance_tables_extracted",
    "raw_document_text_published",
    "dbmfe_currency_unhedged_caveat_recorded",
    "mfeh_english_kid_blocker_preserved",
    "both_subjects_remain_unselected",
    "no_candidate_admission_or_allocation",
    "capital_authority_absent",
}
CAPITAL_AUTHORITY_KEYS = {
    "raw_document_text_publication",
    "performance_table_extraction",
    "historical_performance_claim",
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


def _number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and value == value
        and value not in (float("inf"), float("-inf"))
    )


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


def _validate_extraction_controls(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("extraction_controls_object_required")
        return
    _schema_issues(issues, label="extraction_controls", actual=set(value), required=EXTRACTION_CONTROL_KEYS)
    if value.get("document_hashes_verified") is not True:
        issues.append("extraction_document_hashes_not_verified")
    if value.get("performance_tables_extracted") is not False:
        issues.append("extraction_performance_tables_extracted")
    if value.get("raw_text_published") is not False:
        issues.append("extraction_raw_text_published")
    for key in ("pdf_extraction_engine", "html_extraction_method", "review_boundary"):
        if not _text(value.get(key)):
            issues.append(f"extraction_{key}_required")


def _validate_documents_used(issues: list[str], label: str, value: Any) -> None:
    if not isinstance(value, list) or len(value) < 4:
        issues.append(f"{label}_documents_used_count_invalid")
        return
    for index, item in enumerate(value):
        if not isinstance(item, Mapping):
            issues.append(f"{label}_document_{index}_object_required")
            continue
        _schema_issues(issues, label=f"{label}_document_{index}", actual=set(item), required=DOCUMENT_USED_KEYS)
        if not _text(item.get("document_id")) or not _text(item.get("role")):
            issues.append(f"{label}_document_{index}_identity_required")
        if not _sha(item.get("sha256")):
            issues.append(f"{label}_document_{index}_sha_invalid")
        if item.get("status") != "BOUND":
            issues.append(f"{label}_document_{index}_must_be_bound")


def _validate_review(issues: list[str], index: int, review: Any) -> None:
    label = f"subject_review_{index}"
    if not isinstance(review, Mapping):
        issues.append(f"{label}_object_required")
        return
    _schema_issues(issues, label=label, actual=set(review), required=REVIEW_KEYS)
    if review.get("standing") != "unselected_due_diligence_subject":
        issues.append(f"{label}_standing_invalid")
    if review.get("subject_id") not in {"managed-futures-imgp-r-eur", "managed-futures-imgp-mfeh"}:
        issues.append(f"{label}_subject_id_invalid")
    _validate_documents_used(issues, label, review.get("documents_used"))
    for block_name, required in (
        ("identity", IDENTITY_KEYS),
        ("currency_and_hedge", CURRENCY_KEYS),
        ("strategy_semantics", STRATEGY_KEYS),
        ("risk_semantics", RISK_KEYS),
        ("cost_semantics", COST_KEYS),
        ("implementation_semantics", IMPLEMENTATION_KEYS),
    ):
        block = review.get(block_name)
        if not isinstance(block, Mapping):
            issues.append(f"{label}_{block_name}_object_required")
            continue
        _schema_issues(issues, label=f"{label}_{block_name}", actual=set(block), required=required)
    risk = review.get("risk_semantics") or {}
    if risk.get("summary_risk_indicator_1_to_7") != 4:
        issues.append(f"{label}_risk_indicator_invalid")
    if risk.get("recommended_holding_years") != 4:
        issues.append(f"{label}_holding_period_invalid")
    costs = review.get("cost_semantics") or {}
    for key in (
        "management_fee_factsheet_percent",
        "ongoing_costs_kid_percent",
        "transaction_costs_kid_percent",
        "entry_fee_kid_percent",
        "exit_fee_max_kid_percent",
        "conversion_fee_max_kid_percent",
        "prospectus_max_r_management_fee_percent",
    ):
        if not _number(costs.get(key)) or costs.get(key) < 0:
            issues.append(f"{label}_{key}_invalid")
    if costs.get("ranking_use_status") != "DUE_DILIGENCE_ONLY_NO_AFTER_TAX_RANKING":
        issues.append(f"{label}_cost_ranking_status_invalid")
    if not isinstance(review.get("blockers"), list) or len(review["blockers"]) < 3:
        issues.append(f"{label}_blockers_insufficient")
    if review.get("subject_id") == "managed-futures-imgp-r-eur":
        if review.get("gate_status") != "ADVANCE_TO_EXACT_SELECTION_RUBRIC_WITH_CURRENCY_UNHEDGED_CAVEAT":
            issues.append("dbmfe_gate_status_invalid")
        currency = review.get("currency_and_hedge") or {}
        if currency.get("issuer_currency_hedged_flag") is not False:
            issues.append("dbmfe_currency_hedged_flag_invalid")
    if review.get("subject_id") == "managed-futures-imgp-mfeh":
        if review.get("gate_status") != "BLOCKED_PENDING_ENGLISH_KID_OR_OWNER_APPROVED_TRANSLATION_REVIEW":
            issues.append("mfeh_gate_status_invalid")
        currency = review.get("currency_and_hedge") or {}
        if currency.get("issuer_currency_hedged_flag") is not True:
            issues.append("mfeh_currency_hedged_flag_invalid")


def _validate_cross_findings(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("cross_subject_findings_object_required")
        return
    _schema_issues(issues, label="cross_subject_findings", actual=set(value), required=CROSS_FINDINGS_KEYS)
    if value.get("same_sub_fund") is not True or value.get("same_strategy_semantics") is not True:
        issues.append("cross_subject_same_fund_strategy_invalid")
    if value.get("same_portfolio_composition_hash") is not True:
        issues.append("cross_subject_portfolio_hash_invalid")
    for key in ("key_difference", "cost_model_implication", "selection_implication"):
        if not _text(value.get(key)):
            issues.append(f"cross_subject_{key}_required")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "SEMANTIC_REVIEW_ONLY_NOT_PRODUCT_SELECTION":
        issues.append("interpretation_result_label_invalid")
    if value.get("dbmfe_gate_status") != "ADVANCE_TO_EXACT_SELECTION_RUBRIC_WITH_CURRENCY_UNHEDGED_CAVEAT":
        issues.append("interpretation_dbmfe_gate_invalid")
    if value.get("mfeh_gate_status") != "BLOCKED_PENDING_ENGLISH_KID_OR_OWNER_APPROVED_TRANSLATION_REVIEW":
        issues.append("interpretation_mfeh_gate_invalid")
    for key in ("exact_product_selected", "candidate_admission_granted", "capital_authority_present"):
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
        expected = False if key in {"performance_tables_extracted", "raw_document_text_published"} else True
        if value.get(key) is not expected:
            issues.append(f"quality_control_{key}_invalid")


def validate_semantic_review(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
    _validate_extraction_controls(issues, payload.get("extraction_controls"))
    reviews = payload.get("subject_semantic_reviews")
    if not isinstance(reviews, list) or len(reviews) != 2:
        issues.append("subject_semantic_reviews_count_invalid")
    else:
        for index, review in enumerate(reviews):
            _validate_review(issues, index, review)
    _validate_cross_findings(issues, payload.get("cross_subject_findings"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    if not isinstance(payload.get("next_actions"), list) or not payload.get("next_actions"):
        issues.append("next_actions_required")
    return tuple(sorted(set(issues)))


def load_semantic_review(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("V22 Rank 3 semantic-review receipt must be a JSON object")
    return payload


def summarize_semantic_review(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_semantic_review(path)
    issues = validate_semantic_review(payload)
    if issues:
        raise ValueError("; ".join(issues))
    reviews = {item["subject_id"]: item for item in payload["subject_semantic_reviews"]}
    return {
        "status": payload["status"],
        "dbmfe_gate_status": payload["interpretation"]["dbmfe_gate_status"],
        "mfeh_gate_status": payload["interpretation"]["mfeh_gate_status"],
        "dbmfe_currency_hedged": reviews["managed-futures-imgp-r-eur"]["currency_and_hedge"]["issuer_currency_hedged_flag"],
        "mfeh_currency_hedged": reviews["managed-futures-imgp-mfeh"]["currency_and_hedge"]["issuer_currency_hedged_flag"],
        "risk_indicator": reviews["managed-futures-imgp-r-eur"]["risk_semantics"]["summary_risk_indicator_1_to_7"],
        "exact_product_selected": payload["interpretation"]["exact_product_selected"],
        "candidate_admission_granted": payload["interpretation"]["candidate_admission_granted"],
        "capital_authority_present": payload["interpretation"]["capital_authority_present"],
    }
