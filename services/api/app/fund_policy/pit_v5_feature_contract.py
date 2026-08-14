"""Results-blind PIT v5 forecast-origin feature contract and pure constructor."""

from __future__ import annotations

import calendar
import hashlib
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v5-forecast-origin-feature-contract-2026-08-07.json"
CANONICAL_SHA256 = "fa0a841130304b677003779e1aaacd4312d51cce15b20771be4acce37850ce3a"
ORDERED_FEATURES = ["credit_spreads", "growth", "inflation", "real_yield"]
SOURCE_SERIES = {
    "credit_spreads": ["BAMLH0A0HYM2"],
    "growth": ["INDPRO"],
    "inflation": ["CPIAUCSL"],
    "real_yield": ["DGS10", "T10YIE"],
}
EXPECTED_FEATURES = [
    {"feature_id": "credit_spreads", "source_series": ["BAMLH0A0HYM2"], "frequency_class": "daily_or_business_day", "origin_formula": "100_times_latest_known_level", "selection": "latest_eligible_observation_date", "required_history": "one_eligible_observation", "staleness_limit": "pending_separate_results_blind_binding", "status": "specified_candidate_but_mandatory_abstention_until_staleness_limit_and_coverage_gate_are_frozen", "current_admission": False},
    {"feature_id": "growth", "source_series": ["INDPRO"], "frequency_class": "monthly", "origin_formula": "100_times_level_m_over_level_m_minus_12_minus_1_minus_100_times_level_m_minus_1_over_level_m_minus_13_minus_1", "selection": "latest_eligible_month_with_m_m_minus_1_m_minus_12_and_m_minus_13", "required_history": "four_latest_known_vintage_months_at_offsets_0_1_12_13_with_positive_denominators", "staleness_limit": "pending_separate_results_blind_binding", "status": "specified_candidate_but_mandatory_abstention_until_staleness_limit_and_coverage_gate_are_frozen", "current_admission": False},
    {"feature_id": "inflation", "source_series": ["CPIAUCSL"], "frequency_class": "monthly", "origin_formula": "100_times_level_m_over_level_m_minus_12_minus_1_minus_100_times_level_m_minus_1_over_level_m_minus_13_minus_1", "selection": "latest_eligible_month_with_m_m_minus_1_m_minus_12_and_m_minus_13", "required_history": "four_latest_known_vintage_months_at_offsets_0_1_12_13_with_positive_denominators", "staleness_limit": "pending_separate_results_blind_binding", "status": "specified_candidate_but_mandatory_abstention_until_staleness_limit_and_coverage_gate_are_frozen", "current_admission": False},
    {"feature_id": "real_yield", "source_series": ["DGS10", "T10YIE"], "frequency_class": "daily_or_business_day", "origin_formula": "100_times_DGS10_level_minus_T10YIE_level_on_latest_common_eligible_observation_date", "selection": "latest_common_eligible_observation_date_with_both_legs", "required_history": "both_legs_on_same_observation_date", "staleness_limit": "pending_separate_results_blind_binding", "status": "specified_candidate_but_mandatory_abstention_until_staleness_limit_and_coverage_gate_are_frozen", "current_admission": False},
]
EXPECTED_BINDINGS = {
    "pit_v4_independent_review": ("docs/fund/stage3-pit-v4-continuous-forecast-independent-review-2026-08-07.json", "01076044090f0d921c607c24fe390ab0f4878f7bc083f62a1ed79f9d75a8ca86", "rejection_and_required_forecast_origin_remediation"),
    "successor_factor_binding_v3": ("services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-successor-v3.json", "ab1c46afea5ed2be5b4aa3db8e30e7264fe7509d07a2bc734c8e60d1f03db640", "source_identity_and_time_t_transformation_predecessor_not_horizon_operator_authority"),
    "vintage_foundation_status": ("docs/fund/stage3-pit-vintage-foundation-status-2026-08-06.json", "207b0fbd84a9190fa9cfbac717a18aa2dd7daedd496d5ee20ae5c10832dea34c", "sealed_manifest_and_authority_status"),
    "vintage_foundation_independent_review": ("docs/fund/stage3-pit-vintage-foundation-independent-review-2026-08-06.json", "7265f88029aa16122c7cee594eb8d2f3b54694989f7c1dd4b08e4e3fc11f3a8f", "reviewed_vintage_lineage_boundary"),
    "fred_alfred_ingestion_manifest": ("docs/fund/fred-alfred-vintage-ingestion-2026-08-04.json", "23a3b558004f8bcbe1ee56ad75f4636fd96b695514d1d2aae1be119166455cdd", "metadata_only_series_coverage_not_value_authority"),
    "macro_vintage_manifest_validator": ("services/api/app/fund_policy/macro_vintage_manifest.py", "c0fc4f737e2660b9b097db0f5e249b3f3a52c2e4e1995111abb11c2c3d28bb5f", "available_at_and_observation_date_lineage_semantics"),
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(_strict_equal(actual[key], value) for key, value in expected.items())
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(_strict_equal(left, right) for left, right in zip(actual, expected))
    return actual == expected


def _parse_timestamp(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError("available_at must be a timezone-aware ISO timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("available_at must be a timezone-aware ISO timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError("available_at must be a timezone-aware ISO timestamp")
    return parsed.astimezone(timezone.utc)


def _parse_origin(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else _parse_timestamp(value)
    if parsed.tzinfo is None:
        raise ValueError("forecast origin must be timezone-aware")
    parsed = parsed.astimezone(timezone.utc)
    last_day = calendar.monthrange(parsed.year, parsed.month)[1]
    if (parsed.day, parsed.hour, parsed.minute, parsed.second, parsed.microsecond) != (last_day, 23, 59, 59, 0):
        raise ValueError("forecast origin must be calendar month end at 23:59:59 UTC")
    return parsed


def _eligible_vintages(rows: Iterable[Mapping[str, Any]], origin: datetime) -> dict[str, dict[date, Mapping[str, Any]]]:
    supported = {series for values in SOURCE_SERIES.values() for series in values}
    selected: dict[str, dict[date, tuple[datetime, str, Mapping[str, Any]]]] = {series: {} for series in supported}
    for row in rows:
        series = row.get("series_id")
        if series not in supported:
            continue
        available_at = _parse_timestamp(row.get("available_at"))
        try:
            observed = date.fromisoformat(str(row.get("observation_date")))
        except ValueError as exc:
            raise ValueError("observation_date must be an ISO calendar date") from exc
        if available_at > origin or observed > origin.date():
            continue
        revision_id = row.get("revision_id")
        value = row.get("value")
        if not isinstance(revision_id, str) or not revision_id:
            raise ValueError("eligible row revision_id must be non-empty text")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError("eligible row value must be a finite real number")
        candidate = (available_at, revision_id, row)
        current = selected[series].get(observed)
        if current is None or candidate[:2] > current[:2]:
            selected[series][observed] = candidate
    return {series: {observed: item[2] for observed, item in values.items()} for series, values in selected.items()}


def _abstain(reason: str) -> dict[str, Any]:
    return {"emitted": False, "value": None, "reason": reason, "observation_dates": []}


def _latest_level(rows: Mapping[date, Mapping[str, Any]], multiplier: float = 1.0) -> dict[str, Any]:
    if not rows:
        return _abstain("no_eligible_vintage")
    observed = max(rows)
    return {"emitted": True, "value": multiplier * float(rows[observed]["value"]), "reason": None, "observation_dates": [observed.isoformat()]}


def _shift_month(year: int, month: int, offset: int) -> tuple[int, int]:
    absolute = year * 12 + month - 1 + offset
    return absolute // 12, absolute % 12 + 1


def _monthly_acceleration(rows: Mapping[date, Mapping[str, Any]]) -> dict[str, Any]:
    by_month: dict[tuple[int, int], tuple[date, Mapping[str, Any]]] = {}
    for observed, row in rows.items():
        key = (observed.year, observed.month)
        if key not in by_month or observed > by_month[key][0]:
            by_month[key] = (observed, row)
    for current in sorted(by_month, reverse=True):
        keys = [current, _shift_month(*current, -1), _shift_month(*current, -12), _shift_month(*current, -13)]
        if not all(key in by_month for key in keys):
            continue
        values = [float(by_month[key][1]["value"]) for key in keys]
        if values[2] <= 0.0 or values[3] <= 0.0:
            return _abstain("nonpositive_yoy_denominator")
        value = 100.0 * (values[0] / values[2] - 1.0) - 100.0 * (values[1] / values[3] - 1.0)
        dates = [by_month[key][0].isoformat() for key in keys]
        return {"emitted": True, "value": value, "reason": None, "observation_dates": dates}
    return _abstain("insufficient_contiguous_known_vintage_history")


def _real_yield(dgs10: Mapping[date, Mapping[str, Any]], breakeven: Mapping[date, Mapping[str, Any]]) -> dict[str, Any]:
    common = set(dgs10) & set(breakeven)
    if not common:
        return _abstain("no_common_eligible_observation_date")
    observed = max(common)
    value = 100.0 * (float(dgs10[observed]["value"]) - float(breakeven[observed]["value"]))
    return {"emitted": True, "value": value, "reason": None, "observation_dates": [observed.isoformat()]}


def construct_forecast_origin_features(rows: Iterable[Mapping[str, Any]], *, origin: str | datetime) -> dict[str, Any]:
    """Construct synthetic/research candidates only; this function grants no data access."""
    cutoff = _parse_origin(origin)
    vintages = _eligible_vintages(rows, cutoff)
    features = {
        "credit_spreads": _latest_level(vintages["BAMLH0A0HYM2"], 100.0),
        "growth": _monthly_acceleration(vintages["INDPRO"]),
        "inflation": _monthly_acceleration(vintages["CPIAUCSL"]),
        "real_yield": _real_yield(vintages["DGS10"], vintages["T10YIE"]),
    }
    return {
        "origin": cutoff.isoformat(),
        "ordered_features": features,
        "candidate_vector_complete": all(item["emitted"] for item in features.values()),
        "model_use_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def validate_pit_v5_feature_contract(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    fields = {"schema_version", "artifact", "contract_version", "as_of_date", "owner_profile_id", "status", "purpose", "bindings", "results_blind_boundary", "forecast_origin_contract", "input_row_contract", "ordered_features", "leakage_prohibitions", "abstention_and_next_gates", "authority"}
    if not isinstance(payload, Mapping) or set(payload) != fields:
        raise ValueError("PIT v5 top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v5 canonical content differs")
    identity = {key: payload[key] for key in ("schema_version", "artifact", "contract_version", "as_of_date", "owner_profile_id", "status")}
    expected_identity = {"schema_version": "1.0", "artifact": "stage3_pit_v5_forecast_origin_feature_contract", "contract_version": "stage3-pit-forecast-origin-features:v5-candidate", "as_of_date": "2026-08-07", "owner_profile_id": "pilot_project_owner_personal_fund", "status": "results_blind_feature_contract_candidate_withheld_pending_independent_review_and_full_preregistration"}
    if not _strict_equal(identity, expected_identity):
        raise ValueError("PIT v5 identity differs")
    if payload["purpose"] != "replace_the_rejected_v4_ambiguous_predictor_names_with_exact_forecast_origin_features_that_use_only_information_known_at_the_origin_cutoff":
        raise ValueError("PIT v5 purpose differs")
    if set(payload["bindings"]) != set(EXPECTED_BINDINGS):
        raise ValueError("PIT v5 binding registry differs")
    for name, (path_text, sha256, role) in EXPECTED_BINDINGS.items():
        if not _strict_equal(payload["bindings"][name], {"path": path_text, "sha256": sha256, "role": role}):
            raise ValueError(f"PIT v5 binding identity differs: {name}")
        relative = Path(path_text)
        path = repo_root / relative
        if relative.is_absolute() or ".." in relative.parts or path.is_symlink() or repo_root.resolve() not in path.resolve().parents or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
            raise ValueError(f"PIT v5 binding missing or changed: {name}")
    boundary = payload["results_blind_boundary"]
    if set(boundary) != {"outcome_values_accessed", "predictor_values_accessed", "database_rows_read", "provider_series_values_fetched", "calibration_run", "backtest_run", "feature_parameters_selected_from_results"} or any(value is not False for value in boundary.values()):
        raise ValueError("PIT v5 results-blind boundary differs")
    origin = payload["forecast_origin_contract"]
    expected_origin = {"origin_id": "calendar_month_end_utc", "decision_cutoff": "origin_calendar_month_last_day_at_23_59_59_utc", "eligible_row_rule": "series_id_matches_and_observation_date_is_not_after_origin_date_and_available_at_is_not_after_decision_cutoff", "vintage_selection_rule": "for_each_series_and_observation_date_select_the_row_with_maximum_available_at_then_lexicographically_maximum_revision_id", "fixed_release_lag_assumed": False, "availability_lag_rule": "use_actual_available_at_timestamp_only_no_zero_to_120_day_search_or_assumed_lag", "retrieved_at_used_as_economic_known_by_timestamp": False, "latest_revised_value_fallback_permitted": False, "one_leg_fallback_permitted": False, "future_rows_must_be_ignored_before_value_parsing": True, "t_plus_h_inputs_permitted": False, "outcome_or_label_columns_permitted": False}
    if not _strict_equal(origin, expected_origin):
        raise ValueError("PIT v5 forecast-origin semantics differ")
    expected_rows = {"required_fields": ["series_id", "observation_date", "available_at", "revision_id", "value"], "observation_date_format": "ISO_8601_calendar_date", "available_at_format": "ISO_8601_timezone_aware_timestamp", "value_rule": "finite_real_number_and_not_boolean", "duplicate_resolution": "forecast_origin_contract.vintage_selection_rule", "unknown_series_rule": "ignore", "malformed_eligible_row_rule": "fail_closed_entire_feature_vector", "missing_required_history_rule": "feature_abstains"}
    if not _strict_equal(payload["input_row_contract"], expected_rows):
        raise ValueError("PIT v5 input-row semantics differ")
    features = payload["ordered_features"]
    if not _strict_equal(features, EXPECTED_FEATURES):
        raise ValueError("PIT v5 ordered feature semantics differ")
    leakage = payload["leakage_prohibitions"]
    expected_leakage = {"future_observations": "never_read_or_validate_values_from_rows_failing_the_origin_eligibility_rule", "future_vintages": "never_select_a_revision_with_available_at_after_the_decision_cutoff", "horizon_end_inputs": "prohibited_for_every_feature", "outcome_conditioning": "prohibited_for_feature_construction_missingness_staleness_and_parameter_choices", "revised_history_fallback": "prohibited_when_no_eligible_vintage_exists", "mutation_invariance_requirement": "changing_adding_or_removing_any_future_observation_or_future_vintage_must_not_change_the_origin_vector"}
    if not _strict_equal(leakage, expected_leakage):
        raise ValueError("PIT v5 leakage prohibitions differ")
    gates = payload["abstention_and_next_gates"]
    expected_gates = {"contract_can_compute_research_candidate_values_from_synthetic_or_later_authorized_rows": True, "all_four_features_currently_abstain_from_model_use": True, "reasons": ["staleness_limits_not_frozen", "date_only_joint_coverage_gate_not_frozen", "full_walk_forward_and_label_maturity_contract_not_frozen", "independent_statistical_and_code_review_pending", "owner_acceptance_pending"], "successor_does_not_rehabilitate_v4": True}
    if not _strict_equal(gates, expected_gates):
        raise ValueError("PIT v5 abstention gates differ")
    expected_authority = {"feature_contract_candidate_complete": True, "feature_contract_accepted": False, "model_specification_authorized": False, "source_value_fetch_authorized": False, "predictor_value_access_authorized": False, "outcome_value_access_authorized": False, "calibration_authorized": False, "backtest_authorized": False, "live_prediction_authorized": False, "factor_admission_authorized": False, "allocation_authorized": False, "capital_deployment_authorized": False, "orders_authorized": False, "trades_authorized": False}
    if not _strict_equal(payload["authority"], expected_authority):
        raise ValueError("PIT v5 authority differs")
    return {"valid": True, "status": "withheld_results_blind_candidate", "features": 4, "features_admitted": 0, "outcome_access_authorized": False, "allocation_authorized": False, "trades_authorized": False}


def load_and_validate_pit_v5_feature_contract(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_pit_v5_feature_contract(json.loads(path.read_text(encoding="utf-8")))
