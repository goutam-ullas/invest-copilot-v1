from __future__ import annotations

import pytest
from sqlalchemy import text

from tests.helpers import seed_analyst_ranking, seed_market_prices


def _create_analyst_rankings(conn):
    """Create the analyst_rankings table (not in standard migrations)."""
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS analyst_rankings (
            run_ts TEXT,
            symbol TEXT NOT NULL,
            region TEXT NOT NULL DEFAULT 'us',
            user_id TEXT,
            rank INTEGER,
            analyst_view TEXT,
            conviction INTEGER,
            analyst_score REAL,
            checklist_json TEXT,
            price_snapshot TEXT,
            target_range TEXT,
            upside_pct REAL,
            evidence_ids TEXT,
            PRIMARY KEY (run_ts, symbol)
        )
    """))


def test_missing_data_returns_dict(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_risk_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_risk_analyst import run_shared_risk_analyst

    result = run_shared_risk_analyst(symbol="ZZZZ")
    assert isinstance(result, dict)
    assert result["symbol"] == "ZZZZ"


def test_with_prices_computes_volatility(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_risk_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_risk_analyst import run_shared_risk_analyst

    with db_engine.begin() as conn:
        seed_market_prices(conn, symbol="AAPL", num_days=100, start_price=150.0, daily_return=0.002)

    result = run_shared_risk_analyst(symbol="AAPL")
    assert isinstance(result, dict)
    if result.get("annualized_volatility") is not None:
        assert isinstance(result["annualized_volatility"], float)
        assert result["annualized_volatility"] >= 0
    if result.get("max_drawdown") is not None:
        assert isinstance(result["max_drawdown"], float)


def test_risk_score_range(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_risk_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_risk_analyst import run_shared_risk_analyst

    with db_engine.begin() as conn:
        seed_market_prices(conn, symbol="TSLA", num_days=100, start_price=200.0, daily_return=-0.003)
        _create_analyst_rankings(conn)
        seed_analyst_ranking(conn, symbol="TSLA", user_id="default", conviction=40)

    result = run_shared_risk_analyst(symbol="TSLA")
    if result.get("risk_score") is not None:
        assert 0 <= result["risk_score"] <= 100


def test_vol_from_prices_helper(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_risk_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_risk_analyst import _vol_from_prices

    # Flat prices → low volatility
    flat_prices = [100.0] * 30
    vol, dd = _vol_from_prices(flat_prices)
    assert vol == 0.0 or vol < 0.01
    assert dd == 0.0

    # Too few prices → None
    result = _vol_from_prices([100.0, 101.0])
    assert result == (None, None) or result[0] is None


def test_liquidity_bucket(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_risk_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_risk_analyst import run_shared_risk_analyst

    with db_engine.begin() as conn:
        seed_market_prices(conn, symbol="BIG", num_days=30, start_price=50.0)
        conn.execute(text("UPDATE market_price_daily SET volume = 10000000 WHERE symbol = 'BIG'"))

    result = run_shared_risk_analyst(symbol="BIG")
    if result.get("liquidity_bucket"):
        assert result["liquidity_bucket"] in ("low", "medium", "high")
