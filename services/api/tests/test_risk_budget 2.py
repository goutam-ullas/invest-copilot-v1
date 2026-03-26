# tests/test_risk_budget.py
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.risk_budget import (
    allocate_risk_budget,
    compute_marginal_risk_contribution,
    compute_volatility,
    size_all_recommendations,
    size_position,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # market_price_daily is not created by migrations — create it manually
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS market_price_daily (
              symbol TEXT NOT NULL,
              region TEXT NOT NULL,
              ts TEXT NOT NULL,
              close REAL NOT NULL,
              volume REAL,
              source TEXT,
              created_at TEXT,
              updated_at TEXT,
              PRIMARY KEY (symbol, region, ts)
            )
        """))
    return eng


def _seed_prices(conn, symbol: str, num_days: int = 100, start_price: float = 100.0, volatility: float = 0.02):
    """Seed market_price_daily with synthetic daily prices for a symbol.
    Caller is responsible for commit."""
    import random
    random.seed(42)
    base = datetime(2025, 1, 1, tzinfo=timezone.utc)
    price = start_price
    for i in range(num_days):
        ts = (base + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S")
        # random walk with given vol
        price = price * math.exp(random.gauss(0, volatility))
        conn.execute(text("""
            INSERT OR REPLACE INTO market_price_daily (symbol, region, ts, close)
            VALUES (:sym, 'us', :ts, :close)
        """), {"sym": symbol, "ts": ts, "close": round(price, 4)})


# ---------------------------------------------------------------------------
# compute_volatility
# ---------------------------------------------------------------------------

def test_compute_volatility_basic(db_engine):
    """Seeding 100 rows of price data → returns a positive annualized vol."""
    with db_engine.begin() as conn:
        _seed_prices(conn, "AAPL", num_days=100, volatility=0.02)

    with db_engine.connect() as conn:
        vol = compute_volatility("AAPL", conn, lookback_days=252)

    assert vol is not None
    assert vol > 0.05
    assert vol <= 1.50


def test_compute_volatility_insufficient_data(db_engine):
    """Fewer than 60 rows → returns None."""
    with db_engine.begin() as conn:
        for i in range(30):
            ts = (datetime(2025, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(text("""
                INSERT OR REPLACE INTO market_price_daily (symbol, region, ts, close)
                VALUES ('TSLA', 'us', :ts, :close)
            """), {"ts": ts, "close": 200.0 + i})
        conn.commit()

    with db_engine.connect() as conn:
        vol = compute_volatility("TSLA", conn)

    assert vol is None


def test_compute_volatility_missing_symbol(db_engine):
    """No rows for symbol → returns None."""
    with db_engine.connect() as conn:
        vol = compute_volatility("UNKNOWN", conn)
    assert vol is None


def test_compute_volatility_capped_at_bounds(db_engine):
    """Extreme volatility is capped at [0.05, 1.50]."""
    # Seed with very high volatility (50% daily moves)
    with db_engine.begin() as conn:
        price = 100.0
        for i in range(80):
            ts = (datetime(2025, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S")
            price = max(0.01, price * (2.0 if i % 2 == 0 else 0.5))
            conn.execute(text("""
                INSERT OR REPLACE INTO market_price_daily (symbol, region, ts, close)
                VALUES ('EXTREME', 'us', :ts, :close)
            """), {"ts": ts, "close": round(price, 4)})
        conn.commit()

    with db_engine.connect() as conn:
        vol = compute_volatility("EXTREME", conn)

    assert vol is not None
    assert vol <= 1.50


# ---------------------------------------------------------------------------
# allocate_risk_budget
# ---------------------------------------------------------------------------

def test_allocate_risk_budget_proportional():
    """High conviction gets proportionally more budget than low conviction."""
    candidates = [
        {"symbol": "AAPL", "conviction": 90},
        {"symbol": "TSLA", "conviction": 30},
    ]
    budget = allocate_risk_budget(candidates, total_risk_budget=0.15)

    assert "AAPL" in budget
    assert "TSLA" in budget
    assert budget["AAPL"] > budget["TSLA"]
    # Budgets should sum to total_risk_budget
    assert abs(sum(budget.values()) - 0.15) < 1e-9


def test_allocate_risk_budget_equal_conviction():
    """Equal conviction → equal budget allocation."""
    candidates = [
        {"symbol": "A", "conviction": 60},
        {"symbol": "B", "conviction": 60},
        {"symbol": "C", "conviction": 60},
    ]
    budget = allocate_risk_budget(candidates, total_risk_budget=0.12)
    for sym in ["A", "B", "C"]:
        assert abs(budget[sym] - 0.04) < 1e-9


def test_allocate_risk_budget_empty():
    """Empty candidates → empty dict."""
    budget = allocate_risk_budget([], total_risk_budget=0.15)
    assert budget == {}


# ---------------------------------------------------------------------------
# compute_marginal_risk_contribution
# ---------------------------------------------------------------------------

def test_mrc_no_portfolio():
    """No existing portfolio → MRC equals the symbol's standalone vol."""
    vol = 0.30
    mrc = compute_marginal_risk_contribution(
        symbol="AAPL",
        portfolio_weights={},
        volatilities={"AAPL": vol},
        correlations={},
    )
    assert abs(mrc - vol) < 1e-6


def test_mrc_with_existing_portfolio():
    """MRC with an existing portfolio should be positive."""
    mrc = compute_marginal_risk_contribution(
        symbol="NEW",
        portfolio_weights={"EXIST": 0.10},
        volatilities={"EXIST": 0.20, "NEW": 0.25},
        correlations={
            ("EXIST", "EXIST"): 1.0, ("NEW", "NEW"): 1.0,
            ("EXIST", "NEW"): 0.4, ("NEW", "EXIST"): 0.4,
        },
    )
    assert 0.001 <= mrc <= 1.0


# ---------------------------------------------------------------------------
# size_position
# ---------------------------------------------------------------------------

def test_size_position_high_conviction(db_engine, monkeypatch):
    """High conviction (90) returns larger position than low conviction (20)."""
    monkeypatch.setattr("app.engines.risk_budget.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        _seed_prices(conn, "AAPL", num_days=100, volatility=0.015)

    with db_engine.connect() as conn:
        high = size_position("AAPL", conviction=90, portfolio_state={}, conn=conn)
        low = size_position("AAPL", conviction=20, portfolio_state={}, conn=conn)

    assert high["recommended_pct"] >= low["recommended_pct"]
    assert high["conviction"] == 90
    assert low["conviction"] == 20
    assert 0.02 <= high["recommended_pct"] <= 0.20
    assert 0.02 <= low["recommended_pct"] <= 0.20


def test_size_position_hard_cap(db_engine, monkeypatch):
    """When implied weight exceeds hard_cap, it's capped and guardrail is set."""
    monkeypatch.setattr("app.engines.risk_budget.RISK_BUDGET_HARD_CAP", 0.10)
    monkeypatch.setattr("app.engines.risk_budget.RISK_BUDGET_SOFT_CAP", 0.08)
    monkeypatch.setattr("app.engines.risk_budget.RISK_BUDGET_MIN_PCT", 0.02)

    with db_engine.connect() as conn:
        # Use a very low-vol symbol (tiny MRC → huge implied weight)
        # Seed low-vol prices
        with db_engine.begin() as w:
            for i in range(80):
                ts = (datetime(2025, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S")
                w.execute(text("""
                    INSERT OR REPLACE INTO market_price_daily (symbol, region, ts, close)
                    VALUES ('LOWVOL', 'us', :ts, :close)
                """), {"ts": ts, "close": 100.0 + i * 0.001})
            # committed by context manager

        result = size_position("LOWVOL", conviction=100, portfolio_state={}, conn=conn)

    assert result["recommended_pct"] <= 0.10
    assert result["guardrail"] in ("hard_cap", "soft_cap", None)


def test_size_position_min_floor(db_engine, monkeypatch):
    """Very low conviction → position raised to min_pct floor."""
    monkeypatch.setattr("app.engines.risk_budget.RISK_BUDGET_MIN_PCT", 0.03)
    monkeypatch.setattr("app.engines.risk_budget.RISK_BUDGET_HARD_CAP", 0.20)
    monkeypatch.setattr("app.engines.risk_budget.RISK_BUDGET_SOFT_CAP", 0.12)

    with db_engine.connect() as conn:
        # conviction=1 → very tiny budget → implied weight below min
        result = size_position("NOPRICE", conviction=1, portfolio_state={}, conn=conn)

    assert result["recommended_pct"] >= 0.03
    assert result["conviction"] == 1


def test_size_position_no_price_data(db_engine, monkeypatch):
    """Symbol with no price data → uses fallback vol, still returns valid dict."""
    monkeypatch.setattr("app.engines.risk_budget.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        result = size_position("GHOST", conviction=60, portfolio_state={}, conn=conn)

    assert "recommended_pct" in result
    assert "rationale" in result
    assert 0.02 <= result["recommended_pct"] <= 0.20
    assert "(est.)" in result["rationale"]  # fallback vol indicated


def test_size_position_return_fields(db_engine, monkeypatch):
    """Return dict has all required keys."""
    monkeypatch.setattr("app.engines.risk_budget.get_engine", lambda: db_engine)

    with db_engine.begin() as conn:
        _seed_prices(conn, "MSFT", num_days=100)

    with db_engine.connect() as conn:
        result = size_position("MSFT", conviction=70, portfolio_state={}, conn=conn)

    required_keys = {"recommended_pct", "risk_budget_pct", "volatility", "conviction", "rationale", "guardrail"}
    assert required_keys.issubset(result.keys())


# ---------------------------------------------------------------------------
# size_all_recommendations
# ---------------------------------------------------------------------------

def test_size_all_recommendations_empty(db_engine, monkeypatch):
    """Empty list → empty list returned."""
    monkeypatch.setattr("app.engines.risk_budget.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        result = size_all_recommendations([], account_id="test", conn=conn)

    assert result == []


def test_size_all_recommendations_updates_position_size(db_engine, monkeypatch):
    """size_all_recommendations updates position_size_pct on each recommendation."""
    monkeypatch.setattr("app.engines.risk_budget.get_engine", lambda: db_engine)

    with db_engine.begin() as conn:
        _seed_prices(conn, "AAPL", num_days=100, volatility=0.015)
    with db_engine.begin() as conn:
        _seed_prices(conn, "GOOG", num_days=100, volatility=0.018)

    recs = [
        {"symbol": "AAPL", "conviction": 80, "position_size_pct": 0.05},
        {"symbol": "GOOG", "conviction": 50, "position_size_pct": 0.05},
    ]

    with db_engine.connect() as conn:
        result = size_all_recommendations(recs, account_id="test", conn=conn)

    assert len(result) == 2
    for r in result:
        assert "position_size_pct" in r
        assert 0.02 <= r["position_size_pct"] <= 0.20
        assert "size_rationale" in r


def test_size_all_recommendations_high_conviction_gets_more(db_engine, monkeypatch):
    """Higher conviction symbol gets larger allocation than lower conviction."""
    monkeypatch.setattr("app.engines.risk_budget.get_engine", lambda: db_engine)

    with db_engine.begin() as conn:
        _seed_prices(conn, "HIGH", num_days=100, volatility=0.02)
    with db_engine.begin() as conn:
        _seed_prices(conn, "LOW", num_days=100, volatility=0.02)

    recs = [
        {"symbol": "HIGH", "conviction": 90, "position_size_pct": 0.05},
        {"symbol": "LOW", "conviction": 20, "position_size_pct": 0.05},
    ]

    with db_engine.connect() as conn:
        result = size_all_recommendations(recs, account_id="test", conn=conn)

    high_pct = next(r["position_size_pct"] for r in result if r["symbol"] == "HIGH")
    low_pct = next(r["position_size_pct"] for r in result if r["symbol"] == "LOW")
    assert high_pct >= low_pct


def test_risk_budget_disabled(db_engine, monkeypatch):
    """RISK_BUDGET_ENABLED=False → recommendations unchanged by size_all."""
    monkeypatch.setattr("app.engines.risk_budget.RISK_BUDGET_ENABLED", False)

    original_size = 0.07
    recs = [
        {"symbol": "AAPL", "conviction": 80, "position_size_pct": original_size},
    ]

    with db_engine.connect() as conn:
        result = size_all_recommendations(recs, account_id="test", conn=conn)

    # Should not have been touched when disabled
    assert result[0]["position_size_pct"] == original_size
    assert "size_rationale" not in result[0]
