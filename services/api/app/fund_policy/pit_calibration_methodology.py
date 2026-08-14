"""No-results Stage 3 PIT methodology pending exact vintage-manifest binding."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence


METHODOLOGY_VERSION = "stage3-pit-calibration-methodology:v2"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
REQUIRED_HORIZONS_MONTHS = (3, 6, 12)
TECHNOLOGY_RELATIVE_AGGREGATION_METHOD = "separately_compound_legs_then_subtract"
MINIMUM_PRIOR_MONTHS = 120
LOWER_QUANTILE = 0.20
UPPER_QUANTILE = 0.80
REPO_ROOT = Path(__file__).resolve().parents[4]

V1_AUDIT_PATH = "docs/fund/stage3-pit-calibration-methodology-prereg-2026-08-06.json"
V1_AUDIT_SHA256 = "b246f295cadf93bfef165fbb0e374fb1ff32b27c9111632fc87c20f3f5ff523b"

FACTOR_CONTRACT = {
    "credit_spreads": {"unit": "basis_points", "semantic_measure": "change_bps"},
    "energy_commodities": {"unit": "decimal_return", "semantic_measure": "total_return_pct"},
    "fiscal_stress": {"unit": "standard_score", "semantic_measure": "fiscal_stress_composite_change"},
    "global_equity": {"unit": "decimal_return", "semantic_measure": "total_return_pct"},
    "growth": {"unit": "percentage_point", "semantic_measure": "real_growth_direction_and_acceleration"},
    "inflation": {"unit": "percentage_point", "semantic_measure": "inflation_direction_and_acceleration"},
    "market_liquidity": {"unit": "decimal_change", "semantic_measure": "bid_ask_and_haircut_change_pct"},
    "real_yield": {"unit": "basis_points", "semantic_measure": "change_bps"},
    "technology_equity": {"unit": "decimal_return", "semantic_measure": "total_return_pct"},
    "technology_relative_equity": {
        "unit": "decimal_return",
        "semantic_measure": "technology_minus_global_return",
    },
    "ten_year_yield": {"unit": "basis_points", "semantic_measure": "change_bps"},
}

SCENARIO_MINIMUM_DISTINCT_EPISODES = {
    "goldilocks": 8,
    "reflation": 8,
    "stagflation": 8,
    "recession_disinflation": 8,
    "fiscal_bond_selloff": 5,
    "technology_drawdown": 5,
    "energy_shock": 5,
    "liquidity_crisis": 5,
}

REPOSITORY_BINDINGS = {
    "v1_audit_artifact": {"path": V1_AUDIT_PATH, "sha256": V1_AUDIT_SHA256},
    "scenario_config": {
        "path": "services/api/config/fund_scenarios/pilot_project_owner_personal_fund.json",
        "file_sha256": "543a0e72a0744c1e73ea2827b3d7c5ecc4c2db05a13bfb435499ae787951b378",
        "canonical_content_sha256": "ddb572aece919394337b588b94df07ca6990bb38bc5180ac797bdbf0c5a08d22",
    },
    "named_scenario_mapping_code": {
        "path": "services/api/app/fund_policy/named_scenario_mapping.py",
        "file_sha256": "fce82928097bd9fd4677ebf439d4067eb5efc7df8e7fcc5743540ab09535769a",
    },
    "named_scenario_contract_sha256": "b9b0229aceca733b2ea6a96709f114e71cad1bcc0dadc60cff76daa0413d5b20",
    "factor_contract_sha256": "36ad00f39a6e37fb73a0e5bbdad659657ad83f9cbf6e1cfd06b8dcc0a0376de4",
    "joint_calibration_code": {
        "path": "services/api/app/fund_policy/historical_scenario_calibration.py",
        "file_sha256": "217f61fc6ad4a891556da3c9a3da53e8a0b799e9733fcca0638cbffa3a205607",
    },
    "scenario_registry_code": {
        "path": "services/api/app/fund_policy/scenario_foundation.py",
        "file_sha256": "2a99ab771ccaf20e581126084308fe38cd68d5fdaeef2a8426b47936fff49154",
    },
}

TRANSFORMATION_AND_AGGREGATION_CONTRACT = {
    "factor_definitions": FACTOR_CONTRACT,
    "series_transformations_available": {
        "level_difference": "end_value_minus_start_value",
        "level_relative_change": "end_value_divided_by_nonzero_start_value_minus_one",
        "return_compounding": "product_one_plus_returns_t_plus_1_through_t_plus_h_minus_one",
    },
    "factor_specific_series_kind_and_change_method": "pending_exact_vintage_manifest_binding",
    "date_convention": "first_calendar_day_of_month",
    "monthly_cadence": "unique_consecutive_calendar_months",
    "window_endpoints": "level_t_to_t_plus_h_and_returns_t_plus_1_through_t_plus_h",
    "factor_alignment": "exact_shared_dates_same_episode_horizon_and_vintage",
    "joint_vector_rule": "complete_joint_factor_vector_per_window",
    "marginal_recombination_permitted": False,
    "cross_horizon_recombination_permitted": False,
    "missing_factor_imputation_permitted": False,
}

AUTHORITY = {
    "scenario_outcomes_authorized": False,
    "calibration_consumption_authorized": False,
    "account_results_authorized": False,
    "candidate_admission_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}

EXPECTED_PREREGISTRATION: dict[str, Any] = {
    "schema_version": "2.0",
    "artifact": "stage3_pit_calibration_methodology_prereg_v2",
    "as_of_date": "2026-08-06",
    "owner_profile_id": OWNER_PROFILE_ID,
    "methodology_version": METHODOLOGY_VERSION,
    "supersedes_without_mutating": {
        "path": V1_AUDIT_PATH,
        "sha256": V1_AUDIT_SHA256,
    },
    "repository_bindings": REPOSITORY_BINDINGS,
    "scope": {
        "frequency": "monthly",
        "date_convention": "first_calendar_day_of_month",
        "horizons_months": list(REQUIRED_HORIZONS_MONTHS),
        "point_in_time_inputs_required": True,
        "outcome_windows": "months_1_through_horizon_after_episode_start",
    },
    "factor_methodology": TRANSFORMATION_AND_AGGREGATION_CONTRACT,
    "expanding_window_thresholds": {
        "estimator": "empirical_quantile_nearest_rank",
        "lower_probability": LOWER_QUANTILE,
        "upper_probability": UPPER_QUANTILE,
        "minimum_prior_months": MINIMUM_PRIOR_MONTHS,
        "current_month_excluded": True,
        "future_observations_excluded": True,
        "reestimated_at_each_candidate_episode": True,
        "frozen_at_episode_start": True,
    },
    "episode_method": {
        "contiguous_trigger_months": "one_episode",
        "episode_start": "first_trigger_month",
        "episode_end": "last_contiguous_trigger_month",
        "episode_counting_unit": "whole_distinct_episode",
        "non_overlap_rule": "next_start_minus_prior_selected_start_gte_horizon_months",
        "overlapping_trigger_runs": "discard_later_run",
        "phase_timestamp": "episode_start",
        "phase_information_set": "available_by_episode_start_only",
    },
    "phase_sensitivity": {
        "start_state_dimensions": {
            "growth": ["rising", "falling"],
            "inflation": ["rising", "falling"],
        },
        "joint_phase_cells": [
            "growth_rising__inflation_rising",
            "growth_rising__inflation_falling",
            "growth_falling__inflation_rising",
            "growth_falling__inflation_falling",
        ],
        "early_late_split": "chronological_floor_half_early_remainder_late",
        "leave_one_episode_out": "omit_one_whole_episode_per_replication",
        "thresholds_refit_during_sensitivity": False,
        "insufficient_evidence": "abstain_no_pooling_or_imputation",
    },
    "minimum_evidence": {
        "scenario_minimum_distinct_episodes": SCENARIO_MINIMUM_DISTINCT_EPISODES,
        "phase_conditioned_total": 8,
        "all_joint_phase_cells_required": True,
        "per_joint_phase_cell": 3,
        "per_early_late_segment": 4,
        "remaining_after_leave_one_episode_out": 4,
        "scenario_specific_minimum_may_not_be_weakened": True,
    },
    "vintage_manifest_binding": {
        "status": "absent_pending_exact_hashes",
        "exact_manifest_hashes": [],
        "all_factor_source_manifests_required": True,
        "hash_algorithm": "sha256",
        "final_freeze_permitted": False,
        "outcomes_permitted_while_absent": False,
        "required_next_state": "new_version_with_exact_reviewed_vintage_manifest_hashes",
    },
    "preregistration": {
        "status": "preregistration_pending_exact_vintage_manifest_binding",
        "empirical_outcomes_inspected": False,
        "empirical_results_present": False,
        "scenario_magnitudes_present": False,
        "calibration_estimates_present": False,
        "mutation_policy": "new_version_required",
    },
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
}


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _file_sha256(path: str) -> str:
    return hashlib.sha256((REPO_ROOT / path).read_bytes()).hexdigest()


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


def _reject_result_keys(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, nested in value.items():
            if str(key) in _FORBIDDEN_RESULT_KEYS:
                raise ValueError(f"empirical result field is prohibited: {key}")
            _reject_result_keys(nested)
    elif isinstance(value, list):
        for nested in value:
            _reject_result_keys(nested)


def validate_repository_bindings() -> None:
    for name in (
        "v1_audit_artifact",
        "scenario_config",
        "named_scenario_mapping_code",
        "joint_calibration_code",
        "scenario_registry_code",
    ):
        binding = REPOSITORY_BINDINGS[name]
        expected = binding.get("file_sha256") or binding.get("sha256")
        if _file_sha256(binding["path"]) != expected:
            raise ValueError(f"repository binding changed: {name}")

    config = json.loads(
        (REPO_ROOT / REPOSITORY_BINDINGS["scenario_config"]["path"]).read_text(encoding="utf-8")
    )
    if canonical_hash(config) != REPOSITORY_BINDINGS["scenario_config"]["canonical_content_sha256"]:
        raise ValueError("scenario config canonical hash changed")
    if not _same_types_and_values(config.get("factor_contract"), FACTOR_CONTRACT):
        raise ValueError("scenario factor definitions changed")
    normalized_scenarios = {
        item["scenario_id"]: {
            key: item[key]
            for key in ("registry_horizon", "horizon_periods", "minimum_distinct_episodes", "criteria")
        }
        for item in config.get("scenarios", [])
    }
    if canonical_hash(normalized_scenarios) != REPOSITORY_BINDINGS["named_scenario_contract_sha256"]:
        raise ValueError("named scenario contract changed")
    if canonical_hash(config["factor_contract"]) != REPOSITORY_BINDINGS["factor_contract_sha256"]:
        raise ValueError("factor contract hash changed")


def validate_preregistration(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the exact pending v2 contract and its repository trust bindings."""
    _reject_result_keys(payload)
    if not _same_types_and_values(dict(payload), EXPECTED_PREREGISTRATION):
        raise ValueError("PIT calibration preregistration differs from the immutable v2 contract")
    validate_repository_bindings()
    return {
        "valid": True,
        "methodology_version": METHODOLOGY_VERSION,
        "owner_profile_id": OWNER_PROFILE_ID,
        "content_hash": canonical_hash(payload),
        "status": "preregistration_pending_exact_vintage_manifest_binding",
        "empirical_results_present": False,
        "final_freeze_permitted": False,
        "authority": dict(AUTHORITY),
    }


def _strict_positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _nearest_rank(values: Sequence[float], probability: float) -> float:
    ordered = sorted(values)
    rank = max(1, math.ceil(probability * len(ordered)))
    return float(ordered[rank - 1])


def expanding_window_thresholds(
    values: Sequence[float], *, minimum_prior_months: int = MINIMUM_PRIOR_MONTHS
) -> list[dict[str, float | int]]:
    """Calculate thresholds at t from observations strictly before t."""
    _strict_positive_int(minimum_prior_months, "minimum_prior_months")
    if minimum_prior_months != MINIMUM_PRIOR_MONTHS:
        raise ValueError("minimum history differs from the preregistered threshold")
    clean: list[float] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("threshold observations must be finite numbers")
        numeric = float(value)
        if not math.isfinite(numeric):
            raise ValueError("threshold observations must be finite numbers")
        clean.append(numeric)
    return [
        {
            "observation_index": index,
            "prior_observations": index,
            "lower_threshold": _nearest_rank(clean[:index], LOWER_QUANTILE),
            "upper_threshold": _nearest_rank(clean[:index], UPPER_QUANTILE),
        }
        for index in range(minimum_prior_months, len(clean))
    ]


def _month_index(value: str) -> int:
    if not isinstance(value, str):
        raise ValueError("period must be a canonical ISO date")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value or parsed.day != 1:
        raise ValueError("periods must use the first calendar day of each month")
    return parsed.year * 12 + parsed.month - 1


def _validated_monthly_return_leg(
    rows: Sequence[Mapping[str, Any]], *, leg_name: str, horizon_months: int
) -> tuple[list[str], list[float]]:
    if isinstance(rows, (str, bytes)) or not isinstance(rows, Sequence):
        raise ValueError(f"{leg_name} leg must be a sequence of monthly return rows")
    if len(rows) != horizon_months:
        raise ValueError(f"{leg_name} leg must contain exactly horizon_months rows")
    periods: list[str] = []
    returns: list[float] = []
    prior_month: int | None = None
    total_loss_seen = False
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping) or set(row) != {"period", "monthly_return"}:
            raise ValueError(f"{leg_name} leg row {index} has an invalid schema")
        month = _month_index(row["period"])
        if prior_month is not None and month != prior_month + 1:
            raise ValueError(f"{leg_name} leg dates must be unique consecutive months")
        prior_month = month
        value = row["monthly_return"]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{leg_name} monthly returns must be finite numbers")
        numeric = float(value)
        if not math.isfinite(numeric):
            raise ValueError(f"{leg_name} monthly returns must be finite numbers")
        if numeric < -1.0:
            raise ValueError(f"{leg_name} monthly returns cannot be below -100 percent")
        if total_loss_seen and numeric != 0.0:
            raise ValueError(f"{leg_name} returns after a total loss must be zero")
        if numeric == -1.0:
            total_loss_seen = True
        periods.append(str(row["period"]))
        returns.append(numeric)
    return periods, returns


def technology_relative_two_leg_horizon_return(
    technology_leg: Sequence[Mapping[str, Any]],
    global_leg: Sequence[Mapping[str, Any]],
    *,
    episode_start_period: str,
    horizon_months: int,
    aggregation_method: str = TECHNOLOGY_RELATIVE_AGGREGATION_METHOD,
) -> dict[str, float | int | str]:
    """Compound aligned technology/global legs separately, then subtract.

    Inputs are monthly decimal returns for the complete ``t+1`` through ``t+h``
    window. Missing or misaligned legs fail closed; this function never falls back
    to one leg and never compounds monthly active-return differences.
    """
    _strict_positive_int(horizon_months, "horizon_months")
    if horizon_months not in REQUIRED_HORIZONS_MONTHS:
        raise ValueError("horizon is not preregistered")
    if aggregation_method != TECHNOLOGY_RELATIVE_AGGREGATION_METHOD:
        raise ValueError(
            "monthly active returns must not be compounded; compound each leg separately"
        )
    episode_month = _month_index(episode_start_period)
    technology_periods, technology_returns = _validated_monthly_return_leg(
        technology_leg, leg_name="technology", horizon_months=horizon_months
    )
    global_periods, global_returns = _validated_monthly_return_leg(
        global_leg, leg_name="global", horizon_months=horizon_months
    )
    if technology_periods != global_periods:
        raise ValueError("technology and global leg dates must align exactly")
    window_months = [_month_index(period) for period in technology_periods]
    if window_months != list(range(episode_month + 1, episode_month + horizon_months + 1)):
        raise ValueError("leg dates must cover exactly t+1 through t+h")

    technology_return = math.prod(1.0 + value for value in technology_returns) - 1.0
    global_return = math.prod(1.0 + value for value in global_returns) - 1.0
    if not math.isfinite(technology_return) or not math.isfinite(global_return):
        raise ValueError("compounded leg returns must be finite")
    relative_return = technology_return - global_return
    if not math.isfinite(relative_return):
        raise ValueError("technology-relative return must be finite")
    return {
        "episode_start_period": episode_start_period,
        "window_start_period": technology_periods[0],
        "window_end_period": technology_periods[-1],
        "horizon_months": horizon_months,
        "aggregation_method": TECHNOLOGY_RELATIVE_AGGREGATION_METHOD,
        "technology_compounded_return": technology_return,
        "global_compounded_return": global_return,
        "technology_relative_return": relative_return,
    }


def select_non_overlapping_episodes(
    observations: Sequence[Mapping[str, Any]], *, horizon_months: int
) -> list[dict[str, Any]]:
    """Select whole trigger episodes without reading or returning outcomes."""
    _strict_positive_int(horizon_months, "horizon_months")
    if horizon_months not in REQUIRED_HORIZONS_MONTHS:
        raise ValueError("horizon is not preregistered")
    normalized: list[dict[str, Any]] = []
    prior_month: int | None = None
    for row in observations:
        if set(row) != {"period", "triggered", "growth_phase", "inflation_phase"}:
            raise ValueError("episode observation has an invalid schema")
        month = _month_index(row["period"])
        if prior_month is not None and month != prior_month + 1:
            raise ValueError("episode observations must be unique contiguous months")
        prior_month = month
        if not isinstance(row["triggered"], bool):
            raise ValueError("triggered must be boolean")
        if row["growth_phase"] not in {"rising", "falling"}:
            raise ValueError("growth phase is invalid")
        if row["inflation_phase"] not in {"rising", "falling"}:
            raise ValueError("inflation phase is invalid")
        normalized.append({**row, "month_index": month})

    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index, row in enumerate(normalized):
        if row["triggered"] and start is None:
            start = index
        if start is not None and (not row["triggered"] or index == len(normalized) - 1):
            end = index if row["triggered"] else index - 1
            runs.append((start, end))
            start = None

    selected: list[dict[str, Any]] = []
    prior_selected_month: int | None = None
    for start_index, end_index in runs:
        start_row = normalized[start_index]
        if (
            prior_selected_month is not None
            and start_row["month_index"] - prior_selected_month < horizon_months
        ):
            continue
        prior_selected_month = start_row["month_index"]
        selected.append(
            {
                "episode_number": len(selected) + 1,
                "start_period": start_row["period"],
                "end_period": normalized[end_index]["period"],
                "horizon_months": horizon_months,
                "growth_phase_at_start": start_row["growth_phase"],
                "inflation_phase_at_start": start_row["inflation_phase"],
                "joint_phase_cell": (
                    f"growth_{start_row['growth_phase']}__inflation_{start_row['inflation_phase']}"
                ),
            }
        )
    return selected


def build_sensitivity_plan(episodes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Enforce all preregistered sensitivity evidence floors without outcomes."""
    cells = EXPECTED_PREREGISTRATION["phase_sensitivity"]["joint_phase_cells"]
    numbers: list[int] = []
    phase_counts = {cell: 0 for cell in cells}
    for episode in episodes:
        number = episode.get("episode_number")
        _strict_positive_int(number, "episode_number")
        numbers.append(number)
        cell = episode.get("joint_phase_cell")
        if cell not in phase_counts:
            raise ValueError("joint phase cell is invalid")
        phase_counts[cell] += 1
    if numbers != list(range(1, len(numbers) + 1)):
        raise ValueError("episode numbers must be unique, sequential, and chronological")

    count = len(episodes)
    if count < 8:
        raise ValueError("phase-conditioned sensitivity requires at least eight episodes")
    split = count // 2
    early_count, late_count = split, count - split
    if early_count < 4 or late_count < 4:
        raise ValueError("early and late sensitivity segments require at least four episodes each")
    if any(value < 3 for value in phase_counts.values()):
        raise ValueError("every joint phase cell requires at least three episodes")
    if count - 1 < 4:
        raise ValueError("leave-one-episode-out requires at least four remaining episodes")

    return {
        "episode_count": count,
        "early_episode_numbers": numbers[:split],
        "late_episode_numbers": numbers[split:],
        "phase_cell_counts": phase_counts,
        "leave_one_episode_out": [
            {
                "omitted_episode_number": number,
                "remaining_episode_count": count - 1,
                "reportable": True,
            }
            for number in numbers
        ],
        "all_evidence_floors_met": True,
        "outcomes_calculated": False,
    }
