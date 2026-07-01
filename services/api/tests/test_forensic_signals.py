# tests/test_forensic_signals.py
"""
Tests for the forensic_signals engine (Phase 1B).

Covers Beneish M-score, Piotroski F-score, accruals, DB persistence,
feature-flag disabling, and missing-data handling.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.forensic_signals import (
    compute_beneish,
    compute_piotroski,
    compute_accruals,
    run_forensic_signals,
    fetch_forensic_signals,
    _interpret,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # company_facts is created by docloader, not migrations — create minimal schema for tests
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS company_facts (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol     TEXT NOT NULL,
                concept    TEXT NOT NULL,
                unit       TEXT,
                value      REAL,
                period_end TEXT,
                fy         TEXT,
                fp         TEXT,
                form       TEXT
            )
        """))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_cf_sym_concept "
            "ON company_facts(symbol, concept, fp, period_end)"
        ))
    return eng


def _seed_two_years(conn, symbol: str) -> None:
    """Insert two years of key XBRL facts for a symbol."""
    rows = [
        # concept, value, period_end, fp
        ("Revenues",                          100_000_000.0,  "2024-12-31", "FY"),
        ("Revenues",                           90_000_000.0,  "2023-12-31", "FY"),
        ("NetIncomeLoss",                       8_000_000.0,  "2024-12-31", "FY"),
        ("NetIncomeLoss",                       7_000_000.0,  "2023-12-31", "FY"),
        ("NetCashProvidedByUsedInOperatingActivities", 10_000_000.0, "2024-12-31", "FY"),
        ("NetCashProvidedByUsedInOperatingActivities",  9_000_000.0, "2023-12-31", "FY"),
        ("Assets",                             80_000_000.0,  "2024-12-31", "FY"),
        ("Assets",                             75_000_000.0,  "2023-12-31", "FY"),
        ("AssetsCurrent",                      30_000_000.0,  "2024-12-31", "FY"),
        ("AssetsCurrent",                      28_000_000.0,  "2023-12-31", "FY"),
        ("LiabilitiesCurrent",                 10_000_000.0,  "2024-12-31", "FY"),
        ("LiabilitiesCurrent",                 11_000_000.0,  "2023-12-31", "FY"),
        ("LongTermDebt",                        5_000_000.0,  "2024-12-31", "FY"),
        ("LongTermDebt",                        6_000_000.0,  "2023-12-31", "FY"),
        ("AccountsReceivableNetCurrent",        8_000_000.0,  "2024-12-31", "FY"),
        ("AccountsReceivableNetCurrent",        7_000_000.0,  "2023-12-31", "FY"),
        ("CostOfGoodsAndServicesSold",         55_000_000.0,  "2024-12-31", "FY"),
        ("CostOfGoodsAndServicesSold",         50_000_000.0,  "2023-12-31", "FY"),
        ("PropertyPlantAndEquipmentNet",       20_000_000.0,  "2024-12-31", "FY"),
        ("PropertyPlantAndEquipmentNet",       18_000_000.0,  "2023-12-31", "FY"),
        ("DepreciationDepletionAndAmortization", 2_000_000.0, "2024-12-31", "FY"),
        ("DepreciationDepletionAndAmortization", 1_800_000.0, "2023-12-31", "FY"),
        ("SellingGeneralAndAdministrativeExpense", 12_000_000.0, "2024-12-31", "FY"),
        ("SellingGeneralAndAdministrativeExpense", 11_000_000.0, "2023-12-31", "FY"),
        ("GrossProfit",                        45_000_000.0,  "2024-12-31", "FY"),
        ("GrossProfit",                        40_000_000.0,  "2023-12-31", "FY"),
        ("CommonStockSharesOutstanding",      100_000_000.0,  "2024-12-31", "FY"),
        ("CommonStockSharesOutstanding",      100_000_000.0,  "2023-12-31", "FY"),
        ("CashAndCashEquivalentsAtCarryingValue", 5_000_000.0, "2024-12-31", "FY"),
    ]
    for concept, value, period_end, fp in rows:
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES (:sym, :concept, 'USD', :value, :period_end, '2024', :fp, '10-K')
        """), {"sym": symbol, "concept": concept, "value": value,
               "period_end": period_end, "fp": fp})
    conn.commit()


# ---------------------------------------------------------------------------
# Pure function tests (no DB)
# ---------------------------------------------------------------------------

def _healthy_facts() -> dict:
    """Representative facts for a healthy, non-manipulative company."""
    return {
        "revenue_t": 100_000_000.0,
        "revenue_t1": 90_000_000.0,
        "receivables_t": 8_000_000.0,
        "receivables_t1": 7_000_000.0,
        "cogs_t": 55_000_000.0,
        "cogs_t1": 50_000_000.0,
        "ca_t": 30_000_000.0,
        "ca_t1": 28_000_000.0,
        "ppe_t": 20_000_000.0,
        "ppe_t1": 18_000_000.0,
        "assets_t": 80_000_000.0,
        "assets_t1": 75_000_000.0,
        "dep_t": 2_000_000.0,
        "dep_t1": 1_800_000.0,
        "sga_t": 12_000_000.0,
        "sga_t1": 11_000_000.0,
        "ltd_t": 5_000_000.0,
        "ltd_t1": 6_000_000.0,
        "cl_t": 10_000_000.0,
        "cl_t1": 11_000_000.0,
        "ni_t": 8_000_000.0,
        "ni_t1": 7_000_000.0,
        "cfo_t": 10_000_000.0,
        "cfo_t1": 9_000_000.0,
        "gross_profit_t": 45_000_000.0,
        "gross_profit_t1": 40_000_000.0,
        "shares_t": 100_000_000.0,
        "shares_t1": 100_000_000.0,
        "cash_t": 5_000_000.0,
        "std_t": 0.0,
    }


def _enron_like_facts() -> dict:
    """Facts that mimic Enron-style manipulation: high TATA, rapid revenue growth,
    receivables ballooning, CFO much lower than NI."""
    f = _healthy_facts()
    # Revenue jumps 50% but receivables jump 80% → high DSRI
    f["revenue_t"] = 200_000_000.0
    f["receivables_t"] = 30_000_000.0   # was 7M on 90M rev → now 30M on 200M
    # NI far exceeds CFO → high TATA
    f["ni_t"] = 20_000_000.0
    f["cfo_t"] = 2_000_000.0            # very low cash conversion
    # Assets grow fast (aggressive capitalization)
    f["assets_t"] = 150_000_000.0
    f["ca_t"] = 20_000_000.0
    f["ppe_t"] = 80_000_000.0
    return f


def test_compute_beneish_healthy_company():
    result = compute_beneish(_healthy_facts())
    assert result is not None
    assert result["beneish_m"] < -1.78
    assert result["beneish_flag"] is False


def test_compute_beneish_known_case():
    """Enron-like ratios should trigger the manipulation flag."""
    result = compute_beneish(_enron_like_facts())
    assert result is not None
    assert result["beneish_m"] > -1.78
    assert result["beneish_flag"] is True
    # inputs dict should be present
    assert "DSRI" in result["inputs"]
    assert "TATA" in result["inputs"]


def test_compute_beneish_partial_high_growth_is_not_hard_flag():
    """A high-growth partial M-score should be surfaced as partial, not a hard flag."""
    result = compute_beneish({
        "revenue_t": 300.0,
        "revenue_t1": 100.0,
        "assets_t": 100.0,
        "assets_t1": 80.0,
        "ni_t": 10.0,
        "cfo_t": 10.0,
    })
    assert result is not None
    assert result["beneish_m"] > -1.78
    assert result["beneish_flag"] is False
    assert result["beneish_watch"] is True
    assert result["beneish_band"] == "partial_flag"
    assert result["coverage"]["complete"] is False
    assert "DSRI" in result["coverage"]["missing"]


def test_compute_beneish_clipped_outlier_is_watch_not_hard_flag():
    """Extreme component values are watch-level until manually reviewed."""
    facts = _healthy_facts()
    # Make AQI extreme through a tiny prior-year non-current/non-PPE asset base.
    facts["ca_t"] = 10_000_000.0
    facts["ppe_t"] = 10_000_000.0
    facts["assets_t"] = 100_000_000.0
    facts["ca_t1"] = 70_000_000.0
    facts["ppe_t1"] = 28_000_000.0
    facts["assets_t1"] = 100_000_000.0
    facts["revenue_t"] = 220_000_000.0
    facts["revenue_t1"] = 100_000_000.0
    result = compute_beneish(facts)
    assert result is not None
    assert result["coverage"]["clipped"] == ["AQI"]
    assert result["beneish_watch"] is True
    assert result["beneish_flag"] is False
    assert result["beneish_band"].startswith("clipped")


def test_compute_piotroski_strong():
    """All 9 criteria should pass for a high-quality company."""
    facts = _healthy_facts()
    result = compute_piotroski(facts)
    assert result is not None
    # ROA > 0, CFO > 0, ROA improving, CFO > NI: all pass
    assert result["piotroski_f"] >= 7


def test_compute_piotroski_distressed():
    """Distressed company: negative NI, negative CFO, high leverage, diluting."""
    facts = _healthy_facts()
    facts["ni_t"] = -5_000_000.0
    facts["ni_t1"] = -3_000_000.0
    facts["cfo_t"] = -2_000_000.0
    facts["ltd_t"] = 60_000_000.0    # leverage up
    facts["ltd_t1"] = 30_000_000.0
    facts["shares_t"] = 150_000_000.0  # dilution
    facts["ca_t"] = 10_000_000.0      # current ratio down
    facts["ca_t1"] = 28_000_000.0
    facts["gross_profit_t"] = 20_000_000.0  # margin down
    result = compute_piotroski(facts)
    assert result is not None
    assert result["piotroski_f"] <= 2


def test_compute_accruals_healthy():
    facts = _healthy_facts()
    result = compute_accruals(facts)
    assert result is not None
    # CFO > NI → negative accruals_ratio (cash-rich quality indicator)
    assert result["accruals_ratio"] < 0
    assert result["sloan_ratio"] is not None


def test_compute_accruals_missing_cfo():
    facts = _healthy_facts()
    facts["cfo_t"] = None
    result = compute_accruals(facts)
    assert result is None


# ---------------------------------------------------------------------------
# Interpretation tests
# ---------------------------------------------------------------------------

def test_interpret_manipulation_flag():
    assert _interpret(True, 8, -0.05) == "manipulation_flag"


def test_interpret_high_quality():
    assert _interpret(False, 7, -0.05) == "high_quality"


def test_interpret_low_quality_piotroski():
    assert _interpret(False, 2, 0.01) == "low_quality"


def test_interpret_low_quality_accruals():
    assert _interpret(False, 5, 0.10) == "low_quality"


def test_interpret_medium_quality():
    assert _interpret(False, 5, 0.01) == "medium_quality"


# ---------------------------------------------------------------------------
# DB-backed tests
# ---------------------------------------------------------------------------

def test_run_forensic_signals_insufficient_data(db_engine, monkeypatch):
    """Symbol with no company_facts → data_quality='insufficient', no crash."""
    monkeypatch.setattr("app.engines.forensic_signals.get_engine", lambda: db_engine)
    result = run_forensic_signals(["ZZZNONE"])
    assert result["ok"] is True
    # Row should still be persisted with data_quality='insufficient'
    row = fetch_forensic_signals("ZZZNONE")
    assert row is not None
    assert row["data_quality"] == "insufficient"


def test_fetch_forensic_signals_missing(db_engine, monkeypatch):
    """Unknown symbol → None."""
    monkeypatch.setattr("app.engines.forensic_signals.get_engine", lambda: db_engine)
    result = fetch_forensic_signals("UNKNOWN123")
    assert result is None


def test_run_forensic_signals_basic(db_engine, monkeypatch):
    """Symbol with two years of XBRL data → full computation succeeds."""
    monkeypatch.setattr("app.engines.forensic_signals.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        _seed_two_years(conn, "TESTCO")

    result = run_forensic_signals(["TESTCO"])
    assert result["ok"] is True
    assert result["count"] == 1
    assert result["errors"] == 0

    row = fetch_forensic_signals("TESTCO")
    assert row is not None
    assert row["piotroski_f"] is not None
    assert 0 <= row["piotroski_f"] <= 9
    assert row["beneish_m"] is not None
    assert row["interpretation"] in ("high_quality", "medium_quality", "low_quality", "manipulation_flag")
    assert row["data_quality"] in ("full", "partial")


def test_run_forensic_signals_empty_symbols(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.forensic_signals.get_engine", lambda: db_engine)
    result = run_forensic_signals([])
    assert result["ok"] is True
    assert result["count"] == 0


def test_forensic_disabled_skips(db_engine, monkeypatch):
    """FORENSIC_SIGNALS_ENABLED=False → skipped=True, no DB writes."""
    monkeypatch.setattr("app.engines.forensic_signals.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.forensic_signals.FORENSIC_SIGNALS_ENABLED", False)
    result = run_forensic_signals(["AAPL"])
    assert result.get("skipped") is True
    assert result["ok"] is True
