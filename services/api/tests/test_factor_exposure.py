"""
Tests for factor_exposure.py (Phase 6A).
Uses SQLite temp DB + migrations + monkeypatch pattern.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.factor_exposure import (
    compute_tilts,
    compute_portfolio_factor_loadings,
    run_factor_exposure,
    fetch_factor_exposure,
    BENCHMARK_FACTORS,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)

    # Create tables not managed by migrations
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                run_ts TEXT,
                score_total REAL,
                sector TEXT,
                market_cap REAL,
                price REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_scores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                run_ts TEXT,
                score_value REAL,
                score_growth REAL,
                score_quality REAL,
                score_momentum REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS market_price_daily (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT NOT NULL DEFAULT 'us',
                ts TEXT NOT NULL,
                close REAL,
                volume REAL
            )
        """))

    return eng


def _seed_position(conn, account_id: str, symbol: str, qty: float, mkt_price: float):
    mkt_value = qty * mkt_price
    conn.execute(text("""
        INSERT INTO portfolio_positions
            (account_id, symbol, user_id, qty, mkt_price, mkt_value, avg_cost, updated_at)
        VALUES
            (:acct, :sym, 'default', :qty, :price, :val, :price, CURRENT_TIMESTAMP)
        ON CONFLICT (account_id, symbol) DO UPDATE SET
            qty = EXCLUDED.qty,
            mkt_price = EXCLUDED.mkt_price,
            mkt_value = EXCLUDED.mkt_value,
            updated_at = EXCLUDED.updated_at
    """), {"acct": account_id, "sym": symbol, "qty": qty, "price": mkt_price, "val": mkt_value})
    # Also seed market_price_daily so the JOIN in compute_portfolio_factor_loadings
    # can resolve prices (the production query JOINs market_price_daily for current prices)
    conn.execute(text("""
        INSERT INTO market_price_daily (symbol, region, ts, close, volume)
        VALUES (:sym, 'us', datetime('now'), :price, 1000000)
    """), {"sym": symbol, "price": mkt_price})


def _seed_scores(conn, symbol: str, score_value: float, score_growth: float,
                 score_quality: float, score_momentum: float):
    conn.execute(text("""
        INSERT INTO screen_scores (symbol, run_ts, score_value, score_growth, score_quality, score_momentum)
        VALUES (:sym, CURRENT_TIMESTAMP, :sv, :sg, :sq, :sm)
    """), {"sym": symbol, "sv": score_value, "sg": score_growth, "sq": score_quality, "sm": score_momentum})


# ---------------------------------------------------------------------------
# Test 1: compute_tilts — neutral portfolio
# ---------------------------------------------------------------------------

def test_compute_tilts_neutral():
    """When portfolio matches benchmark exactly, all tilts should be ~0."""
    portfolio_factors = {
        "beta": 1.0,
        "growth": 0.0,
        "value": 0.0,
        "momentum": 0.0,
        "quality": 0.0,
        "risk": 0.0,
    }
    tilts = compute_tilts(portfolio_factors)

    for factor in BENCHMARK_FACTORS:
        assert factor in tilts
        assert abs(tilts[factor]["tilt"]) < 1e-6, f"Expected neutral tilt for {factor}"
        assert tilts[factor]["label"] == "neutral"


# ---------------------------------------------------------------------------
# Test 2: compute_tilts — momentum overweight
# ---------------------------------------------------------------------------

def test_compute_tilts_momentum_overweight():
    """High momentum score → positive momentum tilt → overweight label."""
    portfolio_factors = {
        "beta": 1.0,
        "growth": 0.0,
        "value": 0.0,
        "momentum": 0.8,   # significantly above benchmark 0.0
        "quality": 0.0,
        "risk": 0.0,
    }
    tilts = compute_tilts(portfolio_factors)

    assert tilts["momentum"]["tilt"] == pytest.approx(0.8, abs=1e-4)
    assert tilts["momentum"]["label"] == "significant_overweight"
    # Other factors should be neutral
    assert tilts["value"]["label"] == "neutral"
    assert tilts["quality"]["label"] == "neutral"


# ---------------------------------------------------------------------------
# Test 3: compute_portfolio_factor_loadings — no positions
# ---------------------------------------------------------------------------

def test_compute_portfolio_no_positions(db_engine, monkeypatch):
    """Empty portfolio → compute_portfolio_factor_loadings returns None."""
    monkeypatch.setattr("app.engines.factor_exposure.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        result = compute_portfolio_factor_loadings("empty_account", conn)

    assert result is None


# ---------------------------------------------------------------------------
# Test 4: compute_portfolio_partial_scores — missing screen_scores handled
# ---------------------------------------------------------------------------

def test_compute_portfolio_partial_scores(db_engine, monkeypatch):
    """Positions without screen_scores are treated as neutral (0) for each factor."""
    monkeypatch.setattr("app.engines.factor_exposure.get_engine", lambda: db_engine)

    with db_engine.begin() as conn:
        # Seed positions but NO screen_scores
        _seed_position(conn, "acct_partial", "AAPL", 10.0, 150.0)
        _seed_position(conn, "acct_partial", "MSFT", 5.0, 300.0)

    with db_engine.connect() as conn:
        result = compute_portfolio_factor_loadings("acct_partial", conn, user_id="default")

    # Should still return a valid result — missing scores default to 0
    assert result is not None
    assert result["position_count"] == 2
    assert result["total_value"] == pytest.approx(1500.0 + 1500.0, abs=0.01)
    # With no screen_scores, value/momentum/quality/risk/size should all be ~0
    assert abs(result["value"]) < 1e-6
    assert abs(result["momentum"]) < 1e-6
    assert abs(result["quality"]) < 1e-6


# ---------------------------------------------------------------------------
# Test 5: run_factor_exposure — basic end-to-end
# ---------------------------------------------------------------------------

def test_run_factor_exposure_basic(db_engine, monkeypatch):
    """Seed positions + scores → run_factor_exposure creates a DB row and returns valid data."""
    monkeypatch.setattr("app.engines.factor_exposure.get_engine", lambda: db_engine)

    with db_engine.begin() as conn:
        _seed_position(conn, "acct_basic", "AAPL", 10.0, 150.0)
        _seed_position(conn, "acct_basic", "GOOGL", 3.0, 200.0)
        # Screener stores z-scores (centered at 0, range ~[-2, +2])
        _seed_scores(conn, "AAPL",  score_value=0.8, score_growth=0.5,
                     score_quality=1.2, score_momentum=0.9)
        _seed_scores(conn, "GOOGL", score_value=0.3, score_growth=0.7,
                     score_quality=0.6, score_momentum=0.4)

    result = run_factor_exposure(account_id="acct_basic", user_id="default")

    assert result["ok"] is True
    assert result["position_count"] == 2
    assert "factor_json" in result
    assert "tilts_json" in result
    assert isinstance(result["active_risk"], float)
    assert 0.0 <= result["active_risk"] <= 0.30

    # Verify row was persisted
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT account_id FROM portfolio_factor_exposure WHERE account_id = 'acct_basic'"
        )).first()
    assert row is not None


# ---------------------------------------------------------------------------
# Test 6: fetch_factor_exposure — missing data returns None
# ---------------------------------------------------------------------------

def test_fetch_factor_exposure_missing(db_engine, monkeypatch):
    """No data for account → fetch_factor_exposure returns None."""
    monkeypatch.setattr("app.engines.factor_exposure.get_engine", lambda: db_engine)

    result = fetch_factor_exposure("nonexistent_account")
    assert result is None
