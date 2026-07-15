"""Tests for the L1 PIT quant-signal substrate (pure functions + synthetic data)."""
from __future__ import annotations

from datetime import datetime

import pytest

from app.evals import quant_signals as qs


def _dt(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d")


def _series(pairs):
    return [(_dt(d), float(c)) for d, c in pairs]


def test_asof_returns_last_close_on_or_before():
    s = _series([("2024-01-01", 10.0), ("2024-02-01", 20.0), ("2024-03-01", 30.0)])
    assert qs._asof(s, _dt("2024-02-15")) == 20.0
    assert qs._asof(s, _dt("2024-01-01")) == 10.0
    assert qs._asof(s, _dt("2023-12-01")) is None


def test_technical_features_momentum_and_trend():
    # daily-ish points across a year; price rises 100 -> 200 with a dip near anchor.
    pairs = []
    # build ~ a year of monthly points ending just before anchor 2025-01-02
    base = [
        ("2024-01-02", 100.0), ("2024-04-01", 120.0), ("2024-07-01", 150.0),
        ("2024-10-01", 180.0), ("2024-12-03", 200.0),
    ]
    s = _series(base)
    feats = qs.technical_features(s, "2025-01-02")
    # 12-1 momentum: price ~30d before anchor (2024-12-03, 200) / ~365d before (2024-01-02, 100) - 1
    assert feats["mom_12_1"] == pytest.approx(1.0, abs=1e-6)
    # 6m trend: price@anchor (200) / ~180d before (2024-07-01 -> 150) - 1
    assert feats["trend_6m"] == pytest.approx(200 / 150 - 1, abs=1e-6)
    # low_vol is present (negative volatility) or None if too few points
    assert "low_vol" in feats


def test_low_vol_sign_is_negative_volatility():
    # dense daily series with variation → volatility computed, stored negated
    pairs = []
    px = 100.0
    d = _dt("2024-06-01")
    from datetime import timedelta
    for i in range(120):
        px *= (1.0 + (0.01 if i % 2 == 0 else -0.008))
        pairs.append((d + timedelta(days=i), px))
    s = pairs
    feats = qs.technical_features(s, "2024-10-15")
    assert feats["low_vol"] is not None
    assert feats["low_vol"] < 0    # -volatility


def test_zscore_direction_and_thinness():
    # 4 cells within one anchor; higher raw momentum -> higher z (sign +1)
    cells = [
        {"symbol": s, "anchor": "A", "sector": "T", "raw": {"mom_12_1": v}}
        for s, v in [("A", 0.4), ("B", 0.2), ("C", 0.0), ("D", -0.2)]
    ]
    qs._zscore(cells, "mom_12_1", "mom_12_1", group_keys=("anchor",))
    zmap = {c["symbol"]: c["z"]["mom_12_1"] for c in cells}
    assert zmap["A"] > zmap["B"] > zmap["C"] > zmap["D"]
    assert abs(sum(zmap.values())) < 1e-9        # z is mean-zero

    # buyback has sign -1 conceptually? No — 'buyback' is +1 (already sign-flipped upstream).
    # low_vol is +1 too. Verify a thin group (n<3) yields None.
    thin = [{"symbol": "A", "anchor": "B", "sector": "T", "raw": {"mom_12_1": 0.1}},
            {"symbol": "B", "anchor": "B", "sector": "T", "raw": {"mom_12_1": 0.2}}]
    qs._zscore(thin, "mom_12_1", "mom_12_1", group_keys=("anchor",))
    assert thin[0]["z"]["mom_12_1"] is None


def test_earnings_yield_pit(monkeypatch):
    # net income 100 filed <= anchor; shares 50 (guarded up to 50M); spot 4 -> mcap 200 -> ey 0.5
    def fake_fact_series(conn, *, symbol, concepts, anchor, fp="FY", limit=6):
        if concepts is qs.NET_INCOME_CONCEPTS:
            return [("2024-12-31", 100.0)]
        if concepts is qs.SHARES_CONCEPTS:
            return [("2024-12-31", 50.0)]   # < 1M -> scaled to 50M
        return []
    monkeypatch.setattr(qs, "_fact_series", fake_fact_series)
    ey = qs.earnings_yield(object(), "X", "2025-01-02", spot=4.0)
    # mcap = 4 * 50e6 = 200e6 ; ey = 100 / 200e6
    assert ey == pytest.approx(100.0 / 200e6, rel=1e-9)


def test_earnings_yield_none_without_spot_or_facts(monkeypatch):
    monkeypatch.setattr(qs, "_fact_series", lambda *a, **k: [])
    assert qs.earnings_yield(object(), "X", "2025-01-02", spot=None) is None
    assert qs.earnings_yield(object(), "X", "2025-01-02", spot=10.0) is None


def test_feature_matrix_z_and_sector_neutral(monkeypatch):
    # Two sectors, 3 names each within one anchor. Patch fundamentals + facts so
    # only technicals + a constant value feature vary; check matrix shape.
    symbols = ["A", "B", "C", "D", "E", "F"]
    anchor = "2025-01-02"
    context = {(s, anchor): {"spot": 10.0, "sector": ("T" if s in "ABC" else "F"),
                             "realized_90d": 0.05} for s in symbols}

    # give each name a different price series so mom differs
    prices = {s: _series([("2024-01-02", 100.0), ("2024-12-03", 100.0 + i * 10)])
              for i, s in enumerate(symbols)}
    monkeypatch.setattr(qs, "load_price_series", lambda conn, sym, region="us": prices[sym])
    monkeypatch.setattr(qs, "fundamental_features",
                        lambda conn, sym, anc: {k: None for k in qs.FUNDAMENTAL_FEATURES})
    monkeypatch.setattr(qs, "earnings_yield", lambda conn, sym, anc, spot: 0.05)

    mat = qs.feature_matrix(object(), symbols=symbols, anchors=[anchor], region="us",
                            context=context, sector_neutral=False)
    assert len(mat) == 6
    # momentum present and z is mean-zero within the anchor
    zs = [mat[(s, anchor)].get("mom_12_1") for s in symbols]
    assert all(z is not None for z in zs)
    assert abs(sum(zs)) < 1e-6

    mat_sn = qs.feature_matrix(object(), symbols=symbols, anchors=[anchor], region="us",
                               context=context, sector_neutral=True)
    # within each 3-name sector, momentum z is mean-zero
    sec_T = [mat_sn[(s, anchor)]["mom_12_1"] for s in "ABC"]
    assert abs(sum(sec_T)) < 1e-6
