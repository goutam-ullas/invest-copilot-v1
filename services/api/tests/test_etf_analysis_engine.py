"""Tests for ETF Analysis Engine."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_etf_reference(eng, symbol="VOO", asset_class="equity"):
    """Insert a minimal etf_reference row so is_etf() returns True."""
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT OR IGNORE INTO etf_reference (symbol, name, asset_class) "
            "VALUES (:sym, :name, :ac)"
        ), {"sym": symbol, "name": f"Test ETF {symbol}", "ac": asset_class})
        conn.commit()


def _seed_prices(eng, symbol, n_days=300, start_price=100.0):
    """Insert mock price data for performance computation."""
    from datetime import datetime, timedelta, timezone
    with eng.connect() as conn:
        base = datetime.now(timezone.utc) - timedelta(days=n_days)
        for i in range(n_days):
            ts = (base + timedelta(days=i)).strftime("%Y-%m-%d")
            # Slight uptrend with noise
            price = start_price * (1 + 0.0003 * i)
            conn.execute(text(
                "INSERT OR IGNORE INTO market_price_daily (symbol, region, ts, close, volume) "
                "VALUES (:sym, 'us', :ts, :p, 1000)"
            ), {"sym": symbol, "ts": ts, "p": round(price, 2)})
        conn.commit()


# ---------------------------------------------------------------------------
# Unit tests for internal helpers
# ---------------------------------------------------------------------------


def test_compute_holdings_metrics():
    from app.engines.etf_analysis_engine import _compute_holdings_metrics

    # Empty
    result = _compute_holdings_metrics([])
    assert result["holdings_count"] == 0
    assert result["holdings_hhi"] == 10000

    # Uniform 10 holdings
    holdings = [{"weight_pct": 10.0} for _ in range(10)]
    result = _compute_holdings_metrics(holdings)
    assert result["holdings_count"] == 10
    assert result["top10_weight"] == 100.0
    assert result["holdings_hhi"] == 1000  # 10 * (10%)^2 * 10000

    # Concentrated: one holding dominates
    holdings = [{"weight_pct": 90.0}] + [{"weight_pct": 1.0} for _ in range(10)]
    result = _compute_holdings_metrics(holdings)
    assert result["holdings_count"] == 11
    assert result["holdings_hhi"] > 8000  # Very concentrated


def test_compute_etf_score():
    from app.engines.etf_analysis_engine import _compute_etf_score

    # Excellent ETF: low expense, good Sharpe, diversified, quality, large AUM
    score, rating = _compute_etf_score(
        expense_ratio=0.0003,
        cat_avg_expense=0.0020,
        sharpe=1.2,
        return_1y=0.12,
        holdings_hhi=100,
        avg_quality=0.8,
        aum=100e9,
    )
    assert score >= 75
    assert rating in ("Strong", "Good")

    # Poor ETF: high expense, negative Sharpe, concentrated
    score2, rating2 = _compute_etf_score(
        expense_ratio=0.008,
        cat_avg_expense=0.002,
        sharpe=-0.5,
        return_1y=-0.10,
        holdings_hhi=5000,
        avg_quality=0.2,
        aum=50e6,
    )
    assert score2 < 30
    assert rating2 == "Weak"


def test_compute_etf_score_unknown():
    from app.engines.etf_analysis_engine import _compute_etf_score

    # All unknowns → neutral scores
    score, rating = _compute_etf_score(
        expense_ratio=None,
        cat_avg_expense=0.002,
        sharpe=None,
        return_1y=None,
        holdings_hhi=10000,
        avg_quality=None,
        aum=None,
    )
    assert 20 <= score <= 50
    assert rating in ("Average", "Weak")


def test_generate_etf_flags_high_expense():
    from app.engines.etf_analysis_engine import _generate_etf_flags

    flags = _generate_etf_flags(
        expense_ratio=0.006,
        cat_avg_expense=0.002,
        top10_weight=30,
        tracking_error=0.01,
        holdings_count=500,
        avg_quality=0.5,
        asset_class="equity",
    )
    # Should flag high expense
    levels = [f["level"] for f in flags]
    assert "red" in levels or "yellow" in levels


def test_generate_etf_flags_low_expense_diversified():
    from app.engines.etf_analysis_engine import _generate_etf_flags

    flags = _generate_etf_flags(
        expense_ratio=0.0003,
        cat_avg_expense=0.002,
        top10_weight=20,
        tracking_error=0.005,
        holdings_count=500,
        avg_quality=0.75,
        asset_class="equity",
    )
    levels = [f["level"] for f in flags]
    assert "green" in levels
    assert "red" not in levels


def test_generate_etf_flags_concentrated():
    from app.engines.etf_analysis_engine import _generate_etf_flags

    flags = _generate_etf_flags(
        expense_ratio=0.001,
        cat_avg_expense=0.002,
        top10_weight=75,
        tracking_error=None,
        holdings_count=30,
        avg_quality=None,
        asset_class="equity",
    )
    messages = [f["message"] for f in flags]
    assert any("top 10" in m.lower() or "concentrated" in m.lower() for m in messages)


# ---------------------------------------------------------------------------
# Integration tests (DB + engine)
# ---------------------------------------------------------------------------


def test_run_etf_analysis_not_etf(db_engine, monkeypatch):
    """Non-ETF symbol should fail gracefully."""
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)
    from app.engines.etf_analysis_engine import run_etf_analysis

    result = run_etf_analysis("AAPL")
    assert result["ok"] is False
    assert "not a known ETF" in result.get("error", "")


def test_run_etf_analysis_disabled(monkeypatch):
    """When feature is disabled, should return skipped."""
    monkeypatch.setattr("app.engines.etf_analysis_engine.ETF_ANALYSIS_ENABLED", False)
    from app.engines.etf_analysis_engine import run_etf_analysis

    result = run_etf_analysis("VOO")
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_run_etf_analysis_success(db_engine, monkeypatch):
    """Full run with mocked FMP + yfinance data."""
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.etf_constituents_engine.get_engine", lambda: db_engine)

    _seed_etf_reference(db_engine, "VOO", "equity")
    _seed_prices(db_engine, "VOO", n_days=300)
    _seed_prices(db_engine, "SPY", n_days=300)

    # Mock yfinance sector weights (primary source)
    monkeypatch.setattr("app.integrations.yfinance_adapter.get_etf_sector_weights", lambda s: [
        {"sector": "Technology", "weight_pct": 33.1},
        {"sector": "Healthcare", "weight_pct": 12.5},
        {"sector": "Financial Services", "weight_pct": 13.2},
    ])
    # Mock yfinance top holdings
    monkeypatch.setattr("app.integrations.yfinance_adapter.get_etf_top_holdings", lambda s: [
        {"symbol": "NVDA", "name": "NVIDIA Corp", "weight_pct": 7.3},
        {"symbol": "AAPL", "name": "Apple Inc", "weight_pct": 6.6},
        {"symbol": "MSFT", "name": "Microsoft Corp", "weight_pct": 6.1},
    ])

    monkeypatch.setattr("app.engines.etf_analysis_engine._fetch_country_weights", lambda s, **kw: [
        {"country": "United States", "weight_pct": 98.0},
    ])
    monkeypatch.setattr("app.engines.etf_analysis_engine._fetch_live_etf_data", lambda s: {
        "aum": 350000000000,
        "dividend_yield": 0.013,
    })

    # Mock holdings (seed data for quality aggregation)
    mock_holdings = [
        {"symbol": f"STOCK{i}", "weight_pct": 10.0 - i * 0.5, "name": f"Stock {i}"}
        for i in range(20)
    ]
    monkeypatch.setattr("app.engines.etf_constituents_engine.fetch_etf_holdings",
                        lambda s: mock_holdings)

    from app.engines.etf_analysis_engine import run_etf_analysis

    result = run_etf_analysis("VOO")
    assert result["ok"] is True
    assert result["symbol"] == "VOO"
    assert result["asset_class"] == "equity"
    assert result["expense_ratio"] == 0.0003
    assert result["holdings_count"] == 20
    assert result["etf_score"] > 0
    assert result["etf_rating"] in ("Strong", "Good", "Average", "Weak")
    assert isinstance(result["flags_json"], list)
    # Verify yfinance sector weights are used
    assert len(result["sector_weights_json"]) == 3
    assert result["sector_weights_json"][0]["sector"] == "Technology"
    # Verify yfinance top holdings are used
    assert result["top_holdings_json"][0]["symbol"] == "NVDA"


def test_fetch_etf_analysis_missing(db_engine, monkeypatch):
    """Fetch returns None for unknown symbol."""
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)
    from app.engines.etf_analysis_engine import fetch_etf_analysis

    result = fetch_etf_analysis("UNKNOWN")
    assert result is None


def test_fetch_etf_analysis_after_persist(db_engine, monkeypatch):
    """After running analysis, fetch should return the persisted data."""
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.etf_constituents_engine.get_engine", lambda: db_engine)

    _seed_etf_reference(db_engine, "QQQ", "equity")
    _seed_prices(db_engine, "QQQ", n_days=300, start_price=400)
    _seed_prices(db_engine, "SPY", n_days=300)

    # Mock yfinance to return None (no data) — tests fallback path
    monkeypatch.setattr("app.integrations.yfinance_adapter.get_etf_sector_weights", lambda s: None)
    monkeypatch.setattr("app.integrations.yfinance_adapter.get_etf_top_holdings", lambda s: None)
    monkeypatch.setattr("app.engines.etf_analysis_engine._fetch_country_weights", lambda s, **kw: [])
    monkeypatch.setattr("app.engines.etf_analysis_engine._fetch_live_etf_data", lambda s: None)
    monkeypatch.setattr("app.engines.etf_constituents_engine.fetch_etf_holdings", lambda s, **kw: [
        {"symbol": "AAPL", "weight_pct": 12.0},
        {"symbol": "MSFT", "weight_pct": 10.0},
    ])

    from app.engines.etf_analysis_engine import run_etf_analysis, fetch_etf_analysis

    run_result = run_etf_analysis("QQQ")
    assert run_result["ok"] is True

    fetched = fetch_etf_analysis("QQQ")
    assert fetched is not None
    assert fetched["symbol"] == "QQQ"
    assert fetched["holdings_count"] == 2
    assert isinstance(fetched["sector_weights_json"], list)
    assert isinstance(fetched["flags_json"], list)


# ---------------------------------------------------------------------------
# Copilot tool integration
# ---------------------------------------------------------------------------


def test_yfinance_sector_weights_primary(db_engine, monkeypatch):
    """yfinance should be the primary source for sector weights."""
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.etf_constituents_engine.get_engine", lambda: db_engine)

    _seed_etf_reference(db_engine, "SPY", "equity")
    _seed_prices(db_engine, "SPY", n_days=300)

    # yfinance returns 11 sectors
    yf_sectors = [
        {"sector": "Technology", "weight_pct": 33.1},
        {"sector": "Financial Services", "weight_pct": 13.2},
        {"sector": "Healthcare", "weight_pct": 12.5},
        {"sector": "Consumer Cyclical", "weight_pct": 10.8},
        {"sector": "Communication Services", "weight_pct": 9.2},
        {"sector": "Industrials", "weight_pct": 8.4},
        {"sector": "Consumer Defensive", "weight_pct": 5.9},
        {"sector": "Energy", "weight_pct": 3.4},
        {"sector": "Utilities", "weight_pct": 2.3},
        {"sector": "Real Estate", "weight_pct": 2.1},
        {"sector": "Basic Materials", "weight_pct": 2.0},
    ]
    monkeypatch.setattr("app.integrations.yfinance_adapter.get_etf_sector_weights", lambda s: yf_sectors)
    monkeypatch.setattr("app.integrations.yfinance_adapter.get_etf_top_holdings", lambda s: None)
    monkeypatch.setattr("app.engines.etf_analysis_engine._fetch_country_weights", lambda s, **kw: [])
    monkeypatch.setattr("app.engines.etf_analysis_engine._fetch_live_etf_data", lambda s: None)
    monkeypatch.setattr("app.engines.etf_constituents_engine.fetch_etf_holdings", lambda s: [
        {"symbol": "AAPL", "weight_pct": 7.0},
    ])

    from app.engines.etf_analysis_engine import run_etf_analysis

    result = run_etf_analysis("SPY")
    assert result["ok"] is True
    assert len(result["sector_weights_json"]) == 11
    assert result["sector_weights_json"][0]["sector"] == "Technology"
    assert result["sector_weights_json"][0]["weight_pct"] == 33.1


def test_update_etf_reference_persists(db_engine, monkeypatch):
    """_update_etf_reference should update AUM and dividend_yield in etf_reference."""
    _seed_etf_reference(db_engine, "VOO", "equity")

    from app.engines.etf_analysis_engine import _update_etf_reference
    from sqlalchemy import text

    with db_engine.connect() as conn:
        _update_etf_reference(conn, "VOO", aum=1_500_000_000_000, dividend_yield=0.013)
        conn.commit()

    with db_engine.connect() as conn:
        row = conn.execute(
            text("SELECT aum, dividend_yield FROM etf_reference WHERE symbol = 'VOO'")
        ).fetchone()

    assert row is not None
    assert row[0] == 1_500_000_000_000  # AUM stored as-is
    assert row[1] == 1.3  # 0.013 → 1.3% in etf_reference format


def test_copilot_etf_tool_not_etf(db_engine, monkeypatch):
    """etf_analysis copilot tool should reject non-ETF symbols."""
    monkeypatch.setattr("app.engines.etf_constituents_engine.get_engine", lambda: db_engine)
    from app.engines.copilot_tools import run_tool

    result = run_tool("etf_analysis", {"symbol": "AAPL"})
    assert result["ok"] is True
    inner = result["result"]
    assert inner.get("is_etf") is False


def test_copilot_forensic_etf_guard(db_engine, monkeypatch):
    """forensic_check should return ETF redirect for ETF symbols."""
    monkeypatch.setattr("app.engines.etf_constituents_engine.get_engine", lambda: db_engine)
    _seed_etf_reference(db_engine, "VOO")

    from app.engines.copilot_tools import run_tool

    result = run_tool("forensic_check", {"symbol": "VOO"})
    assert result["ok"] is True
    inner = result["result"]
    assert inner.get("is_etf") is True
    assert "etf_analysis" in inner.get("message", "").lower()


def test_copilot_valuation_etf_guard(db_engine, monkeypatch):
    """valuation_deep_dive should return ETF redirect for ETF symbols."""
    monkeypatch.setattr("app.engines.etf_constituents_engine.get_engine", lambda: db_engine)
    _seed_etf_reference(db_engine, "SCHD")

    from app.engines.copilot_tools import run_tool

    result = run_tool("valuation_deep_dive", {"symbol": "SCHD"})
    assert result["ok"] is True
    inner = result["result"]
    assert inner.get("is_etf") is True
