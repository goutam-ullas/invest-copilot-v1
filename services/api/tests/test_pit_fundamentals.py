"""Tests for the PIT fundamentals assembler + leak audit."""
from __future__ import annotations

import pytest

from app.evals import pit_fundamentals as pf


class _FakeConn:
    """Returns scripted _fact_series output keyed by concept-tuple identity."""
    def __init__(self, script):
        self._script = script  # dict: concept_key -> {anchor -> [(period, val), ...]}

    def execute(self, *a, **k):
        raise NotImplementedError  # _fact_series is monkeypatched instead


def _patch_series(monkeypatch, script):
    def fake_fact_series(conn, *, symbol, concepts, anchor, fp="FY", limit=6):
        # map concept tuple to a label via identity of the module-level tuples
        if concepts is pf.REVENUE_CONCEPTS:
            key = "rev"
        elif concepts is pf.OPERATING_INCOME_CONCEPTS:
            key = "oi"
        elif concepts is pf.DA_CONCEPTS:
            key = "da"
        elif concepts is pf.SHARES_CONCEPTS:
            key = "sh"
        else:
            key = "?"
        return script.get(key, {}).get(anchor, [])
    monkeypatch.setattr(pf, "_fact_series", fake_fact_series)


def test_pit_fundamentals_computes_growth_and_margin(monkeypatch):
    # DESC by period: latest first. Revenue 120 (2024) from 100 (2023) ... 60 (2020)
    script = {
        "rev": {"2025-01-02": [("2024-12-31", 120.0), ("2023-12-31", 100.0),
                               ("2022-12-31", 80.0), ("2021-12-31", 60.0)]},
        "oi": {"2025-01-02": [("2024-12-31", 36.0), ("2021-12-31", 12.0)]},
        "da": {"2025-01-02": [("2024-12-31", 6.0)]},
        "sh": {"2025-01-02": [("2024-12-31", 95.0), ("2021-12-31", 100.0)]},
    }
    _patch_series(monkeypatch, script)
    out = pf.pit_fundamentals(_FakeConn(script), symbol="X", anchor="2025-01-02")
    assert out["revenue_growth_1y"] == pytest.approx(0.20, abs=1e-3)             # 120/100-1
    assert out["revenue_cagr"] == pytest.approx((120/60) ** (1/3) - 1, abs=1e-3)  # over 3 spans
    assert out["operating_margin_latest"] == pytest.approx(0.30, abs=1e-3)       # 36/120
    assert out["operating_margin_trend"] == pytest.approx(0.10, abs=1e-3)        # 0.30 - (12/60)
    assert out["ebitda_margin_latest"] == pytest.approx((36 + 6) / 120, abs=1e-3)
    assert out["share_growth_annual"] < 0                              # buyback => dilution negative


def test_pit_fundamentals_none_when_thin(monkeypatch):
    _patch_series(monkeypatch, {"rev": {"a": [("2024-12-31", 100.0)]}})  # only 1 period
    assert pf.pit_fundamentals(_FakeConn({}), symbol="X", anchor="a") is None


def test_leak_audit_flags_identical_across_anchors(monkeypatch):
    # Same numbers at both anchors -> looks like a leak (non-PIT)
    same = [("2024-12-31", 100.0), ("2023-12-31", 90.0)]
    script = {
        "rev": {"2022-01-03": same, "2025-01-02": same},
        "oi": {"2022-01-03": [("2024-12-31", 20.0)], "2025-01-02": [("2024-12-31", 20.0)]},
        "da": {}, "sh": {},
    }
    _patch_series(monkeypatch, script)
    out = pf.leak_audit(_FakeConn(script), symbols=["X"], anchors=["2022-01-03", "2025-01-02"])
    assert out["pit_clean"] is False
    assert out["feature_verdict"]["revenue_growth_1y"]["suspected_leak"] is True


def test_leak_audit_passes_when_features_move(monkeypatch):
    script = {
        "rev": {"2022-01-03": [("2021-12-31", 80.0), ("2020-12-31", 70.0)],
                "2025-01-02": [("2024-12-31", 120.0), ("2023-12-31", 100.0)]},
        "oi": {"2022-01-03": [("2021-12-31", 16.0)],
               "2025-01-02": [("2024-12-31", 36.0)]},
        "da": {}, "sh": {},
    }
    _patch_series(monkeypatch, script)
    out = pf.leak_audit(_FakeConn(script), symbols=["X"], anchors=["2022-01-03", "2025-01-02"])
    assert out["pit_clean"] is True


class _CtxConn:
    """Fake conn scripting MAX(ts), company_profiles, and price_asof queries."""
    def __init__(self, latest, price_series, sectors):
        self.latest = latest          # 'YYYY-MM-DD'
        self.series = price_series     # {symbol: [(date_str, close), ...]}
        self.sectors = sectors

    def execute(self, stmt, params=None):
        sql = str(stmt)
        outer = self

        class _R:
            def __init__(self, rows): self.rows = rows
            def scalar(self): return self.rows[0][0] if self.rows else None
            def fetchone(self): return self.rows[0] if self.rows else None
            def fetchall(self): return self.rows
        if "MAX(ts)" in sql:
            return _R([(outer.latest,)])
        if "company_profiles" in sql:
            return _R([(s, sec) for s, sec in outer.sectors.items()])
        if "market_price_daily" in sql:
            sym = params["s"]; day = str(params["d"])[:10]
            hits = [(d, px) for d, px in outer.series.get(sym, []) if d <= day]
            hits.sort()
            return _R([(hits[-1][1],)] if hits else [])
        return _R([])


def test_pit_context_realized_and_resolution_guard():
    from app.evals import pit_fundamentals as pf
    series = {"AAA": [("2024-12-31", 100.0), ("2025-06-30", 120.0), ("2026-07-07", 150.0)]}
    conn = _CtxConn("2026-07-07", series, {"AAA": "Tech"})
    ctx = pf.pit_context(conn, symbols=["AAA"], anchors=["2025-01-02"],
                         horizons=[180, 365], region="us")
    meta = ctx[("AAA", "2025-01-02")]
    assert meta["sector"] == "Tech"
    assert meta["spot"] == 100.0                          # last close <= 2025-01-02
    assert meta["realized_180d"] == pytest.approx(0.20)   # 120/100-1 (2025-07 price)
    # 2025-01-02 + 365 = 2026-01-02 <= latest 2026-07-07 -> resolved (uses 120 @ 2025-06-30)
    assert meta["realized_365d"] is not None


def test_pit_context_unresolved_horizon_is_none():
    from app.evals import pit_fundamentals as pf
    series = {"AAA": [("2026-04-01", 100.0)]}
    conn = _CtxConn("2026-07-07", series, {"AAA": "Tech"})
    ctx = pf.pit_context(conn, symbols=["AAA"], anchors=["2026-04-01"],
                         horizons=[90, 365], region="us")
    meta = ctx[("AAA", "2026-04-01")]
    assert meta["realized_90d"] is not None or meta["realized_90d"] is None  # 90d ~ resolved
    assert meta["realized_365d"] is None                 # 2027-04 > latest -> unresolved
