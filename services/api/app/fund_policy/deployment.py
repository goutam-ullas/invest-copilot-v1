"""Regret-aware model deployment for the lean fund.

This module produces sleeve targets and monitoring state. It deliberately does
not select securities, construct orders, or authorize execution.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Mapping

from .policy import POLICY_VERSION, policy_for_aum


DEPLOYMENT_ENGINE_VERSION = "continuous-deployment:v1"
_TOLERANCE = 1e-9

REGIME_TILTS: dict[str, dict[str, float]] = {
    "goldilocks": {
        "liquidity_collateral_reserve": -0.025,
        "global_equity_core": 0.025,
    },
    "reflation": {
        "nominal_treasuries": -0.025,
        "tips": 0.010,
        "gold": 0.010,
        "broad_commodities": 0.005,
    },
    "mixed_elevated_inflation": {
        "liquidity_collateral_reserve": 0.005,
        "nominal_treasuries": -0.025,
        "tips": 0.010,
        "gold": 0.010,
    },
    "stagflation": {
        "global_equity_core": -0.050,
        "nominal_treasuries": -0.025,
        "liquidity_collateral_reserve": 0.025,
        "tips": 0.020,
        "gold": 0.020,
        "broad_commodities": 0.010,
    },
    "recession_disinflation": {
        "global_equity_core": -0.050,
        "broad_commodities": -0.010,
        "gold": -0.005,
        "liquidity_collateral_reserve": 0.015,
        "nominal_treasuries": 0.050,
    },
}

EVIDENCE_REQUIRED_SLEEVES = frozenset({
    "active_long_only",
    "funded_trend_vehicle",
    "hedge_premium_reserve",
})

FALLBACK_WEIGHTS: dict[str, dict[str, float]] = {
    "active_long_only": {"global_equity_core": 1.0},
    "funded_trend_vehicle": {
        "liquidity_collateral_reserve": 0.50,
        "nominal_treasuries": 0.25,
        "tips": 0.25,
    },
    "hedge_premium_reserve": {"liquidity_collateral_reserve": 1.0},
    "research_transition_reserve": {"liquidity_collateral_reserve": 1.0},
}


@dataclass(frozen=True)
class DeploymentInputs:
    capital: float
    current_weights: Mapping[str, float] | None = None
    admitted_sleeves: frozenset[str] = frozenset()
    regime: str = "mixed_elevated_inflation"
    regime_confidence: float = 0.0
    account_truth_complete: bool = False
    tax_lots_complete: bool = False


@dataclass(frozen=True)
class DeploymentPlan:
    engine_version: str
    policy_version: str
    status: str
    capital: float
    aum_tier: str
    strategic_targets: dict[str, float]
    effective_targets: dict[str, float]
    current_weights: dict[str, float]
    sleeve_gaps: dict[str, float]
    redirected_sleeves: dict[str, dict[str, Any]]
    objective: dict[str, Any]
    regime: dict[str, Any]
    capital_assignment_ratio: float
    transition_mode: str
    transition_constraints: tuple[str, ...]
    implementation_sequence: tuple[str, ...]
    monitoring: dict[str, Any]
    execution: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _validated_current_weights(weights: Mapping[str, float] | None) -> dict[str, float]:
    if not weights:
        return {}
    clean = {str(key): float(value) for key, value in weights.items()}
    if any(value < 0 for value in clean.values()):
        raise ValueError("current sleeve weights cannot be negative")
    if abs(sum(clean.values()) - 1.0) > 1e-6:
        raise ValueError("current sleeve weights must sum to 100%")
    return clean


def _strategic_targets(capital: float) -> tuple[Any, dict[str, float], dict[str, Any]]:
    tier = policy_for_aum(capital)
    if tier is None:
        raise ValueError("capital is outside the currently configured and approved AUM tiers")
    targets = {sleeve.sleeve_id: sleeve.band.target for sleeve in tier.nav_allocation}
    sleeves = {sleeve.sleeve_id: sleeve for sleeve in tier.nav_allocation}
    return tier, targets, sleeves


def _apply_regime_tilt(
    targets: dict[str, float], sleeves: Mapping[str, Any], regime: str, confidence: float
) -> tuple[dict[str, float], dict[str, float]]:
    confidence = max(0.0, min(1.0, float(confidence)))
    result = dict(targets)
    applied: dict[str, float] = {}
    for sleeve_id, full_tilt in REGIME_TILTS.get(regime, {}).items():
        if sleeve_id not in result:
            continue
        band = sleeves[sleeve_id].band
        proposed = result[sleeve_id] + full_tilt * confidence
        bounded = min(band.maximum, max(band.minimum, proposed))
        applied[sleeve_id] = bounded - result[sleeve_id]
        result[sleeve_id] = bounded

    residual = 1.0 - sum(result.values())
    if abs(residual) > _TOLERANCE:
        liquidity = sleeves["liquidity_collateral_reserve"].band
        proposed = result["liquidity_collateral_reserve"] + residual
        if not liquidity.minimum - _TOLERANCE <= proposed <= liquidity.maximum + _TOLERANCE:
            raise ValueError("bounded regime tilt cannot be balanced inside the liquidity band")
        result["liquidity_collateral_reserve"] = proposed
        applied["liquidity_collateral_reserve"] = applied.get("liquidity_collateral_reserve", 0.0) + residual
    return result, {key: round(value, 10) for key, value in applied.items() if abs(value) > _TOLERANCE}


def _redirect_unavailable(
    targets: dict[str, float], admitted_sleeves: frozenset[str]
) -> tuple[dict[str, float], dict[str, dict[str, Any]]]:
    result = dict(targets)
    redirected: dict[str, dict[str, Any]] = {}
    for sleeve_id in sorted(EVIDENCE_REQUIRED_SLEEVES):
        amount = result.get(sleeve_id, 0.0)
        if amount <= _TOLERANCE or sleeve_id in admitted_sleeves:
            continue
        result[sleeve_id] = 0.0
        allocations = {}
        for destination, share in FALLBACK_WEIGHTS[sleeve_id].items():
            addition = amount * share
            result[destination] = result.get(destination, 0.0) + addition
            allocations[destination] = addition
        redirected[sleeve_id] = {
            "reason": "candidate_not_admitted",
            "weight": amount,
            "fallback_allocations": allocations,
        }

    research = result.get("research_transition_reserve", 0.0)
    if research > _TOLERANCE:
        result["research_transition_reserve"] = 0.0
        result["liquidity_collateral_reserve"] += research
        redirected["research_transition_reserve"] = {
            "reason": "research_budget_is_not_an_asset_class",
            "weight": research,
            "fallback_allocations": {"liquidity_collateral_reserve": research},
        }
    return result, redirected


def _project_to_policy_bands(
    targets: dict[str, float], sleeves: Mapping[str, Any]
) -> dict[str, float]:
    result = dict(targets)
    liquidity_id = "liquidity_collateral_reserve"
    residual = 0.0
    for sleeve_id, sleeve in sleeves.items():
        if sleeve_id == liquidity_id:
            continue
        bounded = min(sleeve.band.maximum, max(sleeve.band.minimum, result[sleeve_id]))
        residual += result[sleeve_id] - bounded
        result[sleeve_id] = bounded

    result[liquidity_id] += residual
    liquidity = sleeves[liquidity_id].band
    if not liquidity.minimum - _TOLERANCE <= result[liquidity_id] <= liquidity.maximum + _TOLERANCE:
        raise ValueError("effective allocation cannot be projected inside policy bands")
    return result


def build_deployment_plan(inputs: DeploymentInputs) -> DeploymentPlan:
    """Build a fully assigned model portfolio and non-executable transition state."""
    current = _validated_current_weights(inputs.current_weights)
    tier, strategic, sleeves = _strategic_targets(float(inputs.capital))
    tilted, applied_tilts = _apply_regime_tilt(strategic, sleeves, inputs.regime, inputs.regime_confidence)
    effective, redirected = _redirect_unavailable(tilted, inputs.admitted_sleeves)
    effective = _project_to_policy_bands(effective, sleeves)
    assignment = sum(effective.values())
    if abs(assignment - 1.0) > 1e-8:
        raise ValueError("effective targets must assign 100% of capital")

    all_ids = sorted(set(current) | set(effective))
    gaps = {
        sleeve_id: round(effective.get(sleeve_id, 0.0) - current.get(sleeve_id, 0.0), 10)
        for sleeve_id in all_ids
    }
    constraints = []
    if not inputs.account_truth_complete:
        constraints.append("reconcile cash, liabilities, and current holdings before account-specific sequencing")
    if not inputs.tax_lots_complete:
        constraints.append("obtain tax lots before choosing which appreciated legacy positions to reduce first")

    transition_mode = "tax_aware_sleeve_rebalancing_ready" if not constraints else "model_target_ready_account_sequence_constrained"
    return DeploymentPlan(
        engine_version=DEPLOYMENT_ENGINE_VERSION,
        policy_version=POLICY_VERSION,
        status="model_deployment_ready",
        capital=float(inputs.capital),
        aum_tier=tier.tier_id,
        strategic_targets=strategic,
        effective_targets={key: round(value, 10) for key, value in effective.items()},
        current_weights=current,
        sleeve_gaps=gaps,
        redirected_sleeves=redirected,
        objective={
            "primary": "maximize_long_horizon_after_cost_after_tax_real_geometric_return",
            "method": "robust_policy_bands_with_bounded_confidence_scaled_regime_tilts",
            "hard_constraints": (
                "100_percent_capital_assignment",
                "10_percent_annualized_volatility_ceiling",
                "20_percent_drawdown_review_limit",
                "5_percent_single_issuer_limit_after_transition",
                "24_month_operating_liquidity",
                "no_unapproved_derivative_notional",
            ),
            "penalties": ("implementation_cost", "tax_drag", "illiquidity", "allocation_regret"),
            "false_precision_control": "no unconstrained mean_variance optimizer or single-regime forecast",
        },
        regime={
            "label": inputs.regime,
            "confidence": max(0.0, min(1.0, float(inputs.regime_confidence))),
            "applied_tilts": applied_tilts,
            "maximum_total_tactical_reallocation": 0.10,
        },
        capital_assignment_ratio=round(assignment, 10),
        transition_mode=transition_mode,
        transition_constraints=tuple(constraints),
        implementation_sequence=(
            "Assign all unencumbered cash and new contributions to the largest underweight strategic sleeves.",
            "Use dividends, distributions, and maturities to repair underweights without forced realization.",
            "Reduce issuer and factor concentration using verified loss and lowest-tax-cost lots first.",
            "Move remaining legacy gains toward target bands under the approved annual tax budget.",
        ),
        monitoring={
            "weekly": ("capital assignment", "issuer concentration", "band breaches", "data freshness"),
            "monthly": ("risk contribution", "scenario loss", "benchmark regret", "tax drag"),
            "rebalance_rule": "cash-flow-first; otherwise rebalance only on band breach or material risk-budget breach",
            "regime_tilt_rule": "bounded by sleeve bands and scaled by evidence confidence",
        },
        execution={
            "orders_generated": False,
            "security_selection_performed": False,
            "trade_execution_authorized": False,
            "purpose": "portfolio-level decision support only",
        },
    )


def evaluate_allocation_regret(
    *,
    portfolio_return: float,
    policy_benchmark_return: float,
    best_admissible_return: float,
    ordinary_costs: float = 0.0,
    period: str,
) -> dict[str, Any]:
    """Measure realized allocation regret without hindsight-only alternatives.

    ``best_admissible_return`` must come from the alternatives documented as
    implementable at the start of the measurement period.
    """
    if ordinary_costs < 0:
        raise ValueError("ordinary_costs cannot be negative")
    net_return = float(portfolio_return) - float(ordinary_costs)
    benchmark = float(policy_benchmark_return)
    admissible = float(best_admissible_return)
    return {
        "period": str(period),
        "portfolio_net_return": net_return,
        "policy_benchmark_return": benchmark,
        "best_predeclared_admissible_return": admissible,
        "benchmark_relative_return": net_return - benchmark,
        "allocation_regret": max(0.0, admissible - net_return),
        "method": "predeclared_admissible_alternatives_only",
    }
