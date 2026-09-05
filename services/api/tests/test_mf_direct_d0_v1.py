import numpy as np
import pandas as pd
import pytest

from app.fund_policy.mf_direct_d0_v1 import build_strategy, compound_monthly, performance


CLASSES = {"equity": ["A"], "rates": ["B"], "fx": ["C"], "commodities": ["D"]}


def prices() -> pd.DataFrame:
    index = pd.bdate_range("2020-01-01", periods=430)
    x = np.arange(len(index), dtype=float)
    return pd.DataFrame(
        {"A": 100 + x * 0.10, "B": 100 + x * 0.08, "C": 100 - x * 0.04, "D": 100 + x * 0.06},
        index=index,
    )


def test_strategy_is_lagged_and_bounded() -> None:
    result = build_strategy(prices(), CLASSES, one_way_cost_bps=2.0)
    assert len(result["net_returns"]) > 50
    assert result["net_returns"].index[0] >= prices().index[295]
    assert result["gross_notional"].max() <= 4.0 + 1e-12
    assert result["costs"].min() >= 0


def test_higher_cost_cannot_raise_return() -> None:
    low = build_strategy(prices(), CLASSES, one_way_cost_bps=2.0)
    high = build_strategy(prices(), CLASSES, one_way_cost_bps=5.0)
    assert high["net_returns"].sum() <= low["net_returns"].sum()


def test_nonpositive_price_is_counted() -> None:
    frame = prices()
    frame.loc[frame.index[300], "A"] = -1
    result = build_strategy(frame, CLASSES, one_way_cost_bps=2.0)
    assert result["invalid_price_counts"]["A"] == 1


def test_performance_and_monthly_compounding() -> None:
    values = pd.Series([0.01, -0.005, 0.002], index=pd.to_datetime(["2020-01-02", "2020-01-03", "2020-02-03"]))
    assert performance(values)["observations"] == 3
    monthly = compound_monthly(values)
    assert monthly.iloc[0] == pytest.approx((1.01 * 0.995) - 1)


def test_invalid_class_partition_rejected() -> None:
    with pytest.raises(ValueError):
        build_strategy(prices(), {"one": ["A", "B", "C", "D"]}, one_way_cost_bps=2.0)


def test_warmup_zeros_are_not_eligible() -> None:
    result = build_strategy(prices(), CLASSES, one_way_cost_bps=2.0)
    assert not (result["gross_notional"] == 0).any()
