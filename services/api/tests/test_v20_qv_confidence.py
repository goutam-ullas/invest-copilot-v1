import pytest

from app.fund_policy.v20_qv_confidence import attach_outcomes, construct_cap_weighted_arms
from app.fund_policy.v20_qv_confidence_data import filter_domestic_rows


def _rows(count=150):
    return [
        {
            "ticker": f"T{i:03d}", "market_cap": float(i + 1), "momentum": i / count,
            "value_components": {"a": i, "b": i + 2},
            "quality_components": {"a": count - i, "b": count - i + 2},
        }
        for i in range(count)
    ]


def test_constructed_arms_are_fully_invested_and_size_neutral_has_breadth():
    rows = _rows()
    arms = construct_cap_weighted_arms(rows)
    assert arms is not None
    for weights in arms.values():
        assert sum(weights.values()) == pytest.approx(1)
    assert len(arms["qv_cap"]) == 50
    assert len(arms["qv_size_neutral"]) == 50
    ordered = sorted(rows, key=lambda row: row["market_cap"])
    for index in range(5):
        bucket = {
            row["ticker"]
            for row in ordered[index * len(ordered) // 5:(index + 1) * len(ordered) // 5]
        }
        broad_budget = sum(weight for ticker, weight in arms["broad_cap"].items() if ticker in bucket)
        qv_budget = sum(weight for ticker, weight in arms["qv_size_neutral"].items() if ticker in bucket)
        assert qv_budget == pytest.approx(broad_budget)


def test_outcomes_renormalize_after_small_fill_loss():
    arms = construct_cap_weighted_arms(_rows())
    assert arms is not None
    outcomes = {row["ticker"]: 0.01 for row in _rows()}
    result = attach_outcomes(arms, outcomes, set(outcomes))
    assert result is not None
    assert result["qv_cap"]["return"] == pytest.approx(0.01)
    assert sum(result["qv_cap"]["weights"].values()) == pytest.approx(1)


def test_domestic_filter_excludes_adrs_before_construction():
    cells = {"2020-01-02": [{"ticker": "AAPL"}, {"ticker": "TSM"}, {"ticker": "MSFT"}]}
    assert filter_domestic_rows(cells, {"AAPL", "MSFT"}) == {
        "2020-01-02": [{"ticker": "AAPL"}, {"ticker": "MSFT"}],
    }
