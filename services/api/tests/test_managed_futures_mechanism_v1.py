import pytest

from app.fund_policy.managed_futures_mechanism_v1 import (
    blend,
    evaluate,
    funded_trend_return,
    performance_metrics,
    supportive,
)


def test_funded_trend_adds_cash_and_deducts_fee() -> None:
    assert funded_trend_return(excess_return=0.02, cash_return=0.003, annual_fee=0.012) == pytest.approx(0.022)


def test_blend_rejects_bad_dose() -> None:
    with pytest.raises(ValueError):
        blend([0.01], [0.02], 1.1)


def test_metrics_report_drawdown() -> None:
    result = performance_metrics([0.10, -0.20, 0.05], [0.0, 0.0, 0.0])
    assert result["maximum_drawdown"] == pytest.approx(-0.20)


def test_support_requires_all_three_points() -> None:
    bases = {point: [0.0, 0.0, 0.0, 0.0] for point in ("R10", "R12", "R14")}
    result = evaluate(
        base_returns=bases,
        cash_returns=[0.0] * 4,
        trend_excess_returns=[0.005, 0.015, 0.005, 0.015],
        annual_fee=0.0,
    )
    assert supportive(result)


def test_evaluate_rejects_missing_point() -> None:
    with pytest.raises(ValueError):
        evaluate(
            base_returns={"R10": [0.0]},
            cash_returns=[0.0],
            trend_excess_returns=[0.0],
            annual_fee=0.0,
        )
