"""Validator for the no-results fiscal-stress methodology proposal."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


METHODOLOGY_VERSION = "stage3-fiscal-stress-methodology:v1"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
REPO_ROOT = Path(__file__).resolve().parents[4]
PROPOSAL_PATH = "docs/fund/stage3-fiscal-stress-method-proposal-2026-08-06.json"

REPOSITORY_BINDINGS = {
    "fiscal_source_client": {
        "path": "services/api/app/engines/macro_sources/fiscal_client.py",
        "file_sha256": "6c60b5f17ff008de58ea0232a401d1692cd34d67f27d7fb6ca22ddb62cdff52c",
    },
    "current_state_fiscal_monitor": {
        "path": "services/api/app/engines/macro_cycle_state.py",
        "file_sha256": "bddb9ffae7e45b991abb931fb01f7a7f7751527052c041369dc0200e5153c18a",
    },
    "mutable_store_schema": {
        "path": "services/api/app/migrations/versions/v20260805_0241_macro_country_tables.py",
        "file_sha256": "b0beed008e32b84f70a53bf751bb42c8ef8a6dfb27da77bded51de6af847db89",
    },
    "factor_binding_v2": {
        "path": "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-v2.json",
        "file_sha256": "bddc5e3e63bf33196364ea83c26430917a0d73d8c7ce50d9fc004c7ef3b559bc",
    },
}

COMPONENTS = [
    {
        "component_id": "interest_burden",
        "concept": "trailing_twelve_month_interest_expense_divided_by_receipts",
        "source_inputs": [
            {"source_id": "fiscaldata", "series_id": "interest_expense_usd", "unit": "USD"},
            {"source_id": "fred_alfred_required", "series_id": "MTSR133FMS", "normalized_series_id": "mts_receipts_usd_mn", "unit": "USD_millions"},
        ],
        "formula": "100 * sum_12_shared_months(interest_expense_usd) / (1000000 * sum_12_shared_months(mts_receipts_usd_mn))",
        "direction": "higher_is_more_fiscal_stress",
        "weight": {"numerator": 1, "denominator": 3},
    },
    {
        "component_id": "deficit_burden",
        "concept": "trailing_twelve_month_federal_deficit_divided_by_nominal_gdp",
        "source_inputs": [
            {"source_id": "fred_alfred_required", "series_id": "MTSDS133FMS", "normalized_series_id": "mts_deficit_usd_mn", "unit": "USD_millions_surplus_positive_deficit_negative"},
            {"source_id": "fred_alfred_required", "series_id": "GDP", "normalized_series_id": "gdp_nominal", "unit": "USD_billions_seasonally_adjusted_annual_rate"},
        ],
        "formula": "100 * (-sum_12_shared_months(mts_deficit_usd_mn)) / (1000 * latest_available_nominal_gdp_usd_bn)",
        "direction": "higher_is_more_fiscal_stress",
        "weight": {"numerator": 1, "denominator": 3},
    },
    {
        "component_id": "debt_burden",
        "concept": "total_public_debt_outstanding_divided_by_nominal_gdp",
        "source_inputs": [
            {"source_id": "fiscaldata", "series_id": "debt_outstanding_usd", "unit": "USD"},
            {"source_id": "fred_alfred_required", "series_id": "GDP", "normalized_series_id": "gdp_nominal", "unit": "USD_billions_seasonally_adjusted_annual_rate"},
        ],
        "formula": "100 * latest_available_debt_outstanding_usd / (1000000000 * latest_available_nominal_gdp_usd_bn)",
        "direction": "higher_is_more_fiscal_stress",
        "weight": {"numerator": 1, "denominator": 3},
    },
]

AUTHORITY = {
    "historical_pit_authorized": False,
    "scenario_outcomes_authorized": False,
    "calibration_authorized": False,
    "factor_admission_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}

BLOCKERS = [
    "fred_alfred_initial_release_and_revision_archives_for_MTSR133FMS_MTSDS133FMS_and_GDP_not_sealed",
    "fiscaldata_interest_expense_historical_release_revision_archive_not_available",
    "fiscaldata_debt_outstanding_historical_release_revision_archive_not_available",
    "raw_provider_payloads_and_payload_hashes_not_retained_for_current_fiscal_store",
    "current_macro_country_series_is_mutable_delete_and_reinsert_storage",
    "current_published_at_values_are_synthetic_fixed_lags_not_observed_release_timestamps",
    "only_one_current_fiscal_ingest_seal_exists_not_a_longitudinal_vintage_archive",
    "exact_source_manifest_hashes_absent",
    "method_not_integrated_into_a_new_stage3_preregistration_version",
    "independent_review_and_owner_acceptance_absent",
]

EXPECTED_PROPOSAL: dict[str, Any] = {
    "schema_version": "1.0",
    "artifact": "stage3_fiscal_stress_method_proposal",
    "as_of_date": "2026-08-06",
    "owner_profile_id": OWNER_PROFILE_ID,
    "methodology_version": METHODOLOGY_VERSION,
    "scope": {
        "jurisdiction": "United_States_federal_fiscal_position",
        "frequency": "monthly",
        "date_convention": "first_calendar_day_of_month",
        "semantic_measure": "fiscal_stress_composite_change",
        "unit": "standard_score_change",
        "no_results_method_proposal": True,
    },
    "source_audit": {
        "repository_bindings": REPOSITORY_BINDINGS,
        "current_store": {
            "table": "macro_country_series",
            "storage_semantics": "mutable_scoped_delete_and_reinsert",
            "historical_pit_authority": False,
            "published_at_semantics": "observation_date_plus_fixed_documented_lag_not_observed_release_timestamp",
            "metadata_only_audit_at": "2026-08-06",
            "series": [
                {"source_id": "fiscaldata", "series_id": "debt_outstanding_usd", "row_count": 401, "first_observation": "1993-04-30", "last_observation": "2026-08-03", "configured_lag_days": 2},
                {"source_id": "fred", "series_id": "gdp_nominal", "row_count": 318, "first_observation": "1947-03-31", "last_observation": "2026-06-30", "configured_lag_days": 30},
                {"source_id": "fiscaldata", "series_id": "interest_expense_usd", "row_count": 194, "first_observation": "2010-05-31", "last_observation": "2026-06-30", "configured_lag_days": 12},
                {"source_id": "fred", "series_id": "mts_deficit_usd_mn", "row_count": 549, "first_observation": "1980-10-01", "last_observation": "2026-06-01", "configured_lag_days": 12},
                {"source_id": "fred", "series_id": "mts_receipts_usd_mn", "row_count": 549, "first_observation": "1980-10-01", "last_observation": "2026-06-01", "configured_lag_days": 12},
            ],
            "fiscal_ingest_seals": {"seal_count": 1, "distinct_manifest_hash_count": 1, "latest_as_of_date": "2026-08-05"},
        },
        "existing_factor_binding_status": "blocked_method_and_pit",
        "current_state_monitor_reusable_semantics": [
            "shared_trailing_complete_twelve_month_fiscal_flows",
            "interest_over_revenue_ratio",
            "deficit_over_nominal_gdp_ratio",
            "debt_over_nominal_gdp_ratio",
        ],
        "current_state_monitor_not_reused_as_evidence": True,
    },
    "candidate_components": COMPONENTS,
    "weighting": {
        "rule": "fixed_equal_weight_arithmetic_mean",
        "data_selected_weights_permitted": False,
        "outcome_selected_weights_permitted": False,
        "renormalization_when_missing_permitted": False,
        "weights_sum": {"numerator": 3, "denominator": 3},
    },
    "frequency_alignment": {
        "factor_period_label": "first_calendar_day_t",
        "information_cutoff": "strictly_before_00_00_00_UTC_on_first_calendar_day_t",
        "flow_endpoint": "latest_common_interest_receipts_deficit_observation_month_available_before_cutoff",
        "flow_window": "exactly_twelve_consecutive_common_observation_months_ending_at_flow_endpoint",
        "debt_alignment": "latest_month_end_observation_available_before_cutoff",
        "gdp_alignment": "latest_quarterly_observation_vintage_available_before_cutoff",
        "state_carry_forward": "debt_and_gdp_only_within_staleness_limits_not_general_imputation",
        "maximum_staleness_months": {"flow_endpoint": 2, "debt": 2, "gdp": 4},
        "silent_frequency_interpolation_permitted": False,
    },
    "publication_and_pit": {
        "required_final_rule": "every_selected_value_requires_actual_available_at_strictly_before_factor_period_start_plus_release_revision_and_payload_hash_lineage",
        "revision_selection": "latest_revision_actually_available_before_factor_period_start",
        "current_research_only_fixed_lags_days": {
            "MTSR133FMS": 12,
            "MTSDS133FMS": 12,
            "interest_expense_usd": 12,
            "debt_outstanding_usd": 2,
            "GDP": 30,
        },
        "fixed_lags_admissible_as_historical_pit_evidence": False,
        "required_row_lineage": [
            "observation_date",
            "actual_available_at",
            "retrieved_at",
            "source_id",
            "series_id",
            "release_id",
            "revision_id",
            "source_payload_hash",
            "source_manifest_hash",
        ],
    },
    "standardization": {
        "applied_to": "each_raw_component_ratio_before_weighting",
        "window": "exactly_120_consecutive_prior_monthly_component_observations",
        "current_month_in_window": False,
        "future_observations_permitted": False,
        "estimator": "arithmetic_mean_and_sample_standard_deviation_n_minus_1",
        "formula": "z_component_t=(component_t-mean(component_t_minus_120_through_t_minus_1))/sample_sd(component_t_minus_120_through_t_minus_1)",
        "winsorization_permitted": False,
        "clipping_permitted": False,
        "minimum_sample_standard_deviation": "strictly_greater_than_zero",
    },
    "composite_and_factor": {
        "level_formula": "fiscal_stress_level_t=(z_interest_burden_t+z_deficit_burden_t+z_debt_burden_t)/3",
        "factor_formula": "fiscal_stress_composite_change_t=fiscal_stress_level_t-fiscal_stress_level_t_minus_1",
        "higher_level_meaning": "greater_fiscal_stress",
        "positive_change_meaning": "fiscal_stress_increased_from_prior_month",
        "horizon_aggregation": "level_difference_from_episode_start_t_to_t_plus_h",
        "marginal_component_recombination_permitted": False,
    },
    "missingness": {
        "component_imputation_permitted": False,
        "partial_composite_permitted": False,
        "weight_renormalization_permitted": False,
        "interpolation_permitted": False,
        "missing_if": [
            "any_required_input_is_missing_or_not_available_before_cutoff",
            "flow_months_are_not_twelve_consecutive_common_months",
            "receipt_or_gdp_denominator_is_nonpositive",
            "any_input_exceeds_its_staleness_limit",
            "any_component_lacks_120_consecutive_prior_values",
            "any_component_prior_window_has_zero_or_nonfinite_sample_standard_deviation",
            "current_or_prior_composite_level_is_missing",
        ],
        "missing_output": "abstain_no_factor_value",
    },
    "unavailable_data_archives": BLOCKERS[:7],
    "preregistration": {
        "status": "method_proposal_complete_data_archives_blocked",
        "empirical_outcomes_inspected": False,
        "empirical_results_present": False,
        "scenario_results_accessed": False,
        "database_mutated": False,
        "admission_claimed": False,
        "mutation_policy": "new_version_required",
    },
    "blockers": BLOCKERS,
    "authority": AUTHORITY,
}

_FORBIDDEN_RESULT_KEYS = {
    "account_results",
    "calibration_estimates",
    "empirical_outcomes",
    "episode_returns",
    "factor_outcomes",
    "portfolio_losses",
    "scenario_magnitudes",
    "scenario_outcomes",
    "trade_recommendations",
}


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            payload,
            allow_nan=False,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _same_types_and_values(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(
            _same_types_and_values(actual[key], expected[key]) for key in expected
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _same_types_and_values(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def _reject_results(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, nested in value.items():
            normalized = str(key).lower()
            if normalized in _FORBIDDEN_RESULT_KEYS or "outcome" in normalized:
                if normalized not in {
                    "empirical_outcomes_inspected",
                    "scenario_results_accessed",
                    "scenario_outcomes_authorized",
                    "outcome_selected_weights_permitted",
                }:
                    raise ValueError(f"empirical result field is prohibited: {key}")
            _reject_results(nested)
    elif isinstance(value, list):
        for nested in value:
            _reject_results(nested)


def validate_repository_bindings() -> None:
    for name, binding in REPOSITORY_BINDINGS.items():
        actual = hashlib.sha256((REPO_ROOT / binding["path"]).read_bytes()).hexdigest()
        if actual != binding["file_sha256"]:
            raise ValueError(f"fiscal methodology repository binding changed: {name}")


def validate_fiscal_stress_proposal(payload: Mapping[str, Any]) -> dict[str, Any]:
    _reject_results(payload)
    if not _same_types_and_values(dict(payload), EXPECTED_PROPOSAL):
        raise ValueError("fiscal-stress proposal differs from the exact no-results contract")
    validate_repository_bindings()
    return {
        "valid": True,
        "methodology_version": METHODOLOGY_VERSION,
        "owner_profile_id": OWNER_PROFILE_ID,
        "content_hash": canonical_hash(payload),
        "status": "method_proposal_complete_data_archives_blocked",
        "admission_authorized": False,
        "historical_pit_authorized": False,
        "blockers": list(BLOCKERS),
    }
