"""Validation for the V22 equity architecture cost/tax/spread overlay.

This artifact translates the gross exact-overlap result into a research-only
implementation-friction view. It can record evidence and sensitivities, but it
cannot admit the candidate, rank candidates after tax, allocate capital, or
authorize orders.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-equity-architecture-cost-tax-withholding-spread-overlay-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_equity_architecture_cost_tax_withholding_spread_overlay"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "cost_tax_withholding_spread_overlay_installed_research_sensitivity_only"

AUTHORITY = {
    "cost_tax_withholding_spread_overlay": True,
    "quote_bar_spread_diagnostics": True,
    "research_sensitivity_calculation": True,
    "gross_overlap_reference": True,
    "raw_ibkr_rows_publication": False,
    "after_tax_candidate_ranking": False,
    "tax_advice_claim": False,
    "commission_schedule_reconciliation_claim": False,
    "execution_liquidity_gate": False,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "risk_point_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

POLICY = {
    "exact_overlap_only": True,
    "spread_diagnostics_use_common_level_dates_only": True,
    "daily_bid_ask_bars_are_not_executable_quotes": True,
    "fund_expense_ratio_not_double_deducted_from_adjusted_prices": True,
    "withholding_tax_not_applied_until_specialist_confirmation": True,
    "after_tax_candidate_ranking_forbidden": True,
    "fx_conversion_deducted_only_if_trade_path_requires_conversion": True,
    "raw_ibkr_rows_remain_private": True,
    "capital_authority_forbidden": True,
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "generated_at",
    "owner_profile_id",
    "candidate_id",
    "registry_idea_id",
    "status",
    "authority",
    "policy",
    "input_references",
    "panel",
    "cost_model_context",
    "contract_currency_check",
    "quote_bar_spread_diagnostics",
    "return_adjustment_scenarios",
    "tax_and_withholding_treatment",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "gross_overlap_utility_v2",
    "candidate_contract_history_binding_v1",
    "benchmark_private_lineage",
    "research_cost_model_config",
    "dutch_tax_measurement_status",
    "market_liquidity_methodology",
}
PANEL_KEYS = {
    "first_common_date",
    "last_common_date",
    "common_level_observations",
    "common_return_intervals",
    "benchmark_instrument_id",
    "window_status",
}
COST_MODEL_CONTEXT_KEYS = {
    "model_version",
    "asof_date",
    "sleeve_proxy_used",
    "global_equity_components_bps",
    "evidence_status_by_component",
    "application_rule_by_component",
}
CONTRACT_CURRENCY_KEYS = {
    "candidate_all_contracts_eur",
    "benchmark_contract_eur",
    "fx_conversion_applied_bps",
    "instrument_currencies",
}
SPREAD_KEYS = {
    "method",
    "candidate_weighted_median_half_spread_bps",
    "candidate_weighted_p95_half_spread_bps",
    "benchmark_median_half_spread_bps",
    "benchmark_p95_half_spread_bps",
    "instrument_summaries",
    "execution_gate_eligible",
}
INSTRUMENT_SPREAD_KEYS = {
    "instrument_id",
    "weight_percent",
    "paired_common_quote_bar_observations",
    "valid_positive_spread_observations",
    "invalid_or_crossed_quote_bar_observations",
    "median_half_spread_bps",
    "p95_half_spread_bps",
}
SCENARIO_KEYS = {
    "gross_reference",
    "ongoing_rebalance_median_quote_case",
    "ongoing_rebalance_p95_quote_case",
    "establishment_one_way_sensitivity",
}
CASE_KEYS = {
    "quote_half_spread_bps",
    "commission_bps",
    "market_impact_sensitivity_bps",
    "fx_conversion_bps",
    "total_one_way_cost_bps",
    "annual_rebalance_count",
    "average_one_way_turnover_at_rebalance",
    "total_candidate_rebalance_cost_drag_bps_over_window",
    "annualized_candidate_rebalance_cost_drag_bps",
    "cost_adjusted_candidate_cagr",
    "cost_adjusted_annualized_active_return",
}
TAX_KEYS = {
    "fund_expense_ratio_applied_bps_per_year",
    "fund_expense_ratio_rationale",
    "owner_withholding_tax_applied_bps",
    "owner_withholding_tax_status",
    "dutch_box3_tax_applied_to_returns_bps",
    "dutch_box3_status",
    "after_tax_candidate_ranking_authorized",
    "specialist_confirmed",
}
INTERPRETATION_KEYS = {
    "result_label",
    "candidate_admission_granted",
    "learning_pilot_authorized",
    "capital_authority_present",
    "after_tax_candidate_ranking_made",
    "primary_takeaways",
    "remaining_blockers",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "private_quote_hashes_verified_by_builder",
    "public_receipt_contains_raw_rows",
    "all_contract_currencies_checked",
    "tax_status_imported_from_owner_accepted_provisional_artifact",
    "fund_expense_ratio_double_count_prevented",
    "spread_bars_marked_non_executable",
    "no_after_tax_ranking_or_tax_advice",
    "no_candidate_admission_or_allocation",
    "capital_authority_absent",
}
CAPITAL_AUTHORITY_KEYS = {
    "raw_ibkr_rows_publication",
    "after_tax_candidate_ranking",
    "tax_advice_claim",
    "commission_schedule_reconciliation_claim",
    "execution_liquidity_gate",
    "candidate_admission",
    "learning_pilot_authorization",
    "production_admission",
    "risk_point_selection",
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


def _nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _finite_number(value: Any) -> bool:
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
    _schema_issues(
        issues,
        label=f"input_reference_{name}",
        actual=set(value),
        required=REFERENCE_KEYS,
    )
    if not _safe_relative_path(value.get("path")):
        issues.append(f"input_reference_{name}_path_invalid")
    if not isinstance(value.get("sha256"), str) or not SHA256_RE.fullmatch(value.get("sha256")):
        issues.append(f"input_reference_{name}_sha256_invalid")
    if not _nonempty_text(value.get("role")):
        issues.append(f"input_reference_{name}_role_required")


def _validate_authority(issues: list[str], payload: Mapping[str, Any]) -> None:
    if payload.get("authority") != AUTHORITY:
        issues.append("authority_widened_or_changed")
    authority = payload.get("authority") or {}
    if any(authority.get(key) is not False for key in CAPITAL_AUTHORITY_KEYS):
        issues.append("capital_or_external_authority_present")


def _validate_panel(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("panel_object_required")
        return
    _schema_issues(issues, label="panel", actual=set(value), required=PANEL_KEYS)
    if value.get("window_status") != "SHORT_EXACT_OVERLAP_ONLY_NOT_LONG_HORIZON":
        issues.append("panel_window_status_invalid")
    if value.get("benchmark_instrument_id") != "global-equity-spdr-acwi-imi-acc":
        issues.append("panel_benchmark_instrument_invalid")
    if not isinstance(value.get("common_return_intervals"), int) or value.get("common_return_intervals") < 252:
        issues.append("common_return_intervals_insufficient_or_invalid")


def _validate_cost_model_context(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("cost_model_context_object_required")
        return
    _schema_issues(
        issues,
        label="cost_model_context",
        actual=set(value),
        required=COST_MODEL_CONTEXT_KEYS,
    )
    if value.get("sleeve_proxy_used") != "global_equity":
        issues.append("cost_model_sleeve_proxy_invalid")
    components = value.get("global_equity_components_bps")
    if not isinstance(components, Mapping):
        issues.append("global_equity_components_object_required")
    else:
        for key in (
            "fund_expense_ratio",
            "commissions_and_fees",
            "fx_conversion",
            "bid_ask_spread",
            "market_impact",
            "withholding_tax",
        ):
            if not _finite_number(components.get(key)):
                issues.append(f"cost_component_{key}_numeric_required")


def _validate_contract_currency(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("contract_currency_check_object_required")
        return
    _schema_issues(
        issues,
        label="contract_currency_check",
        actual=set(value),
        required=CONTRACT_CURRENCY_KEYS,
    )
    if value.get("candidate_all_contracts_eur") is not True:
        issues.append("candidate_contracts_not_all_eur")
    if value.get("benchmark_contract_eur") is not True:
        issues.append("benchmark_contract_not_eur")
    if value.get("fx_conversion_applied_bps") != 0:
        issues.append("fx_conversion_should_not_be_applied")


def _validate_spreads(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("quote_bar_spread_diagnostics_object_required")
        return
    _schema_issues(issues, label="quote_bar_spread_diagnostics", actual=set(value), required=SPREAD_KEYS)
    if value.get("execution_gate_eligible") is not False:
        issues.append("execution_gate_must_remain_false")
    for key in (
        "candidate_weighted_median_half_spread_bps",
        "candidate_weighted_p95_half_spread_bps",
        "benchmark_median_half_spread_bps",
        "benchmark_p95_half_spread_bps",
    ):
        if not _finite_number(value.get(key)) or value.get(key) < 0:
            issues.append(f"spread_{key}_invalid")
    summaries = value.get("instrument_summaries")
    if not isinstance(summaries, list) or len(summaries) != 5:
        issues.append("instrument_spread_summaries_count_invalid")
        return
    for index, item in enumerate(summaries):
        if not isinstance(item, Mapping):
            issues.append(f"instrument_spread_{index}_object_required")
            continue
        _schema_issues(
            issues,
            label=f"instrument_spread_{index}",
            actual=set(item),
            required=INSTRUMENT_SPREAD_KEYS,
        )
        if not _nonempty_text(item.get("instrument_id")):
            issues.append(f"instrument_spread_{index}_id_required")
        for key in (
            "weight_percent",
            "median_half_spread_bps",
            "p95_half_spread_bps",
        ):
            if not _finite_number(item.get(key)) or item.get(key) < 0:
                issues.append(f"instrument_spread_{index}_{key}_invalid")
        for key in (
            "paired_common_quote_bar_observations",
            "valid_positive_spread_observations",
            "invalid_or_crossed_quote_bar_observations",
        ):
            if not isinstance(item.get(key), int) or item.get(key) < 0:
                issues.append(f"instrument_spread_{index}_{key}_integer_required")


def _validate_return_scenarios(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("return_adjustment_scenarios_object_required")
        return
    _schema_issues(
        issues,
        label="return_adjustment_scenarios",
        actual=set(value),
        required=SCENARIO_KEYS,
    )
    gross = value.get("gross_reference")
    if not isinstance(gross, Mapping):
        issues.append("gross_reference_object_required")
    else:
        for key in (
            "candidate_cagr",
            "benchmark_cagr",
            "annualized_active_return",
            "annualized_tracking_error",
        ):
            if not _finite_number(gross.get(key)):
                issues.append(f"gross_reference_{key}_numeric_required")
    for name in ("ongoing_rebalance_median_quote_case", "ongoing_rebalance_p95_quote_case"):
        case = value.get(name)
        if not isinstance(case, Mapping):
            issues.append(f"{name}_object_required")
            continue
        _schema_issues(issues, label=name, actual=set(case), required=CASE_KEYS)
        for key in CASE_KEYS - {"annual_rebalance_count"}:
            if not _finite_number(case.get(key)):
                issues.append(f"{name}_{key}_numeric_required")
        if not isinstance(case.get("annual_rebalance_count"), int):
            issues.append(f"{name}_annual_rebalance_count_integer_required")
    establishment = value.get("establishment_one_way_sensitivity")
    if not isinstance(establishment, Mapping):
        issues.append("establishment_one_way_sensitivity_object_required")
    else:
        required = {
            "candidate_one_way_cost_bps",
            "benchmark_one_way_cost_bps",
            "actual_current_holdings_required",
            "applied_to_admission_decision",
        }
        _schema_issues(
            issues,
            label="establishment_one_way_sensitivity",
            actual=set(establishment),
            required=required,
        )
        if establishment.get("actual_current_holdings_required") is not True:
            issues.append("establishment_requires_actual_holdings")
        if establishment.get("applied_to_admission_decision") is not False:
            issues.append("establishment_applied_to_admission_forbidden")


def _validate_tax(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("tax_and_withholding_treatment_object_required")
        return
    _schema_issues(issues, label="tax_and_withholding_treatment", actual=set(value), required=TAX_KEYS)
    if value.get("fund_expense_ratio_applied_bps_per_year") != 0:
        issues.append("fund_expense_ratio_double_deducted")
    if value.get("owner_withholding_tax_applied_bps") != 0:
        issues.append("withholding_tax_applied_without_confirmation")
    if value.get("dutch_box3_tax_applied_to_returns_bps") != 0:
        issues.append("dutch_box3_tax_applied_to_returns")
    if value.get("after_tax_candidate_ranking_authorized") is not False:
        issues.append("after_tax_candidate_ranking_authorized")
    if value.get("specialist_confirmed") is not False:
        issues.append("specialist_confirmation_must_be_false")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "RESEARCH_SENSITIVITY_ONLY_NOT_ADMISSION":
        issues.append("interpretation_result_label_invalid")
    for key in (
        "candidate_admission_granted",
        "learning_pilot_authorized",
        "capital_authority_present",
        "after_tax_candidate_ranking_made",
    ):
        if value.get(key) is not False:
            issues.append(f"interpretation_{key}_must_be_false")
    if not isinstance(value.get("primary_takeaways"), list) or len(value.get("primary_takeaways")) < 3:
        issues.append("interpretation_primary_takeaways_insufficient")
    if not isinstance(value.get("remaining_blockers"), list) or len(value.get("remaining_blockers")) < 3:
        issues.append("interpretation_remaining_blockers_insufficient")


def _validate_quality_controls(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("quality_controls_object_required")
        return
    _schema_issues(issues, label="quality_controls", actual=set(value), required=QUALITY_CONTROL_KEYS)
    for key in QUALITY_CONTROL_KEYS:
        expected = False if key == "public_receipt_contains_raw_rows" else True
        if value.get(key) is not expected:
            issues.append(f"quality_control_{key}_invalid")


def validate_cost_overlay(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
    _validate_panel(issues, payload.get("panel"))
    _validate_cost_model_context(issues, payload.get("cost_model_context"))
    _validate_contract_currency(issues, payload.get("contract_currency_check"))
    _validate_spreads(issues, payload.get("quote_bar_spread_diagnostics"))
    _validate_return_scenarios(issues, payload.get("return_adjustment_scenarios"))
    _validate_tax(issues, payload.get("tax_and_withholding_treatment"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality_controls(issues, payload.get("quality_controls"))
    if not isinstance(payload.get("next_actions"), list) or not payload.get("next_actions"):
        issues.append("next_actions_required")
    return tuple(sorted(set(issues)))


def load_cost_overlay(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("V22 cost overlay receipt must be a JSON object")
    return payload


def summarize_cost_overlay(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_cost_overlay(path)
    issues = validate_cost_overlay(payload)
    if issues:
        raise ValueError("; ".join(issues))
    scenarios = payload["return_adjustment_scenarios"]
    spreads = payload["quote_bar_spread_diagnostics"]
    interpretation = payload["interpretation"]
    return {
        "status": payload["status"],
        "candidate_weighted_median_half_spread_bps": spreads["candidate_weighted_median_half_spread_bps"],
        "benchmark_median_half_spread_bps": spreads["benchmark_median_half_spread_bps"],
        "median_case_annualized_rebalance_drag_bps": scenarios["ongoing_rebalance_median_quote_case"]["annualized_candidate_rebalance_cost_drag_bps"],
        "median_case_cost_adjusted_active_return": scenarios["ongoing_rebalance_median_quote_case"]["cost_adjusted_annualized_active_return"],
        "after_tax_candidate_ranking_made": interpretation["after_tax_candidate_ranking_made"],
        "candidate_admission_granted": interpretation["candidate_admission_granted"],
        "capital_authority_present": interpretation["capital_authority_present"],
    }
