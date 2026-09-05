import pytest

from app.fund_policy.rebalancing_policy_v1 import band_breached, simulate


TARGET = (0.5, 0.2, 0.1, 0.1, 0.05, 0.05)


def test_band_requires_absolute_and_relative_breach():
    assert not band_breached((0.519, 0.181, 0.1, 0.1, 0.05, 0.05), TARGET)
    assert band_breached((0.47, 0.20, 0.1, 0.1, 0.08, 0.05), TARGET)


def test_band_only_avoids_calendar_trade_without_drift():
    result = simulate(
        months=("2024-12", "2025-01", "2025-02"),
        sleeve_returns=((0, 0, 0, 0, 0, 0),) * 3,
        cash_returns=(0, 0, 0),
        target_weights=TARGET,
        policy="band_only_full",
    )
    assert result["rebalance_events"] == 0
    assert result["annualized_one_way_turnover"] == 0
    assert result["average_equity_weight"] == pytest.approx(0.5)


def test_annual_rule_trades_back_after_drift():
    result = simulate(
        months=("2024-12", "2025-01"),
        sleeve_returns=((0.10, -0.10, 0, 0, 0, 0), (0, 0, 0, 0, 0, 0)),
        cash_returns=(0, 0),
        target_weights=TARGET,
        policy="annual_plus_band_full",
    )
    assert result["rebalance_events"] == 1
    assert result["annualized_one_way_turnover"] > 0


def test_halfway_trades_less_than_full_on_same_breach():
    kwargs = dict(
        months=("2024-01", "2024-02", "2024-03"),
        sleeve_returns=((0.50, -0.30, 0, 0, 0, 0), (0, 0, 0, 0, 0, 0), (0, 0, 0, 0, 0, 0)),
        cash_returns=(0, 0, 0),
        target_weights=TARGET,
    )
    full = simulate(policy="band_only_full", **kwargs)
    halfway = simulate(policy="band_only_halfway", **kwargs)
    assert halfway["annualized_one_way_turnover"] < full["annualized_one_way_turnover"]


def test_rejects_unknown_policy():
    with pytest.raises(ValueError):
        simulate(months=("2024-01",), sleeve_returns=((0, 0, 0, 0, 0, 0),), cash_returns=(0,), target_weights=TARGET, policy="daily_magic")
