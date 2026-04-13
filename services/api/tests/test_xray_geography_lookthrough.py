"""Tests for ETF country look-through geography in portfolio xray."""
from __future__ import annotations

import json
import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
from app.engines.portfolio_xray import compute_portfolio_xray, invalidate_xray_cache
from app.engines.symbol_enrichment import invalidate_enrichment_cache


@pytest.fixture
def db_engine(tmp_path):
    invalidate_xray_cache()
    invalidate_enrichment_cache()
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # screen_results is created by the screener engine, not by migrations
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                sector TEXT,
                market_cap REAL,
                div_yield REAL,
                pe_fwd REAL,
                ps_fwd REAL,
                ev_ebitda REAL,
                roe REAL,
                ebitda_margin REAL,
                rev_cagr_3y REAL,
                mom_12m REAL,
                vol_1y REAL,
                drawdown_1y REAL,
                score_value REAL,
                score_growth REAL,
                score_quality REAL,
                score_momentum REAL,
                score_risk REAL,
                score_total REAL,
                rank INTEGER,
                run_ts TEXT,
                user_id TEXT,
                price REAL,
                country TEXT,
                industry TEXT
            )
        """))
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
                explanation_short TEXT,
                checklist_json TEXT,
                price_snapshot TEXT,
                target_range TEXT,
                upside_pct REAL,
                sources_used TEXT,
                PRIMARY KEY (run_ts, symbol)
            )
        """))
    return eng


@pytest.fixture(autouse=True)
def _patch_enrichment(db_engine, monkeypatch):
    """Ensure symbol_enrichment uses the same test DB and clean cache."""
    monkeypatch.setattr("app.engines.symbol_enrichment.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_enrichment._CACHE", {})


def _seed_portfolio(conn, user_id: str, holdings: list[dict]):
    """Seed portfolio_positions with given holdings."""
    for h in holdings:
        conn.execute(text("""
            INSERT OR REPLACE INTO portfolio_positions (account_id, symbol, user_id, qty, mkt_value, mkt_price)
            VALUES (:acct, :sym, :uid, :qty, :mv, :price)
        """), {
            "acct": "primary",
            "sym": h["symbol"],
            "uid": user_id,
            "qty": h.get("qty", 100),
            "mv": h["mkt_value"],
            "price": h.get("price", h["mkt_value"] / max(h.get("qty", 100), 1)),
        })


def _seed_etf_reference(conn, symbol: str, country: str = "International", sector: str = "International"):
    """Seed etf_reference for an ETF symbol."""
    conn.execute(text("""
        INSERT OR REPLACE INTO etf_reference (symbol, name, asset_class, sector, country, price)
        VALUES (:sym, :name, 'equity', :sector, :country, 100.0)
    """), {"sym": symbol, "name": f"{symbol} ETF", "sector": sector, "country": country})


def _seed_etf_analysis(conn, symbol: str, country_weights: list[dict]):
    """Seed etf_analysis with country weights JSON."""
    conn.execute(text("""
        INSERT INTO etf_analysis (symbol, region, run_ts, country_weights_json)
        VALUES (:sym, 'us', datetime('now'), :cw)
    """), {"sym": symbol, "cw": json.dumps(country_weights)})


def _seed_screen_results(conn, symbol: str, country: str = "United States", sector: str = "Technology"):
    """Seed screen_results for a stock symbol."""
    conn.execute(text("""
        INSERT OR REPLACE INTO screen_results (run_ts, user_id, region, symbol, country, sector, price, market_cap)
        VALUES (datetime('now'), 'system', 'us', :sym, :country, :sector, 100.0, 1000000000)
    """), {"sym": symbol, "country": country, "sector": sector})


def test_etf_country_lookthrough(db_engine, monkeypatch):
    """VXUS country weights should be decomposed into constituent countries."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    invalidate_xray_cache()

    with db_engine.connect() as conn:
        # Seed: 50% VOO (US stock ETF) + 50% VXUS (international)
        _seed_portfolio(conn, "user1", [
            {"symbol": "VOO", "mkt_value": 5000},
            {"symbol": "VXUS", "mkt_value": 5000},
        ])
        _seed_etf_reference(conn, "VOO", country="United States", sector="Blend")
        _seed_etf_reference(conn, "VXUS", country="International", sector="International")

        # VOO country weights: 100% US
        _seed_etf_analysis(conn, "VOO", [
            {"country": "United States", "weight_pct": 100.0},
        ])
        # VXUS country weights: Japan 15%, UK 10%, China 8%, rest
        _seed_etf_analysis(conn, "VXUS", [
            {"country": "Japan", "weight_pct": 15.0},
            {"country": "United Kingdom", "weight_pct": 10.0},
            {"country": "China", "weight_pct": 8.0},
            {"country": "France", "weight_pct": 6.0},
            {"country": "Germany", "weight_pct": 5.0},
            {"country": "Canada", "weight_pct": 5.0},
            {"country": "Switzerland", "weight_pct": 4.0},
            {"country": "Australia", "weight_pct": 3.0},
            {"country": "India", "weight_pct": 3.0},
            {"country": "Other", "weight_pct": 41.0},
        ])
        conn.commit()

    result = compute_portfolio_xray("user1", region="us")
    assert result["ok"] is True
    xray = result["xray"]
    geo = {g["country"]: g["weight_pct"] for g in xray["geography_weights"]}

    # VOO contributes 50% US. VXUS contributes 50% * 15% = 7.5% Japan, etc.
    assert geo.get("United States", 0) >= 45  # VOO 50% US
    assert geo.get("Japan", 0) >= 5  # VXUS 50% * 15% = 7.5%
    assert geo.get("United Kingdom", 0) >= 3  # VXUS 50% * 10% = 5%
    assert geo.get("China", 0) >= 2  # VXUS 50% * 8% = 4%
    # Should NOT have "International" as a bucket
    assert "International" not in geo


def test_etf_without_country_data_falls_back(db_engine, monkeypatch):
    """ETF without etf_analysis data should use position-level country."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    # Prevent on-demand FMP fetch
    monkeypatch.setattr("app.engines.portfolio_xray._MAX_ETF_COUNTRY_FETCH", 0)
    invalidate_xray_cache()

    with db_engine.connect() as conn:
        _seed_portfolio(conn, "user2", [
            {"symbol": "AAPL", "mkt_value": 5000},
            {"symbol": "XYZ_ETF", "mkt_value": 5000},
        ])
        _seed_screen_results(conn, "AAPL", country="United States")
        _seed_etf_reference(conn, "XYZ_ETF", country="International")
        # No etf_analysis entry for XYZ_ETF
        conn.commit()

    result = compute_portfolio_xray("user2", region="us")
    assert result["ok"] is True
    geo = {g["country"]: g["weight_pct"] for g in result["xray"]["geography_weights"]}

    # AAPL = US, XYZ_ETF = "International" (fallback to etf_reference.country)
    assert geo.get("United States", 0) >= 40
    assert geo.get("International", 0) >= 40


def test_mixed_stocks_and_etfs(db_engine, monkeypatch):
    """Portfolio with stocks (use position country) and ETFs (decompose)."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_xray._MAX_ETF_COUNTRY_FETCH", 0)
    invalidate_xray_cache()

    with db_engine.connect() as conn:
        _seed_portfolio(conn, "user3", [
            {"symbol": "NVDA", "mkt_value": 3000},
            {"symbol": "MU", "mkt_value": 2000},
            {"symbol": "VXUS", "mkt_value": 5000},
        ])
        _seed_screen_results(conn, "NVDA", country="United States")
        _seed_screen_results(conn, "MU", country="United States")
        _seed_etf_reference(conn, "VXUS", country="International")
        _seed_etf_analysis(conn, "VXUS", [
            {"country": "Japan", "weight_pct": 20.0},
            {"country": "United Kingdom", "weight_pct": 15.0},
            {"country": "Other", "weight_pct": 65.0},
        ])
        conn.commit()

    result = compute_portfolio_xray("user3", region="us")
    assert result["ok"] is True
    geo = {g["country"]: g["weight_pct"] for g in result["xray"]["geography_weights"]}

    # NVDA 30% + MU 20% = 50% US (stocks). VXUS 50% decomposes.
    assert geo.get("United States", 0) >= 45
    assert geo.get("Japan", 0) >= 5  # VXUS 50% * 20% = 10%
    assert geo.get("United Kingdom", 0) >= 3  # VXUS 50% * 15% = 7.5%
