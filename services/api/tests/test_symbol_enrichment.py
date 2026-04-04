"""Tests for the centralized symbol enrichment layer."""
from __future__ import annotations

import json
import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test_enrich.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # screen_results + analyst_rankings are created by engines, not migrations
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                sector TEXT, market_cap REAL, div_yield REAL,
                pe_fwd REAL, ps_fwd REAL, ev_ebitda REAL,
                roe REAL, ebitda_margin REAL, rev_cagr_3y REAL,
                mom_12m REAL, vol_1y REAL, drawdown_1y REAL,
                score_value REAL, score_growth REAL, score_quality REAL,
                score_momentum REAL, score_risk REAL,
                score_total REAL, rank INTEGER, run_ts TEXT, user_id TEXT,
                price REAL, country TEXT, industry TEXT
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


def _seed_screen_results(eng, symbol: str, **kwargs):
    defaults = {
        "sector": "Technology", "industry": "Software", "country": "US",
        "pe_fwd": 25.0, "ps_fwd": 8.0, "ev_ebitda": 18.0,
        "market_cap": 3e12, "price": 180.0,
        "roe": 0.35, "ebitda_margin": 0.30, "div_yield": 0.006,
        "rev_cagr_3y": 0.12, "mom_12m": 0.25, "vol_1y": 0.22, "drawdown_1y": -0.10,
        "score_value": 0.3, "score_growth": 0.6, "score_quality": 0.7,
        "score_momentum": 0.5, "score_risk": -0.2,
        "region": "us", "run_ts": "2026-04-01",
    }
    defaults.update(kwargs)
    d = defaults
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO screen_results (
                symbol, region, run_ts, sector, industry, country,
                pe_fwd, ps_fwd, ev_ebitda, market_cap, price,
                roe, ebitda_margin, div_yield,
                rev_cagr_3y, mom_12m, vol_1y, drawdown_1y,
                score_value, score_growth, score_quality,
                score_momentum, score_risk
            ) VALUES (
                :sym, :region, :run_ts, :sector, :industry, :country,
                :pe_fwd, :ps_fwd, :ev_ebitda, :market_cap, :price,
                :roe, :ebitda_margin, :div_yield,
                :rev_cagr_3y, :mom_12m, :vol_1y, :drawdown_1y,
                :score_value, :score_growth, :score_quality,
                :score_momentum, :score_risk
            )
        """), {
            "sym": symbol, "region": d["region"], "run_ts": d["run_ts"],
            "sector": d["sector"], "industry": d["industry"], "country": d["country"],
            "pe_fwd": d["pe_fwd"], "ps_fwd": d["ps_fwd"], "ev_ebitda": d["ev_ebitda"],
            "market_cap": d["market_cap"], "price": d["price"],
            "roe": d["roe"], "ebitda_margin": d["ebitda_margin"], "div_yield": d["div_yield"],
            "rev_cagr_3y": d["rev_cagr_3y"], "mom_12m": d["mom_12m"],
            "vol_1y": d["vol_1y"], "drawdown_1y": d["drawdown_1y"],
            "score_value": d["score_value"], "score_growth": d["score_growth"],
            "score_quality": d["score_quality"], "score_momentum": d["score_momentum"],
            "score_risk": d["score_risk"],
        })
        conn.commit()


def _seed_analyst_rankings(eng, symbol: str, valuation_metrics: dict | None = None,
                           price_snapshot: dict | None = None):
    cj = {}
    if valuation_metrics:
        cj["valuation_metrics"] = valuation_metrics
    ps = price_snapshot or {}
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO analyst_rankings (
                symbol, region, user_id, run_ts, analyst_view, conviction,
                analyst_score, explanation_short, checklist_json, price_snapshot
            ) VALUES (
                :sym, 'us', 'default', '2026-04-01', 'POSITIVE', 75,
                80.0, 'test', :cj, :ps
            )
        """), {
            "sym": symbol,
            "cj": json.dumps(cj),
            "ps": json.dumps(ps),
        })
        conn.commit()


def _seed_etf_reference(eng, symbol: str, **kwargs):
    defaults = {
        "name": f"{symbol} ETF", "asset_class": "Equity", "sector": "Blend",
        "industry": None, "country": "US", "dividend_yield": 1.5,
        "expense_ratio": 0.03, "aum": 500e9, "price": 450.0,
    }
    defaults.update(kwargs)
    d = defaults
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT OR REPLACE INTO etf_reference (
                symbol, name, asset_class, sector, industry, country,
                dividend_yield, expense_ratio, aum, price
            ) VALUES (
                :sym, :name, :ac, :sector, :industry, :country,
                :dy, :er, :aum, :price
            )
        """), {
            "sym": symbol, "name": d["name"], "ac": d["asset_class"],
            "sector": d["sector"], "industry": d["industry"], "country": d["country"],
            "dy": d["dividend_yield"], "er": d["expense_ratio"],
            "aum": d["aum"], "price": d["price"],
        })
        conn.commit()


# ── Tests ────────────────────────────────────────────────────────────────────

def test_screen_results_primary(db_engine, monkeypatch):
    """When screen_results has data, it's the primary source."""
    monkeypatch.setattr("app.engines.symbol_enrichment.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_enrichment._CACHE", {})
    _seed_screen_results(db_engine, "AAPL", pe_fwd=28.5, div_yield=0.005)

    from app.engines.symbol_enrichment import get_enriched_symbols
    result = get_enriched_symbols(["AAPL"], region="us")

    assert "AAPL" in result
    assert result["AAPL"]["pe_fwd"] == 28.5
    assert result["AAPL"]["div_yield"] == 0.005
    assert result["AAPL"]["sector"] == "Technology"
    assert result["AAPL"]["score_growth"] == 0.6


def test_analyst_rankings_fallback(db_engine, monkeypatch):
    """When screen_results is missing, analyst_rankings provides enrichment."""
    monkeypatch.setattr("app.engines.symbol_enrichment.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_enrichment._CACHE", {})
    _seed_analyst_rankings(
        db_engine, "TSLA",
        valuation_metrics={"pe_fwd": 55.0, "ps_fwd": 12.0, "roe": 0.18, "market_cap": 800e9},
        price_snapshot={"price": 250.0, "div_yield": 0.0, "market_cap": 800e9},
    )

    from app.engines.symbol_enrichment import get_enriched_symbols
    result = get_enriched_symbols(["TSLA"], region="us")

    assert "TSLA" in result
    assert result["TSLA"]["pe_fwd"] == 55.0
    assert result["TSLA"]["ps_fwd"] == 12.0
    assert result["TSLA"]["roe"] == 0.18
    assert result["TSLA"]["market_cap"] == 800e9


def test_etf_reference_fallback(db_engine, monkeypatch):
    """ETF-specific fields come from etf_reference."""
    monkeypatch.setattr("app.engines.symbol_enrichment.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_enrichment._CACHE", {})
    _seed_etf_reference(
        db_engine, "VOO",
        asset_class="Equity", dividend_yield=1.3, expense_ratio=0.03,
        aum=400e9, sector="Blend",
    )

    from app.engines.symbol_enrichment import get_enriched_symbols
    result = get_enriched_symbols(["VOO"], region="us")

    assert "VOO" in result
    assert result["VOO"]["asset_class"] == "Equity"
    assert result["VOO"]["expense_ratio"] == 0.03
    # dividend_yield 1.3% → fraction 0.013
    assert abs(result["VOO"]["div_yield"] - 0.013) < 0.001
    # aum → market_cap
    assert result["VOO"]["market_cap"] == 400e9


def test_static_sector_fallback(db_engine, monkeypatch):
    """When no DB data exists, static GICS map provides sector."""
    monkeypatch.setattr("app.engines.symbol_enrichment.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_enrichment._CACHE", {})

    from app.engines.symbol_enrichment import get_enriched_symbols
    result = get_enriched_symbols(["AAPL"], region="us")

    # AAPL should be in GICS map
    assert "AAPL" in result
    sector = result["AAPL"].get("sector")
    assert sector is not None
    assert sector == "Technology"


def test_per_field_priority(db_engine, monkeypatch):
    """screen_results sector wins over analyst, but analyst div_yield fills gap."""
    monkeypatch.setattr("app.engines.symbol_enrichment.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_enrichment._CACHE", {})

    # screen_results has sector but NOT div_yield
    _seed_screen_results(db_engine, "MSFT", div_yield=None, sector="Technology")
    # analyst_rankings has div_yield
    _seed_analyst_rankings(
        db_engine, "MSFT",
        price_snapshot={"div_yield": 0.75},  # 0.75% → fraction 0.0075
    )

    from app.engines.symbol_enrichment import get_enriched_symbols
    result = get_enriched_symbols(["MSFT"], region="us")

    # Sector from screen_results
    assert result["MSFT"]["sector"] == "Technology"
    # div_yield from analyst_rankings (percentage → fraction)
    assert abs(result["MSFT"]["div_yield"] - 0.0075) < 0.001


def test_cache_hit(db_engine, monkeypatch):
    """Second call within TTL returns cached data even if DB is unavailable."""
    monkeypatch.setattr("app.engines.symbol_enrichment.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_enrichment._CACHE", {})
    _seed_screen_results(db_engine, "GOOG", pe_fwd=22.0)

    from app.engines.symbol_enrichment import get_enriched_symbols

    # First call populates cache
    r1 = get_enriched_symbols(["GOOG"], region="us")
    assert r1["GOOG"]["pe_fwd"] == 22.0

    # Break DB
    def broken_engine():
        raise RuntimeError("DB down")
    monkeypatch.setattr("app.engines.symbol_enrichment.get_engine", broken_engine)

    # Second call still works (cached)
    r2 = get_enriched_symbols(["GOOG"], region="us")
    assert r2["GOOG"]["pe_fwd"] == 22.0


def test_never_raises(db_engine, monkeypatch):
    """Unknown symbols return empty dict, no exception."""
    monkeypatch.setattr("app.engines.symbol_enrichment.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_enrichment._CACHE", {})

    from app.engines.symbol_enrichment import get_enriched_symbols
    result = get_enriched_symbols(["ZZZZZ123", "FAKE99"], region="us")

    assert isinstance(result, dict)
    # May have empty dicts or sector from static map
    assert "ZZZZZ123" in result
    assert isinstance(result["ZZZZZ123"], dict)


def test_div_yield_conversion(db_engine, monkeypatch):
    """Analyst div_yield (percentage like 1.35) converts to fraction (0.0135)."""
    monkeypatch.setattr("app.engines.symbol_enrichment.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_enrichment._CACHE", {})
    _seed_analyst_rankings(
        db_engine, "JNJ",
        price_snapshot={"div_yield": 2.95},  # 2.95% annual yield
    )

    from app.engines.symbol_enrichment import get_enriched_symbols
    result = get_enriched_symbols(["JNJ"], region="us")

    assert abs(result["JNJ"]["div_yield"] - 0.0295) < 0.001
