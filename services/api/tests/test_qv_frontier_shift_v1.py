from __future__ import annotations

import math
from datetime import date

import pytest

from app.fund_policy import qv_frontier_shift_v1 as subject


pytestmark = pytest.mark.unit


def test_fx_conversion_and_asof_rules():
    fx = {"2020-01-02": 1.10, "2020-01-03": 1.20, "2020-04-02": 1.00}
    assert subject.next_value(fx, date(2020, 1, 2)) == ("2020-01-02", 1.10)
    assert subject.previous_value(fx, date(2020, 1, 4)) == ("2020-01-03", 1.20)
    assert subject.usd_return_to_eur(0.10, 1.20, 1.00) == pytest.approx(0.32)


def test_metrics_and_unlevered_risk_match():
    candidate = [0.02, -0.01, 0.03, 0.01] * 3
    cash = [0.002] * len(candidate)
    result = subject.metrics(candidate, cash)
    assert result["cagr"] > 0
    assert result["annualized_volatility"] > 0
    assert result["maximum_drawdown"] < 0

    target = result["annualized_volatility"] * 0.5
    matched, status = subject.risk_match_to_base(candidate, cash, target)
    assert status["status"] == "FEASIBLE"
    assert status["scale"] == pytest.approx(0.5, rel=0.15)
    assert math.isfinite(subject.metrics(matched, cash)["cagr"])


def test_risk_match_refuses_leverage():
    candidate = [0.01, -0.01] * 6
    cash = [0.0] * len(candidate)
    matched, status = subject.risk_match_to_base(candidate, cash, 0.50)
    assert matched is None
    assert status["status"] == "INFEASIBLE_UNLEVERED"


def test_risk_match_accepts_unit_scale_inside_tolerance():
    candidate = [0.01, -0.01] * 6
    cash = [0.0] * len(candidate)
    candidate_vol = subject.metrics(candidate, cash)["annualized_volatility"]
    matched, status = subject.risk_match_to_base(candidate, cash, candidate_vol + 0.001)
    assert matched == candidate
    assert status["status"] == "FEASIBLE_WITHIN_TOLERANCE"
    assert status["scale"] == 1.0


def test_cost_model_charges_candidate_fee_and_turnover():
    assert subject.net_arm_return(0.05, 0.25, annual_fee_bps=15) == pytest.approx(
        0.05 - 0.25 * 0.003 - 0.0015 / 4
    )
