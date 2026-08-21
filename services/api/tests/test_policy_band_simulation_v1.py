import pytest

from app.fund_policy.policy_band_simulation_v1 import simulate_policy_band_path


def test_no_drift_preserves_weights_without_rebalance():
    result = simulate_policy_band_path([[.01, .01]] * 6, [.6, .4])
    assert result["rebalance_months"] == []
    assert result["ending_weights"] == pytest.approx([.6, .4])


def test_drift_requires_absolute_and_relative_thresholds():
    result = simulate_policy_band_path([[.60, 0.0], [0.0, 0.0]], [.5, .5])
    assert result["rebalance_months"] == [2]


def test_annual_rebalance_occurs_before_month_thirteen():
    result = simulate_policy_band_path([[.01, 0.0]] * 13, [.5, .5], absolute_drift=1, relative_drift=1)
    assert result["rebalance_months"] == [13]


def test_turnover_cost_reduces_return():
    path = [[.60, 0.0], [0.0, 0.0]]
    free = simulate_policy_band_path(path, [.5, .5])
    costly = simulate_policy_band_path(path, [.5, .5], cost_bps_per_unit_turnover=100)
    assert costly["monthly_returns"][1] < free["monthly_returns"][1]
    assert costly["total_turnover"] > 0
