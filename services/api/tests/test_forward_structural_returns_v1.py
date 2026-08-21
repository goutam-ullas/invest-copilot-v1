import math

import pytest

from app.fund_policy.forward_structural_returns_v1 import (
    additive_driver_return,
    cash_return,
    equity_nominal_return,
    frontier_nominal_return,
    inflation_linked_bond_nominal_return,
    nominal_bond_return,
    validate_ordered_cases,
)


SLEEVES = (
    "global_equity", "nominal_bonds", "inflation_linked_bonds",
    "gold", "broad_commodities", "cash",
)


def test_equity_decomposition_is_explicit_and_additive():
    result = equity_nominal_return(
        dividend_yield=.02, net_buyback_yield=.01, real_earnings_growth=.015,
        inflation=.02, annual_valuation_normalization=-.01, fund_fee=.002,
        fund_level_tax_tracking_drag=.003,
    )
    assert result == pytest.approx(.05)


def test_nominal_bond_duration_effect_is_spread_over_horizon():
    result = nominal_bond_return(
        yield_to_maturity=.03, roll_carry_adjustment=.001, annual_default_loss=0,
        effective_duration=7, terminal_yield_change=.01, horizon_years=10,
        fees_and_tax=.001,
    )
    assert result == pytest.approx(.023)


def test_linker_uses_fisher_compounding_and_real_duration():
    result = inflation_linked_bond_nominal_return(
        starting_real_yield=.01, inflation=.02, effective_duration=8,
        terminal_real_yield_change=-.005, horizon_years=10, fees_and_tax=.001,
    )
    assert result == pytest.approx((1.01 * 1.02 - 1) + .004 - .001)


def test_cash_and_driver_returns_have_no_hidden_intercept():
    assert cash_return(average_short_rate=.025, fees_and_tax=.002) == pytest.approx(.023)
    assert additive_driver_return(
        drivers={"inflation": .01, "real_rate": -.004}, implementation_drag=.002,
    ) == pytest.approx(.004)


def test_frontier_aggregation_requires_exact_order_and_full_investment():
    weights = dict(zip(SLEEVES, (.4, .2, .1, .1, .1, .1), strict=True))
    returns = dict(zip(SLEEVES, (.06, .03, .035, .02, .025, .02), strict=True))
    assert frontier_nominal_return(weights=weights, sleeve_returns=returns) == pytest.approx(.04)

    bad = dict(weights)
    bad["cash"] = .09
    with pytest.raises(ValueError, match="sum to one"):
        frontier_nominal_return(weights=bad, sleeve_returns=returns)


def test_nonfinite_inputs_fail_closed():
    with pytest.raises(ValueError, match="finite"):
        cash_return(average_short_rate=math.nan, fees_and_tax=0)


def test_uncertainty_cases_must_be_ordered_and_exact():
    validate_ordered_cases({"pessimistic": .01, "central": .04, "optimistic": .07})
    with pytest.raises(ValueError, match="pessimistic-to-optimistic"):
        validate_ordered_cases({"pessimistic": .05, "central": .04, "optimistic": .07})
    with pytest.raises(ValueError, match="case order differs"):
        validate_ordered_cases({"central": .04, "pessimistic": .01, "optimistic": .07})
