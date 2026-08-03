from __future__ import annotations

import json
import math
from dataclasses import replace

import pytest

from app.fund_policy import (
    MandateInputs,
    build_policy_snapshot,
    load_owner_profile,
    policy_for_aum,
    validate_policy_definition,
)
from app.fund_policy.policy import (
    ANNUAL_OPTION_PREMIUM,
    AUM_TIERS,
    AUTHORIZATION_POLICY,
    CASH_PLUS_HURDLE,
    FUTURES_COLLATERAL,
    OVERLAY_GROSS_NOTIONAL,
    POLICY_BENCHMARK,
    PORTFOLIO_VOLATILITY,
    TIER_1_NAV,
    TIER_2_NAV,
    Band,
)


EXPECTED_SLEEVES = (
    "liquidity_collateral_reserve",
    "global_equity_core",
    "active_long_only",
    "nominal_treasuries",
    "tips",
    "gold",
    "broad_commodities",
    "funded_trend_vehicle",
    "hedge_premium_reserve",
    "research_transition_reserve",
)

EXPECTED_TIER_1 = {
    "liquidity_collateral_reserve": (0.10, 0.15, 0.25),
    "global_equity_core": (0.45, 0.55, 0.60),
    "active_long_only": (0.00, 0.00, 0.05),
    "nominal_treasuries": (0.05, 0.10, 0.15),
    "tips": (0.05, 0.10, 0.15),
    "gold": (0.05, 0.075, 0.10),
    "broad_commodities": (0.00, 0.025, 0.05),
    "funded_trend_vehicle": (0.00, 0.00, 0.05),
    "hedge_premium_reserve": (0.00, 0.00, 0.01),
    "research_transition_reserve": (0.00, 0.00, 0.05),
}

EXPECTED_TIER_2 = {
    "liquidity_collateral_reserve": (0.08, 0.125, 0.20),
    "global_equity_core": (0.40, 0.50, 0.55),
    "active_long_only": (0.00, 0.05, 0.08),
    "nominal_treasuries": (0.05, 0.10, 0.15),
    "tips": (0.05, 0.10, 0.15),
    "gold": (0.05, 0.075, 0.10),
    "broad_commodities": (0.00, 0.025, 0.05),
    "funded_trend_vehicle": (0.00, 0.025, 0.05),
    "hedge_premium_reserve": (0.00, 0.00, 0.01),
    "research_transition_reserve": (0.00, 0.00, 0.05),
}


def _confirmed_inputs(capital: float = 366_000.0) -> MandateInputs:
    return replace(load_owner_profile().mandate_inputs(), capital=capital)


def _bands(sleeves) -> dict[str, tuple[float, float, float]]:
    return {
        sleeve.sleeve_id: (sleeve.band.minimum, sleeve.band.target, sleeve.band.maximum)
        for sleeve in sleeves
    }


def _codes(snapshot) -> set[str]:
    return {issue.code for issue in snapshot.validation_errors}


def test_master_plan_v2_has_exactly_two_current_mandate_tiers():
    assert len(AUM_TIERS) == 2
    assert AUM_TIERS[0].tier_id == "tier_1_below_500k"
    assert AUM_TIERS[1].tier_id == "tier_2_500k_to_1m"
    assert policy_for_aum(366_000).tier_id == "tier_1_below_500k"
    assert policy_for_aum(499_999.99).tier_id == "tier_1_below_500k"
    assert policy_for_aum(500_000).tier_id == "tier_2_500k_to_1m"
    assert policy_for_aum(1_000_000).tier_id == "tier_2_500k_to_1m"
    assert policy_for_aum(0) is None
    assert policy_for_aum(1_000_000.01) is None


def test_both_tiers_contain_all_and_only_v2_sleeves():
    assert tuple(s.sleeve_id for s in TIER_1_NAV) == EXPECTED_SLEEVES
    assert tuple(s.sleeve_id for s in TIER_2_NAV) == EXPECTED_SLEEVES


def test_tier_1_bands_and_targets_match_master_plan_v3():
    assert _bands(TIER_1_NAV) == EXPECTED_TIER_1
    assert sum(s.band.target for s in TIER_1_NAV) == 1.0


def test_tier_2_bands_and_targets_match_master_plan_v3():
    assert _bands(TIER_2_NAV) == EXPECTED_TIER_2
    assert sum(s.band.target for s in TIER_2_NAV) == 1.0


def test_foundation_tier_has_no_active_trend_or_hedge_target():
    bands = _bands(TIER_1_NAV)
    assert bands["active_long_only"][1] == 0.0
    assert bands["funded_trend_vehicle"][1] == 0.0
    assert bands["hedge_premium_reserve"][1] == 0.0


def test_sleeves_separate_model_eligibility_from_evidence_admission():
    for tier in AUM_TIERS:
        statuses = {sleeve.sleeve_id: sleeve.authorization_status for sleeve in tier.nav_allocation}
        assert statuses["global_equity_core"] == "model_eligible"
        assert statuses["active_long_only"] == "evidence_required"
        assert statuses["funded_trend_vehicle"] == "evidence_required"
        assert tier.direct_futures_permitted is False


def test_confirmed_inputs_produce_model_but_never_authorize_execution():
    snapshot = build_policy_snapshot(_confirmed_inputs())
    assert snapshot.validation_errors == ()
    assert snapshot.status == "model_portfolio_ready"
    assert snapshot.authorization["automatic_authorization"] is False
    assert snapshot.authorization["capital_deployment_authorized"] is False
    assert snapshot.authorization["model_allocation_available"] is True
    assert snapshot.authorization["trade_execution_authorized"] is False


def test_missing_mandate_facts_fail_closed():
    snapshot = build_policy_snapshot(MandateInputs())
    assert snapshot.status == "blocked"
    assert {
        "capital",
        "base_currency",
        "tax_jurisdiction",
        "liabilities",
        "liquidity_needs",
    }.issubset({issue.field for issue in snapshot.validation_errors})
    assert snapshot.nav_allocation == ()


def test_each_required_mandate_fact_independently_blocks():
    cases = (
        (MandateInputs(None, "USD", "US", True, True), "capital"),
        (MandateInputs(366_000, None, "US", True, True), "base_currency"),
        (MandateInputs(366_000, "USD", None, True, True), "tax_jurisdiction"),
        (MandateInputs(366_000, "USD", "US", False, True), "liabilities"),
        (MandateInputs(366_000, "USD", "US", True, False), "liquidity_needs"),
    )
    for inputs, field in cases:
        snapshot = build_policy_snapshot(inputs)
        assert snapshot.status == "blocked"
        assert field in {issue.field for issue in snapshot.validation_errors}


def test_invalid_capital_and_currency_fail_closed():
    snapshot = build_policy_snapshot(MandateInputs(1_000_001, "USDD", "US", True, True))
    assert {"outside_configured_aum_tiers", "invalid_currency"}.issubset(_codes(snapshot))
    assert snapshot.status == "blocked"


def test_provisional_benchmark_exactly_matches_master_plan_v3_tier_1():
    assert POLICY_BENCHMARK["status"] == "provisional_pending_policy_approval"
    assert [(c["benchmark"], c["weight"]) for c in POLICY_BENCHMARK["components"]] == [
        ("MSCI ACWI Net Total Return", 0.55),
        ("FTSE 3-Month U.S. Treasury Bill Index", 0.15),
        ("Bloomberg U.S. Treasury 7-10 Year Index", 0.10),
        ("Bloomberg U.S. TIPS 1-10 Year Index", 0.10),
        ("LBMA Gold Price PM in USD", 0.075),
        ("Bloomberg Commodity Total Return Index", 0.025),
    ]
    assert sum(c["weight"] for c in POLICY_BENCHMARK["components"]) == 1.0


def test_hedge_premium_spend_is_cost_attribution_not_benchmark_input():
    benchmark_names = [component["benchmark"] for component in POLICY_BENCHMARK["components"]]
    assert all("hedge-premium spend" not in name.lower() for name in benchmark_names)
    assert math.isclose(
        sum(
            component["weight"]
            for component in POLICY_BENCHMARK["components"]
            if component["benchmark"] == "FTSE 3-Month U.S. Treasury Bill Index"
        ),
        0.15,
    )
    treatment = POLICY_BENCHMARK["portfolio_cost_attribution"]["actual_hedge_premium_spend"]
    assert treatment == {
        "benchmark_treatment": "excluded_from_benchmark_return",
        "portfolio_treatment": "reported_separately_as_cost_and_attribution_item",
        "unit": "annual_premium_over_nav",
    }


def test_cash_plus_hurdle_matches_master_plan_v3():
    assert CASH_PLUS_HURDLE["cash_proxy"] == "policy_currency_cash_or_short_government_bills"
    assert CASH_PLUS_HURDLE["annualized_spread"] == 0.025
    assert CASH_PLUS_HURDLE["measurement_window_years"] == 7
    assert CASH_PLUS_HURDLE["measurement_period"] == "rolling_seven_years_and_complete_market_cycles"
    assert CASH_PLUS_HURDLE["basis"] == "after_cost_after_tax_policy_currency_geometric_return"


def test_exposure_accounting_keeps_five_quantities_separate():
    snapshot = build_policy_snapshot(_confirmed_inputs(750_000))
    assert all(s.band.unit == "funded_nav" for s in snapshot.nav_allocation)
    assert FUTURES_COLLATERAL.unit == "nav_reserved_subset"
    assert OVERLAY_GROSS_NOTIONAL.unit == "gross_notional_over_nav"
    assert PORTFOLIO_VOLATILITY.unit == "annualized_volatility"
    assert snapshot.risk_budget["accounting_unit"] == "share_of_total_portfolio_risk"
    assert ANNUAL_OPTION_PREMIUM.unit == "annual_premium_over_nav"
    assert sum(s.band.target for s in snapshot.nav_allocation) == 1.0


def test_current_policy_does_not_authorize_direct_derivative_exposure():
    assert FUTURES_COLLATERAL.maximum == 0.0
    assert OVERLAY_GROSS_NOTIONAL.maximum == 0.0
    assert ANNUAL_OPTION_PREMIUM.target == 0.0
    assert ANNUAL_OPTION_PREMIUM.maximum == 0.005


def test_risk_objectives_match_owner_limits_and_remain_unapproved():
    snapshot = build_policy_snapshot(_confirmed_inputs())
    assert snapshot.portfolio_volatility.target == 0.08
    assert snapshot.portfolio_volatility.maximum == 0.10
    assert snapshot.risk_budget["portfolio_drawdown_limit"] == 0.20
    assert snapshot.risk_budget["first_real_capital_pilot_stop_and_review"] == 0.15
    assert snapshot.risk_budget["sleeve_risk_budgets"] == {}
    assert snapshot.risk_budget["status"] == "pending_scenario_validation_and_owner_approval_after_codex_challenge"


def test_owner_constraints_drive_policy_snapshot_instead_of_module_constants():
    inputs = replace(
        _confirmed_inputs(),
        cash_hurdle_spread=0.0175,
        inflation_hurdle_spread=0.0225,
        target_annualized_volatility=0.06,
        hard_annualized_volatility_ceiling=0.07,
        portfolio_drawdown_review_limit=0.12,
        pilot_drawdown_stop_and_review=0.09,
        single_issuer_limit_after_transition=0.03,
    )

    snapshot = build_policy_snapshot(inputs)

    assert snapshot.validation_errors == ()
    assert snapshot.cash_plus_hurdle["annualized_spread"] == 0.0175
    assert snapshot.cash_plus_hurdle["inflation_annualized_spread"] == 0.0225
    assert snapshot.portfolio_volatility == Band(0.0, 0.06, 0.07, "annualized_volatility")
    assert snapshot.risk_budget["portfolio_drawdown_limit"] == 0.12
    assert snapshot.risk_budget["first_real_capital_pilot_stop_and_review"] == 0.09
    assert snapshot.caps["maximum_single_issuer_nav"] == 0.03


def test_direct_mandate_inputs_cannot_bypass_semantic_validation():
    invalid = replace(
        _confirmed_inputs(),
        primary_objective="invented_objective",
        measurement_horizon_years=-10,
        evaluation_rolling_years=-7,
        cash_hurdle_spread=-0.01,
        inflation_hurdle_spread=float("inf"),
        target_annualized_volatility=-0.08,
        hard_annualized_volatility_ceiling=-0.10,
        portfolio_drawdown_review_limit=1.2,
        pilot_drawdown_stop_and_review=-0.15,
        single_issuer_limit_after_transition=-0.05,
        leverage_requires_separate_approval=False,
    )

    snapshot = build_policy_snapshot(invalid)

    assert snapshot.status == "blocked"
    fields = {issue.field for issue in snapshot.validation_errors}
    assert {
        "primary_objective",
        "measurement_horizon_years",
        "evaluation_rolling_years",
        "cash_hurdle_spread",
        "inflation_hurdle_spread",
        "target_annualized_volatility",
        "hard_annualized_volatility_ceiling",
        "portfolio_drawdown_review_limit",
        "pilot_drawdown_stop_and_review",
        "single_issuer_limit_after_transition",
        "leverage_requires_separate_approval",
    }.issubset(fields)


@pytest.mark.parametrize("capital", [float("nan"), float("inf"), True])
def test_direct_mandate_rejects_nonfinite_or_boolean_capital(capital):
    snapshot = build_policy_snapshot(replace(_confirmed_inputs(), capital=capital))

    assert snapshot.status == "blocked"
    assert snapshot.aum_tier is None
    assert "invalid_capital" in _codes(snapshot)


def test_direct_mandate_rejects_invalid_identity_and_confirmation_types():
    snapshot = build_policy_snapshot(replace(
        _confirmed_inputs(),
        base_currency=123,
        tax_jurisdiction="NLD",
        liabilities_confirmed=1,
        liquidity_needs_confirmed="yes",
    ))

    assert snapshot.status == "blocked"
    fields = {issue.field for issue in snapshot.validation_errors}
    assert {"base_currency", "tax_jurisdiction", "liabilities", "liquidity_needs"}.issubset(fields)


def test_direct_mandate_malformed_containers_block_without_raising():
    snapshot = build_policy_snapshot(replace(
        _confirmed_inputs(),
        primary_objective=["not", "hashable"],
        objective_currency=["EUR"],
        cash_hurdle_reference={"bad": "value"},
        target_annualized_volatility=[0.08],
        hard_annualized_volatility_ceiling={"value": 0.10},
        pilot_drawdown_stop_and_review=[0.15],
        portfolio_drawdown_review_limit={"value": 0.20},
    ))

    assert snapshot.status == "blocked"
    fields = {issue.field for issue in snapshot.validation_errors}
    assert {
        "primary_objective",
        "objective_currency",
        "cash_hurdle_reference",
        "target_annualized_volatility",
        "hard_annualized_volatility_ceiling",
        "pilot_drawdown_stop_and_review",
        "portfolio_drawdown_review_limit",
    }.issubset(fields)


def test_tier_caps_derive_from_tier_specific_bands():
    tier_1 = build_policy_snapshot(_confirmed_inputs(366_000)).caps
    tier_2 = build_policy_snapshot(_confirmed_inputs(750_000)).caps
    assert tier_1["minimum_liquidity_nav"] == 0.10
    assert tier_2["minimum_liquidity_nav"] == 0.08
    assert tier_1["maximum_active_nav"] == 0.05
    assert tier_2["maximum_active_nav"] == 0.08
    assert tier_1["maximum_funded_trend_nav"] == 0.05
    assert tier_2["maximum_funded_trend_nav"] == 0.05
    assert tier_1["maximum_research_transition_nav"] == 0.05
    assert tier_2["maximum_research_transition_nav"] == 0.05


def test_policy_definition_detects_tier_count_and_boundary_drift():
    assert "invalid_tier_count" in {
        issue.code for issue in validate_policy_definition(aum_tiers=AUM_TIERS[:1])
    }
    bad_second = replace(AUM_TIERS[1], minimum_aum=600_000)
    assert "invalid_tier_boundaries" in {
        issue.code for issue in validate_policy_definition(aum_tiers=(AUM_TIERS[0], bad_second))
    }


def test_policy_definition_detects_allocation_and_sleeve_drift():
    bad_sleeve = replace(TIER_1_NAV[0], band=Band(0.25, 0.31, 0.40, "funded_nav"))
    bad_first = replace(AUM_TIERS[0], nav_allocation=(bad_sleeve,) + TIER_1_NAV[1:])
    assert "nav_targets_do_not_sum_to_one" in {
        issue.code for issue in validate_policy_definition(aum_tiers=(bad_first, AUM_TIERS[1]))
    }
    missing_sleeve = replace(AUM_TIERS[1], nav_allocation=TIER_2_NAV[:-1])
    assert "inconsistent_tier_sleeves" in {
        issue.code for issue in validate_policy_definition(aum_tiers=(AUM_TIERS[0], missing_sleeve))
    }


def test_policy_definition_detects_benchmark_and_authorization_drift():
    bad_benchmark = {**POLICY_BENCHMARK, "components": POLICY_BENCHMARK["components"][:-1]}
    assert "benchmark_does_not_sum_to_one" in {
        issue.code for issue in validate_policy_definition(benchmark=bad_benchmark)
    }
    bad_authorization = {**AUTHORIZATION_POLICY, "capital_deployment_authorized": True}
    assert "automatic_authorization" in {
        issue.code for issue in validate_policy_definition(authorization=bad_authorization)
    }


def test_policy_definition_rejects_endogenous_hedge_cost_benchmark():
    components = list(POLICY_BENCHMARK["components"])
    components[-1] = {
        "benchmark": "Cash benchmark minus actual hedge-premium spend",
        "weight": 0.02,
    }
    bad_benchmark = {**POLICY_BENCHMARK, "components": components}
    assert "endogenous_benchmark_component" in {
        issue.code for issue in validate_policy_definition(benchmark=bad_benchmark)
    }

    missing_separation = {**POLICY_BENCHMARK, "portfolio_cost_attribution": {}}
    assert "missing_hedge_cost_separation" in {
        issue.code for issue in validate_policy_definition(benchmark=missing_separation)
    }


def test_policy_definition_detects_accounting_drift():
    bad_collateral = Band(0.0, 0.01, 0.02, "nav_reserved_subset")
    assert "derivatives_require_separate_policy" in {
        issue.code for issue in validate_policy_definition(futures_collateral=bad_collateral)
    }
    bad_premium = Band(0.0, 0.01, 0.01, "annual_premium_over_nav")
    assert "initial_premium_ceiling_exceeded" in {
        issue.code for issue in validate_policy_definition(annual_option_premium=bad_premium)
    }


def test_snapshot_is_machine_readable_and_contains_no_orders():
    payload = build_policy_snapshot(_confirmed_inputs()).to_dict()
    decoded = json.loads(json.dumps(payload, sort_keys=True))
    assert decoded["status"] == "model_portfolio_ready"
    assert decoded["policy_version"] == "master-plan-v3.0-2026-08-03"
    assert decoded["nav_allocation"][0]["band"]["unit"] == "funded_nav"
    encoded = json.dumps(decoded).lower()
    assert "ticker" not in encoded
    assert "planning_policy_not_trading_advice" in encoded
