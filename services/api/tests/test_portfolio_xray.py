"""Tests for portfolio X-Ray engine."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.portfolio_xray import compute_portfolio_xray, invalidate_xray_cache
from app.engines.symbol_enrichment import invalidate_enrichment_cache


@pytest.fixture
def db_engine(tmp_path):
    # Clear the process-level xray cache so tests don't see stale results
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


def _seed_positions(conn, positions: list[dict], user_id: str = "u1") -> None:
    for p in positions:
        conn.execute(text("""
            INSERT INTO portfolio_positions (symbol, qty, mkt_value, mkt_price, avg_cost, account_id, user_id)
            VALUES (:sym, :qty, :mv, :price, :cost, 'primary', :uid)
        """), {
            "sym": p["symbol"],
            "qty": p.get("qty", 10),
            "mv": p.get("mkt_value", 1000),
            "price": p.get("mkt_price", 100),
            "cost": p.get("avg_cost", 80),
            "uid": user_id,
        })


def _seed_screen_results(conn, rows: list[dict]) -> None:
    for r in rows:
        conn.execute(text("""
            INSERT INTO screen_results (
                symbol, region, sector, market_cap, div_yield,
                pe_fwd, ps_fwd, ev_ebitda, roe, ebitda_margin,
                rev_cagr_3y, mom_12m, vol_1y, drawdown_1y,
                score_value, score_growth, score_quality, score_momentum, score_risk,
                run_ts, rank, score_total, country, industry
            ) VALUES (
                :symbol, :region, :sector, :market_cap, :div_yield,
                :pe_fwd, :ps_fwd, :ev_ebitda, :roe, :ebitda_margin,
                :rev_cagr_3y, :mom_12m, :vol_1y, :drawdown_1y,
                :score_value, :score_growth, :score_quality, :score_momentum, :score_risk,
                CURRENT_TIMESTAMP, 1, 50, :country, :industry
            )
        """), {
            "symbol": r["symbol"],
            "region": r.get("region", "us"),
            "sector": r.get("sector", "Technology"),
            "market_cap": r.get("market_cap", 100_000_000_000),
            "div_yield": r.get("div_yield", 0.5),
            "pe_fwd": r.get("pe_fwd", 25),
            "ps_fwd": r.get("ps_fwd", 5),
            "ev_ebitda": r.get("ev_ebitda", 15),
            "roe": r.get("roe", 20),
            "ebitda_margin": r.get("ebitda_margin", 25),
            "rev_cagr_3y": r.get("rev_cagr_3y", 10),
            "mom_12m": r.get("mom_12m", 15),
            "vol_1y": r.get("vol_1y", 20),
            "drawdown_1y": r.get("drawdown_1y", -10),
            "score_value": r.get("score_value", 50),
            "score_growth": r.get("score_growth", 60),
            "score_quality": r.get("score_quality", 70),
            "score_momentum": r.get("score_momentum", 55),
            "score_risk": r.get("score_risk", 40),
            "country": r.get("country", "United States"),
            "industry": r.get("industry"),
        })


# ---------------------------------------------------------------------------
# Basic tests
# ---------------------------------------------------------------------------

def test_xray_empty_portfolio(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    result = compute_portfolio_xray("u1")
    assert result["ok"] is True
    assert result["xray"] is None
    assert result["reason"] == "no_positions"


def test_xray_no_user_id(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    result = compute_portfolio_xray("")
    assert result["ok"] is True
    assert result["xray"] is None


def test_xray_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_xray.PORTFOLIO_XRAY_ENABLED", False)
    result = compute_portfolio_xray("u1")
    assert result["ok"] is True
    assert result.get("reason") == "feature_disabled"


# ---------------------------------------------------------------------------
# Concentration tests
# ---------------------------------------------------------------------------

def test_xray_concentration_single_stock(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "UBER", "mkt_value": 10000},
            {"symbol": "AAPL", "mkt_value": 3000},
            {"symbol": "GOOG", "mkt_value": 2000},
        ])
        _seed_screen_results(conn, [
            {"symbol": "UBER", "sector": "Technology"},
            {"symbol": "AAPL", "sector": "Technology"},
            {"symbol": "GOOG", "sector": "Communication Services"},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    assert result["ok"] is True
    xray = result["xray"]

    # UBER is 10000/15000 = 66.7%
    assert xray["concentration"]["max_single"]["symbol"] == "UBER"
    assert xray["concentration"]["max_single"]["weight"] == pytest.approx(66.7, abs=0.1)
    assert xray["concentration"]["position_count"] == 3

    # Top 3 = 100%
    assert xray["concentration"]["top_5_weight"] == pytest.approx(100.0, abs=0.1)


def test_xray_hhi_high_concentration(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # Equal weights across many names = low HHI
        _seed_positions(conn, [
            {"symbol": f"SYM{i}", "mkt_value": 1000}
            for i in range(11)
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    assert result["ok"] is True
    # 11 equal positions: HHI = 11 * (1/11)^2 * 10000 ≈ 909, below the
    # 1000 "Moderate" floor (1000/2000/3000 ladder) → "Low".
    assert result["xray"]["concentration"]["hhi"] == 909
    assert result["xray"]["concentration"]["hhi_label"] == "Low"


# ---------------------------------------------------------------------------
# Sector tests
# ---------------------------------------------------------------------------

def test_xray_sector_breakdown(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 7000},
            {"symbol": "JPM", "mkt_value": 2000},
            {"symbol": "XOM", "mkt_value": 1000},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology"},
            {"symbol": "JPM", "sector": "Financial Services"},
            {"symbol": "XOM", "sector": "Energy"},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    xray = result["xray"]

    sectors = {s["sector"]: s["weight"] for s in xray["sector_weights"]}
    assert sectors["Technology"] == pytest.approx(70.0, abs=0.1)
    assert sectors["Financial Services"] == pytest.approx(20.0, abs=0.1)
    assert sectors["Energy"] == pytest.approx(10.0, abs=0.1)

    # Missing sectors
    assert "Healthcare" in xray["missing_sectors"]
    assert "Utilities" in xray["missing_sectors"]
    # Present sectors should NOT be missing
    assert "Technology" not in xray["missing_sectors"]
    assert "Energy" not in xray["missing_sectors"]


# ---------------------------------------------------------------------------
# Market cap distribution
# ---------------------------------------------------------------------------

def test_xray_market_cap_distribution(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 5000},
            {"symbol": "MID1", "mkt_value": 5000},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "market_cap": 3_000_000_000_000},  # mega
            {"symbol": "MID1", "market_cap": 5_000_000_000},      # mid
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    cap = result["xray"]["market_cap_distribution"]
    assert cap["mega"] == pytest.approx(50.0, abs=0.1)
    assert cap["mid"] == pytest.approx(50.0, abs=0.1)


# ---------------------------------------------------------------------------
# Valuation & quality
# ---------------------------------------------------------------------------

def test_xray_valuation_weighted(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "HIGH", "mkt_value": 7000},
            {"symbol": "LOW", "mkt_value": 3000},
        ])
        _seed_screen_results(conn, [
            {"symbol": "HIGH", "pe_fwd": 50, "roe": 30},
            {"symbol": "LOW", "pe_fwd": 10, "roe": 10},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    v = result["xray"]["valuation"]
    # Weighted PE: 50*0.7 + 10*0.3 = 38
    assert v["pe"] == pytest.approx(38.0, abs=0.1)

    q = result["xray"]["quality"]
    # ROE stored as percentage points (30 = 30%).
    # Weighted ROE: 30*0.7 + 10*0.3 = 24.0
    assert q["roe"] == pytest.approx(24.0, abs=0.1)


# ---------------------------------------------------------------------------
# Risk flags
# ---------------------------------------------------------------------------

def test_xray_risk_flags_concentrated_portfolio(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "INTC", "mkt_value": 35000},  # 70%
            {"symbol": "AAPL", "mkt_value": 10000},  # 20%
            {"symbol": "GOOG", "mkt_value": 5000},   # 10%
        ])
        _seed_screen_results(conn, [
            {"symbol": "INTC", "sector": "Technology", "pe_fwd": 60, "div_yield": 0},
            {"symbol": "AAPL", "sector": "Technology", "pe_fwd": 30, "div_yield": 0.002},
            {"symbol": "GOOG", "sector": "Technology", "pe_fwd": 25, "div_yield": 0},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    flags = result["xray"]["risk_flags"]
    messages = [f["message"] for f in flags]
    levels = {f["message"]: f["level"] for f in flags}

    # Should flag INTC >20% as red
    intc_flag = [m for m in messages if "INTC" in m and "extreme" in m.lower()]
    assert len(intc_flag) == 1
    assert levels[intc_flag[0]] == "red"

    # Should flag AAPL >15% as yellow
    aapl_flag = [m for m in messages if "AAPL" in m and "large" in m.lower()]
    assert len(aapl_flag) == 1

    # Should flag Technology >40% as red
    tech_flag = [m for m in messages if "Technology" in m and "severe" in m.lower()]
    assert len(tech_flag) == 1
    assert levels[tech_flag[0]] == "red"

    # Should flag missing sectors
    missing_flag = [m for m in messages if "No exposure" in m]
    assert len(missing_flag) == 1

    # Should flag low dividend yield
    div_flag = [m for m in messages if "yield" in m.lower() and "minimal" in m.lower()]
    assert len(div_flag) == 1


def test_xray_risk_flags_well_diversified(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # 10 equal positions across sectors — well diversified
        sectors = ["Technology", "Healthcare", "Financial Services", "Consumer Cyclical",
                    "Industrials", "Energy", "Utilities", "Real Estate", "Basic Materials",
                    "Communication Services"]
        for i, sec in enumerate(sectors):
            _seed_positions(conn, [
                {"symbol": f"S{i}", "mkt_value": 1000}
            ])
            _seed_screen_results(conn, [
                {"symbol": f"S{i}", "sector": sec, "pe_fwd": 20, "div_yield": 1.5, "roe": 20}
            ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    flags = result["xray"]["risk_flags"]

    # No red flags for well-diversified portfolio
    red_flags = [f for f in flags if f["level"] == "red"]
    assert len(red_flags) == 0

    # Should have green flags for quality/income
    green_flags = [f for f in flags if f["level"] == "green"]
    assert len(green_flags) >= 1


# ---------------------------------------------------------------------------
# Coverage / graceful degradation
# ---------------------------------------------------------------------------

def test_xray_missing_screen_results(db_engine, monkeypatch):
    """Positions without screen_results should still show with 'Unknown' sector."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 5000},
            {"symbol": "MYSTERY", "mkt_value": 5000},
        ])
        # Only seed screen data for AAPL
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology"},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    xray = result["xray"]

    # Coverage should be 50%
    assert xray["coverage_pct"] == pytest.approx(50.0, abs=0.1)

    # Should still have 2 positions
    assert xray["concentration"]["position_count"] == 2

    # Unknown sector should appear
    sectors = {s["sector"]: s["weight"] for s in xray["sector_weights"]}
    assert "Unknown" in sectors


# ---------------------------------------------------------------------------
# Price fallback for CSV uploads (mkt_value = 0)
# ---------------------------------------------------------------------------

def test_xray_zero_mkt_value_uses_price_fallback(db_engine, monkeypatch):
    """CSV uploads store mkt_value=0; xray should compute from qty * mkt_price."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # Simulate CSV upload: mkt_value=0 but qty and mkt_price are set
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 0, "qty": 50, "mkt_price": 200},
            {"symbol": "GOOG", "mkt_value": 0, "qty": 10, "mkt_price": 150},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology"},
            {"symbol": "GOOG", "sector": "Communication Services"},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    assert result["ok"] is True
    xray = result["xray"]
    assert xray is not None, f"Expected xray data but got reason={result.get('reason')}"

    # AAPL = 50*200=10000, GOOG = 10*150=1500, total=11500
    # AAPL weight = 10000/11500 = 86.96%
    assert xray["concentration"]["max_single"]["symbol"] == "AAPL"
    assert xray["concentration"]["max_single"]["weight"] == pytest.approx(87.0, abs=0.1)
    assert xray["concentration"]["position_count"] == 2


def test_xray_csv_upload_zero_price_uses_screen_results(db_engine, monkeypatch):
    """CSV uploads with mkt_value=0 AND mkt_price=0 should fall back to screen_results.price."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        # Simulate CSV upload: both mkt_value=0 and mkt_price=0
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 0, "qty": 50, "mkt_price": 0},
            {"symbol": "GOOG", "mkt_value": 0, "qty": 20, "mkt_price": 0},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology"},
            {"symbol": "GOOG", "sector": "Communication Services"},
        ])
        # Set screen_results.price as the fallback
        conn.execute(text("UPDATE screen_results SET price = 200 WHERE symbol = 'AAPL'"))
        conn.execute(text("UPDATE screen_results SET price = 150 WHERE symbol = 'GOOG'"))
        conn.commit()

    result = compute_portfolio_xray("u1")
    assert result["ok"] is True
    xray = result["xray"]
    assert xray is not None, f"Expected xray data but got reason={result.get('reason')}"

    # AAPL = 50*200=10000, GOOG = 20*150=3000, total=13000
    # AAPL weight = 10000/13000 = 76.9%
    assert xray["concentration"]["max_single"]["symbol"] == "AAPL"
    assert xray["concentration"]["max_single"]["weight"] == pytest.approx(76.9, abs=0.2)
    assert xray["concentration"]["position_count"] == 2


# ---------------------------------------------------------------------------
# Geography exposure
# ---------------------------------------------------------------------------

def test_xray_geography_weights(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 6000},
            {"symbol": "TSM", "mkt_value": 3000},
            {"symbol": "SAP", "mkt_value": 1000},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology", "country": "United States"},
            {"symbol": "TSM", "sector": "Technology", "country": "Taiwan"},
            {"symbol": "SAP", "sector": "Technology", "country": "Germany"},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    xray = result["xray"]
    geo = {g["country"]: g["weight_pct"] for g in xray["geography_weights"]}
    assert geo["United States"] == pytest.approx(60.0, abs=0.1)
    assert geo["Taiwan"] == pytest.approx(30.0, abs=0.1)
    assert geo["Germany"] == pytest.approx(10.0, abs=0.1)


def test_xray_geography_unknown_country(db_engine, monkeypatch):
    """Stocks without country data should appear as 'Unknown'."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 5000},
            {"symbol": "MYSTERY", "mkt_value": 5000},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology", "country": "United States"},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    geo = {g["country"]: g["weight_pct"] for g in result["xray"]["geography_weights"]}
    assert "Unknown" in geo
    assert geo["Unknown"] == pytest.approx(50.0, abs=0.1)


def test_xray_us_concentration_flag(db_engine, monkeypatch):
    """All-US portfolio should trigger geography concentration flag."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 5000},
            {"symbol": "MSFT", "mkt_value": 5000},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology", "country": "United States"},
            {"symbol": "MSFT", "sector": "Technology", "country": "United States"},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    flags = result["xray"]["risk_flags"]
    geo_flags = [f for f in flags if f.get("category") == "geography"]
    assert len(geo_flags) == 1
    assert "100%" in geo_flags[0]["message"]
    assert geo_flags[0]["level"] == "yellow"


# ---------------------------------------------------------------------------
# Theme exposure
# ---------------------------------------------------------------------------

def test_xray_theme_exposure_semiconductor(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "NVDA", "mkt_value": 5000},
            {"symbol": "JPM", "mkt_value": 5000},
        ])
        _seed_screen_results(conn, [
            {"symbol": "NVDA", "sector": "Technology", "industry": "Semiconductors"},
            {"symbol": "JPM", "sector": "Financial Services", "industry": "Banks—Diversified"},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    themes = {t["theme"]: t for t in result["xray"]["theme_weights"]}
    assert "AI & Semiconductors" in themes
    assert themes["AI & Semiconductors"]["weight_pct"] == pytest.approx(50.0, abs=0.1)
    assert "NVDA" in themes["AI & Semiconductors"]["top_holdings"]


def test_xray_theme_exposure_dividend(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "KO", "mkt_value": 5000},
            {"symbol": "NVDA", "mkt_value": 5000},
        ])
        _seed_screen_results(conn, [
            {"symbol": "KO", "sector": "Consumer Defensive", "div_yield": 3.2},
            {"symbol": "NVDA", "sector": "Technology", "div_yield": 0.03},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    themes = {t["theme"]: t for t in result["xray"]["theme_weights"]}
    assert "Dividend & Income" in themes
    assert "KO" in themes["Dividend & Income"]["top_holdings"]
    # NVDA should NOT be in Dividend theme
    assert "NVDA" not in themes.get("Dividend & Income", {}).get("top_holdings", [])


def test_xray_theme_multi_theme_stock(db_engine, monkeypatch):
    """A stock can match multiple themes (e.g., AI symbol + high growth score)."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "NVDA", "mkt_value": 10000},
        ])
        _seed_screen_results(conn, [
            {"symbol": "NVDA", "sector": "Technology", "industry": "Semiconductors",
             "score_growth": 85, "div_yield": 0.03},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    theme_names = [t["theme"] for t in result["xray"]["theme_weights"]]
    assert "AI & Semiconductors" in theme_names
    assert "Growth style" in theme_names


# ── Asset class breakdown tests ──


def test_xray_asset_class_all_equities(db_engine, monkeypatch):
    """Individual stocks should all classify as Equities."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 5000},
            {"symbol": "MSFT", "mkt_value": 5000},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology"},
            {"symbol": "MSFT", "sector": "Technology"},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    acw = result["xray"]["asset_class_weights"]
    assert len(acw) == 1
    assert acw[0]["asset_class"] == "Equities"
    assert acw[0]["weight_pct"] == 100.0


def test_xray_asset_class_bond_etf(db_engine, monkeypatch):
    """BND should classify as Fixed Income."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 7000},
            {"symbol": "BND", "mkt_value": 3000},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology"},
            {"symbol": "BND", "sector": ""},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    acw = {a["asset_class"]: a["weight_pct"] for a in result["xray"]["asset_class_weights"]}
    assert acw["Equities"] == 70.0
    assert acw["Fixed Income"] == 30.0


def test_xray_asset_class_mixed(db_engine, monkeypatch):
    """Mix of equities, bonds, cash, and alternatives."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 5000},
            {"symbol": "BND", "mkt_value": 3000},
            {"symbol": "SGOV", "mkt_value": 1000},
            {"symbol": "GLD", "mkt_value": 1000},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology"},
            {"symbol": "BND", "sector": ""},
            {"symbol": "SGOV", "sector": ""},
            {"symbol": "GLD", "sector": ""},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    acw = {a["asset_class"]: a["weight_pct"] for a in result["xray"]["asset_class_weights"]}
    assert acw["Equities"] == 50.0
    assert acw["Fixed Income"] == 30.0
    assert acw["Cash"] == 10.0
    assert acw["Alternatives"] == 10.0


# ── ETF reference integration tests ──


def test_xray_etf_sector_from_reference(db_engine, monkeypatch):
    """ETF not in screen_results gets decomposed into constituent sectors via look-through."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # VTI is in etf_reference (seeded by migration) but NOT in screen_results
        _seed_positions(conn, [
            {"symbol": "VTI", "mkt_value": 10000},
        ])
        _seed_etf_constituents(conn, "VTI", [
            ("AAPL", 7.0), ("MSFT", 6.5), ("GOOGL", 4.0), ("AMZN", 3.5),
            ("META", 2.5), ("NVDA", 3.0), ("JPM", 2.0), ("JNJ", 1.8),
            ("UNH", 1.5), ("V", 1.5),
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    assert result["ok"] is True
    xray = result["xray"]
    # With look-through, VTI is decomposed into constituent sectors
    sector_names = [s["sector"] for s in xray["sector_weights"]]
    assert "Technology" in sector_names, f"Expected constituent sectors, got {sector_names}"
    # "Broad Market" should NOT appear — ETFs are decomposed
    assert "Broad Market" not in sector_names, f"Broad Market should be decomposed, got {sector_names}"


def test_xray_etf_bond_sector_and_asset_class(db_engine, monkeypatch):
    """BND (bond ETF) gets proper sector and asset class from etf_reference."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "BND", "mkt_value": 10000},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    assert result["ok"] is True
    xray = result["xray"]
    # Sector should be "Fixed Income" from etf_reference
    sector_names = [s["sector"] for s in xray["sector_weights"]]
    assert "Fixed Income" in sector_names, f"Expected 'Fixed Income', got {sector_names}"
    # Asset class should be Fixed Income (from etf_asset_class column)
    acw = {a["asset_class"]: a["weight_pct"] for a in xray["asset_class_weights"]}
    assert acw.get("Fixed Income") == 100.0


def test_xray_mixed_stocks_and_etfs(db_engine, monkeypatch):
    """AAPL (from screen_results) + VTI + BND (from etf_reference) all get proper metadata."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 5000},
            {"symbol": "VTI", "mkt_value": 3000},
            {"symbol": "BND", "mkt_value": 2000},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology", "country": "United States"},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    assert result["ok"] is True
    xray = result["xray"]
    # VTI gets decomposed via look-through (constituents seeded by migration)
    sector_names = [s["sector"] for s in xray["sector_weights"]]
    assert "Technology" in sector_names
    assert "Fixed Income" in sector_names
    # "Broad Market" should NOT appear — VTI is decomposed into constituent sectors
    assert "Broad Market" not in sector_names
    assert "Unknown" not in sector_names
    # Asset class breakdown
    acw = {a["asset_class"]: a["weight_pct"] for a in xray["asset_class_weights"]}
    assert acw["Equities"] == 80.0   # AAPL 50% + VTI 30%
    assert acw["Fixed Income"] == 20.0  # BND


def test_xray_etf_country_from_reference(db_engine, monkeypatch):
    """ETFs get country from etf_reference when not in screen_results."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "VTI", "mkt_value": 10000},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    xray = result["xray"]
    geo = {g["country"]: g["weight_pct"] for g in xray["geography_weights"]}
    assert geo.get("United States") == 100.0, f"Expected US from etf_reference, got {geo}"


# ---------------------------------------------------------------------------
# ETF sector look-through tests
# ---------------------------------------------------------------------------

def _seed_etf_constituents(conn, etf_symbol: str, constituents: list[tuple[str, float]]) -> None:
    """Seed ETF constituent data for testing."""
    for sym, wt in constituents:
        conn.execute(text(
            "INSERT OR IGNORE INTO etf_constituents (etf_symbol, constituent_symbol, weight_pct) "
            "VALUES (:etf, :sym, :wt)"
        ), {"etf": etf_symbol, "sym": sym, "wt": wt})


def test_xray_etf_sector_look_through(db_engine, monkeypatch):
    """VOO should be decomposed into constituent sectors, not 'Broad Market'."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # Portfolio: 50% AAPL (direct), 50% VOO (ETF)
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 5000},
            {"symbol": "VOO", "mkt_value": 5000},
        ])
        # Seed VOO constituents
        _seed_etf_constituents(conn, "VOO", [
            ("AAPL", 7.0), ("MSFT", 6.5), ("NVDA", 6.0), ("AMZN", 3.8),
            ("META", 2.5), ("GOOGL", 2.1), ("BRK.B", 1.7), ("LLY", 1.5),
        ])
        # Constituent sectors in screen_results
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology"},
            {"symbol": "MSFT", "sector": "Technology"},
            {"symbol": "NVDA", "sector": "Technology"},
            {"symbol": "AMZN", "sector": "Consumer Cyclical"},
            {"symbol": "META", "sector": "Communication Services"},
            {"symbol": "GOOGL", "sector": "Communication Services"},
            {"symbol": "BRK.B", "sector": "Financial Services"},
            {"symbol": "LLY", "sector": "Healthcare"},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    assert result["ok"]
    xray = result["xray"]

    # Verify look-through metadata
    assert xray["sector_look_through"]["enabled"] is True
    assert "VOO" in xray["sector_look_through"]["etfs_decomposed"]

    # Sector weights should NOT contain "Broad Market" (VOO was decomposed)
    sw = {s["sector"]: s["weight"] for s in xray["sector_weights"]}
    assert "Broad Market" not in sw, f"Expected VOO decomposed, but got Broad Market: {sw}"

    # Technology should be > 50% (AAPL direct 50% + VOO's tech constituents)
    assert sw.get("Technology", 0) > 50, f"Expected Technology > 50%, got {sw}"


def test_xray_etf_look_through_bond_etf_not_decomposed(db_engine, monkeypatch):
    """Bond ETFs (BND) should NOT be decomposed — they keep their assigned sector."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 5000},
            {"symbol": "BND", "mkt_value": 5000},
        ])
        _seed_etf_constituents(conn, "BND", [("_BOND_FUND", 0.0)])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology"},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    assert result["ok"]
    xray = result["xray"]

    # BND should NOT be in decomposed list
    assert "BND" not in xray["sector_look_through"].get("etfs_decomposed", [])


def test_xray_etf_look_through_no_constituent_data(db_engine, monkeypatch):
    """ETF with no constituent data should fall back to etf_reference sector."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # Insert a fake ETF in etf_reference with no constituent data
        conn.execute(text(
            "INSERT INTO etf_reference (symbol, name, sector, asset_class, country) "
            "VALUES ('FAKE', 'Fake ETF', 'Technology', 'equity', 'United States')"
        ))
        _seed_positions(conn, [
            {"symbol": "FAKE", "mkt_value": 10000},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    assert result["ok"]
    xray = result["xray"]
    sw = {s["sector"]: s["weight"] for s in xray["sector_weights"]}
    # Should fall back to etf_reference sector = "Technology"
    assert sw.get("Technology", 0) == 100.0


def test_xray_etf_look_through_mixed_portfolio(db_engine, monkeypatch):
    """Mixed portfolio: direct stocks + equity ETF + bond ETF. Weights should sum to ~100%."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 4000},
            {"symbol": "VOO", "mkt_value": 4000},
            {"symbol": "BND", "mkt_value": 2000},
        ])
        _seed_etf_constituents(conn, "VOO", [
            ("AAPL", 7.0), ("MSFT", 6.5), ("NVDA", 6.0), ("AMZN", 3.8),
        ])
        _seed_etf_constituents(conn, "BND", [("_BOND_FUND", 0.0)])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology"},
            {"symbol": "MSFT", "sector": "Technology"},
            {"symbol": "NVDA", "sector": "Technology"},
            {"symbol": "AMZN", "sector": "Consumer Cyclical"},
        ])
        conn.commit()

    result = compute_portfolio_xray("u1")
    assert result["ok"]
    xray = result["xray"]
    total = sum(s["weight"] for s in xray["sector_weights"])
    assert 99.5 <= total <= 100.5, f"Sector weights should sum to ~100%, got {total}"
