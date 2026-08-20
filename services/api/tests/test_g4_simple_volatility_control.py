from __future__ import annotations

import pytest

from app.fund_policy.g4_simple_volatility_control import run


def test_control_never_leverages_and_uses_only_trailing_window():
    static = [0.01, -0.01] * 60
    result = run("R10", static, [0.001] * 120)
    assert result["minimum_exposure"] >= 0.5
    assert result["mean_exposure"] <= 1
    assert result["exposures"][:12] == [1.0] * 12


def test_high_volatility_reduces_exposure_and_charges_cost():
    static = [0.10, -0.10] * 60
    result = run("R04", static, [0.0] * 120)
    assert result["minimum_exposure"] == pytest.approx(0.5)
    assert result["annualized_overlay_cost"] > 0
    assert abs(result["controlled"]["maximum_drawdown"]) < abs(result["static"]["maximum_drawdown"])


def test_input_contract_fails_closed():
    with pytest.raises(ValueError, match="differs"):
        run("R05", [0.0] * 120, [0.0] * 120)
    with pytest.raises(ValueError, match="differs"):
        run("R04", [0.0] * 119, [0.0] * 119)
