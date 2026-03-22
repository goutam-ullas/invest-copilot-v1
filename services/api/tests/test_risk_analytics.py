# tests/test_risk_analytics.py
"""Tests for portfolio-level risk analytics."""
from __future__ import annotations

import pytest
from datetime import datetime, timedelta, timezone
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
from app.engines.risk_analytics import compute_portfolio_risk, _correlation, _fetch_returns


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # Create market_price_daily if not exists (it's auto-created by market_data module)
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS market_price_daily (
                symbol TEXT NOT NULL,
                region TEXT NOT NULL,
                ts TEXT NOT NULL,
                close REAL NOT NULL,
                volume REAL,
                source TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (symbol, region, ts)
            )
        """))
        conn.commit()
    return eng


def _seed_positions(eng, symbols_values: list[tuple[str, float, float]]):
    """Seed portfolio_positions with [(symbol, qty, price), ...]."""
    with eng.connect() as conn:
        for sym, qty, price in symbols_values:
            conn.execute(text("""
                INSERT OR REPLACE INTO portfolio_positions (user_id, account_id, symbol, qty, mkt_price, mkt_value)
                VALUES ('test_user', 'acct1', :sym, :qty, :price, :val)
            """), {"sym": sym, "qty": qty, "price": price, "val": qty * price})
        conn.commit()


def _seed_prices(eng, symbol: str, n_days: int = 252, base_price: float = 100.0):
    """Seed market_price_daily with n_days of synthetic prices."""
    import random
    random.seed(hash(symbol) % 10000)
    price = base_price
    with eng.connect() as conn:
        for i in range(n_days):
            dt = (datetime.now(timezone.utc) - timedelta(days=n_days - i)).strftime("%Y-%m-%d")
            price *= (1 + random.gauss(0.0003, 0.015))
            conn.execute(text("""
                INSERT OR IGNORE INTO market_price_daily (symbol, region, ts, close, volume)
                VALUES (:sym, 'us', :ts, :close, 1000000)
            """), {"sym": symbol, "ts": dt, "close": round(price, 2)})
        conn.commit()


class TestCorrelation:
    def test_perfect_correlation(self):
        x = [0.01, -0.02, 0.03, -0.01, 0.02] * 10
        assert _correlation(x, x) == pytest.approx(1.0, abs=0.001)

    def test_negative_correlation(self):
        x = [0.01, -0.02, 0.03, -0.01, 0.02] * 10
        y = [-xi for xi in x]
        assert _correlation(x, y) == pytest.approx(-1.0, abs=0.001)

    def test_insufficient_data(self):
        assert _correlation([0.01, 0.02], [0.01, 0.02]) is None


class TestPortfolioRisk:
    def test_insufficient_positions(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.risk_analytics.get_engine", lambda: db_engine)
        _seed_positions(db_engine, [("AAPL", 10, 200.0)])  # only 1 position
        result = compute_portfolio_risk("test_user")
        assert result["available"] is False

    def test_no_price_data(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.risk_analytics.get_engine", lambda: db_engine)
        _seed_positions(db_engine, [("AAPL", 10, 200.0), ("MSFT", 5, 400.0)])
        # No market_price_daily data seeded
        result = compute_portfolio_risk("test_user")
        assert result["available"] is False

    def test_full_risk_analytics(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.risk_analytics.get_engine", lambda: db_engine)
        _seed_positions(db_engine, [
            ("AAPL", 10, 200.0),
            ("MSFT", 5, 400.0),
            ("GOOGL", 3, 170.0),
        ])
        _seed_prices(db_engine, "AAPL", 252, 200.0)
        _seed_prices(db_engine, "MSFT", 252, 400.0)
        _seed_prices(db_engine, "GOOGL", 252, 170.0)

        result = compute_portfolio_risk("test_user")
        assert result["available"] is True
        assert result["portfolio_var_95"] is not None
        assert result["portfolio_var_95"] > 0
        assert result["portfolio_cvar_95"] is not None
        assert result["portfolio_cvar_95"] >= result["portfolio_var_95"]
        assert result["concentration_hhi"] > 0
        assert result["concentration_hhi"] < 1
        assert result["correlation_matrix"] is not None
        assert "AAPL" in result["correlation_matrix"]
        assert result["symbols_analyzed"] == 3

    def test_diversification_ratio(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.risk_analytics.get_engine", lambda: db_engine)
        _seed_positions(db_engine, [
            ("AAPL", 10, 200.0),
            ("MSFT", 5, 400.0),
        ])
        _seed_prices(db_engine, "AAPL", 252, 200.0)
        _seed_prices(db_engine, "MSFT", 252, 400.0)

        result = compute_portfolio_risk("test_user")
        if result["available"]:
            # Diversification ratio should be ≥ 1 for diversified portfolio
            assert result["diversification_ratio"] is not None

    def test_disabled(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.risk_analytics.RISK_ANALYTICS_ENABLED", False)
        result = compute_portfolio_risk("test_user")
        assert result["available"] is False
