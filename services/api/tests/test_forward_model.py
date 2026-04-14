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
    _beta_from_db,
    _safe_execute,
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
                beta REAL,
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
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS symbol_enrichment (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                beta REAL,
                sector TEXT,
                name TEXT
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


# ---------------------------------------------------------------------------
# Helper: seed UBER-like profitability-inflecting company
# ---------------------------------------------------------------------------

def _seed_uber_like(conn, symbol: str = "UBRX"):
    """Seed 5 years for a company transitioning from heavy losses to profit.

    Revenue: ~15B → ~40B (30% CAGR)
    OI margins: -20%, -15%, -5%, +10%, +15%
    """
    margins = [-0.20, -0.15, -0.05, 0.10, 0.15]
    rev_base = 15e9
    growth = 0.30
    for i in range(5):
        yr = 2019 + i
        pe = f"{yr}-12-31"
        rev = rev_base * ((1 + growth) ** i)
        margin = margins[i]
        oi = rev * margin
        # Revenue
        conn.execute(text(
            "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
            "VALUES (:s, 'Revenues', 'USD', :v, :pe, :fy, 'FY', '10-K')"
        ), {"s": symbol, "v": rev, "pe": pe, "fy": yr})
        # Operating income
        conn.execute(text(
            "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
            "VALUES (:s, 'OperatingIncomeLoss', 'USD', :v, :pe, :fy, 'FY', '10-K')"
        ), {"s": symbol, "v": oi, "pe": pe, "fy": yr})
        # D&A ~2% of revenue
        conn.execute(text(
            "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
            "VALUES (:s, 'DepreciationDepletionAndAmortization', 'USD', :v, :pe, :fy, 'FY', '10-K')"
        ), {"s": symbol, "v": rev * 0.02, "pe": pe, "fy": yr})
        # Capex ~5% of revenue
        conn.execute(text(
            "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
            "VALUES (:s, 'PaymentsToAcquirePropertyPlantAndEquipment', 'USD', :v, :pe, :fy, 'FY', '10-K')"
        ), {"s": symbol, "v": rev * 0.05, "pe": pe, "fy": yr})
        # Shares outstanding ~2B
        conn.execute(text(
            "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
            "VALUES (:s, 'CommonStockSharesOutstanding', 'shares', :v, :pe, :fy, 'FY', '10-K')"
        ), {"s": symbol, "v": 2e9, "pe": pe, "fy": yr})
    # Screen results: $150B mcap, $75 price
    conn.execute(text(
        "INSERT INTO screen_results (symbol, region, market_cap, price, run_ts) "
        "VALUES (:s, 'us', 150e9, 75.0, '2026-04-01')"
    ), {"s": symbol})
    conn.commit()


# ---------------------------------------------------------------------------
# Test 12: Negative implied price is floored at $0.01
# ---------------------------------------------------------------------------

def test_implied_price_floor_at_001():
    """Bear case with thin margin, heavy capex, and massive debt → price floors at $0.01."""
    historical = {
        "latest_revenue": 1e9,
        "rev_cagr_5y": -0.02,
        "ebitda_margin_avg": 0.04,
        "ebitda_margin_latest": 0.04,
        "ebitda_margin_trend": -0.01,
        "capex_pct_rev_avg": 0.08,
        "nwc_delta_approx": 0.05,
        "rev_std_dev": 0.05,
        "shares_outstanding": 1e8,
        "total_debt": 5e9,     # huge debt
        "cash_and_equivalents": 1e8,
    }
    result = _project_scenario(historical, "bear", None, wacc=0.12)
    assert result["implied_price"] is not None
    assert result["implied_price"] >= 0.01, "Negative implied price should be floored at $0.01"


# ---------------------------------------------------------------------------
# Test 13–14: Bear margin floor prevents negative FCF
# ---------------------------------------------------------------------------

def test_bear_margin_floor_prevents_negative_fcf():
    """Bear scenario with thin starting margin should still have positive year-5 FCF."""
    historical = {
        "latest_revenue": 1e9,
        "rev_cagr_5y": 0.05,
        "ebitda_margin_avg": 0.08,  # thin margin
        "ebitda_margin_latest": 0.08,
        "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.06,
        "nwc_delta_approx": 0.04,
        "rev_std_dev": 0.03,
        "shares_outstanding": 1e7,
    }
    bear = _project_scenario(historical, "bear", None, wacc=0.10)
    # After 5 years of -100bps/yr from 0.08 → 0.03, but floor = max(3%, 6%+4%+1%)=11%
    # So margin should be floored, and FCF should be positive
    assert bear["year5_fcf"] > 0, "Bear year-5 FCF should be positive due to margin floor"


def test_bear_margin_floor_formula():
    """Verify floor = max(5%, (capex+nwc)/(1-tax)+2%) for different reinvestment levels."""
    # Case A: low reinvestment — 5% floor binds
    hist_low = {
        "latest_revenue": 1e9, "rev_cagr_5y": 0.05,
        "ebitda_margin_avg": 0.06, "ebitda_margin_latest": 0.06,
        "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.01, "nwc_delta_approx": 0.005,
        "rev_std_dev": 0.02, "shares_outstanding": 1e7,
    }
    bear_low = _project_scenario(hist_low, "bear", None, wacc=0.09)
    # Floor = max(5%, (1%+0.5%)/0.79 + 2%) = max(5%, 3.9%) = 5%
    assert bear_low["ebitda_margin_y5"] >= 0.05

    # Case B: high reinvestment — formula floor binds
    hist_high = {
        "latest_revenue": 1e9, "rev_cagr_5y": 0.05,
        "ebitda_margin_avg": 0.20, "ebitda_margin_latest": 0.20,
        "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.08, "nwc_delta_approx": 0.05,
        "rev_std_dev": 0.02, "shares_outstanding": 1e7,
    }
    bear_high = _project_scenario(hist_high, "bear", None, wacc=0.09)
    # Floor = max(5%, (8%+5%)/0.79 + 2%) = max(5%, 18.5%) = 18.5%
    assert bear_high["ebitda_margin_y5"] >= 0.18
    # And FCF should be positive
    assert bear_high["year5_fcf"] > 0


# ---------------------------------------------------------------------------
# Test 15–16: Recency-weighted margin (catches UBER bug)
# ---------------------------------------------------------------------------

def test_recency_weighted_margin_inflecting_company(db_engine):
    """Company transitioning from losses to profits: weighted avg should be > simple avg."""
    with db_engine.connect() as conn:
        _seed_uber_like(conn, "INFLECT")
        result = _extract_historical("INFLECT", conn)

    assert result is not None
    # Simple avg of EBITDA margins [-18%, -13%, -3%, +12%, +17%] ≈ -1%
    # (OI + D&A: margins are roughly OI margin + 2% D&A)
    # With 3x/2x weighting on years 4-5, should be significantly positive
    assert result["ebitda_margin_avg"] > 0.03, \
        f"Recency-weighted margin should be positive, got {result['ebitda_margin_avg']:.4f}"
    # Latest margin should track the most recent year
    assert result["ebitda_margin_latest"] > 0.10


def test_recency_weighted_margin_stable_company(db_engine):
    """Stable company: weighted avg ≈ simple avg (weighting doesn't distort)."""
    with db_engine.connect() as conn:
        _seed_company_facts(conn, "STBL", years=5, revenue_base=1e9)
        result = _extract_historical("STBL", conn)

    assert result is not None
    # Seeded with constant 20% OI margin + 3% D&A = ~23% EBITDA margin
    margin = result["ebitda_margin_avg"]
    assert 0.20 <= margin <= 0.26, f"Stable margin should be ~23%, got {margin:.4f}"


# ---------------------------------------------------------------------------
# Test 17–20: Multi-source beta fallback
# ---------------------------------------------------------------------------

def test_beta_from_db_enrichment_priority(db_engine):
    """symbol_enrichment beta takes priority over screen_results and vol proxy."""
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO symbol_enrichment (symbol, beta) VALUES ('BT1', 1.2)"
        ))
        conn.execute(text(
            "INSERT INTO screen_results (symbol, beta, run_ts) VALUES ('BT1', 0.8, '2026-01-01')"
        ))
        conn.execute(text(
            "INSERT INTO screen_universe (symbol, vol_1y) VALUES ('BT1', 0.36)"
        ))
        conn.commit()
        beta = _beta_from_db("BT1", conn)
    assert beta == pytest.approx(1.2, abs=0.01)


def test_beta_from_db_screen_results_fallback(db_engine):
    """When no symbol_enrichment, falls back to screen_results beta."""
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO screen_results (symbol, beta, run_ts) VALUES ('BT2', 1.5, '2026-01-01')"
        ))
        conn.commit()
        beta = _beta_from_db("BT2", conn)
    assert beta == pytest.approx(1.5, abs=0.01)


def test_beta_from_db_vol_proxy_capped_at_1_8(db_engine):
    """Vol proxy beta = vol/0.18, but capped at 1.8."""
    with db_engine.connect() as conn:
        # vol=0.40 → raw beta = 0.40/0.18 = 2.22 → should be capped at 1.8
        conn.execute(text(
            "INSERT INTO screen_universe (symbol, vol_1y) VALUES ('BT3', 0.40)"
        ))
        conn.commit()
        beta = _beta_from_db("BT3", conn)
    assert beta is not None
    assert beta == pytest.approx(1.8, abs=0.01), \
        f"Vol proxy beta should be capped at 1.8, got {beta}"


def test_beta_from_db_no_sources_returns_none(db_engine):
    """When no beta source exists, returns None."""
    with db_engine.connect() as conn:
        beta = _beta_from_db("NOSRC", conn)
    assert beta is None


# ---------------------------------------------------------------------------
# Test 21–22: WACC bounds
# ---------------------------------------------------------------------------

def test_wacc_capped_at_15_percent(db_engine):
    """Very high beta + small cap → WACC should be capped at 15%."""
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO symbol_enrichment (symbol, beta) VALUES ('HBETA', 1.95)"
        ))
        conn.commit()
        result = _compute_wacc("HBETA", conn, market_cap=500e6)
    # Raw: 4.2% + 1.95*5.5% + 1.5% = 16.43% → capped at 15%
    assert result["wacc"] == pytest.approx(0.15, abs=0.001)


def test_wacc_floored_at_7_percent(db_engine):
    """Very low beta + large cap → WACC should be floored at 7%."""
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO symbol_enrichment (symbol, beta) VALUES ('LBETA', 0.41)"
        ))
        conn.commit()
        result = _compute_wacc("LBETA", conn, market_cap=100e9)
    # Raw: 4.2% + 0.41*5.5% + 0% = 6.46% → floored at 7%
    assert result["wacc"] == pytest.approx(0.07, abs=0.001)


# ---------------------------------------------------------------------------
# Test 23–24: Transaction isolation (_safe_execute)
# ---------------------------------------------------------------------------

def test_safe_execute_isolates_query_failure(db_engine):
    """Failed query via _safe_execute should not poison the connection for subsequent queries."""
    with db_engine.connect() as conn:
        # This should fail (nonexistent table) but not poison the connection
        with pytest.raises(Exception):
            _safe_execute(conn, "SELECT * FROM nonexistent_table_xyz_12345")

        # This should succeed — connection is not poisoned
        result = _safe_execute(conn, "SELECT 1 AS val")
        row = result.fetchone()
        assert row is not None
        assert row[0] == 1


def test_build_forward_model_survives_missing_optional_tables(db_engine, monkeypatch):
    """build_forward_model produces a valid model even without symbol_enrichment data."""
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        _seed_company_facts(conn, "SURV", years=5, revenue_base=5e9)
        conn.execute(text(
            "INSERT INTO screen_results (symbol, region, market_cap, price, run_ts) "
            "VALUES ('SURV', 'us', 50e9, 100.0, '2026-04-01')"
        ))
        conn.commit()

    with db_engine.connect() as conn:
        model = build_forward_model("SURV", user_id=None, conn=conn)

    assert model is not None
    assert model["symbol"] == "SURV"
    assert 0.07 <= model["wacc"] <= 0.15
    scenarios = json.loads(model["scenario_json"])
    assert all(s in scenarios for s in ("bull", "base", "bear"))


# ---------------------------------------------------------------------------
# Test 25: End-to-end reasonableness for UBER-like company
# ---------------------------------------------------------------------------

def test_uber_like_company_reasonable_prices(db_engine, monkeypatch):
    """UBER-like company with profitability inflection: prices should be reasonable, not $9."""
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        _seed_uber_like(conn, "UBRX")

    result = run_forward_model(["UBRX"])
    assert result["ok"] is True
    assert result["count"] == 1

    model = fetch_forward_model("UBRX")
    assert model is not None

    iv = model["intrinsic_value_json"]
    assert iv is not None
    bear_iv = iv["bear_iv"]
    base_iv = iv["base_iv"]
    bull_iv = iv["bull_iv"]

    # All prices should be positive
    assert bear_iv is not None and bear_iv > 0, f"Bear IV should be > 0, got {bear_iv}"
    assert base_iv is not None and base_iv > 0, f"Base IV should be > 0, got {base_iv}"
    assert bull_iv is not None and bull_iv > 0, f"Bull IV should be > 0, got {bull_iv}"

    # Ordering: bull > base > bear
    assert bull_iv > base_iv > bear_iv, \
        f"Ordering failed: bull={bull_iv}, base={base_iv}, bear={bear_iv}"

    # Base price should be reasonable relative to $75 market price
    # DCF can deviate but should be within 0.1x–10x range
    assert base_iv > 75 * 0.1, f"Base IV ${base_iv:.2f} is implausibly low vs $75 market"
    assert base_iv < 75 * 10, f"Base IV ${base_iv:.2f} is implausibly high vs $75 market"

    # WACC should be within bounds
    assert 0.07 <= model["wacc"] <= 0.15
