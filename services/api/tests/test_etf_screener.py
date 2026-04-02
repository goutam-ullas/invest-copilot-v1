"""Tests for ETF NL Screener routing and filtering."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_etf_screen(eng):
    """Insert sample ETF screen results for testing."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    rows = [
        {"symbol": "VOO", "name": "Vanguard S&P 500", "asset_class": "equity", "category": "Large Cap Blend",
         "expense_ratio": 0.0003, "dividend_yield": 0.013, "aum": 530e9, "risk_level": "moderate",
         "return_1y": 0.12, "volatility_1y": 0.15, "sharpe_ratio": 0.8,
         "holdings_count": 500, "top10_weight": 30, "etf_score": 85, "etf_rating": "Strong",
         "avg_quality_score": 0.7, "sector": "Broad Market"},
        {"symbol": "SCHD", "name": "Schwab Dividend Equity", "asset_class": "equity", "category": "Dividend",
         "expense_ratio": 0.0006, "dividend_yield": 0.035, "aum": 60e9, "risk_level": "moderate",
         "return_1y": 0.08, "volatility_1y": 0.14, "sharpe_ratio": 0.6,
         "holdings_count": 100, "top10_weight": 40, "etf_score": 72, "etf_rating": "Good",
         "avg_quality_score": 0.65, "sector": "Dividend"},
        {"symbol": "BND", "name": "Vanguard Total Bond", "asset_class": "fixed_income", "category": "US Aggregate",
         "expense_ratio": 0.0003, "dividend_yield": 0.04, "aum": 100e9, "risk_level": "low",
         "return_1y": 0.03, "volatility_1y": 0.05, "sharpe_ratio": 0.3,
         "holdings_count": 10000, "top10_weight": 5, "etf_score": 70, "etf_rating": "Good",
         "avg_quality_score": None, "sector": "Bond"},
        {"symbol": "ARKK", "name": "ARK Innovation", "asset_class": "equity", "category": "Thematic",
         "expense_ratio": 0.0075, "dividend_yield": 0.0, "aum": 5e9, "risk_level": "very_high",
         "return_1y": -0.20, "volatility_1y": 0.45, "sharpe_ratio": -0.5,
         "holdings_count": 35, "top10_weight": 55, "etf_score": 28, "etf_rating": "Weak",
         "avg_quality_score": 0.4, "sector": "Technology"},
    ]
    with eng.connect() as conn:
        for r in rows:
            conn.execute(text("""
                INSERT INTO etf_screen_results (
                    run_ts, symbol, name, asset_class, category,
                    expense_ratio, dividend_yield, aum, risk_level,
                    return_1y, volatility_1y, sharpe_ratio,
                    holdings_count, top10_weight, etf_score, etf_rating,
                    avg_quality_score, sector, region
                ) VALUES (
                    :run_ts, :symbol, :name, :asset_class, :category,
                    :expense_ratio, :dividend_yield, :aum, :risk_level,
                    :return_1y, :volatility_1y, :sharpe_ratio,
                    :holdings_count, :top10_weight, :etf_score, :etf_rating,
                    :avg_quality_score, :sector, 'us'
                )
            """), {"run_ts": now, **r})
        conn.commit()


# ---------------------------------------------------------------------------
# ETF keyword detection
# ---------------------------------------------------------------------------


def test_etf_query_detection():
    from app.engines.nl_screener import _is_etf_query

    assert _is_etf_query("find me low-cost ETFs") is True
    assert _is_etf_query("best broad market index funds") is True
    assert _is_etf_query("show me bond ETFs with high yield") is True
    assert _is_etf_query("find me high growth tech stocks") is False
    assert _is_etf_query("compare AAPL to peers") is False


# ---------------------------------------------------------------------------
# ETF filter parsing
# ---------------------------------------------------------------------------


def test_etf_filter_low_cost():
    from app.engines.nl_screener import _parse_etf_filters

    filters = _parse_etf_filters("low cost broad market ETFs")
    fields = [f["field"] for f in filters]
    assert "expense_ratio" in fields
    assert "holdings_count" in fields


def test_etf_filter_bond():
    from app.engines.nl_screener import _parse_etf_filters

    filters = _parse_etf_filters("bond ETFs with high yield")
    fields = [f["field"] for f in filters]
    assert "asset_class" in fields
    vals = {f["field"]: f["value"] for f in filters}
    assert vals["asset_class"] == "fixed_income"


def test_etf_filter_best():
    from app.engines.nl_screener import _parse_etf_filters

    filters = _parse_etf_filters("best ETFs")
    fields = [f["field"] for f in filters]
    assert "etf_score" in fields


def test_etf_filter_dividend():
    from app.engines.nl_screener import _parse_etf_filters

    filters = _parse_etf_filters("dividend ETFs with yield above 3%")
    vals = {f["field"]: f for f in filters}
    assert "dividend_yield" in vals
    assert vals["dividend_yield"]["value"] == 0.03


# ---------------------------------------------------------------------------
# ETF screen execution
# ---------------------------------------------------------------------------


def test_run_nl_screen_etf_routing(db_engine, monkeypatch):
    """ETF queries should route to ETF screener."""
    monkeypatch.setattr("app.engines.nl_screener.get_engine", lambda: db_engine)
    _seed_etf_screen(db_engine)

    from app.engines.nl_screener import run_nl_screen

    result = run_nl_screen("find me low cost ETFs")
    assert result["ok"] is True
    assert result["type"] == "etf_screener"
    # Should filter to low expense
    symbols = [r["symbol"] for r in result["results"]]
    assert "VOO" in symbols  # 0.03% expense
    assert "ARKK" not in symbols  # 0.75% expense


def test_run_nl_screen_bond_etf(db_engine, monkeypatch):
    """Bond ETF query should filter by asset class."""
    monkeypatch.setattr("app.engines.nl_screener.get_engine", lambda: db_engine)
    _seed_etf_screen(db_engine)

    from app.engines.nl_screener import run_nl_screen

    result = run_nl_screen("bond ETFs")
    assert result["ok"] is True
    assert result["type"] == "etf_screener"
    symbols = [r["symbol"] for r in result["results"]]
    assert "BND" in symbols
    assert "VOO" not in symbols


def test_run_nl_screen_stock_not_routed(db_engine, monkeypatch):
    """Stock queries should NOT route to ETF screener."""
    monkeypatch.setattr("app.engines.nl_screener.get_engine", lambda: db_engine)

    from app.engines.nl_screener import run_nl_screen

    result = run_nl_screen("high growth tech stocks with PE under 25")
    assert result.get("type") != "etf_screener"


def test_etf_risk_level():
    from app.engines.nl_screener import _etf_risk_level

    assert _etf_risk_level(0.10, "equity") == "low"
    assert _etf_risk_level(0.18, "equity") == "moderate"
    assert _etf_risk_level(0.35, "equity") == "very_high"
    assert _etf_risk_level(0.03, "fixed_income") == "low"
    assert _etf_risk_level(0.08, "fixed_income") == "moderate"
    assert _etf_risk_level(None, "equity") == "unknown"
