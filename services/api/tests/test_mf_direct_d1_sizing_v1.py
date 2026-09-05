import math

import pytest

from app.fund_policy.mf_direct_d1_sizing_v1 import (
    annualized_return_volatility,
    contract_sizing,
    per_market_risk_budget_eur,
)


def test_annualized_volatility_uses_price_returns() -> None:
    result = annualized_return_volatility([100.0, 101.0, 99.0, 102.0])
    returns = [0.01, 99.0 / 101.0 - 1.0, 102.0 / 99.0 - 1.0]
    mean = sum(returns) / len(returns)
    expected = math.sqrt(sum((item - mean) ** 2 for item in returns) / 2 * 252)
    assert result == pytest.approx(expected)


def test_equal_class_market_budget() -> None:
    assert per_market_risk_budget_eur(320_000.0, 4) == pytest.approx(2_000.0)


def test_contract_sizing_converts_usd_risk_and_applies_limit() -> None:
    result = contract_sizing(
        nav_eur=320_000.0,
        market_count_in_class=4,
        price=100.0,
        price_scale=1.0,
        multiplier=1_000.0,
        annualized_volatility=0.02,
        usd_per_eur=1.25,
    )
    assert result["notional_usd"] == pytest.approx(100_000.0)
    assert result["one_contract_annual_risk_eur"] == pytest.approx(1_600.0)
    assert result["granularity_ratio"] == pytest.approx(0.8)
    assert result["minimum_nav_for_125_percent_limit_eur"] == pytest.approx(204_800.0)
    assert result["passes_125_percent_granularity_limit"] is True


def test_invalid_inputs_fail_closed() -> None:
    with pytest.raises(ValueError):
        annualized_return_volatility([100.0, 101.0])
    with pytest.raises(ValueError):
        per_market_risk_budget_eur(0.0, 2)
