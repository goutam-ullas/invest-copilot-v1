from __future__ import annotations

import pytest
from sqlalchemy import text

from tests.helpers import seed_analyst_ranking


def _create_analyst_rankings(conn):
    """Create the analyst_rankings table (not in standard migrations)."""
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS analyst_rankings (
            run_ts TEXT,
            screener_run_ts TEXT,
            symbol TEXT NOT NULL,
            region TEXT NOT NULL DEFAULT 'us',
            user_id TEXT,
            rank INTEGER,
            analyst_view TEXT,
            conviction INTEGER,
            analyst_score REAL,
            explanation_short TEXT,
            evidence_ids TEXT,
            sources_used TEXT,
            config_snapshot TEXT,
            checklist_json TEXT,
            price_snapshot TEXT,
            target_range TEXT,
            upside_pct REAL,
            why_now TEXT,
            probability_bull REAL,
            primary_risk TEXT,
            key_disagreements TEXT,
            PRIMARY KEY (run_ts, symbol)
        )
    """))


def test_missing_table_returns_fallback(db_engine, monkeypatch):
    """When analyst_rankings table doesn't exist, returns fallback dict."""
    monkeypatch.setattr("app.engines.shared_valuation_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_valuation_analyst import run_shared_valuation_analyst

    result = run_shared_valuation_analyst(symbol="ZZZZ")
    assert isinstance(result, dict)
    assert result["upside_pct"] is None
    assert result["target_range"] == {}
    assert "No valuation" in result["summary"]


def test_with_ranking(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_valuation_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_valuation_analyst import run_shared_valuation_analyst

    with db_engine.begin() as conn:
        _create_analyst_rankings(conn)
        seed_analyst_ranking(
            conn,
            symbol="AAPL",
            user_id="default",
            upside_pct=18.5,
            target_range={"target_low": 140, "target_base": 160, "target_high": 180, "confidence": 0.7},
        )

    result = run_shared_valuation_analyst(symbol="AAPL")
    assert result["symbol"] == "AAPL"
    assert isinstance(result["upside_pct"], (int, float))
    assert result["asof_ts"] is not None
    assert isinstance(result["claims"], list)

    tr = result.get("target_range", {})
    if tr:
        assert "target_low" in tr or "target_base" in tr

    band = result.get("valuation_band", {})
    if band and band.get("low") and band.get("high"):
        assert band["high"] >= band["low"]


def test_band_spread_ratio(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_valuation_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_valuation_analyst import run_shared_valuation_analyst

    with db_engine.begin() as conn:
        _create_analyst_rankings(conn)
        seed_analyst_ranking(
            conn,
            symbol="GOOG",
            user_id="default",
            target_range={"target_low": 100, "target_base": 150, "target_high": 200, "confidence": 0.8},
        )

    result = run_shared_valuation_analyst(symbol="GOOG")
    band = result.get("valuation_band", {})
    if band and band.get("spread_ratio") is not None:
        assert 0.5 <= band["spread_ratio"] <= 2.0
