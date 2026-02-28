from __future__ import annotations

import json
import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.forward_model import (
    _extract_historical,
    _compute_wacc,
    _project_scenario,
    _sensitivity_table,
    run_forward_model,
    fetch_forward_model,
    build_forward_model,
    WACC_TERMINAL_GROWTH_BASE,
)


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # Tables not created by migrations — create manually for tests
    with eng.begin() as conn:
        # company_facts is created by docloader, not migrations
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS company_facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                concept TEXT NOT NULL,
                unit TEXT,
                value REAL,
                period_end TEXT,
                fy INTEGER,
                fp TEXT,
                form TEXT
            )
        """))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_cf_sym_concept "
            "ON company_facts(symbol, concept, fp, period_end)"
        ))
        # screen_results is created by screener, not migrations
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                region TEXT DEFAULT 'us',
                rank INTEGER,
                score_total REAL,
                sector TEXT,
                market_cap REAL,
                price REAL,
                run_ts TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_universe (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                vol_1y REAL
            )
        """))
    return eng


def _seed_company_facts(conn, symbol: str, years: int = 5, revenue_base: float = 1e9):
    """Seed N years of annual FY company_facts for a symbol."""
    for i in range(years):
        yr = 2019 + i
        period_end = f"{yr}-12-31"
        rev = revenue_base * (1.05 ** i)
        # Revenue
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, 'Revenues', 'USD', :val, :pe, :fy, 'FY', '10-K')
        """), {"sym": symbol, "val": rev, "pe": period_end, "fy": yr})
        # Operating income (~20% margin)
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, 'OperatingIncomeLoss', 'USD', :val, :pe, :fy, 'FY', '10-K')
        """), {"sym": symbol, "val": rev * 0.20, "pe": period_end, "fy": yr})
        # D&A (~3% of revenue)
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, 'DepreciationDepletionAndAmortization', 'USD', :val, :pe, :fy, 'FY', '10-K')
        """), {"sym": symbol, "val": rev * 0.03, "pe": period_end, "fy": yr})
        # Capex (~4% of revenue)
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, 'PaymentsToAcquirePropertyPlantAndEquipment', 'USD', :val, :pe, :fy, 'FY', '10-K')
        """), {"sym": symbol, "val": rev * 0.04, "pe": period_end, "fy": yr})
        # Shares outstanding
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, 'CommonStockSharesOutstanding', 'shares', :val, :pe, :fy, 'FY', '10-K')
        """), {"sym": symbol, "val": 1e7, "pe": period_end, "fy": yr})
    conn.commit()


# ---------------------------------------------------------------------------
# Test 1: insufficient data (< 3 years)
# ---------------------------------------------------------------------------

def test_extract_historical_insufficient(db_engine):
    with db_engine.connect() as conn:
        # Only 2 years of revenue data
        for i in range(2):
            yr = 2022 + i
            conn.execute(text("""
                INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
                VALUES ('FEW', 'Revenues', 'USD', :val, :pe, :fy, 'FY', '10-K')
            """), {"val": 1e9, "pe": f"{yr}-12-31", "fy": yr})
        conn.commit()

        result = _extract_historical("FEW", conn)
    assert result is None


# ---------------------------------------------------------------------------
# Test 2: five years → correct CAGR
# ---------------------------------------------------------------------------

def test_extract_historical_five_years(db_engine):
    with db_engine.connect() as conn:
        _seed_company_facts(conn, "AAPL", years=5, revenue_base=1e9)
        result = _extract_historical("AAPL", conn)

    assert result is not None
    assert result["years_available"] == 5
    assert result["data_quality"] == "full"
    # 5% annual growth seeded → CAGR should be ~0.05
    cagr = result["rev_cagr_5y"]
    assert cagr is not None
    assert abs(cagr - 0.05) < 0.005
    assert result["latest_revenue"] > 0
    assert result["ebitda_margin_avg"] > 0


# ---------------------------------------------------------------------------
# Test 3: WACC large cap → size premium = 0
# ---------------------------------------------------------------------------

def test_compute_wacc_large_cap(db_engine):
    with db_engine.connect() as conn:
        result = _compute_wacc("BIGCO", conn, market_cap=50e9)
    assert result["size_premium"] == 0.0
    assert 0.07 <= result["wacc"] <= 0.18


# ---------------------------------------------------------------------------
# Test 4: WACC small cap → size premium = 0.015
# ---------------------------------------------------------------------------

def test_compute_wacc_small_cap(db_engine):
    with db_engine.connect() as conn:
        result = _compute_wacc("SMCO", conn, market_cap=1e9)
    assert result["size_premium"] == 0.015
    assert 0.07 <= result["wacc"] <= 0.18


# ---------------------------------------------------------------------------
# Test 5: base scenario → IV > 0
# ---------------------------------------------------------------------------

def test_project_scenario_base(db_engine):
    historical = {
        "latest_revenue": 1e9,
        "rev_cagr_5y": 0.10,
        "ebitda_margin_avg": 0.20,
        "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.04,
        "nwc_delta_approx": 0.02,
        "rev_std_dev": 0.03,
        "shares_outstanding": 1e7,
    }
    result = _project_scenario(historical, "base", None, wacc=0.09)
    assert result["intrinsic_value"] > 0
    assert result["implied_price"] is not None
    assert result["implied_price"] > 0
    assert result["year5_revenue"] > historical["latest_revenue"]


# ---------------------------------------------------------------------------
# Test 6: bull > base > bear
# ---------------------------------------------------------------------------

def test_project_scenario_bull_gt_base_gt_bear(db_engine):
    historical = {
        "latest_revenue": 1e9,
        "rev_cagr_5y": 0.10,
        "ebitda_margin_avg": 0.20,
        "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.04,
        "nwc_delta_approx": 0.02,
        "rev_std_dev": 0.03,
        "shares_outstanding": 1e7,
    }
    wacc = 0.09
    base = _project_scenario(historical, "base", None, wacc)
    bull = _project_scenario(historical, "bull", None, wacc)
    bear = _project_scenario(historical, "bear", None, wacc)

    assert bull["intrinsic_value"] > base["intrinsic_value"] > bear["intrinsic_value"]
    assert bull["implied_price"] > base["implied_price"] > bear["implied_price"]


# ---------------------------------------------------------------------------
# Test 7: sensitivity table → 5x3, all values >= 0 (or None if WACC <= TG)
# ---------------------------------------------------------------------------

def test_sensitivity_table_shape():
    base_scenario = {
        "year5_fcf": 2e8,
        "present_value_fcfs": 5e8,
    }
    table = _sensitivity_table(base_scenario, wacc_base=0.09, tg_base=0.025, shares=1e7)
    assert len(table) == 5
    for row in table:
        assert len(row) == 3
        for val in row:
            if val is not None:
                assert val >= 0


# ---------------------------------------------------------------------------
# Test 8: run_forward_model with no symbols → count=0, no crash
# ---------------------------------------------------------------------------

def test_run_forward_model_no_active_coverage(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)
    result = run_forward_model([])
    assert result["ok"] is True
    assert result["count"] == 0


# ---------------------------------------------------------------------------
# Test 9: fetch_forward_model missing → None
# ---------------------------------------------------------------------------

def test_fetch_forward_model_missing(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)
    result = fetch_forward_model("AAPL")
    assert result is None


# ---------------------------------------------------------------------------
# Test 10: run_forward_model with seeded data → persists a row
# ---------------------------------------------------------------------------

def test_run_forward_model_with_data(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        _seed_company_facts(conn, "MSFT", years=5, revenue_base=5e9)
        conn.execute(text(
            "INSERT INTO screen_results (symbol, region, market_cap, price, run_ts) "
            "VALUES ('MSFT', 'us', 2e12, 350.0, '2026-02-28')"
        ))
        conn.commit()

    result = run_forward_model(["MSFT"])
    assert result["ok"] is True
    assert result["count"] == 1

    model = fetch_forward_model("MSFT")
    assert model is not None
    assert model["symbol"] == "MSFT"
    assert model["wacc"] is not None
    assert 0.07 <= model["wacc"] <= 0.18
    # Deserialized JSON
    iv = model["intrinsic_value_json"]
    assert isinstance(iv, dict)
    assert "base_iv" in iv
    assert "bull_iv" in iv
    assert "bear_iv" in iv
    scenarios = model["scenario_json"]
    assert isinstance(scenarios, dict)
    assert "bull" in scenarios
    assert "base" in scenarios
    assert "bear" in scenarios
    sensitivity = model["sensitivity_json"]
    assert isinstance(sensitivity, list)
    assert len(sensitivity) == 5


# ---------------------------------------------------------------------------
# Test 11: forward model disabled → skipped
# ---------------------------------------------------------------------------

def test_forward_model_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.forward_model.FORWARD_MODEL_ENABLED", False)
    result = run_forward_model(["AAPL"])
    assert result.get("skipped") is True
