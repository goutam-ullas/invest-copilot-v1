import pytest

from app.fund_policy.v20_global_equity_architecture import (
    annual_rebalanced_returns, architecture_grid, measure, pareto_ids,
)


def test_grid_is_frozen_and_fully_invested():
    grid = architecture_grid()
    assert len(grid) == 102
    assert any(row["architecture_id"] == "US60_DX25_EM10_SC05" for row in grid)
    for row in grid:
        assert sum(float(row[key]) for key in ("US_LARGE", "DEVELOPED_EX_US", "EMERGING", "US_SMALL")) == pytest.approx(1)


def test_annual_rebalance_preserves_constant_equal_components():
    months = [f"202{i // 12}-{i % 12 + 1:02d}" for i in range(72)]
    components = {"A": [0.01] * 72, "B": [0.01] * 72}
    result, turnover = annual_rebalanced_returns(months, components, {"A": 0.6, "B": 0.4})
    assert result == pytest.approx([0.01] * 72)
    assert turnover == pytest.approx(0)


def test_measure_and_pareto_are_directionally_correct():
    benchmark = [0.005] * 60
    better = measure([0.006] * 60, benchmark)
    assert better["robust_challenger"] is True
    rows = [
        {"architecture_id": "A", "candidate_cagr": 0.08, "candidate_volatility": 0.10, "candidate_max_drawdown": -0.20},
        {"architecture_id": "B", "candidate_cagr": 0.07, "candidate_volatility": 0.11, "candidate_max_drawdown": -0.21},
    ]
    assert pareto_ids(rows) == ["A"]
