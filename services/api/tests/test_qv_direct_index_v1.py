from __future__ import annotations

import pytest

from app.fund_policy import qv_direct_index_v1 as subject


pytestmark = pytest.mark.unit


def rows(count=1500):
    return [
        {
            "ticker": f"T{index:04d}",
            "market_cap": float((index + 10) ** 1.35),
            "momentum": index / count,
            "value_components": {"a": index + 1, "b": index + 2},
            "quality_components": {"a": count - index, "b": count - index + 2},
        }
        for index in range(count)
    ]


def test_compression_is_exact_fully_invested_and_capped():
    arms = subject.construct_compressed_arms(rows())
    assert arms is not None
    for target in (100, 150, 200, 250):
        weights = arms[f"qv_direct_{target}"]
        assert len(weights) == target
        assert sum(weights.values()) == pytest.approx(1.0)
        assert max(weights.values()) <= 0.02 + 1e-12


def test_compression_does_not_read_outcomes():
    base = rows()
    altered = [{**row, "realized": index * 100.0} for index, row in enumerate(base)]
    assert subject.construct_compressed_arms(base) == subject.construct_compressed_arms(altered)


def test_commission_floor_counts_entry_and_rebalance_orders():
    entry = subject.commission_floor_drag(None, {"A": 0.6, "B": 0.4}, sleeve_notional_eur=100_000, usd_per_eur=1.2)
    assert entry["order_count"] == 2
    assert entry["commission_floor_eur"] == pytest.approx(0.70 / 1.2)
    rebalance = subject.commission_floor_drag(
        {"A": 0.6, "B": 0.4}, {"A": 0.5, "C": 0.5}, sleeve_notional_eur=100_000, usd_per_eur=1.2,
    )
    assert rebalance["order_count"] == 3
    assert rebalance["one_way_turnover"] == pytest.approx(1.0)
