"""Validation for V22 Layer 1 Rank 3 managed-futures intake.

This receipt assigns the next research queue position by evidence readiness and
product-class feasibility. It is deliberately not a product selection, outcome
comparison, sleeve admission, allocation, order, or trade authority.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-layer1-rank3-managed-futures-intake-and-data-fitness-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_managed_futures_intake_and_data_fitness"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "rank3_managed_futures_due_diligence_intake_installed_no_product_selection"

AUTHORITY = {
    "research_queue_position_assignment": True,
    "product_class_due_diligence_intake": True,
    "private_history_hash_verification": True,
    "quote_bar_spread_diagnostics": True,
    "raw_ibkr_rows_publication": False,
    "historical_performance_claim": False,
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
    "selection_basis_is_evidence_readiness_not_returns": True,
    "managed_futures_remains_zero_deployable_weight": True,
    "dbmfe_and_mfeh_are_unselected_due_diligence_subjects": True,
    "daily_bid_ask_bars_are_not_executable_quotes": True,
    "short_vehicle_histories_do_not_support_long_horizon_claims": True,
    "issuer_kid_prospectus_byte_binding_required_before_exact_selection": True,
    "tax_and_currency_semantics_unresolved_until_separate_gate": True,
    "raw_ibkr_rows_remain_private": True,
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
    "queue_selection",
    "rank3_candidate_class",
    "instrument_data_fitness",
    "cost_context",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "funded_managed_futures_declaration",
    "d5_product_feasibility_disposition",
    "stage2_execution_candidate_approvals",
    "fund_market_data_registry",
    "dbmfe_private_lineage",
    "mfeh_private_lineage",
    "research_cost_model_config",
}
QUEUE_KEYS = {
    "rule_version",
    "rank2_completed_reference",
    "performance_or_outcome_data_used",
    "evaluated_candidate_classes",
    "selected_rank3_research_lane",
    "selection_rationale",
}
CLASS_RECORD_KEYS = {
    "candidate_class",
    "standing",
    "disposition",
    "owner_approved_ibkr_subject_count",
    "private_history_subject_count",
    "route",
    "route_reason",
}
RANK3_KEYS = {
    "candidate_id",
    "candidate_kind",
    "role",
    "hypothesis",
    "null_hypothesis",
    "standing",
    "exact_product_selected",
    "deployable_weight",
}
FITNESS_KEYS = {
    "instrument_id",
    "isin",
    "symbol",
    "con_id",
    "currency",
    "primary_exchange",
    "adjusted_last_history",
    "quote_bar_diagnostics",
    "fitness_status",
    "blocking_items",
}
HISTORY_KEYS = {"first_date", "last_date", "row_count", "private_csv_sha256", "ten_year_history_met"}
QUOTE_KEYS = {
    "paired_quote_bar_observations",
    "valid_positive_spread_observations",
    "invalid_or_crossed_quote_bar_observations",
    "median_half_spread_bps",
    "p95_half_spread_bps",
    "execution_gate_eligible",
    "interpretation",
}
COST_KEYS = {
    "sleeve_proxy_used",
    "managed_futures_components_bps",
    "evidence_status_by_component",
    "application_rule_by_component",
}
INTERPRETATION_KEYS = {
    "result_label",
    "research_lane_advanced",
    "exact_product_selected",
    "candidate_admission_granted",
    "capital_authority_present",
    "primary_takeaways",
    "remaining_blockers",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "private_history_hashes_verified_by_builder",
    "public_receipt_contains_raw_rows",
    "queue_selection_used_no_return_outcomes",
    "both_subjects_remain_unselected",
    "quote_bars_marked_non_executable",
    "no_candidate_admission_or_allocation",
    "capital_authority_absent",
}
CAPITAL_AUTHORITY_KEYS = {
    "raw_ibkr_rows_publication",
    "historical_performance_claim",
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
    if not isinstance(value.get("sha256"), str) or not SHA256_RE.fullmatch(value.get("sha256")):
        issues.append(f"input_reference_{name}_sha256_invalid")
    if not _text(value.get("role")):
        issues.append(f"input_reference_{name}_role_required")


def _validate_authority(issues: list[str], payload: Mapping[str, Any]) -> None:
    if payload.get("authority") != AUTHORITY:
        issues.append("authority_widened_or_changed")
    authority = payload.get("authority") or {}
    if any(authority.get(key) is not False for key in CAPITAL_AUTHORITY_KEYS):
        issues.append("capital_or_external_authority_present")


def _validate_queue(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("queue_selection_object_required")
        return
    _schema_issues(issues, label="queue_selection", actual=set(value), required=QUEUE_KEYS)
    if value.get("performance_or_outcome_data_used") is not False:
        issues.append("queue_selection_used_return_outcomes")
    if value.get("selected_rank3_research_lane") != "d5_funded_managed_futures_successor:v1":
        issues.append("rank3_research_lane_invalid")
    records = value.get("evaluated_candidate_classes")
    if not isinstance(records, list) or len(records) != 4:
        issues.append("evaluated_candidate_classes_count_invalid")
        return
    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            issues.append(f"candidate_class_{index}_object_required")
            continue
        _schema_issues(issues, label=f"candidate_class_{index}", actual=set(record), required=CLASS_RECORD_KEYS)
        if not _text(record.get("candidate_class")):
            issues.append(f"candidate_class_{index}_id_required")


def _validate_rank3(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("rank3_candidate_class_object_required")
        return
    _schema_issues(issues, label="rank3_candidate_class", actual=set(value), required=RANK3_KEYS)
    if value.get("candidate_id") != "d5_funded_managed_futures_successor:v1":
        issues.append("rank3_candidate_id_invalid")
    if value.get("exact_product_selected") is not False:
        issues.append("exact_product_selected_forbidden")
    if value.get("deployable_weight") != 0:
        issues.append("managed_futures_deployable_weight_must_be_zero")


def _validate_fitness(issues: list[str], records: Any) -> None:
    if not isinstance(records, list) or len(records) != 2:
        issues.append("instrument_data_fitness_count_invalid")
        return
    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            issues.append(f"instrument_data_fitness_{index}_object_required")
            continue
        _schema_issues(issues, label=f"instrument_data_fitness_{index}", actual=set(record), required=FITNESS_KEYS)
        history = record.get("adjusted_last_history")
        if not isinstance(history, Mapping):
            issues.append(f"instrument_data_fitness_{index}_history_object_required")
        else:
            _schema_issues(issues, label=f"instrument_data_fitness_{index}_history", actual=set(history), required=HISTORY_KEYS)
            if history.get("ten_year_history_met") is not False:
                issues.append(f"instrument_data_fitness_{index}_ten_year_history_must_be_false")
            if not isinstance(history.get("private_csv_sha256"), str) or not SHA256_RE.fullmatch(history.get("private_csv_sha256")):
                issues.append(f"instrument_data_fitness_{index}_history_sha_invalid")
        quote = record.get("quote_bar_diagnostics")
        if not isinstance(quote, Mapping):
            issues.append(f"instrument_data_fitness_{index}_quote_object_required")
        else:
            _schema_issues(issues, label=f"instrument_data_fitness_{index}_quote", actual=set(quote), required=QUOTE_KEYS)
            if quote.get("execution_gate_eligible") is not False:
                issues.append(f"instrument_data_fitness_{index}_execution_gate_must_be_false")
            for key in ("median_half_spread_bps", "p95_half_spread_bps"):
                if not _number(quote.get(key)) or quote.get(key) < 0:
                    issues.append(f"instrument_data_fitness_{index}_{key}_invalid")
        if not isinstance(record.get("blocking_items"), list) or not record.get("blocking_items"):
            issues.append(f"instrument_data_fitness_{index}_blocking_items_required")


def _validate_cost(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("cost_context_object_required")
        return
    _schema_issues(issues, label="cost_context", actual=set(value), required=COST_KEYS)
    if value.get("sleeve_proxy_used") != "managed_futures":
        issues.append("cost_context_sleeve_proxy_invalid")
    components = value.get("managed_futures_components_bps")
    if not isinstance(components, Mapping):
        issues.append("managed_futures_components_object_required")
    else:
        for key in ("fund_expense_ratio", "bid_ask_spread", "commissions_and_fees", "market_impact", "fx_conversion", "withholding_tax"):
            if not _number(components.get(key)):
                issues.append(f"managed_futures_cost_{key}_numeric_required")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "RANK3_RESEARCH_INTAKE_ONLY_NOT_PRODUCT_SELECTION":
        issues.append("interpretation_result_label_invalid")
    for key in ("exact_product_selected", "candidate_admission_granted", "capital_authority_present"):
        if value.get(key) is not False:
            issues.append(f"interpretation_{key}_must_be_false")
    if value.get("research_lane_advanced") != "d5_funded_managed_futures_successor:v1":
        issues.append("interpretation_research_lane_invalid")
    if not isinstance(value.get("primary_takeaways"), list) or len(value.get("primary_takeaways")) < 3:
        issues.append("interpretation_primary_takeaways_insufficient")
    if not isinstance(value.get("remaining_blockers"), list) or len(value.get("remaining_blockers")) < 4:
        issues.append("interpretation_remaining_blockers_insufficient")


def _validate_quality(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("quality_controls_object_required")
        return
    _schema_issues(issues, label="quality_controls", actual=set(value), required=QUALITY_CONTROL_KEYS)
    for key in QUALITY_CONTROL_KEYS:
        expected = False if key == "public_receipt_contains_raw_rows" else True
        if value.get(key) is not expected:
            issues.append(f"quality_control_{key}_invalid")


def validate_rank3_intake(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
    _validate_queue(issues, payload.get("queue_selection"))
    _validate_rank3(issues, payload.get("rank3_candidate_class"))
    _validate_fitness(issues, payload.get("instrument_data_fitness"))
    _validate_cost(issues, payload.get("cost_context"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    if not isinstance(payload.get("next_actions"), list) or not payload.get("next_actions"):
        issues.append("next_actions_required")
    return tuple(sorted(set(issues)))


def load_rank3_intake(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("V22 Rank 3 intake receipt must be a JSON object")
    return payload


def summarize_rank3_intake(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_rank3_intake(path)
    issues = validate_rank3_intake(payload)
    if issues:
        raise ValueError("; ".join(issues))
    fitness = {
        item["instrument_id"]: {
            "row_count": item["adjusted_last_history"]["row_count"],
            "median_half_spread_bps": item["quote_bar_diagnostics"]["median_half_spread_bps"],
            "fitness_status": item["fitness_status"],
        }
        for item in payload["instrument_data_fitness"]
    }
    interpretation = payload["interpretation"]
    return {
        "status": payload["status"],
        "rank3_research_lane": payload["queue_selection"]["selected_rank3_research_lane"],
        "exact_product_selected": interpretation["exact_product_selected"],
        "candidate_admission_granted": interpretation["candidate_admission_granted"],
        "capital_authority_present": interpretation["capital_authority_present"],
        "instrument_fitness": fitness,
    }
