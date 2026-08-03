from __future__ import annotations

import json

import pytest

from app.fund_policy import (
    DeploymentInputs,
    build_deployment_plan,
    evaluate_allocation_regret,
)


def test_current_aum_is_fully_assigned_without_idle_cash():
    plan = build_deployment_plan(DeploymentInputs(capital=362_729.39))

    assert plan.status == "model_deployment_ready"
    assert plan.aum_tier == "tier_1_below_500k"
    assert plan.capital_assignment_ratio == 1.0
    assert plan.objective["primary"] == "maximize_long_horizon_after_cost_after_tax_real_geometric_return"
    assert "allocation_regret" in plan.objective["penalties"]
    assert plan.effective_targets == {
        "liquidity_collateral_reserve": 0.15,
        "global_equity_core": 0.55,
        "active_long_only": 0.0,
        "nominal_treasuries": 0.10,
        "tips": 0.10,
        "gold": 0.075,
        "broad_commodities": 0.025,
        "funded_trend_vehicle": 0.0,
        "hedge_premium_reserve": 0.0,
        "research_transition_reserve": 0.0,
    }


def test_missing_candidate_evidence_redirects_capital_instead_of_idling_it():
    plan = build_deployment_plan(DeploymentInputs(capital=750_000))

    assert plan.effective_targets["active_long_only"] == 0.0
    assert plan.effective_targets["funded_trend_vehicle"] == 0.0
    assert plan.effective_targets["global_equity_core"] == 0.55
    assert plan.effective_targets["liquidity_collateral_reserve"] == 0.1375
    assert plan.effective_targets["nominal_treasuries"] == 0.10625
    assert plan.effective_targets["tips"] == 0.10625
    assert set(plan.redirected_sleeves) == {"active_long_only", "funded_trend_vehicle"}
    assert sum(plan.effective_targets.values()) == pytest.approx(1.0)


def test_admitted_sleeves_retain_their_strategic_allocations():
    plan = build_deployment_plan(DeploymentInputs(
        capital=750_000,
        admitted_sleeves=frozenset({"active_long_only", "funded_trend_vehicle"}),
    ))

    assert plan.effective_targets["active_long_only"] == 0.05
    assert plan.effective_targets["funded_trend_vehicle"] == 0.025
    assert plan.redirected_sleeves == {}


def test_regime_tilt_is_confidence_scaled_bounded_and_balanced():
    half = build_deployment_plan(DeploymentInputs(
        capital=362_729.39,
        regime="mixed_elevated_inflation",
        regime_confidence=0.5,
    ))
    full = build_deployment_plan(DeploymentInputs(
        capital=362_729.39,
        regime="stagflation",
        regime_confidence=1.0,
    ))

    assert half.effective_targets["nominal_treasuries"] == 0.0875
    assert half.effective_targets["tips"] == 0.105
    assert half.effective_targets["gold"] == 0.08
    assert sum(half.effective_targets.values()) == pytest.approx(1.0)
    assert full.effective_targets["global_equity_core"] == 0.50
    assert full.effective_targets["liquidity_collateral_reserve"] == 0.175
    assert sum(full.effective_targets.values()) == pytest.approx(1.0)


def test_fallback_and_regime_tilt_cannot_exceed_policy_bands():
    plan = build_deployment_plan(DeploymentInputs(
        capital=750_000,
        regime="goldilocks",
        regime_confidence=1.0,
    ))

    assert plan.effective_targets["global_equity_core"] == 0.55
    assert plan.effective_targets["liquidity_collateral_reserve"] == 0.1375
    assert sum(plan.effective_targets.values()) == pytest.approx(1.0)


def test_imperfect_account_truth_constrains_sequence_not_target():
    plan = build_deployment_plan(DeploymentInputs(
        capital=362_729.39,
        current_weights={"legacy_concentrated_equity": 1.0},
    ))

    assert plan.status == "model_deployment_ready"
    assert plan.transition_mode == "model_target_ready_account_sequence_constrained"
    assert len(plan.transition_constraints) == 2
    assert plan.sleeve_gaps["legacy_concentrated_equity"] == -1.0
    assert plan.sleeve_gaps["global_equity_core"] == 0.55


def test_complete_truth_enables_tax_aware_sleeve_rebalancing_state():
    plan = build_deployment_plan(DeploymentInputs(
        capital=362_729.39,
        account_truth_complete=True,
        tax_lots_complete=True,
    ))
    assert plan.transition_mode == "tax_aware_sleeve_rebalancing_ready"
    assert plan.transition_constraints == ()


def test_engine_never_generates_orders_or_security_selection():
    payload = build_deployment_plan(DeploymentInputs(capital=362_729.39)).to_dict()
    encoded = json.dumps(payload).lower()

    assert payload["execution"] == {
        "orders_generated": False,
        "security_selection_performed": False,
        "trade_execution_authorized": False,
        "purpose": "portfolio-level decision support only",
    }
    assert "ticker" not in encoded
    assert "quantity" not in encoded


@pytest.mark.parametrize("capital", [0, -1, 1_000_000.01])
def test_out_of_mandate_capital_fails_closed(capital):
    with pytest.raises(ValueError, match="capital"):
        build_deployment_plan(DeploymentInputs(capital=capital))


def test_current_weights_must_be_a_valid_allocation():
    with pytest.raises(ValueError, match="sum to 100%"):
        build_deployment_plan(DeploymentInputs(
            capital=362_729.39,
            current_weights={"legacy_concentrated_equity": 0.9},
        ))


def test_allocation_regret_uses_only_predeclared_admissible_alternative():
    result = evaluate_allocation_regret(
        portfolio_return=0.07,
        ordinary_costs=0.002,
        policy_benchmark_return=0.065,
        best_admissible_return=0.075,
        period="2027",
    )

    assert result["portfolio_net_return"] == pytest.approx(0.068)
    assert result["benchmark_relative_return"] == pytest.approx(0.003)
    assert result["allocation_regret"] == pytest.approx(0.007)
    assert result["method"] == "predeclared_admissible_alternatives_only"
