"""Tests for the batch universe scoring engine."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.universe_scorer import (
    run_universe_scoring,
    _score_symbol,
    _compute_medians,
    _group_medians,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _ensure_screen_results(eng):
    """Create screen_results table if not exists (may be missing in test DB)."""
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT, region TEXT, run_ts TEXT, sector TEXT, industry TEXT,
                market_cap REAL, price REAL, pe_fwd REAL, ps_fwd REAL,
                ev_ebitda REAL, vol_1y REAL, beta REAL,
                score_value REAL, score_quality REAL, score_growth REAL,
                score_momentum REAL, score_risk REAL, score_total REAL
            )
        """))
        conn.commit()


def _seed_screener(eng, symbols):
    """Insert test screen_results rows."""
    _ensure_screen_results(eng)
    with eng.connect() as conn:
        for s in symbols:
            conn.execute(text("""
                INSERT INTO screen_results (
                    symbol, region, run_ts, sector, industry,
                    market_cap, price, pe_fwd, ps_fwd, ev_ebitda,
                    vol_1y, beta, score_value, score_quality,
                    score_growth, score_momentum, score_risk, score_total
                ) VALUES (
                    :symbol, 'us', '2026-03-25T00:00:00', :sector, :industry,
                    :market_cap, :price, :pe_fwd, :ps_fwd, :ev_ebitda,
                    :vol_1y, :beta, :sv, :sq, :sg, :sm, :sr, :st
                )
            """), {
                "symbol": s["symbol"],
                "sector": s.get("sector", "Technology"),
                "industry": s.get("industry", "Software"),
                "market_cap": s.get("market_cap", 10_000_000_000),
                "price": s.get("price", 100.0),
                "pe_fwd": s.get("pe_fwd", 20.0),
                "ps_fwd": s.get("ps_fwd", 5.0),
                "ev_ebitda": s.get("ev_ebitda", 15.0),
                "vol_1y": s.get("vol_1y", 0.30),
                "beta": s.get("beta", 1.0),
                "sv": s.get("score_value", 0.5),
                "sq": s.get("score_quality", 0.5),
                "sg": s.get("score_growth", 0.5),
                "sm": s.get("score_momentum", 0.5),
                "sr": s.get("score_risk", 0.5),
                "st": s.get("score_total", 0.5),
            })
        conn.commit()


def _seed_consensus(eng, symbol, eps_values):
    """Insert consensus_estimates for a symbol."""
    with eng.connect() as conn:
        for i, eps in enumerate(eps_values):
            conn.execute(text("""
                INSERT INTO consensus_estimates (
                    symbol, region, period_type, period_end,
                    eps_est_mean, rev_est_mean, num_analysts, fetched_at
                ) VALUES (
                    :sym, 'us', 'annual', :pe,
                    :eps, :rev, 10, CURRENT_TIMESTAMP
                )
            """), {
                "sym": symbol,
                "pe": f"202{6+i}-12-31",
                "eps": eps,
                "rev": eps * 1_000_000_000,
            })
        conn.commit()


def test_score_symbol_with_anchors():
    """Test scoring a single symbol with valid valuation data."""
    row = {
        "symbol": "TEST",
        "price": 100.0,
        "pe_fwd": 20.0,
        "ps_fwd": 5.0,
        "ev_ebitda": 15.0,
        "vol_1y": 0.25,
        "beta": 1.0,
        "market_cap": 10_000_000_000,
        "sector": "Technology",
        "industry": "Software",
        "score_quality": 0.5,
    }
    medians = {
        "Software": {"pe_fwd": 25.0, "ps_fwd": 6.0, "ev_ebitda": 18.0, "earnings_yield": 0.04, "peer_count": 10},
        "Technology": {"pe_fwd": 22.0, "ps_fwd": 5.5, "ev_ebitda": 16.0, "earnings_yield": 0.045, "peer_count": 50},
    }
    result = _score_symbol(row, medians)
    assert result is not None
    assert result["symbol"] == "TEST"
    assert result["view"] in ("POSITIVE", "NEUTRAL", "NEGATIVE")
    assert 0 <= result["score_composite"] <= 100
    assert result["target_base"] is not None  # Should have anchors
    assert result["upside_pct"] is not None


def test_score_symbol_missing_data():
    """Test scoring with no valuation anchors."""
    row = {
        "symbol": "EMPTY",
        "price": 50.0,
        "pe_fwd": None,
        "ps_fwd": None,
        "ev_ebitda": None,
        "vol_1y": 0.40,
        "market_cap": 1_000_000_000,
        "sector": "Healthcare",
        "industry": "Biotech",
        "score_quality": 0.0,
    }
    medians = {}
    result = _score_symbol(row, medians)
    assert result is not None
    assert result["view"] == "NEUTRAL"
    assert result["target_base"] is None
    assert result["upside_pct"] is None


def test_score_symbol_no_price():
    """Symbols with no price should return None."""
    row = {"symbol": "NOPR", "price": None}
    assert _score_symbol(row, {}) is None


def test_group_medians():
    """Test median computation for a group."""
    rows = [
        {"pe_fwd": 10.0, "ps_fwd": 2.0, "ev_ebitda": 8.0},
        {"pe_fwd": 20.0, "ps_fwd": 4.0, "ev_ebitda": 12.0},
        {"pe_fwd": 15.0, "ps_fwd": 3.0, "ev_ebitda": 10.0},
    ]
    m = _group_medians(rows)
    assert m["pe_fwd"] == 15.0
    assert m["ps_fwd"] == 3.0
    assert m["ev_ebitda"] == 10.0
    assert m["peer_count"] == 3


def test_compute_medians_industry_fallback():
    """Test industry-level medians with sector fallback."""
    universe = [
        {"industry": "Software", "sector": "Technology", "pe_fwd": 30.0, "ps_fwd": 8.0, "ev_ebitda": 20.0},
        {"industry": "Software", "sector": "Technology", "pe_fwd": 25.0, "ps_fwd": 6.0, "ev_ebitda": 18.0},
        {"industry": "Software", "sector": "Technology", "pe_fwd": 35.0, "ps_fwd": 10.0, "ev_ebitda": 22.0},
        {"industry": "Hardware", "sector": "Technology", "pe_fwd": 12.0, "ps_fwd": 2.0, "ev_ebitda": 8.0},
    ]
    medians = _compute_medians(universe)
    # Software should have its own medians (3 peers)
    assert "Software" in medians
    assert medians["Software"]["pe_fwd"] == 30.0  # median of 25, 30, 35
    # Hardware only has 1 peer — should NOT get own medians
    assert "Hardware" not in medians
    # Technology sector should have all 4
    assert "Technology" in medians


def test_positive_view_for_undervalued_stock():
    """A stock trading below all peer medians should get POSITIVE."""
    row = {
        "symbol": "CHEAP",
        "price": 50.0,
        "pe_fwd": 10.0,  # Much below median of 20
        "ps_fwd": 2.0,  # Below median of 5
        "ev_ebitda": 6.0,  # Below median of 12
        "vol_1y": 0.25,
        "beta": 1.0,
        "market_cap": 5_000_000_000,
        "sector": "Technology",
        "industry": "Software",
        "score_quality": 0.8,
    }
    medians = {
        "Software": {"pe_fwd": 20.0, "ps_fwd": 5.0, "ev_ebitda": 12.0, "earnings_yield": 0.05, "peer_count": 10},
    }
    result = _score_symbol(row, medians)
    assert result is not None
    assert result["upside_pct"] is not None
    assert result["upside_pct"] > 0.10  # Should show significant upside
    assert result["view"] == "POSITIVE"


def test_negative_view_for_overvalued_stock():
    """A stock trading well above all peer medians should get NEGATIVE."""
    row = {
        "symbol": "EXPENSIVE",
        "price": 200.0,
        "pe_fwd": 60.0,  # Much above median of 20
        "ps_fwd": 15.0,  # Above median of 5
        "ev_ebitda": 40.0,  # Above median of 12
        "vol_1y": 0.30,
        "beta": 1.2,
        "market_cap": 50_000_000_000,
        "sector": "Technology",
        "industry": "Software",
        "score_quality": 0.3,
    }
    medians = {
        "Software": {"pe_fwd": 20.0, "ps_fwd": 5.0, "ev_ebitda": 12.0, "earnings_yield": 0.05, "peer_count": 10},
    }
    result = _score_symbol(row, medians)
    assert result is not None
    assert result["upside_pct"] is not None
    assert result["upside_pct"] < -0.10
    assert result["view"] == "NEGATIVE"


def test_run_universe_scoring_integration(db_engine, monkeypatch):
    """Integration test: score a small universe and persist."""
    monkeypatch.setattr("app.engines.universe_scorer.get_engine", lambda: db_engine)

    # Seed 5 symbols
    _seed_screener(db_engine, [
        {"symbol": "AAPL", "price": 200.0, "pe_fwd": 25.0, "sector": "Technology", "industry": "Consumer Electronics"},
        {"symbol": "MSFT", "price": 400.0, "pe_fwd": 30.0, "sector": "Technology", "industry": "Software"},
        {"symbol": "GOOG", "price": 150.0, "pe_fwd": 22.0, "sector": "Communication Services", "industry": "Internet"},
        {"symbol": "JNJ", "price": 160.0, "pe_fwd": 15.0, "sector": "Healthcare", "industry": "Drug Manufacturers"},
        {"symbol": "PG", "price": 170.0, "pe_fwd": 24.0, "sector": "Consumer Defensive", "industry": "Household"},
    ])

    # Seed consensus for AAPL
    _seed_consensus(db_engine, "AAPL", [8.0, 9.5, 11.0])

    result = run_universe_scoring("us")
    assert result["ok"] is True
    assert result["scored"] == 5

    # Verify persisted
    with db_engine.connect() as conn:
        rows = conn.execute(text("SELECT symbol, view, score_composite FROM universe_scores ORDER BY score_composite DESC")).fetchall()
        assert len(rows) == 5
        for r in rows:
            assert r[1] in ("POSITIVE", "NEUTRAL", "NEGATIVE")
            assert 0 <= r[2] <= 100

    # Verify view distribution is reasonable
    views = {r[1]: r[1] for r in rows}
    assert len(views) >= 1  # At least one view type present
