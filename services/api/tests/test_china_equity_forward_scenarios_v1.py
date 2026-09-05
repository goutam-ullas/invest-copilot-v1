import pytest

from app.fund_policy.china_equity_forward_scenarios_v1 import (
    conditional_annual_return,
    scenario_range,
)


def test_flat_valuation_compounds_declared_components():
    result = conditional_annual_return(
        dividend_yield=0.02, annual_eps_growth=0.05, current_forward_pe=10,
        terminal_pe=10, annual_eur_currency_return=0.0, annual_fee=0.002,
        horizon_years=10,
    )
    assert result == pytest.approx(1.02 * 1.05 * 0.998 - 1)


def test_scenario_range_is_ordered():
    result = scenario_range(
        {"annual_eps_growth": [0.0, 0.05], "terminal_pe": [8, 12], "annual_eur_currency_return": [-0.02, 0.01]},
        dividend_yield=0.02, current_forward_pe=10, annual_fee=0.002, horizon_years=3,
    )
    assert result["low"] < result["high"]
