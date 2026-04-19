from __future__ import annotations

import json
import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.comps_engine import (
    build_peer_group,
    compute_relative_value,
    cross_sectional_regression,
    fetch_comps,
    implied_value_from_regression,
    run_comps_engine,
    _get_ltm_financials,
    _compute_multiples,
    _valuation_band,
    COMPS_MIN_PEERS,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # These tables are created dynamically outside migrations; create minimal schemas for tests
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                rank INTEGER,
                sector TEXT,
                market_cap REAL,
                score_total REAL,
                price REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_universe (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                rev_cagr_3y REAL,
                ebitda_margin REAL,
                roe REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS company_facts (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol     TEXT NOT NULL,
                concept    TEXT NOT NULL,
                unit       TEXT,
                value      REAL,
                period_end TEXT,
                fy         TEXT,
                fp         TEXT,
                form       TEXT
            )
        """))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_cf_sym_concept "
            "ON company_facts(symbol, concept, fp, period_end)"
        ))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS market_price_daily (
                id     INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT NOT NULL DEFAULT 'us',
                ts     TEXT NOT NULL,
                close  REAL,
                volume INTEGER
            )
        """))
    return eng


def _seed_facts(conn, symbol: str, concept: str, value: float, fp: str = "Q1", period_end: str = "2025-09-30"):
    conn.execute(text("""
        INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
        VALUES (:sym, :concept, 'USD', :val, :period_end, '2025', :fp, '10-Q')
    """), {"sym": symbol, "concept": concept, "val": value, "period_end": period_end, "fp": fp})


def _seed_price(conn, symbol: str, price: float, region: str = "us"):
    conn.execute(text("""
        INSERT INTO market_price_daily (symbol, region, ts, close, volume)
        VALUES (:sym, :reg, '2025-10-01', :price, 1000000)
    """), {"sym": symbol, "reg": region, "price": price})


def _seed_screen_result(conn, symbol: str, sector: str, market_cap: float, rank: int = 1):
    conn.execute(text("""
        INSERT INTO screen_results (symbol, rank, sector, market_cap, score_total, price)
        VALUES (:sym, :rank, :sector, :mktcap, 50.0, 100.0)
    """), {"sym": symbol, "rank": rank, "sector": sector, "mktcap": market_cap})


# ---------------------------------------------------------------------------
# Test 1: _get_ltm_financials from quarterly facts
# ---------------------------------------------------------------------------

def test_get_ltm_financials_from_facts(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        for i, (fp, period_end) in enumerate([
            ("Q1", "2025-03-31"),
            ("Q2", "2025-06-30"),
            ("Q3", "2025-09-30"),
            ("Q4", "2024-12-31"),
        ]):
            _seed_facts(conn, "AAPL", "Revenues", 100_000_000 * (i + 1), fp=fp, period_end=period_end)
        _seed_facts(conn, "AAPL", "CommonStockSharesOutstanding", 15_000_000_000, fp="Q3", period_end="2025-09-30")
        conn.commit()

    with db_engine.connect() as conn:
        ltm = _get_ltm_financials("AAPL", conn)

    assert ltm is not None
    assert ltm["ltm_revenue"] == pytest.approx(100_000_000 + 200_000_000 + 300_000_000 + 400_000_000)
    assert ltm["shares"] == pytest.approx(15_000_000_000)


# ---------------------------------------------------------------------------
# Test 2: _compute_multiples basic
# ---------------------------------------------------------------------------

def test_compute_multiples_basic(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.get_engine", lambda: db_engine)
    ltm = {
        "ltm_revenue": 400_000_000,
        "ltm_ebitda": 120_000_000,
        "ltm_ni": 80_000_000,
        "ltm_fcf": 60_000_000,
        "net_debt": 50_000_000,
        "shares": 1_000_000,
    }
    price = 100.0

    with db_engine.connect() as conn:
        mults = _compute_multiples("AAPL", ltm, price, conn)

    market_cap = 100.0 * 1_000_000  # 100M
    ev = market_cap + 50_000_000  # 150M
    assert mults["ev_revenue"] == pytest.approx(ev / 400_000_000, rel=1e-4)
    assert mults["pe"] == pytest.approx(100.0 / (80_000_000 / 1_000_000), rel=1e-4)


# ---------------------------------------------------------------------------
# Test 3: build_peer_group same sector
# ---------------------------------------------------------------------------

def test_build_peer_group_same_sector(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        _seed_screen_result(conn, "AAPL", "Technology", 3_000_000_000, rank=1)
        _seed_screen_result(conn, "MSFT", "Technology", 3_500_000_000, rank=2)
        _seed_screen_result(conn, "GOOG", "Technology", 2_800_000_000, rank=3)
        # More in-band Technology peers so strict 0.4x-2.5x band reaches
        # COMPS_MIN_PEERS=4 (otherwise Phase 7.6 retry ladder widens).
        _seed_screen_result(conn, "META", "Technology", 2_500_000_000, rank=6)
        _seed_screen_result(conn, "NVDA", "Technology", 3_200_000_000, rank=7)
        # Out-of-sector
        _seed_screen_result(conn, "JPM", "Financial Services", 4_000_000_000, rank=4)
        # Way too large (> 2.5x AAPL's 3B = 7.5B)
        _seed_screen_result(conn, "AMZN", "Technology", 15_000_000_000, rank=5)
        conn.commit()

    with db_engine.connect() as conn:
        peers = build_peer_group("AAPL", conn, max_peers=12)

    assert "MSFT" in peers
    assert "GOOG" in peers
    assert "AAPL" not in peers
    assert "JPM" not in peers
    # AMZN is excluded because strict band now has enough peers (MSFT, GOOG,
    # META, NVDA = 4) — retry ladder doesn't fire, outlier stays filtered.
    assert "AMZN" not in peers


def test_build_peer_group_retry_ladder_widens_on_sparse_sector(db_engine, monkeypatch):
    """Phase 7.6 \u2014 when strict 0.4\u00d7\u20132.5\u00d7 cap band returns < COMPS_MIN_PEERS,
    widen to 0.2\u00d7\u20135.0\u00d7 and then sector-only. Emulates JPM's situation
    where bulge-bracket banks are rare inside any cap band."""
    monkeypatch.setattr("app.engines.comps_engine.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        # JPM-like target at $500B
        _seed_screen_result(conn, "JPM", "Financial Services", 500_000_000_000, rank=1)
        # Smaller same-sector peers \u2014 inside 0.2\u00d7\u20135.0\u00d7 band but not 0.4\u00d7\u20132.5\u00d7
        _seed_screen_result(conn, "WFC", "Financial Services", 200_000_000_000, rank=2)
        _seed_screen_result(conn, "C",   "Financial Services", 100_000_000_000, rank=3)
        _seed_screen_result(conn, "BAC", "Financial Services", 250_000_000_000, rank=4)
        _seed_screen_result(conn, "GS",  "Financial Services", 150_000_000_000, rank=5)
        conn.commit()

    with db_engine.connect() as conn:
        peers = build_peer_group("JPM", conn, max_peers=12)

    # Strict band (0.4\u00d7 500B = 200B, 2.5\u00d7 500B = 1.25T): only WFC, BAC pass.
    # With retry ladder widened to 0.2\u00d7 (100B), C + GS pull in. Expect \u22654.
    assert len(peers) >= 4
    for sym in ("WFC", "C", "BAC", "GS"):
        assert sym in peers, f"{sym} should be in JPM peers after retry widen"


# ---------------------------------------------------------------------------
# Test 4: compute_relative_value premium
# ---------------------------------------------------------------------------

def test_compute_relative_value_premium():
    # Subject trades at EV/Rev of 10x, peers at median 5x → 100% premium
    subject = {"ev_revenue": 10.0, "ev_ebitda": None, "pe": None, "p_fcf": None}
    peers = [
        {"ev_revenue": 5.0, "ev_ebitda": None, "pe": None, "p_fcf": None},
        {"ev_revenue": 5.0, "ev_ebitda": None, "pe": None, "p_fcf": None},
        {"ev_revenue": 5.5, "ev_ebitda": None, "pe": None, "p_fcf": None},
    ]
    result = compute_relative_value(subject, peers)
    assert result["composite_premium_pct"] is not None
    assert result["composite_premium_pct"] > 0.8   # ~100% premium
    assert result["by_multiple"]["ev_revenue"] is not None


def test_compute_relative_value_discount():
    subject = {"ev_revenue": 2.0, "ev_ebitda": 8.0, "pe": None, "p_fcf": None}
    peers = [
        {"ev_revenue": 5.0, "ev_ebitda": 15.0, "pe": None, "p_fcf": None},
        {"ev_revenue": 4.5, "ev_ebitda": 14.0, "pe": None, "p_fcf": None},
    ]
    result = compute_relative_value(subject, peers)
    assert result["composite_premium_pct"] is not None
    assert result["composite_premium_pct"] < 0   # discount


# ---------------------------------------------------------------------------
# Test 5: cross_sectional_regression — fewer than min_peers → None
# ---------------------------------------------------------------------------

def test_cross_sectional_regression_min_peers():
    # Provide fewer than COMPS_MIN_PEERS valid data points
    peer_data = [
        {"symbol": "A", "ev_revenue": 5.0, "rev_cagr_3y": 0.10, "ebitda_margin": 0.20},
        {"symbol": "B", "ev_revenue": 3.0, "rev_cagr_3y": 0.05, "ebitda_margin": 0.15},
    ]
    # COMPS_MIN_PEERS defaults to 4, so 2 data points → None
    result = cross_sectional_regression(peer_data)
    assert result is None


def test_cross_sectional_regression_enough_peers():
    peer_data = [
        {"symbol": "A", "ev_revenue": 5.0, "rev_cagr_3y": 0.20, "ebitda_margin": 0.25},
        {"symbol": "B", "ev_revenue": 3.0, "rev_cagr_3y": 0.08, "ebitda_margin": 0.15},
        {"symbol": "C", "ev_revenue": 7.0, "rev_cagr_3y": 0.30, "ebitda_margin": 0.30},
        {"symbol": "D", "ev_revenue": 4.0, "rev_cagr_3y": 0.12, "ebitda_margin": 0.18},
        {"symbol": "E", "ev_revenue": 6.0, "rev_cagr_3y": 0.25, "ebitda_margin": 0.28},
    ]
    result = cross_sectional_regression(peer_data)
    assert result is not None
    assert "coefficients" in result
    assert len(result["coefficients"]) == 3
    assert "r2" in result
    assert 0.0 <= result["r2"] <= 1.0


# ---------------------------------------------------------------------------
# Test 6: run_comps_engine — no company_facts → graceful skip
# ---------------------------------------------------------------------------

def test_run_comps_engine_no_facts(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_screen_result(conn, "AAPL", "Technology", 3_000_000_000)
        _seed_price(conn, "AAPL", 150.0)
        conn.commit()

    result = run_comps_engine(["AAPL"])
    assert result["ok"] is True
    # AAPL has no company_facts → count = 0
    assert result["count"] == 0


# ---------------------------------------------------------------------------
# Test 7: fetch_comps missing → None
# ---------------------------------------------------------------------------

def test_fetch_comps_missing(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.get_engine", lambda: db_engine)
    result = fetch_comps("ZZZZ")
    assert result is None


# ---------------------------------------------------------------------------
# Test 8: valuation_band thresholds
# ---------------------------------------------------------------------------

def test_valuation_band_rich():
    assert _valuation_band(0.25) == "rich"

def test_valuation_band_very_rich():
    assert _valuation_band(0.45) == "very_rich"

def test_valuation_band_cheap():
    assert _valuation_band(-0.30) == "cheap"

def test_valuation_band_fair():
    assert _valuation_band(0.05) == "fair"
    assert _valuation_band(-0.10) == "fair"

def test_valuation_band_none():
    assert _valuation_band(None) == "unknown"


# ---------------------------------------------------------------------------
# Test 9: run_comps_engine disabled
# ---------------------------------------------------------------------------

def test_run_comps_engine_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.comps_engine.COMPS_ENABLED", False)
    result = run_comps_engine(["AAPL"])
    assert result.get("skipped") is True


# ---------------------------------------------------------------------------
# Test 10: run_comps_engine empty symbols
# ---------------------------------------------------------------------------

def test_run_comps_engine_empty_symbols(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.get_engine", lambda: db_engine)
    result = run_comps_engine([])
    assert result["ok"] is True
    assert result["count"] == 0


# ---------------------------------------------------------------------------
# Test 11: implied_value_from_regression pure function
# ---------------------------------------------------------------------------

def test_implied_value_from_regression():
    # Simple check: with zero growth and margin intercept ~ log(3) → ev/rev ~ 3
    import math
    a = math.log(3.0)  # intercept → EV/Rev = 3
    coeffs = [a, 0.0, 0.0]
    ltm_revenue = 1_000_000_000
    shares = 10_000_000
    net_debt = 100_000_000
    implied_ev = 3.0 * ltm_revenue  # 3B
    implied_price = (implied_ev - net_debt) / shares
    result = implied_value_from_regression("TEST", coeffs, 0.0, 0.0, ltm_revenue, shares, net_debt)
    assert result is not None
    assert result == pytest.approx(implied_price, rel=1e-4)


# ---------------------------------------------------------------------------
# Test 12: full run with seeded data
# ---------------------------------------------------------------------------

def test_run_comps_engine_with_data(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        # Subject AAPL
        _seed_screen_result(conn, "AAPL", "Technology", 3_000_000_000, rank=1)
        _seed_price(conn, "AAPL", 150.0)
        for i, (fp, pe) in enumerate([("Q1", "2025-03-31"), ("Q2", "2025-06-30"),
                                       ("Q3", "2025-09-30"), ("Q4", "2024-12-31")]):
            _seed_facts(conn, "AAPL", "Revenues", 100_000_000, fp=fp, period_end=pe)
        _seed_facts(conn, "AAPL", "CommonStockSharesOutstanding", 20_000_000, fp="Q3", period_end="2025-09-30")
        _seed_facts(conn, "AAPL", "NetIncomeLoss", 80_000_000, fp="FY", period_end="2025-09-30")

        # Peers (need enough to build peer_group)
        for sym, mktcap, rank in [("MSFT", 3_200_000_000, 2), ("GOOG", 2_900_000_000, 3)]:
            _seed_screen_result(conn, sym, "Technology", mktcap, rank=rank)
            _seed_price(conn, sym, 200.0)
            for i, (fp, pe) in enumerate([("Q1", "2025-03-31"), ("Q2", "2025-06-30"),
                                           ("Q3", "2025-09-30"), ("Q4", "2024-12-31")]):
                _seed_facts(conn, sym, "Revenues", 90_000_000, fp=fp, period_end=pe)
            _seed_facts(conn, sym, "CommonStockSharesOutstanding", 15_000_000, fp="Q3", period_end="2025-09-30")

        conn.commit()

    result = run_comps_engine(["AAPL"])
    assert result["ok"] is True
    assert result["count"] == 1

    comps = fetch_comps("AAPL")
    assert comps is not None
    assert comps["symbol"] == "AAPL"
    assert comps["valuation_band"] in ("cheap", "fair", "rich", "very_rich", "unknown")
    assert comps["peer_count"] >= 0
