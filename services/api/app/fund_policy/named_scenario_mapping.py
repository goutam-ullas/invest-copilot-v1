"""Fail-closed contract for future empirical named-scenario mapping."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

from .scenario_foundation import SCENARIO_REGISTRY, validate_registry


MAPPING_VERSION = "named-scenario-mapping-preflight:v3"

REQUIRED_FACTOR_CONTRACT = {
    "credit_spreads": {"unit": "basis_points", "semantic_measure": "change_bps"},
    "energy_commodities": {"unit": "decimal_return", "semantic_measure": "total_return_pct"},
    "fiscal_stress": {"unit": "standard_score", "semantic_measure": "fiscal_stress_composite_change"},
    "global_equity": {"unit": "decimal_return", "semantic_measure": "total_return_pct"},
    "growth": {"unit": "percentage_point", "semantic_measure": "real_growth_direction_and_acceleration"},
    "inflation": {"unit": "percentage_point", "semantic_measure": "inflation_direction_and_acceleration"},
    "market_liquidity": {"unit": "decimal_change", "semantic_measure": "bid_ask_and_haircut_change_pct"},
    "real_yield": {"unit": "basis_points", "semantic_measure": "change_bps"},
    "technology_equity": {"unit": "decimal_return", "semantic_measure": "total_return_pct"},
    "technology_relative_equity": {"unit": "decimal_return", "semantic_measure": "technology_minus_global_return"},
    "ten_year_yield": {"unit": "basis_points", "semantic_measure": "change_bps"},
}

REQUIRED_SCENARIO_CONTRACT = {
    "goldilocks": {
        "registry_horizon": "12_month", "horizon_periods": 12, "minimum_distinct_episodes": 8,
        "criteria": [
            {"factor": "growth", "operator": "positive"},
            {"factor": "inflation", "operator": "negative"},
        ],
    },
    "reflation": {
        "registry_horizon": "12_month", "horizon_periods": 12, "minimum_distinct_episodes": 8,
        "criteria": [
            {"factor": "growth", "operator": "positive"},
            {"factor": "inflation", "operator": "positive"},
        ],
    },
    "stagflation": {
        "registry_horizon": "12_month", "horizon_periods": 12, "minimum_distinct_episodes": 8,
        "criteria": [
            {"factor": "growth", "operator": "negative"},
            {"factor": "inflation", "operator": "positive"},
        ],
    },
    "recession_disinflation": {
        "registry_horizon": "12_month", "horizon_periods": 12, "minimum_distinct_episodes": 8,
        "criteria": [
            {"factor": "growth", "operator": "negative"},
            {"factor": "inflation", "operator": "negative"},
        ],
    },
    "fiscal_bond_selloff": {
        "registry_horizon": "3_to_12_month", "horizon_periods": 12, "minimum_distinct_episodes": 5,
        "criteria": [
            {"factor": "fiscal_stress", "operator": "upper_quantile", "probability": 0.8},
            {"factor": "ten_year_yield", "operator": "upper_quantile", "probability": 0.8},
            {"factor": "real_yield", "operator": "upper_quantile", "probability": 0.8},
            {"factor": "global_equity", "operator": "negative"},
        ],
    },
    "technology_drawdown": {
        "registry_horizon": "1_to_6_month", "horizon_periods": 6, "minimum_distinct_episodes": 5,
        "criteria": [
            {"factor": "technology_relative_equity", "operator": "lower_quantile", "probability": 0.9},
            {"factor": "technology_equity", "operator": "lower_quantile", "probability": 0.8},
        ],
    },
    "energy_shock": {
        "registry_horizon": "3_to_12_month", "horizon_periods": 12, "minimum_distinct_episodes": 5,
        "criteria": [
            {"factor": "energy_commodities", "operator": "upper_quantile", "probability": 0.9},
            {"factor": "inflation", "operator": "positive"},
            {"factor": "growth", "operator": "negative"},
        ],
    },
    "liquidity_crisis": {
        "registry_horizon": "days_to_3_month", "horizon_periods": 3, "minimum_distinct_episodes": 5,
        "criteria": [
            {"factor": "credit_spreads", "operator": "upper_quantile", "probability": 0.9},
            {"factor": "global_equity", "operator": "lower_quantile", "probability": 0.9},
            {"factor": "market_liquidity", "operator": "upper_quantile", "probability": 0.9},
        ],
    },
}


def _canonical_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _validate_contract(mapping_contract: Mapping[str, Any]) -> list[dict[str, Any]]:
    if mapping_contract.get("factor_contract") != REQUIRED_FACTOR_CONTRACT:
        raise ValueError("named scenario factor contract differs from the governed contract")
    scenarios = mapping_contract.get("scenarios")
    if not isinstance(scenarios, list):
        raise ValueError("named scenario contracts are required")
    supplied = {}
    for item in scenarios:
        if not isinstance(item, Mapping):
            raise ValueError("named scenario contract entry must be a mapping")
        scenario_id = str(item.get("scenario_id") or "")
        if not scenario_id or scenario_id in supplied:
            raise ValueError("named scenario IDs are invalid or duplicated")
        supplied[scenario_id] = {
            key: item.get(key)
            for key in ("registry_horizon", "horizon_periods", "minimum_distinct_episodes", "criteria")
        }
    if supplied != REQUIRED_SCENARIO_CONTRACT:
        raise ValueError("named scenario definitions differ from the governed exact contract")
    registry_ids = {scenario.scenario_id for scenario in SCENARIO_REGISTRY}
    if set(supplied) != registry_ids:
        raise ValueError("named scenario contract does not match the governed registry")
    return scenarios


def build_named_scenario_mapping(
    *,
    calibrations_by_horizon: Mapping[int, Mapping[str, Any]],
    mapping_contract: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate mapping requirements, refusing empirical consumption for now."""
    scenarios = _validate_contract(mapping_contract)
    if calibrations_by_horizon:
        raise ValueError(
            "calibration consumption is disabled until signed point-in-time "
            "calibration acceptance and phase-sensitivity methods are implemented"
        )
    registry = validate_registry()
    required_horizons = sorted({item["horizon_periods"] for item in scenarios})
    candidates = [
        {
            "scenario_id": item["scenario_id"],
            "registry_horizon": item["registry_horizon"],
            "horizon_periods": item["horizon_periods"],
            "minimum_distinct_episodes": item["minimum_distinct_episodes"],
            "criteria": item["criteria"],
            "candidate_constructed": False,
            "blockers": [f"missing_horizon_calibration:{item['horizon_periods']}"],
        }
        for item in sorted(scenarios, key=lambda value: value["scenario_id"])
    ]
    blockers = [
        "historical_point_in_time_availability_manifests_required",
        "horizon_phase_sensitivity_method_required",
        "independent_mapping_review_required",
        *[f"missing_horizon_calibration:{horizon}" for horizon in required_horizons],
        "owner_acceptance_required",
        "signed_calibration_acceptance_protocol_required",
    ]
    result = {
        "schema_version": "1.0",
        "methodology_version": MAPPING_VERSION,
        "registry_version": registry["registry_version"],
        "registry_content_hash": registry["content_hash"],
        "mapping_contract_hash": _canonical_hash(mapping_contract),
        "required_horizons_months": required_horizons,
        "required_factor_contract": REQUIRED_FACTOR_CONTRACT,
        "scenario_candidates": candidates,
        "candidate_constructed": False,
        "complete": False,
        "mapping_accepted": False,
        "remaining_blockers": sorted(blockers),
        "controls": {
            "calibration_consumption_enabled": False,
            "database_write_performed": False,
            "account_results_generated": False,
            "scenario_probabilities_assigned": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }
    result["content_hash"] = _canonical_hash(result)
    return result
