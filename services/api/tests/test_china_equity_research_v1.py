import pytest

from app.fund_policy.china_equity_research_v1 import (
    build_frontier_cell,
    portfolio_metrics,
    tilt_dose_for_target,
)


def test_tilt_dose_reconciles_embedded_china_without_double_counting():
    embedded = 0.02
    dose = tilt_dose_for_target(embedded, 0.10)
    assert (1 - dose) * embedded + dose == pytest.approx(0.10)


def test_zero_target_builds_a_synthetic_ex_china_control():
    embedded = 0.02
    dose = tilt_dose_for_target(embedded, 0.0)
    assert dose < 0
    assert (1 - dose) * embedded + dose == pytest.approx(0.0)


def test_metrics_and_frontier_cell():
    series = [0.01] * 24
    metrics = portfolio_metrics(series, [0.001] * 24)
    assert metrics["cagr"] > 0.12
    sleeves = {
        "global_equity": series,
        "nominal_bonds": [0.002] * 24,
        "inflation_linked_bonds": [0.002] * 24,
        "gold": [0.003] * 24,
        "broad_commodities": [0.0] * 24,
        "cash": [0.001] * 24,
    }
    weights = {name: 1 / 6 for name in sleeves}
    base, candidate, dose = build_frontier_cell(sleeves, weights, [0.02] * 24, 0.02, 0.10)
    assert len(base) == len(candidate) == 24
    assert dose > 0
    assert sum(candidate) > sum(base)
