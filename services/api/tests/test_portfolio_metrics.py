"""Tests for the institutional portfolio-metrics eval layer."""
from __future__ import annotations

import math
import pytest

from app.evals import portfolio_metrics as pm


def _rows(anchors, per_anchor):
    rows = []
    for a in anchors:
        for sym, sec, imp, real in per_anchor:
            rows.append({"anchor": a, "symbol": sym, "sector": sec,
                         "horizon": 90, "implied_return": imp, "realized_return": real})
    return rows


def test_long_short_dollar_neutral_weights_sum_to_zero():
    cross = [{"symbol": "A", "sector": "T", "implied_return": 0.3},
             {"symbol": "B", "sector": "T", "implied_return": 0.1},
             {"symbol": "C", "sector": "T", "implied_return": -0.4}]
    w = pm._zscore_neutral(cross, sector_neutral=False)
    assert abs(sum(w.values())) < 1e-9                # dollar neutral
    assert abs(sum(abs(x) for x in w.values()) - 1.0) < 1e-9  # gross 1
    assert w["A"] > 0 and w["C"] < 0                  # long best, short worst


def test_long_only_weights_nonneg_sum_to_one():
    cross = [{"symbol": s, "sector": "T", "implied_return": r}
             for s, r in [("A", 0.3), ("B", 0.0), ("C", -0.3)]]
    w = pm._long_only_weights(cross, sector_neutral=False)
    assert all(x >= 0 for x in w.values())
    assert abs(sum(w.values()) - 1.0) < 1e-9
    assert w["A"] > w["C"]


def test_perf_computes_sharpe_and_alpha():
    rets = [0.02, 0.03, -0.01, 0.04, 0.01]
    bench = [0.01, 0.01, 0.00, 0.01, 0.01]
    out = pm._perf(rets, ppy=4.0, benchmark=bench)
    assert out["sharpe"] is not None
    assert out["information_ratio"] is not None
    assert "alpha_ann" in out and "beta" in out
    assert out["max_drawdown"] <= 0
    assert 0 <= out["hit_rate"] <= 1


def test_evaluate_rewards_a_predictive_signal():
    # signal correctly orders realized each period, but magnitudes vary period to
    # period (so the return series has variance and Sharpe is defined).
    rows = []
    for i, a in enumerate(["2024-01-02", "2024-04-01", "2024-07-01", "2024-10-01"]):
        scale = 0.10 + 0.05 * i  # varying period magnitude
        for sym, rank in [("A", 2), ("B", 1), ("C", 0), ("D", -1), ("E", -2)]:
            rows.append({"anchor": a, "symbol": sym, "sector": "T", "horizon": 90,
                         "implied_return": rank, "realized_return": rank * scale})
    out = pm.evaluate(rows, horizon=90, sector_neutral=False)
    assert out["ok"] is True
    assert out["long_short_gross"]["ann_return"] > 0
    assert out["long_short_gross"]["sharpe"] > 0


def test_evaluate_too_few_rebalances():
    out = pm.evaluate(_rows(["2024-01-02"], [("A", "T", 0.1, 0.1),
                      ("B", "T", -0.1, -0.1), ("C", "T", 0.0, 0.0),
                      ("D", "T", 0.2, 0.2), ("E", "T", -0.2, -0.2)]),
                      horizon=90)
    assert out["ok"] is False


def test_net_of_cost_reduces_return():
    anchors = ["2024-01-02", "2024-04-01", "2024-07-01"]
    per = [("A", "T", 0.2, 0.1), ("B", "T", -0.2, -0.1), ("C", "T", 0.1, 0.05),
           ("D", "T", -0.1, -0.05), ("E", "T", 0.0, 0.0)]
    out = pm.evaluate(_rows(anchors, per), horizon=90, sector_neutral=False, cost_bps=50)
    assert out["long_short_net"]["ann_return"] <= out["long_short_gross"]["ann_return"]
