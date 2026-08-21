import pytest

from app.fund_policy.forward_simulation_v1 import (
    annual_to_monthly_log,
    path_statistics,
    portfolio_return,
)


def test_annual_to_monthly_log_compounds_to_annual():
    monthly_log = annual_to_monthly_log(.12)
    assert __import__("math").exp(monthly_log * 12) - 1 == pytest.approx(.12)


def test_portfolio_return_uses_exact_weights():
    assert portfolio_return([.1, -.1], [.25, .75]) == pytest.approx(-.05)


def test_path_statistics_reports_drawdown_and_real_return():
    result = path_statistics([.1, -.2] * 6, .02)
    assert result["maximum_drawdown"] < 0
    assert result["real_cagr"] < result["nominal_cagr"]


def test_portfolio_rejects_bad_weights():
    with pytest.raises(ValueError, match="sum"):
        portfolio_return([.1, .2], [.2, .2])
