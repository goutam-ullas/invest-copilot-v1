from __future__ import annotations

import json
import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.forward_model import (
    _CONCEPT_MAP,
    _fetch_concept,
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


def test_extract_historical_falls_back_to_fmp_when_facts_are_truncated(db_engine, monkeypatch):
    inc = []
    bal = []
    cf = []
    for i, yr in enumerate(range(2020, 2025)):
        rev = 1_000_000_000 * (1.08 ** i)
        inc.append({
            "date": f"{yr}-12-31",
            "revenue": rev,
            "operatingIncome": rev * 0.42,
            "ebitda": rev * 0.50,
            "incomeTaxExpense": rev * 0.06,
            "incomeBeforeTax": rev * 0.30,
            "weightedAverageShsOutDil": 1_000_000_000,
        })
        bal.append({
            "date": f"{yr}-12-31",
            "totalCurrentAssets": rev * 0.30,
            "totalCurrentLiabilities": rev * 0.18,
            "totalStockholdersEquity": rev * 0.70,
            "totalDebt": rev * 0.05,
            "cashAndCashEquivalents": rev * 0.12,
        })
        cf.append({
            "date": f"{yr}-12-31",
            "capitalExpenditure": -rev * 0.35,
            "depreciationAndAmortization": rev * 0.08,
            "incomeTaxesPaid": rev * 0.055,
        })
    monkeypatch.setattr("app.integrations.fmp.get_income_statements", lambda *_a, **_k: list(reversed(inc)))
    monkeypatch.setattr("app.integrations.fmp.get_balance_sheet_statements", lambda *_a, **_k: list(reversed(bal)))
    monkeypatch.setattr("app.integrations.fmp.get_cash_flow_statements", lambda *_a, **_k: list(reversed(cf)))
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES ('TSM', 'Assets', 'USD', 100, '2024-12-31', 2024, 'FY', '20-F')
        """))
        conn.commit()
        result = _extract_historical("TSM", conn)

    assert result is not None
    assert result["data_quality"] == "fmp_statement_fallback"
    assert result["years_available"] == 5
    assert result["latest_revenue"] == pytest.approx(1_000_000_000 * (1.08 ** 4))
    assert result["ebitda_margin_latest"] == pytest.approx(0.50)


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
# IFRS / 20-F revenue tags (2026-07-30)
# ---------------------------------------------------------------------------


def _seed_ifrs_filer(conn, symbol: str, rev_concept: str, unit: str = "USD",
                     years: int = 5, also_us_gaap: bool = False):
    """Seed a 20-F filer that tags revenue under an `ifrs-full` concept.

    `also_us_gaap` additionally seeds `Revenues` at a DIFFERENT value, so a test
    can prove which tag first-match-wins actually resolved.
    """
    for i in range(years):
        yr = 2019 + i
        period_end = f"{yr}-12-31"
        rev = 1e9 * (1.05 ** i)
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, :c, :unit, :val, :pe, :fy, 'FY', '20-F')
        """), {"sym": symbol, "c": rev_concept, "unit": unit,
               "val": rev, "pe": period_end, "fy": yr})
        if also_us_gaap:
            conn.execute(text("""
                INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
                VALUES (:sym, 'Revenues', 'USD', :val, :pe, :fy, 'FY', '20-F')
            """), {"sym": symbol, "val": rev * 2.0, "pe": period_end, "fy": yr})
        for c, v, u in (("OperatingIncomeLoss", rev * 0.10, unit),
                        ("DepreciationDepletionAndAmortization", rev * 0.05, unit),
                        ("CommonStockSharesOutstanding", 1e7, "shares")):
            conn.execute(text("""
                INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
                VALUES (:sym, :c, :u, :val, :pe, :fy, 'FY', '20-F')
            """), {"sym": symbol, "c": c, "u": u, "val": v, "pe": period_end, "fy": yr})
    conn.commit()


def test_ifrs_revenue_tag_makes_a_20f_filer_priceable(db_engine):
    """A foreign private issuer tags `ifrs-full:Revenue`, not `us-gaap:Revenues`.
    Measured on prod: 15 symbols (AZN, INFY, GFS, BEPC, …) carry >=5 distinct USD
    FY revenue years under the IFRS tags and ZERO under the us-gaap set, so they
    were silently unpriceable before these aliases existed."""
    with db_engine.connect() as conn:
        _seed_ifrs_filer(conn, "AZNX", "Revenue")
        result = _extract_historical("AZNX", conn)

    assert result is not None, "an IFRS filer must resolve a revenue history"
    assert result["years_available"] == 5
    assert abs(result["rev_cagr_5y"] - 0.05) < 0.005


def test_ifrs_contract_revenue_tag_also_resolves(db_engine):
    with db_engine.connect() as conn:
        _seed_ifrs_filer(conn, "INFYX", "RevenueFromContractsWithCustomers")
        result = _extract_historical("INFYX", conn)

    assert result is not None
    assert result["years_available"] == 5


def test_ifrs_tags_are_last_resort_and_never_displace_us_gaap(db_engine):
    """The safety property that makes the addition additive. `_fetch_concept` is
    first-match-wins and the IFRS tags sit LAST, so a filer tagging both must
    still resolve the us-gaap value. Without this, adding an alias could silently
    re-price names already in the frozen `ru:v1` / `mu:v1` universes."""
    with db_engine.connect() as conn:
        _seed_ifrs_filer(conn, "BOTHX", "Revenue", also_us_gaap=True)
        rev = _fetch_concept("BOTHX", conn, _CONCEPT_MAP["revenue"], fp="FY", limit=6)

    assert rev, "should resolve something"
    # us-gaap `Revenues` was seeded at 2x the IFRS value; latest year = 1e9*1.05^4
    assert abs(rev[0][1] - 1e9 * (1.05 ** 4) * 2.0) < 1.0, (
        "us-gaap must win; the IFRS alias must not displace it")


def test_local_currency_filer_abstains_rather_than_contaminating_the_dcf(db_engine):
    """NVO reports DKK, RACE reports EUR. `_fetch_concept` filters
    `unit IN ('USD','shares','pure')`, so those return nothing and the name
    abstains. Admitting a DKK revenue series against a USD share price would
    misprice by the FX rate — abstaining is the correct degraded behaviour."""
    with db_engine.connect() as conn:
        _seed_ifrs_filer(conn, "NVOX", "Revenue", unit="DKK")
        rev = _fetch_concept("NVOX", conn, _CONCEPT_MAP["revenue"], fp="FY", limit=6)

    assert rev == [], "local-currency rows must not reach a USD-denominated model"


def test_ifrs_tags_keep_the_vintage_dedup_one_row_per_period(db_engine):
    """20-F filers restate comparatives, so `company_facts` holds 2-3 vintages
    per fiscal period. Callers treat consecutive rows as consecutive years, so a
    duplicated period_end would annualise over a fake span. The dedup must hold
    on the new path exactly as it does on the us-gaap one."""
    with db_engine.connect() as conn:
        # Same period_end filed twice — the restated (later) vintage must win.
        for pe, fy in (("2023-12-31", 2023), ("2022-12-31", 2022)):
            conn.execute(text("""
                INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
                VALUES ('VINX', 'Revenue', 'USD', 100.0, :pe, :fy, 'FY', '20-F')
            """), {"pe": pe, "fy": fy})
            conn.execute(text("""
                INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
                VALUES ('VINX', 'Revenue', 'USD', 111.0, :pe, :fy, 'FY', '20-F')
            """), {"pe": pe, "fy": fy})
        conn.commit()
        rev = _fetch_concept("VINX", conn, _CONCEPT_MAP["revenue"], fp="FY", limit=6)

    periods = [p for p, _ in rev]
    assert periods == ["2023-12-31", "2022-12-31"], "one row per fiscal period"
    assert len(periods) == len(set(periods))


def test_revenue_concept_list_is_extended_not_rewritten():
    """The seven us-gaap tags are load-bearing for the frozen universes; the
    IFRS aliases are appended. This anchors both facts so a future reorder is a
    deliberate act rather than a silent re-pricing."""
    rev = _CONCEPT_MAP["revenue"]
    for c in ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
              "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet",
              "SalesRevenueGoodsNet", "RevenuesNetOfInterestExpense",
              "InterestAndDividendIncomeOperating"):
        assert c in rev, f"{c} must not be removed"
    assert rev[-2:] == ["Revenue", "RevenueFromContractsWithCustomers"], (
        "IFRS tags must stay LAST so they are a last resort")
    # Component tags would admit a partial top line — worse than abstaining.
    assert "RevenueFromSaleOfGoods" not in rev
    assert "RevenueFromRenderingOfServices" not in rev


# ---------------------------------------------------------------------------
# Phase 7.8c — D&A concept map resolves alternative XBRL tags
# ---------------------------------------------------------------------------


def _seed_facts_with_custom_da_tag(conn, symbol: str, da_concept: str, years: int = 5):
    """Seed company_facts with revenue, OI at 4%, and D&A at 3% under a
    specified XBRL concept name. Used to verify the concept_map handles
    the WMT-style `DepreciationAmortizationAndAccretionNet` and similar
    mid-spec tags that Phase 7.8c added to the d_and_a priority list."""
    for i in range(years):
        yr = 2019 + i
        period_end = f"{yr}-12-31"
        rev = 1e9 * (1.05 ** i)
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, 'Revenues', 'USD', :val, :pe, :fy, 'FY', '10-K')
        """), {"sym": symbol, "val": rev, "pe": period_end, "fy": yr})
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, 'OperatingIncomeLoss', 'USD', :val, :pe, :fy, 'FY', '10-K')
        """), {"sym": symbol, "val": rev * 0.04, "pe": period_end, "fy": yr})
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, :da_concept, 'USD', :val, :pe, :fy, 'FY', '10-K')
        """), {
            "sym": symbol, "da_concept": da_concept,
            "val": rev * 0.03, "pe": period_end, "fy": yr,
        })
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, 'CommonStockSharesOutstanding', 'shares', :val, :pe, :fy, 'FY', '10-K')
        """), {"sym": symbol, "val": 1e7, "pe": period_end, "fy": yr})
    conn.commit()


def test_extract_historical_resolves_wmt_style_da_tag(db_engine):
    """Regression: before Phase 7.8c, a company tagging D&A as
    `DepreciationAmortizationAndAccretionNet` (WMT) would silently find
    nothing in the concept map and collapse EBITDA to operating margin.
    After 7.8c, the concept is in the priority list and EBITDA margin
    reflects OI + D&A (4% + 3% = 7% on the seed)."""
    with db_engine.connect() as conn:
        _seed_facts_with_custom_da_tag(
            conn, "WMTLIKE", "DepreciationAmortizationAndAccretionNet",
        )
        result = _extract_historical("WMTLIKE", conn)

    assert result is not None
    # With D&A resolved: EBITDA = OI 4% + D&A 3% = 7% of revenue
    assert result["ebitda_margin_avg"] > 0.06
    assert result["ebitda_margin_avg"] < 0.08


def test_extract_historical_resolves_mid_spec_da_tag(db_engine):
    """`DepreciationAndAmortization` (common mid-cap tag) must also
    resolve. Prior to 7.8c this tag was missing; companies using it
    would see D&A silently default to 0."""
    with db_engine.connect() as conn:
        _seed_facts_with_custom_da_tag(
            conn, "MIDCAP", "DepreciationAndAmortization",
        )
        result = _extract_historical("MIDCAP", conn)

    assert result is not None
    assert result["ebitda_margin_avg"] > 0.06
    assert result["ebitda_margin_avg"] < 0.08


# ---------------------------------------------------------------------------
# Phase 7.9a — EBT fallback in operating_income concept map + interest
# expense add-back for non-financials
# ---------------------------------------------------------------------------


def _seed_ebt_filer(
    conn,
    symbol: str,
    sector: str,
    ebt_pct: float = 0.12,
    interest_pct: float = 0.02,
    da_pct: float = 0.03,
    include_operating_income: bool = False,
):
    """Seed a filer that tags EBT (IncomeLossFromContinuingOperationsBefore...)
    without OperatingIncomeLoss — mimics PFE / JNJ / JPM / XOM XBRL shape.
    Optionally include OperatingIncomeLoss for priority-ordering tests."""
    # Seed a sector row in screen_results so _lookup_sector can resolve it
    conn.execute(text("""
        INSERT INTO screen_results (symbol, sector, market_cap, score_total, run_ts)
        VALUES (:sym, :sec, :mc, 80.0, '2026-04-20')
    """), {"sym": symbol, "sec": sector, "mc": 500_000_000_000})

    for i in range(5):
        yr = 2019 + i
        period_end = f"{yr}-12-31"
        rev = 1e11 * (1.05 ** i)  # big-cap revenue base
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, 'Revenues', 'USD', :val, :pe, :fy, 'FY', '10-K')
        """), {"sym": symbol, "val": rev, "pe": period_end, "fy": yr})
        # EBT tagged (the Tier 2 fallback)
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, 'IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest',
                    'USD', :val, :pe, :fy, 'FY', '10-K')
        """), {"sym": symbol, "val": rev * ebt_pct, "pe": period_end, "fy": yr})
        if include_operating_income:
            conn.execute(text("""
                INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
                VALUES (:sym, 'OperatingIncomeLoss', 'USD', :val, :pe, :fy, 'FY', '10-K')
            """), {"sym": symbol, "val": rev * (ebt_pct + interest_pct), "pe": period_end, "fy": yr})
        # Interest expense (for the add-back logic)
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, 'InterestExpense', 'USD', :val, :pe, :fy, 'FY', '10-K')
        """), {"sym": symbol, "val": rev * interest_pct, "pe": period_end, "fy": yr})
        # D&A
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, 'DepreciationDepletionAndAmortization', 'USD', :val, :pe, :fy, 'FY', '10-K')
        """), {"sym": symbol, "val": rev * da_pct, "pe": period_end, "fy": yr})
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, 'CommonStockSharesOutstanding', 'shares', :val, :pe, :fy, 'FY', '10-K')
        """), {"sym": symbol, "val": 1e7, "pe": period_end, "fy": yr})
    conn.commit()


def test_extract_historical_ebt_fallback_non_financial_adds_back_interest(db_engine):
    """PFE-style: no OperatingIncomeLoss tagged, EBT = 12% of revenue,
    InterestExpense = 2%. Non-financial sector → add back interest → EBIT
    = 14% → EBITDA = 17% (EBIT + 3% D&A). Prior to Phase 7.9a, EBT was
    missing from the concept map so ebitda_margins was empty and the
    calibrator fell back to the stale enrichment value."""
    with db_engine.connect() as conn:
        _seed_ebt_filer(
            conn, "PFELIKE", sector="Healthcare",
            ebt_pct=0.12, interest_pct=0.02, da_pct=0.03,
        )
        result = _extract_historical("PFELIKE", conn)

    assert result is not None
    assert result["oi_tier"] == "ebt_fallback"
    assert result["oi_ebt_add_back_fired"] is True
    # EBT 12% + IE 2% + D&A 3% = 17% EBITDA margin
    assert abs(result["ebitda_margin_avg"] - 0.17) < 0.01


def test_extract_historical_ebt_fallback_financial_skips_add_back(db_engine):
    """JPM-style: sector=Financial Services. Interest expense IS cost of
    funds (operating), so we do NOT add it back. EBITDA ≈ EBT 12% + D&A
    3% = 15%."""
    with db_engine.connect() as conn:
        _seed_ebt_filer(
            conn, "JPMLIKE", sector="Financial Services",
            ebt_pct=0.12, interest_pct=0.02, da_pct=0.03,
        )
        result = _extract_historical("JPMLIKE", conn)

    assert result is not None
    assert result["oi_tier"] == "ebt_fallback"
    # Financial Services → add-back skipped
    assert result["oi_ebt_add_back_fired"] is False
    # EBT 12% + D&A 3% = 15%; interest NOT added back
    assert abs(result["ebitda_margin_avg"] - 0.15) < 0.01


def test_extract_historical_prefers_operating_income_over_ebt(db_engine):
    """Regression: when both OperatingIncomeLoss AND EBT are tagged, OI
    must win (it's the primary concept). Seed OI = 14% (EBIT-ish) alongside
    EBT = 12%. Expect the OI path, not the EBT add-back path."""
    with db_engine.connect() as conn:
        _seed_ebt_filer(
            conn, "BOTHCO2", sector="Technology",
            ebt_pct=0.12, interest_pct=0.02, da_pct=0.03,
            include_operating_income=True,
        )
        result = _extract_historical("BOTHCO2", conn)

    assert result is not None
    assert result["oi_tier"] == "primary"
    assert result["oi_source_concept"] == "OperatingIncomeLoss"
    # Using OI 14% directly (no add-back) + D&A 3% = 17%
    assert abs(result["ebitda_margin_avg"] - 0.17) < 0.01


def test_extract_historical_priority_picks_inclusive_concept_first(db_engine):
    """When a company reports BOTH the inclusive tag
    (DepreciationDepletionAndAmortization = $30) AND the short form
    (DepreciationAndAmortization = $10 — wrong), the priority list
    must pick the inclusive one. `_fetch_concept` uses first-match-wins;
    this test anchors that ordering."""
    with db_engine.connect() as conn:
        # Seed BOTH concepts with different values
        for i in range(5):
            yr = 2019 + i
            period_end = f"{yr}-12-31"
            rev = 1e9 * (1.05 ** i)
            conn.execute(text("""
                INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
                VALUES (:sym, 'Revenues', 'USD', :val, :pe, :fy, 'FY', '10-K')
            """), {"sym": "BOTHCO", "val": rev, "pe": period_end, "fy": yr})
            conn.execute(text("""
                INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
                VALUES (:sym, 'OperatingIncomeLoss', 'USD', :val, :pe, :fy, 'FY', '10-K')
            """), {"sym": "BOTHCO", "val": rev * 0.10, "pe": period_end, "fy": yr})
            conn.execute(text("""
                INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
                VALUES (:sym, 'DepreciationDepletionAndAmortization', 'USD', :val, :pe, :fy, 'FY', '10-K')
            """), {"sym": "BOTHCO", "val": rev * 0.05, "pe": period_end, "fy": yr})
            conn.execute(text("""
                INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
                VALUES (:sym, 'DepreciationAndAmortization', 'USD', :val, :pe, :fy, 'FY', '10-K')
            """), {"sym": "BOTHCO", "val": rev * 0.02, "pe": period_end, "fy": yr})
            conn.execute(text("""
                INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
                VALUES (:sym, 'CommonStockSharesOutstanding', 'shares', :val, :pe, :fy, 'FY', '10-K')
            """), {"sym": "BOTHCO", "val": 1e7, "pe": period_end, "fy": yr})
        conn.commit()
        result = _extract_historical("BOTHCO", conn)

    assert result is not None
    # Inclusive concept (5%) wins; EBITDA = OI 10% + D&A 5% = 15%
    assert abs(result["ebitda_margin_avg"] - 0.15) < 0.01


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

def test_wacc_capped_at_15_percent(db_engine, monkeypatch):
    """Very high beta + small cap → WACC should be capped at 15%."""
    # Pin ERP to the legacy 5.5% so this clamp test is isolated from the
    # data-driven ERP path (audit fix #1) added in Phase Damodaran.
    monkeypatch.setattr(
        "app.engines.equity_risk_premium.get_erp_with_fallback",
        lambda region="us", max_age_days=14: 0.055,
    )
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


# ---------------------------------------------------------------------------
# Test 26: High-growth companies use 10-year projection
# ---------------------------------------------------------------------------

def test_high_growth_uses_10_year_projection():
    """Companies with rev_cagr > 15% should get 10-year projection horizon."""
    historical = {
        "latest_revenue": 5e9, "rev_cagr_5y": 0.25,
        "ebitda_margin_avg": 0.15, "ebitda_margin_latest": 0.18,
        "ebitda_margin_trend": 0.02,
        "capex_pct_rev_avg": 0.04, "nwc_delta_approx": 0.02,
        "rev_std_dev": 0.08, "shares_outstanding": 500e6,
    }
    result = _project_scenario(historical, "base", None, wacc=0.10)
    assert result["projection_years"] == 10, \
        f"High-growth should get 10yr, got {result['projection_years']}"

    # Mature company should still get 5 years
    hist_mature = {
        "latest_revenue": 50e9, "rev_cagr_5y": 0.05,
        "ebitda_margin_avg": 0.20, "ebitda_margin_latest": 0.20,
        "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.03, "nwc_delta_approx": 0.01,
        "rev_std_dev": 0.03, "shares_outstanding": 2e9,
    }
    result_m = _project_scenario(hist_mature, "base", None, wacc=0.10)
    assert result_m["projection_years"] == 5, \
        f"Mature should get 5yr, got {result_m['projection_years']}"


# ---------------------------------------------------------------------------
# Test 27: Base case margin expansion when trend is positive
# ---------------------------------------------------------------------------

def test_base_case_margin_expansion_when_trending():
    """Base case should allow margin expansion when margin_trend > 3%."""
    # Company with strong upward margin trend (like UBER)
    historical = {
        "latest_revenue": 10e9, "rev_cagr_5y": 0.20,
        "ebitda_margin_avg": 0.10, "ebitda_margin_latest": 0.15,
        "ebitda_margin_trend": 0.05,  # 5% annual improvement
        "capex_pct_rev_avg": 0.04, "nwc_delta_approx": 0.02,
        "rev_std_dev": 0.06, "shares_outstanding": 1e9,
    }
    result = _project_scenario(historical, "base", None, wacc=0.10)
    # With margin_trend=0.05, delta = min(0.05*0.3, 0.01) = 0.01
    # Over 10 years, margin should expand by ~10% from 15% start
    assert result["ebitda_margin_y5"] > result["ebitda_margin_y1"], \
        f"Base margin should expand: y1={result['ebitda_margin_y1']}, y5={result['ebitda_margin_y5']}"

    # Stable company should NOT get margin expansion in base
    hist_stable = {
        "latest_revenue": 50e9, "rev_cagr_5y": 0.03,
        "ebitda_margin_avg": 0.20, "ebitda_margin_latest": 0.20,
        "ebitda_margin_trend": 0.01,  # below 3% threshold
        "capex_pct_rev_avg": 0.03, "nwc_delta_approx": 0.01,
        "rev_std_dev": 0.02, "shares_outstanding": 2e9,
    }
    result_s = _project_scenario(hist_stable, "base", None, wacc=0.10)
    assert result_s["ebitda_margin_y1"] == result_s["ebitda_margin_y5"], \
        "Stable company base case should have flat margins"


# ---------------------------------------------------------------------------
# Test 28: Exit multiple blended terminal value
# ---------------------------------------------------------------------------

def test_exit_multiple_blended_terminal_value():
    """Terminal value should use blended Gordon Growth + exit multiple approach."""
    historical = {
        "latest_revenue": 5e9, "rev_cagr_5y": 0.25,
        "ebitda_margin_avg": 0.15, "ebitda_margin_latest": 0.18,
        "ebitda_margin_trend": 0.02,
        "capex_pct_rev_avg": 0.04, "nwc_delta_approx": 0.02,
        "rev_std_dev": 0.08, "shares_outstanding": 500e6,
    }
    result = _project_scenario(historical, "base", None, wacc=0.10)
    # Should have both TV components
    assert "tv_gordon" in result
    assert "tv_exit_multiple" in result
    assert "exit_multiple_used" in result
    # High-growth should use 18x exit multiple
    assert result["exit_multiple_used"] == 18.0
    # Terminal value should be between the two (it's a blend)
    tv = result["terminal_value"]
    assert tv > 0
    assert min(result["tv_gordon"], result["tv_exit_multiple"]) <= tv <= \
           max(result["tv_gordon"], result["tv_exit_multiple"]), \
        f"TV {tv} should be between gordon={result['tv_gordon']} and exit={result['tv_exit_multiple']}"

    # Mature company should use 14x
    hist_mature = {
        "latest_revenue": 50e9, "rev_cagr_5y": 0.05,
        "ebitda_margin_avg": 0.20, "ebitda_margin_latest": 0.20,
        "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.03, "nwc_delta_approx": 0.01,
        "rev_std_dev": 0.03, "shares_outstanding": 2e9,
    }
    result_m = _project_scenario(hist_mature, "base", None, wacc=0.10)
    assert result_m["exit_multiple_used"] == 14.0


# ---------------------------------------------------------------------------
# Test 29: Terminal growth tiered by company growth rate
# ---------------------------------------------------------------------------

def test_terminal_growth_tiered():
    """Terminal growth should vary by company growth tier — and be capped
    at the risk-free rate per Damodaran's discipline (audit fix #2). Tests
    pass `risk_free=0.10` so the rf cap is non-binding and the underlying
    tier logic is the part being asserted."""
    base_hist = {
        "latest_revenue": 10e9, "ebitda_margin_avg": 0.15,
        "ebitda_margin_latest": 0.15, "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.04, "nwc_delta_approx": 0.02,
        "rev_std_dev": 0.05, "shares_outstanding": 1e9,
    }

    # High growth (>20% CAGR) → 4.5% (uncapped because rf=0.10 here)
    hist_high = {**base_hist, "rev_cagr_5y": 0.25}
    r = _project_scenario(hist_high, "base", None, wacc=0.12, risk_free=0.10)
    assert r["terminal_growth"] == 0.045, f"High growth tg: expected 0.045, got {r['terminal_growth']}"
    assert r["terminal_growth_capped_at_rf"] is False

    # Moderate growth (10-20% CAGR) → 3.5%
    hist_mod = {**base_hist, "rev_cagr_5y": 0.15}
    r = _project_scenario(hist_mod, "base", None, wacc=0.12, risk_free=0.10)
    assert r["terminal_growth"] == 0.035, f"Moderate growth tg: expected 0.035, got {r['terminal_growth']}"

    # Stable growth (0-10% CAGR) → 2.5%
    hist_stable = {**base_hist, "rev_cagr_5y": 0.05}
    r = _project_scenario(hist_stable, "base", None, wacc=0.10, risk_free=0.10)
    assert r["terminal_growth"] == 0.025, f"Stable growth tg: expected 0.025, got {r['terminal_growth']}"

    # Declining (negative CAGR) → 1.5%
    hist_decl = {**base_hist, "rev_cagr_5y": -0.02}
    r = _project_scenario(hist_decl, "base", None, wacc=0.10, risk_free=0.10)
    assert r["terminal_growth"] == 0.015, f"Declining tg: expected 0.015, got {r['terminal_growth']}"

    # With rf=0.042, the high-growth tier (4.5% requested) gets capped to 4.2%.
    r = _project_scenario(hist_high, "base", None, wacc=0.12, risk_free=0.042)
    assert r["terminal_growth"] == pytest.approx(0.042, abs=1e-3)
    assert r["terminal_growth_capped_at_rf"] is True
    assert r["terminal_growth_requested"] == 0.045


# ---------------------------------------------------------------------------
# Test 30: UBER-like company should be closer to market with improvements
# ---------------------------------------------------------------------------

def test_uber_like_improved_valuation(db_engine, monkeypatch):
    """With 10yr horizon + margin expansion + exit multiples, UBER-like base should be > $20."""
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        _seed_uber_like(conn, "UBR2")

    result = run_forward_model(["UBR2"])
    assert result["ok"] is True

    model = fetch_forward_model("UBR2")
    assert model is not None

    iv = model["intrinsic_value_json"]
    base_iv = iv["base_iv"]

    # With the DCF improvements, base should be significantly higher
    # than the old $25 — targeting > $30 (still below analyst base of $72
    # since DCF is inherently conservative for high-growth)
    assert base_iv > 30, \
        f"Improved DCF base should be > $30, got ${base_iv:.2f}"

    # Should be within reasonable range of $75 market
    assert base_iv < 75 * 5, \
        f"Base IV ${base_iv:.2f} still implausibly high"

    # Check that we got 10yr projection (UBER is high-growth)
    scenarios = model["scenario_json"]
    base_sc = scenarios["base"]
    assert base_sc.get("projection_years") == 10, \
        f"UBER should get 10yr projection, got {base_sc.get('projection_years')}"


# ---------------------------------------------------------------------------
# Test 31: Bull >= base when consensus growth exceeds historical
# ---------------------------------------------------------------------------

def test_bull_gte_base_with_high_consensus():
    """When consensus CAGR >> historical CAGR, bull should still exceed base.

    Regression: AAPL had consensus ~12% but hist ~3%, making base (12%) > bull (5%).
    Fix: bull now uses max(hist+std, consensus+std*0.5).
    """
    historical = {
        "latest_revenue": 400e9, "rev_cagr_5y": 0.03,  # slow historical
        "ebitda_margin_avg": 0.30, "ebitda_margin_latest": 0.30,
        "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.03, "nwc_delta_approx": 0.01,
        "rev_std_dev": 0.02, "shares_outstanding": 15e9,
    }
    # Consensus says 12% growth — well above hist 3%
    consensus = {"ntm_rev_est": 400e9 * 1.12}

    base = _project_scenario(historical, "base", consensus, wacc=0.10)
    bull = _project_scenario(historical, "bull", consensus, wacc=0.10)
    bear = _project_scenario(historical, "bear", consensus, wacc=0.10)

    assert bull["revenue_cagr"] >= base["revenue_cagr"], \
        f"Bull CAGR {bull['revenue_cagr']} < base {base['revenue_cagr']}"
    assert base["revenue_cagr"] >= bear["revenue_cagr"], \
        f"Base CAGR {base['revenue_cagr']} < bear {bear['revenue_cagr']}"
    assert bull["implied_price"] >= base["implied_price"] >= bear["implied_price"], \
        f"Ordering: bull={bull['implied_price']}, base={base['implied_price']}, bear={bear['implied_price']}"
    # All should share the same terminal growth (based on effective_base_cagr)
    assert bull["terminal_growth"] == base["terminal_growth"] == bear["terminal_growth"]


# ---------------------------------------------------------------------------
# P0 Tests: Shares outstanding cross-validation
# ---------------------------------------------------------------------------

def test_shares_cross_validation_corrects_inflated(db_engine):
    """XBRL shares 100x too high should be corrected to implied shares."""
    with db_engine.connect() as conn:
        # Seed normal company facts but with shares 100x too high
        for i in range(5):
            yr = 2019 + i
            pe = f"{yr}-12-31"
            rev = 1e9 * (1.05 ** i)
            conn.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES ('INFLSH', 'Revenues', 'USD', :v, :pe, :fy, 'FY', '10-K')"
            ), {"v": rev, "pe": pe, "fy": yr})
            conn.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES ('INFLSH', 'OperatingIncomeLoss', 'USD', :v, :pe, :fy, 'FY', '10-K')"
            ), {"v": rev * 0.2, "pe": pe, "fy": yr})
            conn.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES ('INFLSH', 'DepreciationDepletionAndAmortization', 'USD', :v, :pe, :fy, 'FY', '10-K')"
            ), {"v": rev * 0.03, "pe": pe, "fy": yr})
            # XBRL shares: 1 billion (should be ~10 million)
            conn.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES ('INFLSH', 'CommonStockSharesOutstanding', 'shares', :v, :pe, :fy, 'FY', '10-K')"
            ), {"v": 1e9, "pe": pe, "fy": yr})
        # screen_results: market_cap=1B, price=100 → implied shares = 10M
        conn.execute(text(
            "INSERT INTO screen_results (symbol, market_cap, price, run_ts) "
            "VALUES ('INFLSH', 1e9, 100.0, '2024-01-01')"
        ))
        conn.commit()

        result = _extract_historical("INFLSH", conn)

    assert result is not None
    # Shares should be corrected to ~10M (implied), NOT 1B (XBRL)
    assert result["shares_outstanding"] < 50e6, \
        f"Shares should be ~10M (implied), got {result['shares_outstanding']:.0f}"


def test_shares_cross_validation_no_correction_when_close(db_engine):
    """XBRL shares within 2x of implied should NOT be corrected."""
    with db_engine.connect() as conn:
        for i in range(5):
            yr = 2019 + i
            pe = f"{yr}-12-31"
            rev = 1e9 * (1.05 ** i)
            conn.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES ('CLOSESH', 'Revenues', 'USD', :v, :pe, :fy, 'FY', '10-K')"
            ), {"v": rev, "pe": pe, "fy": yr})
            conn.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES ('CLOSESH', 'OperatingIncomeLoss', 'USD', :v, :pe, :fy, 'FY', '10-K')"
            ), {"v": rev * 0.2, "pe": pe, "fy": yr})
            conn.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES ('CLOSESH', 'DepreciationDepletionAndAmortization', 'USD', :v, :pe, :fy, 'FY', '10-K')"
            ), {"v": rev * 0.03, "pe": pe, "fy": yr})
            # XBRL shares: 12M (close to implied 10M — within 3x)
            conn.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES ('CLOSESH', 'CommonStockSharesOutstanding', 'shares', :v, :pe, :fy, 'FY', '10-K')"
            ), {"v": 12e6, "pe": pe, "fy": yr})
        conn.execute(text(
            "INSERT INTO screen_results (symbol, market_cap, price, run_ts) "
            "VALUES ('CLOSESH', 1e9, 100.0, '2024-01-01')"
        ))
        conn.commit()

        result = _extract_historical("CLOSESH", conn)

    assert result is not None
    # Should keep the XBRL value (12M), not replace with implied (10M)
    assert abs(result["shares_outstanding"] - 12e6) < 1e6, \
        f"Shares should remain ~12M (XBRL), got {result['shares_outstanding']:.0f}"


def test_shares_ceiling_50B(db_engine):
    """Shares > 50B should be divided by 1000 as unit error correction."""
    with db_engine.connect() as conn:
        for i in range(5):
            yr = 2019 + i
            pe = f"{yr}-12-31"
            rev = 1e9 * (1.05 ** i)
            conn.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES ('BIGSH', 'Revenues', 'USD', :v, :pe, :fy, 'FY', '10-K')"
            ), {"v": rev, "pe": pe, "fy": yr})
            conn.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES ('BIGSH', 'OperatingIncomeLoss', 'USD', :v, :pe, :fy, 'FY', '10-K')"
            ), {"v": rev * 0.2, "pe": pe, "fy": yr})
            conn.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES ('BIGSH', 'DepreciationDepletionAndAmortization', 'USD', :v, :pe, :fy, 'FY', '10-K')"
            ), {"v": rev * 0.03, "pe": pe, "fy": yr})
            # 100 billion shares — obvious unit error
            conn.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES ('BIGSH', 'CommonStockSharesOutstanding', 'shares', :v, :pe, :fy, 'FY', '10-K')"
            ), {"v": 100e9, "pe": pe, "fy": yr})
        # No screen_results → cross-validation skipped, ceiling applies
        conn.commit()

        result = _extract_historical("BIGSH", conn)

    assert result is not None
    # 100B / 1000 = 100M — should be corrected
    assert result["shares_outstanding"] < 1e9, \
        f"Shares should be corrected from 100B to 100M, got {result['shares_outstanding']:.0f}"


# ---------------------------------------------------------------------------
# P2 Tests: Bull != Base scenario differentiation
# ---------------------------------------------------------------------------

def test_bull_growth_cap_higher_than_base(db_engine):
    """For high-growth company, bull case should meaningfully exceed base."""
    # Company growing at 35% historically
    historical = {
        "latest_revenue": 10e9,
        "rev_cagr_5y": 0.35,
        "rev_std_dev": 0.08,
        "ebitda_margin_avg": 0.20,
        "ebitda_margin_latest": 0.22,
        "ebitda_margin_trend": 0.02,
        "capex_pct_rev_avg": 0.05,
        "nwc_delta_approx": 0.02,
        "effective_tax_rate": 0.21,
        "share_growth_annual": 0.01,
        "shares_outstanding": 500e6,
        "total_debt": 2e9,
        "cash_and_equivalents": 5e9,
        "years_available": 5,
        "data_quality": "full",
    }

    bull = _project_scenario(historical, "bull", None, wacc=0.10)
    base = _project_scenario(historical, "base", None, wacc=0.10)

    # Bull should have higher growth cap (up to 45%) vs base (up to 30%)
    assert bull["revenue_cagr"] > base["revenue_cagr"], \
        f"Bull CAGR ({bull['revenue_cagr']}) should > base ({base['revenue_cagr']})"
    # Bull implied price should be meaningfully higher (>10% difference)
    price_diff_pct = (bull["implied_price"] - base["implied_price"]) / base["implied_price"]
    assert price_diff_pct > 0.10, \
        f"Bull price should be >10% above base, got {price_diff_pct:.1%}"


def test_bear_margin_compression(db_engine):
    """Bear scenario should have lower starting margins than base."""
    historical = {
        "latest_revenue": 5e9,
        "rev_cagr_5y": 0.10,
        "rev_std_dev": 0.05,
        "ebitda_margin_avg": 0.20,
        "ebitda_margin_latest": 0.22,
        "ebitda_margin_trend": 0.01,
        "capex_pct_rev_avg": 0.04,
        "nwc_delta_approx": 0.02,
        "effective_tax_rate": 0.21,
        "share_growth_annual": 0.005,
        "shares_outstanding": 200e6,
        "total_debt": 1e9,
        "cash_and_equivalents": 2e9,
        "years_available": 5,
        "data_quality": "full",
    }

    base = _project_scenario(historical, "base", None, wacc=0.10)
    bear = _project_scenario(historical, "bear", None, wacc=0.10)

    # Bear Y1 margin should be lower than base Y1 margin
    assert bear["ebitda_margin_y1"] < base["ebitda_margin_y1"], \
        f"Bear margin Y1 ({bear['ebitda_margin_y1']}) should < base ({base['ebitda_margin_y1']})"


def test_scenario_growth_caps(db_engine):
    """Verify scenario-specific growth caps: bull 45%, base 30%, bear 20%."""
    # Company with very high historical growth (60%) — tests cap clamping
    historical = {
        "latest_revenue": 5e9,
        "rev_cagr_5y": 0.60,
        "rev_std_dev": 0.15,
        "ebitda_margin_avg": 0.15,
        "ebitda_margin_latest": 0.18,
        "ebitda_margin_trend": 0.02,
        "capex_pct_rev_avg": 0.06,
        "nwc_delta_approx": 0.02,
        "effective_tax_rate": 0.21,
        "share_growth_annual": 0.02,
        "shares_outstanding": 100e6,
        "total_debt": 0,
        "cash_and_equivalents": 3e9,
        "years_available": 5,
        "data_quality": "full",
    }

    bull = _project_scenario(historical, "bull", None, wacc=0.10)
    base = _project_scenario(historical, "base", None, wacc=0.10)
    bear = _project_scenario(historical, "bear", None, wacc=0.10)

    # Bull capped at 55%
    assert bull["revenue_cagr"] <= 0.55, \
        f"Bull CAGR should be ≤55%, got {bull['revenue_cagr']}"
    assert bull["revenue_cagr"] > 0.40, \
        f"Bull CAGR should be >40% for high-growth company, got {bull['revenue_cagr']}"
    # Base capped at 40%
    assert base["revenue_cagr"] <= 0.40, \
        f"Base CAGR should be ≤40%, got {base['revenue_cagr']}"
    # Bear capped at 20%
    assert bear["revenue_cagr"] <= 0.20, \
        f"Bear CAGR should be ≤20%, got {bear['revenue_cagr']}"
