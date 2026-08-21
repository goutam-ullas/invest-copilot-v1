"""Pure foundation contract for forward expectations and regime paths."""

from __future__ import annotations

from itertools import product
from typing import Any, Mapping


CORE_STATES = (
    "productivity_disinflationary_growth",
    "inflationary_growth",
    "ordinary_normalization",
    "stagflation",
    "deflationary_contraction",
    "prolonged_low_real_growth",
)
LIQUIDITY_STATES = ("normal", "stressed")
POLICY_STATES = ("conventional", "fiscal_dominance")
FRONTIER_POINTS = ("R04", "R06", "R08", "R10", "R12", "R14", "R16")
SLEEVES = (
    "global_equity",
    "nominal_bonds",
    "inflation_linked_bonds",
    "gold",
    "broad_commodities",
    "cash",
)
REQUIRED_BASELINES = (
    "joint_state_climatology",
    "joint_state_persistence",
    "unconditional_structural_returns",
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def joint_state_ids() -> tuple[str, ...]:
    """Return the frozen mutually exclusive state-space identifiers."""
    return tuple(
        f"{core}__liquidity_{liquidity}__policy_{policy}"
        for core, liquidity, policy in product(
            CORE_STATES, LIQUIDITY_STATES, POLICY_STATES,
        )
    )


def build_foundation_contract(source_bindings: Mapping[str, str]) -> dict[str, Any]:
    """Build the deterministic F8.0 contract without reading economic values."""
    required_sources = {
        "master_plan_v11",
        "frontier_kit_v9",
        "scenario_contract_d6",
        "pmo1_terminal_disposition",
    }
    _require(set(source_bindings) == required_sources, "source binding set differs")
    _require(
        all(isinstance(value, str) and len(value) == 64 for value in source_bindings.values()),
        "source binding hash differs",
    )
    states = [
        {
            "state_id": state_id,
            "core_state": core,
            "liquidity_overlay": liquidity,
            "policy_overlay": policy,
        }
        for (core, liquidity, policy), state_id in zip(
            product(CORE_STATES, LIQUIDITY_STATES, POLICY_STATES),
            joint_state_ids(),
            strict=True,
        )
    ]
    return {
        "schema_version": "1.0",
        "artifact": "f8_forward_expectations_regime_paths_foundation",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "RESEARCH_FOUNDATION_NO_ECONOMIC_VALUE_ACCESS",
        "source_bindings": dict(sorted(source_bindings.items())),
        "horizon": {
            "frequency": "quarterly",
            "quarters": 40,
            "years": 10,
            "rebalancing_rule": "frozen_frontier_policy_bands_only",
        },
        "frontier_points": list(FRONTIER_POINTS),
        "sleeves": list(SLEEVES),
        "state_dimensions": {
            "core_states": list(CORE_STATES),
            "liquidity_overlays": list(LIQUIDITY_STATES),
            "policy_overlays": list(POLICY_STATES),
        },
        "joint_states": states,
        "taxonomy_rule": "frozen_before_conditional_return_or_portfolio_outcome_access",
        "structural_return_components": {
            "global_equity": [
                "dividend_yield", "net_buybacks", "real_earnings_growth",
                "inflation", "valuation_normalization", "fees_and_tax",
            ],
            "nominal_bonds": [
                "yield_to_maturity", "roll_and_carry", "default_loss",
                "terminal_yield_duration_effect", "fees_and_tax",
            ],
            "inflation_linked_bonds": [
                "starting_real_yield", "realized_inflation",
                "terminal_real_yield_duration_effect", "fees_and_tax",
            ],
            "cash": ["short_rate_path", "fees_and_tax"],
            "gold": ["real_rate", "currency", "inflation", "crisis_state"],
            "broad_commodities": [
                "collateral_yield", "curve_roll", "spot_inflation_response",
                "implementation_drag",
            ],
            "currency": ["eur_translation", "hedging_carry", "hedging_cost"],
        },
        "required_baselines": list(REQUIRED_BASELINES),
        "validation": {
            "probability_metrics": ["brier_score", "log_loss", "calibration"],
            "distribution_metrics": [
                "interval_coverage", "probability_integral_transform", "tail_exceedance",
            ],
            "comparison_mode": "walk_forward_point_in_time_origins_only",
            "conditional_admission_rule": (
                "improve_probability_calibration_and_out_of_sample_distribution_quality_"
                "without_materially_worsening_tail_coverage"
            ),
            "failure_fallback": "unconditional_structural_model_plus_named_stresses",
        },
        "required_outputs_per_frontier_point": [
            "nominal_cagr_p05_p25_p50_p75_p95",
            "real_cagr_p05_p25_p50_p75_p95",
            "seven_and_ten_year_hurdle_clearance_probabilities",
            "maximum_drawdown_distribution",
            "underwater_duration_distribution",
            "regime_and_sleeve_attribution",
            "current_and_successor_state_probabilities_with_uncertainty",
            "adjacent_point_regret",
            "plain_language_loss_biographies",
            "separate_cost_currency_and_provisional_tax_layers",
        ],
        "source_admission_content_sanity": {
            "required": True,
            "fields": [
                "first_observations", "last_observations", "minimum", "maximum",
                "sign_distribution", "missingness", "units_interpretation",
                "reviewer_countersignature",
            ],
        },
        "return_convention_reconciliation": {
            "required_before_cross_source_publication": True,
            "conventions": ["nominal_total_return", "excess_return", "real_return"],
        },
        "authority": {
            "research_design": True,
            "pure_implementation": True,
            "synthetic_testing": True,
            "economic_value_access": False,
            "model_fitting": False,
            "frontier_selection": False,
            "tactical_tilts": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }


def validate_foundation_contract(contract: Mapping[str, Any]) -> None:
    """Fail closed when the foundation expands scope or changes its taxonomy."""
    _require(contract.get("schema_version") == "1.0", "schema version differs")
    _require(
        contract.get("artifact") == "f8_forward_expectations_regime_paths_foundation",
        "artifact differs",
    )
    _require(tuple(contract.get("frontier_points", ())) == FRONTIER_POINTS, "frontier differs")
    _require(tuple(contract.get("sleeves", ())) == SLEEVES, "sleeves differ")
    dimensions = contract.get("state_dimensions") or {}
    _require(tuple(dimensions.get("core_states", ())) == CORE_STATES, "core states differ")
    _require(
        tuple(dimensions.get("liquidity_overlays", ())) == LIQUIDITY_STATES,
        "liquidity states differ",
    )
    _require(
        tuple(dimensions.get("policy_overlays", ())) == POLICY_STATES,
        "policy states differ",
    )
    state_ids = tuple(row.get("state_id") for row in contract.get("joint_states", ()))
    _require(state_ids == joint_state_ids(), "joint state space differs")
    _require(len(set(state_ids)) == 24, "joint states are not unique and exhaustive")
    _require(
        tuple(contract.get("required_baselines", ())) == REQUIRED_BASELINES,
        "baseline set differs",
    )
    _require(
        contract.get("taxonomy_rule")
        == "frozen_before_conditional_return_or_portfolio_outcome_access",
        "taxonomy is not outcome blind",
    )
    authority = contract.get("authority") or {}
    forbidden = (
        "economic_value_access", "model_fitting", "frontier_selection", "tactical_tilts",
        "allocation", "deployment", "orders", "trades",
    )
    _require(all(authority.get(key) is False for key in forbidden), "authority exceeds F8.0")
    _require(
        (contract.get("source_admission_content_sanity") or {}).get("required") is True,
        "content sanity is not mandatory",
    )
    _require(
        (contract.get("return_convention_reconciliation") or {}).get(
            "required_before_cross_source_publication"
        ) is True,
        "return conventions are not reconciled",
    )


__all__ = (
    "CORE_STATES", "FRONTIER_POINTS", "LIQUIDITY_STATES", "POLICY_STATES",
    "REQUIRED_BASELINES", "SLEEVES", "build_foundation_contract",
    "joint_state_ids", "validate_foundation_contract",
)
