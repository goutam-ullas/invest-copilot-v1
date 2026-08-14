"""Fail-closed validation for the owner-pilot successor factor binding."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-successor-v3.json"
CANONICAL_SHA256 = "5303ab004cdda6971a0513f0049ea7913ade742a1ea542bdc03f6c07857d0317"

EXPECTED_SOURCE_MANIFESTS = {
    "fred_alfred": {"manifest_hash": "a8bdcb6ad17735fce5242f3f69d77656782ead3a8c378e5750bdbcdeab8c0a96", "historical_PIT_role": "strict_core_candidate_inputs"},
    "ecb_reference": {"manifest_hash": "1553e445cc0d1289e7ccdf31e866bd483c5ef19a313252da247827490b663dd6", "historical_PIT_role": "geographic_sensitivity_candidate_not_core"},
    "market_proxy": {"manifest_hash": "98e4b3f6ab26e295377fd59c09f8fcdfe7cd25b57aa40cbf6a5407d870689649", "historical_PIT_role": "none_prospective_diagnostic_only"},
    "fiscal_v2": {"manifest_hash": "2cfd25d58eab4ec184c34f1a781d76e69a25f3ab8840fdfab9bbf3031a0e9446", "historical_PIT_role": "none_forward_monitor_only"},
    "market_liquidity_v1": {"manifest_hash": "c1d201b21fc8e7606d46a04237eda829f018262f5127b86ac784bead277fd96e", "historical_PIT_role": "none_prospective_paper_only"},
}

EXPECTED_FACTOR_SEMANTICS = {
    "credit_spreads": (["BAMLH0A0HYM2"], "strict_historical_core_candidate", "US_high_yield_option_adjusted_spread_change_bps", "monthly_level_bps=100*last_available_month_level;horizon_change_bps=level_t_plus_h-level_t"),
    "growth": (["INDPRO"], "strict_historical_core_candidate", "US_industrial_production_yoy_growth_acceleration", "yoy_growth_t=100*(level_t/level_t_minus_12-1);acceleration_t=yoy_growth_t-yoy_growth_t_minus_1"),
    "inflation": (["CPIAUCSL"], "strict_historical_core_candidate", "US_headline_CPI_yoy_inflation_acceleration", "yoy_inflation_t=100*(level_t/level_t_minus_12-1);acceleration_t=yoy_inflation_t-yoy_inflation_t_minus_1"),
    "real_yield": (["DGS10", "T10YIE"], "strict_historical_core_candidate", "implied_US_ten_year_real_yield_change_bps", "monthly_level_bps=100*(DGS10-T10YIE);horizon_change_bps=level_t_plus_h-level_t"),
    "ten_year_yield": (["DGS10"], "outside_eight_proxy_acceptance_scope", "US_ten_year_nominal_yield_change_bps", "monthly_level_bps=100*last_available_month_level"),
    "energy_commodities": (["USO", "DEXUSEU"], "prospective_diagnostic_only", "roll_sensitive_oil_futures_ETF_total_return_in_EUR", "eur_return_t=(1+USO_usd_return_t)/(1+DEXUSEU_return_t)-1"),
    "global_equity": (["SPY", "DEXUSEU"], "prospective_diagnostic_only", "US_large_cap_equity_total_return_in_EUR_not_global_equity", "eur_return_t=(1+SPY_usd_return_t)/(1+DEXUSEU_return_t)-1"),
    "technology_equity": (["XLK", "DEXUSEU"], "prospective_diagnostic_only", "US_technology_sector_total_return_in_EUR_not_global_technology", "eur_return_t=(1+XLK_usd_return_t)/(1+DEXUSEU_return_t)-1"),
    "technology_relative_equity": (["XLK", "SPY", "DEXUSEU"], "prospective_diagnostic_only", "US_technology_relative_to_US_large_cap_two_leg_horizon_return", "compute_XLK_EUR_and_SPY_EUR_monthly_returns_separately_no_compounded_active_return"),
    "fiscal_stress": (["fiscal_stress_v2"], "forward_regime_monitor_only", "bound_fiscal_stress_v2_composite", "inherit_exact_operator_from_bound_fiscal_v2_reviewed_contract"),
    "market_liquidity": (["market_liquidity_v1"], "prospective_paper_only", "bound_bid_ask_and_repo_haircut_candidate", "inherit_exact_operator_from_bound_market_liquidity_v1_reviewed_contract"),
}

EXPECTED_KNOWN_BY_RULES = {
    "credit_spreads": "earliest_release_available_by_episode_start_with_0_to_120_day_lag",
    "growth": "earliest_release_available_by_episode_start_with_0_to_120_day_lag",
    "inflation": "earliest_release_available_by_episode_start_with_0_to_120_day_lag",
    "real_yield": "both_legs_earliest_release_available_by_episode_start_with_0_to_120_day_lag_no_one_leg_fallback",
    "ten_year_yield": "blocked_pending_separate_governance_decision",
    "energy_commodities": "prospective_sealed_observations_only_no_historical_PIT_claim",
    "global_equity": "prospective_sealed_observations_only_no_historical_PIT_claim",
    "technology_equity": "prospective_sealed_observations_only_no_historical_PIT_claim",
    "technology_relative_equity": "both_prospective_market_legs_and_shared_FX_required_no_one_leg_fallback",
    "fiscal_stress": "forward_observations_only_no_historical_joint_vector",
    "market_liquidity": "prospective_paper_observations_only",
}

EXPECTED_HORIZON_AGGREGATIONS = {
    "growth": "acceleration_change_h=acceleration_t_plus_h-acceleration_t",
    "inflation": "acceleration_change_h=acceleration_t_plus_h-acceleration_t",
    "ten_year_yield": "change_bps_h=level_t_plus_h-level_t",
    "energy_commodities": "product_of_1_plus_eur_return_minus_1",
    "global_equity": "product_of_1_plus_eur_return_minus_1",
    "technology_equity": "product_of_1_plus_eur_return_minus_1",
    "technology_relative_equity": "product_of_1_plus_XLK_EUR_returns_minus_product_of_1_plus_SPY_EUR_returns",
}

EXPECTED_REMAINING_GATES = [
    "independent_successor_binding_review",
    "exact_results_blind_preregistration_v3_binding_this_contract",
    "separate_threshold_power_and_economic_loss_budget_protocol",
    "same_timestamp_FX_or_separately_accepted_fixed_reference_rate_policy_before_USD_outcome_access",
]


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")).hexdigest()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_successor_factor_binding(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    expected_fields = {
        "schema_version", "artifact", "contract_version", "as_of_date", "owner_profile_id",
        "research_profile_id", "policy_currency", "status", "bindings", "source_manifests",
        "factor_roles", "non_factor_sleeve_roles", "scenario_disposition",
        "remaining_before_preregistration_freeze", "controls", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("successor factor binding fields differ from the exact contract")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("successor factor binding differs from frozen content")
    for binding in payload["bindings"].values():
        relative = Path(binding["path"])
        path = repo_root / relative
        if (
            relative.is_absolute() or ".." in relative.parts or path.is_symlink()
            or repo_root.resolve() not in path.resolve().parents
            or not path.is_file() or _sha(path) != binding["sha256"]
        ):
            raise ValueError("successor factor binding evidence is missing or changed")
    if payload["source_manifests"] != EXPECTED_SOURCE_MANIFESTS:
        raise ValueError("successor source-manifest identities or roles differ")
    roles = payload["factor_roles"]
    by_id = {item["factor_id"]: item for item in roles}
    expected_ids = {
        "credit_spreads", "energy_commodities", "fiscal_stress", "global_equity", "growth",
        "inflation", "market_liquidity", "real_yield", "technology_equity",
        "technology_relative_equity", "ten_year_yield",
    }
    if len(roles) != 11 or len(by_id) != 11 or set(by_id) != expected_ids:
        raise ValueError("successor binding must define exactly eleven unique factor roles")
    strict = {item["factor_id"] for item in roles if item["track"] == "strict_historical_core_candidate"}
    diagnostic = {item["factor_id"] for item in roles if item["track"] == "prospective_diagnostic_only"}
    if strict != {"credit_spreads", "growth", "inflation", "real_yield"}:
        raise ValueError("successor strict core differs from owner acceptance")
    if diagnostic != {
        "energy_commodities", "global_equity", "technology_equity", "technology_relative_equity"
    }:
        raise ValueError("successor market diagnostic roles differ from owner acceptance")
    if by_id["credit_spreads"]["source_series"] != ["BAMLH0A0HYM2"]:
        raise ValueError("successor credit proxy differs from owner acceptance")
    for factor_id, (sources, track, semantics, transformation) in EXPECTED_FACTOR_SEMANTICS.items():
        item = by_id[factor_id]
        if (
            item["source_series"] != sources or item["track"] != track
            or item["semantic_measure"] != semantics or item["transformation"] != transformation
            or item["known_by_rule"] != EXPECTED_KNOWN_BY_RULES[factor_id]
        ):
            raise ValueError(f"successor factor semantics differ: {factor_id}")
    if any(
        by_id[factor_id].get("horizon_aggregation") != operator
        for factor_id, operator in EXPECTED_HORIZON_AGGREGATIONS.items()
    ):
        raise ValueError("successor horizon operators differ")
    if any(
        by_id[factor_id].get("historical_PIT_authority") is not False
        for factor_id in diagnostic | {"fiscal_stress", "market_liquidity"}
    ):
        raise ValueError("non-core factor gained historical PIT authority")
    if any(item["current_admission"] is not False for item in roles):
        raise ValueError("successor binding prematurely admits a factor")
    scenario_binding = payload["bindings"]["scenario_registry"]
    registry = json.loads((repo_root / scenario_binding["path"]).read_text(encoding="utf-8"))
    non_core = expected_ids - strict
    expected_abstentions = {
        scenario["scenario_id"] for scenario in registry["scenarios"]
        if any(rule["factor"] in non_core for rule in scenario["criteria"])
    }
    disposition = payload["scenario_disposition"]
    expected_reasons = {
        "fiscal_bond_selloff": ["fiscal_stress_forward_only", "global_equity_historical_PIT_denied", "ten_year_yield_outside_acceptance_scope"],
        "technology_drawdown": ["technology_equity_historical_PIT_denied", "technology_relative_equity_historical_PIT_denied"],
        "energy_shock": ["energy_commodities_historical_PIT_denied"],
        "liquidity_crisis": ["market_liquidity_forward_only", "global_equity_historical_PIT_denied"],
    }
    if disposition["mandatory_abstention"] != expected_reasons or set(
        disposition["candidate_after_preregistration_and_all_remaining_gates"]
    ) != {scenario["scenario_id"] for scenario in registry["scenarios"]} - expected_abstentions:
        raise ValueError("successor scenario disposition differs from dependency graph")
    managed = payload["non_factor_sleeve_roles"].get("managed_futures") or {}
    if managed != {
        "status": "paper_only_zero_deployable_weight", "deployable_weight": 0,
        "historical_calibration_role": False, "candidate_admission": False,
    }:
        raise ValueError("managed futures role differs from accepted paper-only zero-weight status")
    if payload["remaining_before_preregistration_freeze"] != EXPECTED_REMAINING_GATES:
        raise ValueError("successor remaining preregistration gates differ")
    controls = payload["controls"]
    if controls["base_v2_mutated"] is not False or controls["admitted_factor_count"] != 0 or any(
        controls[key] is not False for key in (
            "database_rows_read", "database_rows_written", "outcome_values_accessed",
            "scenario_results_accessed", "calibration_run", "capital_deployment_authorized",
            "orders_authorized", "trades_authorized",
        )
    ):
        raise ValueError("successor no-results controls differ")
    authority = payload["authority"]
    if authority["successor_binding_candidate_complete"] is not True or any(
        authority[key] is not False for key in authority if key != "successor_binding_candidate_complete"
    ):
        raise ValueError("successor binding grants premature authority")
    return {
        "valid": True,
        "strict_core_candidates": 4,
        "prospective_market_diagnostics": 4,
        "mandatory_scenario_abstentions": 4,
        "admitted_factors": 0,
        "calibration_authorized": False,
    }


def load_and_validate_successor_factor_binding(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_successor_factor_binding(json.loads(path.read_text(encoding="utf-8")))
