from __future__ import annotations

import pandas as pd
import pytest

from app.fund_policy import eod_ensemble_repair_v1 as subject


pytestmark = pytest.mark.unit


def test_execution_uses_next_day_and_charges_turnover():
    index = pd.bdate_range("2020-01-01", periods=4)
    signal = pd.Series([0.0, 1.0, 1.0, 0.0], index=index)
    risky = pd.Series([0.01, 0.02, 0.03, 0.04], index=index)
    cash = pd.Series(0.0, index=index)
    result = subject.execute_long_cash(signal, risky, cash, cost_bps=10)

    assert result["position"].tolist() == [0.0, 0.0, 1.0, 1.0]
    assert result["return"].iloc[2] == pytest.approx(0.03 - 0.001)
    assert result["turnover"].sum() == pytest.approx(1.0)


def test_gate_requires_return_sharpe_drawdown_halves_and_cost_survival():
    candidate = {"cagr": 0.10, "cash_excess_sharpe": 0.8, "maximum_drawdown": -0.20}
    benchmark = {"cagr": 0.08, "cash_excess_sharpe": 0.6, "maximum_drawdown": -0.30}
    splits = [{"cagr": 0.05}, {"cagr": 0.06}]
    high_cost = {"cagr": 0.07}
    assert subject.gate(candidate, benchmark, splits, high_cost)["status"] == "PASS_DIAGNOSTIC"
    high_cost["cagr"] = -0.01
    assert subject.gate(candidate, benchmark, splits, high_cost)["status"] == "FAIL_DIAGNOSTIC"
