import math

import pytest

from app.fund_policy.v19_asset_class_completion import (
    disposition, eur_returns, metrics, ordinary_least_squares, replacement_test,
)


def test_eur_translation_uses_usd_per_eur_quote():
    assert eur_returns([100, 110, 121], [1, 1.1, 1.1]) == pytest.approx([0, 0.1])


def test_metrics_capture_compounding_and_drawdown():
    result = metrics([0.01] * 12 + [-0.1] + [0.01] * 11)
    assert result["annualized_return"] < 0.07
    assert result["maximum_drawdown"] == pytest.approx(-0.1)
    assert result["monthly_expected_shortfall_95"] < 0


def test_ols_recovers_known_factor_loadings():
    factors = [[math.sin(i), math.cos(i)] for i in range(36)]
    target = [0.002 + 0.7 * row[0] - 0.2 * row[1] for row in factors]
    result = ordinary_least_squares(target, factors)
    assert result["monthly_alpha"] == pytest.approx(0.002)
    assert result["factor_betas"] == pytest.approx([0.7, -0.2])
    assert result["r_squared"] == pytest.approx(1.0)


def test_replacement_and_disposition_require_distinctness_and_both_halves():
    parent = [0.002] * 36
    candidate = [0.006] * 36
    result = replacement_test(parent, candidate, {"parent": parent}, annual_cost_bps=0)
    assert result["annualized_incremental_return"] == pytest.approx(0.0024)
    assert disposition(
        {"r_squared": 0.4, "residual_annualized_volatility": 0.04}, result,
    ) == "SURVIVES_FOR_EXACT_PRODUCT_RESEARCH"
    assert disposition(
        {"r_squared": 0.8, "residual_annualized_volatility": 0.04}, result,
    ) == "REJECTED_AS_STRATEGIC_ADDITION"
