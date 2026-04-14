"""Tests for Lead Analyst tool registry (analyst_tools.py).

Covers P1 (sector DCF bypass) and P3 (consensus anchoring + forward P/E).
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from unittest.mock import patch

from app.migrations.runner import run_migrations
from app.engines.analyst_tools import (
    get_analyst_tool_definitions,
    run_analyst_tool,
    _infer_sector,
    _get_sector_median_pe,
    _get_sector_methods,
)


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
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


def _seed_facts(conn, symbol: str, years: int = 5, rev_base: float = 1e9):
    """Seed N years of annual company_facts."""
    for i in range(years):
        yr = 2019 + i
        pe = f"{yr}-12-31"
        rev = rev_base * (1.05 ** i)
        for concept, mult in [
            ("Revenues", 1.0),
            ("OperatingIncomeLoss", 0.20),
            ("DepreciationDepletionAndAmortization", 0.03),
            ("PaymentsToAcquirePropertyPlantAndEquipment", 0.04),
        ]:
            conn.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                "VALUES (:sym, :c, 'USD', :v, :pe, :fy, 'FY', '10-K')"
            ), {"sym": symbol, "c": concept, "v": rev * mult, "pe": pe, "fy": yr})
        conn.execute(text(
            "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
            "VALUES (:sym, 'CommonStockSharesOutstanding', 'shares', :v, :pe, :fy, 'FY', '10-K')"
        ), {"sym": symbol, "v": 1e7, "pe": pe, "fy": yr})
    conn.commit()


# ---------------------------------------------------------------------------
# Tool registry tests
# ---------------------------------------------------------------------------

def test_tool_definitions_returned():
    """Tool definitions should include all registered tools."""
    defs = get_analyst_tool_definitions()
    names = {d["name"] for d in defs}
    assert "select_framework" in names
    assert "run_custom_dcf" in names
    assert "finalize_report" in names


def test_unknown_tool_returns_error():
    """Unknown tool name should return error dict."""
    result = run_analyst_tool("nonexistent_tool", {})
    assert "error" in result


# ---------------------------------------------------------------------------
# P1: Sector DCF bypass
# ---------------------------------------------------------------------------

def test_dcf_sector_bypass_bank(db_engine):
    """Bank sector should bypass DCF and return sector_bypass status."""
    with db_engine.connect() as conn:
        _seed_facts(conn, "JPM")
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('JPM', 'Financial Services', 500e9, 200.0, '2024-01-01')"
        ))
        conn.commit()

        result = run_analyst_tool(
            "run_custom_dcf", {},
            symbol="JPM", conn=conn, db_engine=db_engine,
        )

    assert result.get("status") == "sector_bypass", f"Expected sector_bypass, got {result}"
    assert "recommended_methods" in result
    assert len(result["recommended_methods"]) > 0


def test_dcf_sector_bypass_reit(db_engine):
    """REIT sector should bypass DCF."""
    with db_engine.connect() as conn:
        _seed_facts(conn, "IRM")
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('IRM', 'Real Estate', 20e9, 100.0, '2024-01-01')"
        ))
        conn.commit()

        result = run_analyst_tool(
            "run_custom_dcf", {},
            symbol="IRM", conn=conn, db_engine=db_engine,
        )

    assert result.get("status") == "sector_bypass"


def test_dcf_no_bypass_for_tech(db_engine):
    """Technology sector should NOT bypass DCF — should run normally."""
    with db_engine.connect() as conn:
        _seed_facts(conn, "NVDA")
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('NVDA', 'Technology', 2000e9, 800.0, '2024-01-01')"
        ))
        conn.commit()

        result = run_analyst_tool(
            "run_custom_dcf", {},
            symbol="NVDA", conn=conn, db_engine=db_engine,
        )

    assert result.get("status") != "sector_bypass"
    assert "implied_price" in result


def test_dcf_sector_bypass_with_forward_pe(db_engine):
    """Bypassed sector should still get forward P/E if consensus available."""
    mock_consensus = {
        "ntm_eps_est": 15.0,
        "ntm_rev_est": 100e9,
    }

    with db_engine.connect() as conn:
        _seed_facts(conn, "BAC")
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('BAC', 'Financial Services', 300e9, 40.0, '2024-01-01')"
        ))
        conn.commit()

        with patch("app.engines.consensus_engine.fetch_consensus_signals", return_value=mock_consensus):
            # Need to re-import after patching
            from app.engines.analyst_tools import _handle_run_custom_dcf
            result = _handle_run_custom_dcf(
                {}, symbol="BAC", conn=conn, db_engine=db_engine,
            )

    assert result.get("status") == "sector_bypass"
    assert "forward_pe_valuation" in result
    fwd = result["forward_pe_valuation"]
    assert fwd["eps_ntm"] == 15.0
    assert fwd["implied_price"] > 0


# ---------------------------------------------------------------------------
# P3: Consensus anchoring + forward P/E cross-check
# ---------------------------------------------------------------------------

def test_dcf_consensus_anchoring(db_engine):
    """DCF should include forward P/E valuation when consensus is available."""
    mock_consensus = {
        "ntm_eps_est": 5.0,
        "ntm_rev_est": 50e9,
    }

    with db_engine.connect() as conn:
        _seed_facts(conn, "AAPL")
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('AAPL', 'Technology', 3000e9, 190.0, '2024-01-01')"
        ))
        conn.commit()

        with patch("app.engines.consensus_engine.fetch_consensus_signals", return_value=mock_consensus):
            from app.engines.analyst_tools import _handle_run_custom_dcf
            result = _handle_run_custom_dcf(
                {}, symbol="AAPL", conn=conn, db_engine=db_engine,
            )

    assert "forward_pe_valuation" in result
    fwd = result["forward_pe_valuation"]
    assert fwd["eps_ntm"] == 5.0
    assert fwd["sector_median_pe"] == 28.0  # Technology
    assert fwd["implied_price"] == 140.0  # 5 × 28


def test_dcf_no_consensus_still_works(db_engine):
    """DCF should work fine without consensus data."""
    with db_engine.connect() as conn:
        _seed_facts(conn, "NCON")
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('NCON', 'Industrials', 10e9, 50.0, '2024-01-01')"
        ))
        conn.commit()

        with patch("app.engines.consensus_engine.fetch_consensus_signals", return_value=None):
            from app.engines.analyst_tools import _handle_run_custom_dcf
            result = _handle_run_custom_dcf(
                {}, symbol="NCON", conn=conn, db_engine=db_engine,
            )

    assert "implied_price" in result
    assert "forward_pe_valuation" not in result


# ---------------------------------------------------------------------------
# Sector helper tests
# ---------------------------------------------------------------------------

def test_infer_sector_from_screen_results(db_engine):
    """_infer_sector should find sector from screen_results."""
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, run_ts) "
            "VALUES ('TST', 'Technology', '2024-01-01')"
        ))
        conn.commit()
        assert _infer_sector("TST", conn) == "Technology"


def test_infer_sector_fallback_enrichment(db_engine):
    """_infer_sector should fall back to symbol_enrichment."""
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO symbol_enrichment (symbol, sector) VALUES ('TST2', 'Healthcare')"
        ))
        conn.commit()
        assert _infer_sector("TST2", conn) == "Healthcare"


def test_get_sector_median_pe():
    """Sector P/E lookup should return known values or 18x default."""
    assert _get_sector_median_pe("Technology") == 28.0
    assert _get_sector_median_pe("Financial Services") == 12.0
    assert _get_sector_median_pe("Unknown Sector") == 18.0
    assert _get_sector_median_pe(None) == 18.0


def test_get_sector_methods_bank():
    """Bank sector should recommend P/B, excess return, dividend discount."""
    methods = _get_sector_methods("Financial Services")
    assert any("P/B" in m for m in methods)


def test_get_sector_methods_reit():
    """REIT sector should recommend P/FFO, NAV."""
    methods = _get_sector_methods("Real Estate")
    assert any("FFO" in m or "NAV" in m for m in methods)
