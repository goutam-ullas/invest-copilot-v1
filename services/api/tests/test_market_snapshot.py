"""Tests for the broad-market snapshot engine (market_snapshot.py).

The breadth/rotation/regime/VIX sources are reused (tested elsewhere) and
monkeypatched here; the snapshot's own logic — index probe, notable-moves
exclusion + ranking, the deterministic headline, per-user positioning, the
market-wide cache, and the additive brief attach — is what these cover.
"""
from __future__ import annotations

import pytest
from sqlalchemy import text

import app.engines.market_snapshot as ms


@pytest.fixture(autouse=True)
def _clear_cache():
    ms._cache.clear()
    yield
    ms._cache.clear()


def _seed_prices(eng):
    """SPY + three movers with 2 closes each (QQQ deliberately absent)."""
    rows = [
        ("SPY", 500.0, 503.0),   # +0.6%
        ("AAPL", 100.0, 112.0),  # +12%
        ("XOM", 100.0, 93.0),    # -7%
        ("NVDA", 100.0, 104.0),  # +4% (will be a HELD name → excluded from notable)
    ]
    with eng.begin() as c:
        for sym, prev, today in rows:
            c.execute(text("INSERT INTO market_price_daily (symbol, region, ts, close) VALUES (:s,'us','2026-06-13',:p)"), {"s": sym, "p": prev})
            c.execute(text("INSERT INTO market_price_daily (symbol, region, ts, close) VALUES (:s,'us','2026-06-14',:t)"), {"s": sym, "t": today})
        for sym, sec in [("AAPL", "Technology"), ("NVDA", "Technology"), ("XOM", "Energy")]:
            c.execute(text("INSERT INTO company_profiles (symbol, sector) VALUES (:s,:sec)"), {"s": sym, "sec": sec})


def _patch_market_deps(monkeypatch, *, regime=True, breadth=True, rotation=True, vix=13.0):
    monkeypatch.setattr("app.engines.macro_regime.get_latest_regime",
                        lambda conn=None: ({"regime": "late_cycle", "recession_prob": 22.0, "rate_trend": "flat", "active_signals": []} if regime else None))
    monkeypatch.setattr("app.engines.market_breadth.compute_breadth",
                        lambda conn: ({"available": True, "as_of": "2026-06-14", "pct_positive_mom_12m": 67.0, "read": "broad uptrend — 67% ..."} if breadth else {"available": False}))
    monkeypatch.setattr("app.engines.market_breadth.compute_sector_rotation",
                        lambda conn: ({"available": True, "as_of": "2026-06-14", "leading": ["Energy", "Financials"], "lagging": ["Technology", "Utilities"]} if rotation else {"available": False}))
    monkeypatch.setattr("app.engines.macro_panel.get_signal", lambda ind, conn=None: vix)


def test_disabled_returns_unavailable(monkeypatch):
    monkeypatch.setattr(ms, "MARKET_SNAPSHOT_ENABLED", False)
    assert ms.build_market_snapshot()["available"] is False


def test_helpers():
    assert ms._vix_band(13.0) == (13.0, "calm")
    assert ms._vix_band(20.0)[1] == "elevated"
    assert ms._vix_band(30.0)[1] == "stressed"
    assert ms._vix_band(None) == (None, None)
    h = ms._headline({"regime": "late_cycle"}, {"available": True, "pct_positive_mom_12m": 67},
                     {"available": True, "leading": ["Energy"], "lagging": ["Tech"]}, "calm")
    assert "Energy leading" in h and "VIX calm" in h
    assert ms._headline(None, None, None, None)  # never empty


def test_snapshot_composition(db_engine, monkeypatch):
    monkeypatch.setattr(ms, "get_engine", lambda: db_engine)
    _patch_market_deps(monkeypatch)
    _seed_prices(db_engine)

    snap = ms.build_market_snapshot(held_symbols=["NVDA"])
    assert snap["available"] is True
    # Index: SPY present, QQQ omitted (no rows).
    assert "SPY" in snap["index"] and "QQQ" not in snap["index"]
    assert snap["index"]["SPY"]["change_pct"] == pytest.approx(0.6, abs=0.05)
    # Notable moves: excludes the held NVDA, sorted by |%|, sector attached.
    syms = [m["symbol"] for m in snap["notable_moves"]]
    assert "NVDA" not in syms
    assert syms[0] == "AAPL"  # +12% is the biggest abs move
    assert {"AAPL", "XOM"} <= set(syms)
    assert next(m for m in snap["notable_moves"] if m["symbol"] == "XOM")["sector"] == "Energy"
    assert snap["headline"]
    assert snap["rotation"]["leading"] == ["Energy", "Financials"]
    assert snap["vix"]["band"] == "calm"


def test_positioning_leader_unheld(db_engine, monkeypatch):
    monkeypatch.setattr(ms, "get_engine", lambda: db_engine)
    _seed_prices(db_engine)
    with db_engine.connect() as conn:
        # Held = AAPL (Technology). Energy leads and is unheld → flagged.
        line = ms._positioning_line(conn, ["AAPL"], {"leading": ["Energy"], "lagging": ["Utilities"]})
    assert line == "You don't hold Energy — today's market leader."


def test_positioning_held_lagging(db_engine, monkeypatch):
    monkeypatch.setattr(ms, "get_engine", lambda: db_engine)
    _seed_prices(db_engine)
    with db_engine.connect() as conn:
        # All leaders held (Technology via AAPL); held Energy (via XOM) lags → flagged.
        line = ms._positioning_line(conn, ["AAPL", "XOM"], {"leading": ["Technology"], "lagging": ["Energy"]})
    assert line == "Your Energy exposure sits in today's market laggards."


def test_market_part_cached(db_engine, monkeypatch):
    monkeypatch.setattr(ms, "get_engine", lambda: db_engine)
    _patch_market_deps(monkeypatch)
    _seed_prices(db_engine)
    calls = {"n": 0}
    real = ms._build_market_part
    monkeypatch.setattr(ms, "_build_market_part", lambda region: (calls.__setitem__("n", calls["n"] + 1) or real(region)))
    ms.build_market_snapshot(held_symbols=["NVDA"])
    ms.build_market_snapshot(held_symbols=["AAPL"])  # different user, same market
    assert calls["n"] == 1  # market part assembled once, served from cache


def test_unavailable_when_no_data(db_engine, monkeypatch):
    monkeypatch.setattr(ms, "get_engine", lambda: db_engine)
    _patch_market_deps(monkeypatch, regime=False, breadth=False, rotation=False, vix=None)
    # No prices seeded, no regime/breadth/rotation → nothing available.
    assert ms.build_market_snapshot(held_symbols=["AAPL"])["available"] is False


def test_attach_to_brief(monkeypatch):
    import app.engines.morning_brief as mb
    monkeypatch.setattr(mb, "MORNING_BRIEF_ENABLED", True)
    monkeypatch.setattr("app.engines.market_snapshot.MARKET_SNAPSHOT_ENABLED", True)
    monkeypatch.setattr("app.engines.market_snapshot.build_market_snapshot",
                        lambda held_symbols=None: {"available": True, "headline": "Risk-on"})
    brief = {"ok": True}
    mb._attach_market_snapshot("u1", brief, held_symbols=["AAPL"])
    assert brief["market_snapshot"]["headline"] == "Risk-on"
    # Degrades silently on a not-ok brief.
    empty = {"ok": False}
    mb._attach_market_snapshot("u1", empty, held_symbols=["AAPL"])
    assert "market_snapshot" not in empty
