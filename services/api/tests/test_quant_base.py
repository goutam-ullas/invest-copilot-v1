"""Tests for the L2 deterministic base forecaster (composite of L1 z-features)."""
from __future__ import annotations

import pytest

from app.evals import quant_base as qb


def test_composite_score_bucket_weighted():
    # only momentum bucket present -> composite == mean of its features (weights renorm)
    feat = {"mom_12_1": 1.0, "trend_6m": 1.0, "trend_3m": 1.0, "low_vol": 1.0}
    assert qb.composite_score(feat) == pytest.approx(1.0)

    # momentum=+1 mean, quality=-1 mean; weights 0.40 vs 0.25 renorm over the two
    feat = {"mom_12_1": 1.0, "trend_6m": 1.0,
            "operating_margin_latest": -1.0, "ebitda_margin_latest": -1.0}
    exp = (0.40 * 1.0 + 0.25 * -1.0) / (0.40 + 0.25)
    assert qb.composite_score(feat) == pytest.approx(exp)


def test_composite_score_none_when_empty():
    assert qb.composite_score({}) is None


def test_composite_missing_bucket_not_penalized():
    # a name with only value present should score off value alone (not dragged to 0)
    assert qb.composite_score({"earnings_yield": 2.0}) == pytest.approx(2.0)


def test_composite_rows_shape_and_realized():
    matrix = {
        ("A", "2025-01-02"): {"mom_12_1": 1.0, "trend_6m": 1.0},
        ("B", "2025-01-02"): {"mom_12_1": -1.0, "trend_6m": -1.0},
        ("C", "2025-01-02"): {},                      # empty -> skipped
    }
    context = {
        ("A", "2025-01-02"): {"sector": "T", "realized_90d": 0.10, "realized_365d": None},
        ("B", "2025-01-02"): {"sector": "T", "realized_90d": -0.05, "realized_365d": 0.2},
        ("C", "2025-01-02"): {"sector": "T", "realized_90d": 0.0},
    }
    rows = qb.composite_rows(matrix, context, horizons=[90, 365])
    # A,B at 90d (2 rows); B also at 365d (1). A 365d realized is None -> dropped. C empty.
    keys = {(r["symbol"], r["horizon"]) for r in rows}
    assert ("A", 90) in keys and ("B", 90) in keys and ("B", 365) in keys
    assert ("A", 365) not in keys and ("C", 90) not in keys
    a90 = next(r for r in rows if r["symbol"] == "A" and r["horizon"] == 90)
    assert a90["implied_return"] > 0 and a90["realized_return"] == 0.10
    assert a90["sector"] == "T"


def test_composite_beats_random_on_synthetic_ordering():
    # composite z that matches realized ordering should have positive rank signal
    matrix, context = {}, {}
    for i, sym in enumerate(["A", "B", "C", "D", "E"]):
        z = (i - 2)  # -2..+2
        matrix[(sym, "2025-01-02")] = {"mom_12_1": float(z), "revenue_growth_1y": float(z)}
        context[(sym, "2025-01-02")] = {"sector": "T", "realized_90d": 0.02 * z}
    rows = qb.composite_rows(matrix, context, horizons=[90])
    ordered = sorted(rows, key=lambda r: r["implied_return"])
    realized = [r["realized_return"] for r in ordered]
    assert realized == sorted(realized)   # monotone: higher composite -> higher realized
