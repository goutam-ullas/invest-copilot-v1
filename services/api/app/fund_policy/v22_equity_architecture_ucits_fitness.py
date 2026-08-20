"""Validation for V22 exact UCITS return/liquidity fitness.

This artifact summarizes hash-bound private IBKR histories for the exact
60/25/10/5 UCITS equity architecture. It is a data-fitness gate only: it can
state which tests are now eligible, but it cannot run a candidate backtest,
admit a candidate, authorize a pilot, allocate, place orders, or trade.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-equity-architecture-ucits-return-liquidity-fitness-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_equity_architecture_ucits_return_liquidity_fitness"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "exact_private_histories_fit_for_short_overlap_research_long_horizon_blocked_by_exus"

EXPECTED_INSTRUMENT_IDS = {
    "sxr8-ishares-core-sp-500-ucits",
    "exus-xtrackers-msci-world-ex-usa-ucits",
    "is3n-ishares-core-msci-em-imi-ucits",
    "zprr-spdr-russell-2000-us-small-cap-ucits",
}
EXUS_INSTRUMENT_ID = "exus-xtrackers-msci-world-ex-usa-ucits"

AUTHORITY = {
    "private_history_hash_verification": True,
    "coverage_fitness_classification": True,
    "return_panel_eligibility_classification": True,
    "coarse_liquidity_diagnostic_classification": True,
    "short_history_route_classification": True,
    "raw_ibkr_rows_publication": False,
    "historical_candidate_backtest": False,
    "forecast_skill_claim": False,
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
    "raw_ibkr_rows_remain_private": True,
    "derived_summary_statistics_only": True,
    "all_private_csv_hashes_must_match_public_binding": True,
    "all_exact_long_horizon_requires_every_sleeve_ten_year_history": True,
    "exus_short_history_cannot_be_silently_bridged": True,
    "three_sleeve_long_panel_is_diagnostic_not_candidate_expression": True,
    "bid_ask_daily_bars_are_asynchronous_not_executable_quotes": True,
    "candidate_backtest_forbidden_in_this_receipt": True,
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
    "short_history_rule",
    "private_data_boundary",
    "instrument_fitness",
    "panel_eligibility",
    "aggregate_results",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
PRIVATE_BOUNDARY_KEYS = {
    "private_market_data_root",
    "raw_rows_publication_authorized",
    "public_receipt_contains_raw_rows",
    "public_receipt_contains_derived_statistics",
}
SHORT_HISTORY_RULE_KEYS = {
    "default_exus_treatment",
    "long_horizon_bridge_allowed_without_new_preregistration",
    "all_exact_short_overlap_allowed",
    "all_exact_long_horizon_allowed",
    "rationale",
}
INSTRUMENT_KEYS = {
    "instrument_id",
    "sleeve",
    "weight_percent",
    "isin",
    "con_id",
    "symbol",
    "local_symbol",
    "currency",
    "primary_exchange",
    "adjusted_last_history",
    "return_scale_diagnostics",
    "asynchronous_quote_bar_close_proxy",
    "fitness_status",
    "blocking_items",
}
HISTORY_KEYS = {
    "first_date",
    "last_date",
    "row_count",
    "return_interval_count",
    "ten_year_history_met",
    "private_csv_sha256",
    "private_manifest_sha256",
}
RETURN_DIAGNOSTIC_KEYS = {
    "annualized_volatility_estimate",
    "max_drawdown_estimate",
    "max_absolute_daily_return_bps",
    "p99_absolute_daily_return_bps",
    "positive_finite_close_levels",
}
QUOTE_PROXY_KEYS = {
    "paired_quote_observations",
    "first_date",
    "last_date",
    "negative_signed_gap_observations_retained",
    "unmatched_bid_dates",
    "unmatched_ask_dates",
    "full_history_absolute_gap",
    "recent_up_to_252_observations",
    "interpretation",
    "execution_gate_eligible",
}
PANEL_KEYS = {
    "all_exact_overlap_panel",
    "three_sleeve_long_panel_without_exus",
    "all_exact_long_horizon_panel",
}
PANEL_RECORD_KEYS = {
    "included_instrument_ids",
    "first_common_date",
    "last_common_date",
    "common_level_observations",
    "common_return_intervals",
    "eligible_use",
    "status",
}
AGGREGATE_KEYS = {
    "instrument_count",
    "ten_year_history_met_count",
    "exact_short_overlap_eligible",
    "all_exact_long_horizon_eligible",
    "three_sleeve_long_panel_available",
    "coarse_liquidity_diagnostics_available_count",
    "execution_liquidity_gate_pass_count",
    "candidate_backtest_performed",
    "candidate_admission_granted",
    "capital_authority_present",
    "overall_status",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "private_history_hashes_verified_by_builder",
    "raw_rows_excluded_from_public_receipt",
    "all_instruments_exact_ibkr_contracts",
    "all_adjusted_last_histories_positive_and_unique",
    "all_quote_diagnostics_marked_non_executable",
    "exus_short_history_flagged",
    "no_candidate_backtest_or_allocation_computed",
    "capital_authority_absent",
}
CAPITAL_AUTHORITY_KEYS = {
    "raw_ibkr_rows_publication",
    "historical_candidate_backtest",
    "forecast_skill_claim",
    "candidate_admission",
    "learning_pilot_authorization",
    "production_admission",
    "risk_point_selection",
    "allocation",
    "deployment",
    "orders",
    "trades",
}

REQUIRED_INPUT_REFERENCES = {
    "contract_response_and_history_binding_v1",
    "rank2_broker_data_status_v1",
    "contract_discovery_private_payload",
}

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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


def _is_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_safe_relative_path(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


def _valid_reference(issues: list[str], name: str, value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append(f"input_reference_{name}_object_required")
        return
    _schema_issues(
        issues,
        label=f"input_reference_{name}",
        actual=set(value),
        required=REFERENCE_KEYS,
    )
    path_value = value.get("path")
    if not _is_safe_relative_path(path_value):
        issues.append(f"input_reference_{name}_path_invalid")
    digest = value.get("sha256")
    if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
        issues.append(f"input_reference_{name}_sha256_invalid")
    if not _is_nonempty_text(value.get("role")):
        issues.append(f"input_reference_{name}_role_required")


def _validate_authority(issues: list[str], payload: Mapping[str, Any]) -> None:
    if payload.get("authority") != AUTHORITY:
        issues.append("authority_widened_or_changed")
    authority = payload.get("authority") or {}
    if any(authority.get(key) is not False for key in CAPITAL_AUTHORITY_KEYS):
        issues.append("capital_or_external_authority_present")


def _validate_private_boundary(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("private_data_boundary_object_required")
        return
    _schema_issues(
        issues,
        label="private_data_boundary",
        actual=set(value),
        required=PRIVATE_BOUNDARY_KEYS,
    )
    if not _is_safe_relative_path(value.get("private_market_data_root")):
        issues.append("private_data_boundary_root_invalid")
    if value.get("raw_rows_publication_authorized") is not False:
        issues.append("raw_rows_publication_must_be_false")
    if value.get("public_receipt_contains_raw_rows") is not False:
        issues.append("public_receipt_contains_raw_rows_must_be_false")
    if value.get("public_receipt_contains_derived_statistics") is not True:
        issues.append("public_receipt_contains_derived_statistics_must_be_true")


def _validate_short_history_rule(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("short_history_rule_object_required")
        return
    _schema_issues(
        issues,
        label="short_history_rule",
        actual=set(value),
        required=SHORT_HISTORY_RULE_KEYS,
    )
    if value.get("default_exus_treatment") != "exact_overlap_only_until_new_preregistered_bridge_or_wait_decision":
        issues.append("short_history_rule_default_exus_treatment_invalid")
    if value.get("long_horizon_bridge_allowed_without_new_preregistration") is not False:
        issues.append("short_history_rule_silent_bridge_must_be_false")
    if value.get("all_exact_short_overlap_allowed") is not True:
        issues.append("short_history_rule_short_overlap_should_be_allowed")
    if value.get("all_exact_long_horizon_allowed") is not False:
        issues.append("short_history_rule_long_horizon_should_be_blocked")
    if not _is_nonempty_text(value.get("rationale")):
        issues.append("short_history_rule_rationale_required")


def _validate_history(issues: list[str], label: str, value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append(f"{label}_adjusted_last_history_object_required")
        return
    _schema_issues(
        issues,
        label=f"{label}_adjusted_last_history",
        actual=set(value),
        required=HISTORY_KEYS,
    )
    if not all(_is_nonempty_text(value.get(key)) for key in ("first_date", "last_date")):
        issues.append(f"{label}_history_dates_required")
    for key in ("row_count", "return_interval_count"):
        if not isinstance(value.get(key), int) or isinstance(value.get(key), bool) or value.get(key) <= 0:
            issues.append(f"{label}_{key}_positive_int_required")
    for key in ("private_csv_sha256", "private_manifest_sha256"):
        if not isinstance(value.get(key), str) or not SHA256_RE.fullmatch(value.get(key)):
            issues.append(f"{label}_{key}_invalid")
    if not isinstance(value.get("ten_year_history_met"), bool):
        issues.append(f"{label}_ten_year_history_met_bool_required")


def _validate_return_diagnostics(issues: list[str], label: str, value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append(f"{label}_return_scale_diagnostics_object_required")
        return
    _schema_issues(
        issues,
        label=f"{label}_return_scale_diagnostics",
        actual=set(value),
        required=RETURN_DIAGNOSTIC_KEYS,
    )
    for key in RETURN_DIAGNOSTIC_KEYS:
        if key == "positive_finite_close_levels":
            if value.get(key) is not True:
                issues.append(f"{label}_positive_finite_close_levels_must_be_true")
        elif not isinstance(value.get(key), (int, float)) or isinstance(value.get(key), bool):
            issues.append(f"{label}_{key}_numeric_required")


def _validate_quote_proxy(issues: list[str], label: str, value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append(f"{label}_quote_proxy_object_required")
        return
    _schema_issues(
        issues,
        label=f"{label}_quote_proxy",
        actual=set(value),
        required=QUOTE_PROXY_KEYS,
    )
    if value.get("execution_gate_eligible") is not False:
        issues.append(f"{label}_quote_proxy_execution_gate_must_be_false")
    if value.get("interpretation") != (
        "asynchronous daily bid-bar and ask-bar closes; invalid as quoted spread, transaction-cost, depth, market-impact, or capacity evidence"
    ):
        issues.append(f"{label}_quote_proxy_interpretation_invalid")
    for key in ("paired_quote_observations", "negative_signed_gap_observations_retained", "unmatched_bid_dates", "unmatched_ask_dates"):
        if not isinstance(value.get(key), int) or isinstance(value.get(key), bool):
            issues.append(f"{label}_quote_proxy_{key}_integer_required")
    for key in ("full_history_absolute_gap", "recent_up_to_252_observations"):
        if not isinstance(value.get(key), Mapping):
            issues.append(f"{label}_quote_proxy_{key}_object_required")


def _validate_instruments(issues: list[str], value: Any) -> None:
    if not isinstance(value, list):
        issues.append("instrument_fitness_list_required")
        return
    ids = [item.get("instrument_id") for item in value if isinstance(item, Mapping)]
    if set(ids) != EXPECTED_INSTRUMENT_IDS or len(ids) != len(set(ids)):
        issues.append("instrument_fitness_ids_invalid")
    ten_year_count = 0
    quote_count = 0
    for index, item in enumerate(value):
        label = str(item.get("instrument_id") or f"instrument_{index}") if isinstance(item, Mapping) else f"instrument_{index}"
        if not isinstance(item, Mapping):
            issues.append(f"{label}_object_required")
            continue
        _schema_issues(
            issues,
            label=label,
            actual=set(item),
            required=INSTRUMENT_KEYS,
        )
        for key in ("instrument_id", "sleeve", "isin", "symbol", "local_symbol", "currency", "primary_exchange", "fitness_status"):
            if not _is_nonempty_text(item.get(key)):
                issues.append(f"{label}_{key}_required")
        if not isinstance(item.get("con_id"), int) or isinstance(item.get("con_id"), bool) or item.get("con_id") <= 0:
            issues.append(f"{label}_con_id_positive_int_required")
        if not isinstance(item.get("weight_percent"), (int, float)) or isinstance(item.get("weight_percent"), bool) or item.get("weight_percent") <= 0:
            issues.append(f"{label}_weight_percent_positive_required")
        _validate_history(issues, label, item.get("adjusted_last_history"))
        _validate_return_diagnostics(issues, label, item.get("return_scale_diagnostics"))
        _validate_quote_proxy(issues, label, item.get("asynchronous_quote_bar_close_proxy"))
        history = item.get("adjusted_last_history") or {}
        if history.get("ten_year_history_met") is True:
            ten_year_count += 1
        if (item.get("asynchronous_quote_bar_close_proxy") or {}).get("paired_quote_observations", 0) >= 250:
            quote_count += 1
        if item.get("instrument_id") == EXUS_INSTRUMENT_ID:
            if history.get("ten_year_history_met") is not False:
                issues.append("exus_must_be_flagged_short_history")
            if item.get("fitness_status") != "SHORT_EXACT_PRODUCT_HISTORY_ONLY":
                issues.append("exus_fitness_status_invalid")
        elif item.get("fitness_status") != "TEN_YEAR_EXACT_PRODUCT_HISTORY_MET":
            issues.append(f"{label}_fitness_status_invalid")
        if not isinstance(item.get("blocking_items"), list):
            issues.append(f"{label}_blocking_items_list_required")
    if ten_year_count != 3:
        issues.append("ten_year_history_met_count_should_be_three")
    if quote_count != 4:
        issues.append("coarse_liquidity_diagnostics_available_count_should_be_four")


def _validate_panel(issues: list[str], label: str, value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append(f"{label}_panel_object_required")
        return
    _schema_issues(
        issues,
        label=label,
        actual=set(value),
        required=PANEL_RECORD_KEYS,
    )
    if not isinstance(value.get("included_instrument_ids"), list) or not value.get("included_instrument_ids"):
        issues.append(f"{label}_included_instrument_ids_required")
    for key in ("first_common_date", "last_common_date", "eligible_use", "status"):
        if not _is_nonempty_text(value.get(key)):
            issues.append(f"{label}_{key}_required")
    for key in ("common_level_observations", "common_return_intervals"):
        if not isinstance(value.get(key), int) or isinstance(value.get(key), bool):
            issues.append(f"{label}_{key}_integer_required")


def _validate_panel_eligibility(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("panel_eligibility_object_required")
        return
    _schema_issues(
        issues,
        label="panel_eligibility",
        actual=set(value),
        required=PANEL_KEYS,
    )
    for key in PANEL_KEYS:
        _validate_panel(issues, key, value.get(key))
    all_exact = (value.get("all_exact_overlap_panel") or {}).get("status")
    long_exact = (value.get("all_exact_long_horizon_panel") or {}).get("status")
    three_sleeve = (value.get("three_sleeve_long_panel_without_exus") or {}).get("status")
    if all_exact != "ELIGIBLE_FOR_SHORT_OVERLAP_RESEARCH_ONLY":
        issues.append("all_exact_overlap_panel_status_invalid")
    if long_exact != "BLOCKED_EXUS_SHORT_EXACT_HISTORY":
        issues.append("all_exact_long_horizon_panel_status_invalid")
    if three_sleeve != "AVAILABLE_DIAGNOSTIC_ONLY_NOT_CANDIDATE_EXPRESSION":
        issues.append("three_sleeve_long_panel_status_invalid")


def _validate_aggregate(issues: list[str], payload: Mapping[str, Any]) -> None:
    aggregate = payload.get("aggregate_results")
    if not isinstance(aggregate, Mapping):
        issues.append("aggregate_results_object_required")
        return
    _schema_issues(
        issues,
        label="aggregate_results",
        actual=set(aggregate),
        required=AGGREGATE_KEYS,
    )
    instruments = payload.get("instrument_fitness") if isinstance(payload.get("instrument_fitness"), list) else []
    expected = {
        "instrument_count": len(instruments),
        "ten_year_history_met_count": sum(
            1 for item in instruments
            if (item.get("adjusted_last_history") or {}).get("ten_year_history_met") is True
        ),
        "exact_short_overlap_eligible": True,
        "all_exact_long_horizon_eligible": False,
        "three_sleeve_long_panel_available": True,
        "coarse_liquidity_diagnostics_available_count": sum(
            1 for item in instruments
            if (item.get("asynchronous_quote_bar_close_proxy") or {}).get("paired_quote_observations", 0) >= 250
        ),
        "execution_liquidity_gate_pass_count": 0,
        "candidate_backtest_performed": False,
        "candidate_admission_granted": False,
        "capital_authority_present": False,
        "overall_status": STATUS,
    }
    for key, expected_value in expected.items():
        if aggregate.get(key) != expected_value:
            issues.append(f"aggregate_results_{key}_differs")


def _validate_quality_controls(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("quality_controls_object_required")
        return
    _schema_issues(
        issues,
        label="quality_controls",
        actual=set(value),
        required=QUALITY_CONTROL_KEYS,
    )
    for key in QUALITY_CONTROL_KEYS:
        if value.get(key) is not True:
            issues.append(f"quality_control_{key}_must_be_true")


def validate_fitness_receipt(payload: Mapping[str, Any]) -> tuple[str, ...]:
    issues: list[str] = []
    _schema_issues(
        issues,
        label="top_level",
        actual=set(payload),
        required=TOP_LEVEL_KEYS,
    )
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
    references = payload.get("input_references")
    if not isinstance(references, Mapping):
        issues.append("input_references_object_required")
    else:
        if set(references) != REQUIRED_INPUT_REFERENCES:
            issues.append("input_references_set_mismatch")
        for name, ref in references.items():
            _valid_reference(issues, str(name), ref)
    _validate_short_history_rule(issues, payload.get("short_history_rule"))
    _validate_private_boundary(issues, payload.get("private_data_boundary"))
    _validate_instruments(issues, payload.get("instrument_fitness"))
    _validate_panel_eligibility(issues, payload.get("panel_eligibility"))
    _validate_aggregate(issues, payload)
    _validate_quality_controls(issues, payload.get("quality_controls"))
    if not isinstance(payload.get("next_actions"), list) or not payload.get("next_actions"):
        issues.append("next_actions_required")
    return tuple(sorted(set(issues)))


def load_fitness_receipt(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("V22 UCITS fitness receipt must be a JSON object")
    return payload


def summarize_fitness_receipt(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_fitness_receipt(path)
    issues = validate_fitness_receipt(payload)
    if issues:
        raise ValueError("; ".join(issues))
    aggregate = payload["aggregate_results"]
    return {
        "status": payload["status"],
        "instrument_count": aggregate["instrument_count"],
        "ten_year_history_met_count": aggregate["ten_year_history_met_count"],
        "exact_short_overlap_eligible": aggregate["exact_short_overlap_eligible"],
        "all_exact_long_horizon_eligible": aggregate["all_exact_long_horizon_eligible"],
        "execution_liquidity_gate_pass_count": aggregate["execution_liquidity_gate_pass_count"],
        "capital_authority_present": aggregate["capital_authority_present"],
    }
