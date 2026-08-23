import pytest

from app.fund_policy.qv_frontier_history_v1 import (
    apply_active_overlay,
    block_bootstrap_metrics,
    compound,
    drawdown_details,
    fit_factor_transport,
    metrics,
    rolling_windows,
)


def test_compound_and_drawdown() -> None:
    assert compound([0.10, -0.10]) == pytest.approx(-0.01)
    details = drawdown_details([0.10, -0.20, 0.05, 0.30])
    assert details["maximum_drawdown"] == pytest.approx(-0.20)
    assert details["longest_underwater_quarters"] == 2


def test_metrics_and_rolling_windows() -> None:
    returns = [0.02, -0.01, 0.03, 0.01] * 10
    result = metrics(returns, [0.005] * len(returns))
    assert result["observations"] == 40
    assert result["maximum_drawdown"] < 0
    windows = rolling_windows(returns, 3)
    assert windows["overlapping_count"] == 29
    assert windows["effective_nonoverlap_count"] == 3


def test_factor_transport_recovers_known_coefficients() -> None:
    hml = [index / 1000 for index in range(24)]
    rmw = [(-1) ** index * 0.01 for index in range(24)]
    active = [0.002 + 0.7 * left - 0.2 * right for left, right in zip(hml, rmw, strict=True)]
    result = fit_factor_transport(active, hml, rmw)
    assert result["quarterly_intercept"] == pytest.approx(0.002)
    assert result["hml_loading"] == pytest.approx(0.7)
    assert result["rmw_loading"] == pytest.approx(-0.2)
    assert result["r_squared"] == pytest.approx(1.0)


def test_overlay_validates_dose() -> None:
    assert apply_active_overlay(0.02, 0.60, 0.25, 0.04) == pytest.approx(0.026)
    with pytest.raises(ValueError):
        apply_active_overlay(0.02, 0.60, 1.1, 0.04)


def test_block_bootstrap_is_deterministic() -> None:
    returns = [0.02, -0.01, 0.03, 0.01] * 4
    left = block_bootstrap_metrics(returns, [0.005] * len(returns), seed=7, replicates=100)
    right = block_bootstrap_metrics(returns, [0.005] * len(returns), seed=7, replicates=100)
    assert left == right
    assert left["intervals"]["cagr"]["lower"] <= left["intervals"]["cagr"]["upper"]
