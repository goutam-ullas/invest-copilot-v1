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
    # implied_price may be at top-level (reliable DCF) or nested in dcf_raw (unreliable)
    has_dcf = "implied_price" in result or (result.get("dcf_raw") or {}).get("implied_price") is not None
    assert has_dcf, f"DCF should produce implied_price: {list(result.keys())}"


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


# ---------------------------------------------------------------------------
# P0: Cross-signal analysis — technical signals + net direction
# ---------------------------------------------------------------------------

def _seed_price_history(conn, symbol: str, num_days: int = 300, base_price: float = 100.0):
    """Seed market_price_daily with synthetic price data for technical signal computation."""
    from datetime import date, timedelta
    import math
    start = date(2025, 1, 1)
    for i in range(num_days):
        d = start + timedelta(days=i)
        # Gentle uptrend with some noise
        price = base_price * (1 + 0.0003 * i + 0.02 * math.sin(i * 0.1))
        conn.execute(text(
            "INSERT INTO market_price_daily (symbol, region, ts, close, volume) "
            "VALUES (:sym, 'us', :ts, :c, 100000)"
        ), {"sym": symbol, "ts": str(d), "c": round(price, 2)})


def test_cross_signal_includes_technical_signals(db_engine):
    """cross_signal_analysis should populate RSI, momentum, MA cross from price history."""
    with db_engine.connect() as conn:
        _seed_price_history(conn, "TECH", num_days=300)
        conn.commit()

        result = run_analyst_tool(
            "cross_signal_analysis", {"focus_areas": ["full_confluence"]},
            symbol="TECH", conn=conn, db_engine=db_engine,
        )

    avail = result["signals_available"]
    assert "rsi_14" in avail, f"rsi_14 missing from signals_available: {avail}"
    assert "price_momentum_3m" in avail or "price_momentum_6m" in avail, \
        f"momentum missing from signals_available: {avail}"


def test_cross_signal_net_direction_present(db_engine):
    """cross_signal_analysis should return net_signal_direction."""
    with db_engine.connect() as conn:
        # Seed strong quality signals → expect bullish direction
        conn.execute(text(
            "INSERT INTO forensic_signals (symbol, piotroski_f, beneish_flag, "
            "beneish_m, accruals_ratio, run_ts) "
            "VALUES ('BULL', 8, FALSE, -3.0, 0.02, '2025-01-01')"
        ))
        conn.execute(text(
            "INSERT INTO insider_signals (symbol, net_buy_90d_usd, run_ts) "
            "VALUES ('BULL', 500000, '2025-01-01')"
        ))
        _seed_price_history(conn, "BULL", num_days=300)
        conn.commit()

        result = run_analyst_tool(
            "cross_signal_analysis", {},
            symbol="BULL", conn=conn, db_engine=db_engine,
        )

    assert "net_signal_direction" in result
    nsd = result["net_signal_direction"]
    assert nsd["direction"] in ("bullish", "bearish", "mixed")
    assert isinstance(nsd["score"], float)
    assert isinstance(nsd["bullish_patterns"], int)
    assert isinstance(nsd["bearish_patterns"], int)


def test_cross_signal_forensic_clean_bill_triggers(db_engine):
    """Forensic clean bill pattern should trigger with clean signals."""
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO forensic_signals (symbol, piotroski_f, beneish_flag, "
            "beneish_m, accruals_ratio, run_ts) "
            "VALUES ('CLN', 8, FALSE, -3.0, 0.03, '2025-01-01')"
        ))
        conn.commit()

        result = run_analyst_tool(
            "cross_signal_analysis", {},
            symbol="CLN", conn=conn, db_engine=db_engine,
        )

    pattern_ids = [p["id"] for p in result["patterns_detected"]]
    assert "forensic_clean_bill" in pattern_ids, \
        f"forensic_clean_bill not detected. Detected: {pattern_ids}"


# ---------------------------------------------------------------------------
# P1: Blended valuation in run_custom_dcf
# ---------------------------------------------------------------------------

def test_dcf_blended_valuation_present(db_engine):
    """run_custom_dcf should include blended_valuation when multiple methods available."""
    with db_engine.connect() as conn:
        _seed_facts(conn, "BLV")
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('BLV', 'Technology', 50e9, 100.0, '2024-01-01')"
        ))
        # Seed sell-side target
        conn.execute(text(
            "INSERT INTO sell_side_ratings (symbol, target_mean, buy_count, hold_count, "
            "sell_count, run_ts) VALUES ('BLV', 120.0, 10, 5, 1, '2024-01-01')"
        ))
        conn.commit()

        with patch("app.engines.consensus_engine.fetch_consensus_signals", return_value={
            "ntm_eps_est": 5.0, "ntm_rev_est": 10e9,
        }):
            from app.engines.analyst_tools import _handle_run_custom_dcf
            result = _handle_run_custom_dcf(
                {}, symbol="BLV", conn=conn, db_engine=db_engine,
            )

    assert "blended_valuation" in result, f"blended_valuation missing: {result.keys()}"
    bv = result["blended_valuation"]
    assert bv["blended_target"] is not None
    assert bv["blended_target"] > 0
    assert bv["methods_count"] >= 2  # At least DCF + forward P/E or sell-side
    assert bv["confidence"] in ("high", "moderate", "low")


def test_dcf_blended_excludes_unreliable_dcf(db_engine):
    """Blended valuation should exclude DCF when ratio is far from 1.0."""
    with db_engine.connect() as conn:
        _seed_facts(conn, "BAD")
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('BAD', 'Technology', 100e9, 200.0, '2024-01-01')"
        ))
        # Seed sell-side target near market price
        conn.execute(text(
            "INSERT INTO sell_side_ratings (symbol, target_mean, buy_count, hold_count, "
            "sell_count, run_ts) VALUES ('BAD', 210.0, 8, 3, 0, '2024-01-01')"
        ))
        conn.commit()

        with patch("app.engines.consensus_engine.fetch_consensus_signals", return_value={
            "ntm_eps_est": 8.0, "ntm_rev_est": 20e9,
        }):
            from app.engines.analyst_tools import _handle_run_custom_dcf
            result = _handle_run_custom_dcf(
                {}, symbol="BAD", conn=conn, db_engine=db_engine,
            )

    # POLICY CHANGE (2026-08-27): a DCF is no longer dropped for disagreeing
    # with the market. The old rule zeroed its weight outside 0.4x-2.5x of
    # price — i.e. it counted for nothing in exactly the case a second opinion
    # exists for, which guaranteed the output tracked the market. Disagreement
    # is the product. A DCF is excluded only when it is not a usable number.
    if "blended_valuation" in result:
        bv = result["blended_valuation"]
        dcf_ratio = result.get("dcf_vs_market_ratio", 1.0)
        dcf_price = result.get("implied_price")
        if dcf_price and dcf_price > 0:
            assert bv["dcf_included"] is True, (
                f"a usable DCF (ratio={dcf_ratio}) must stay in the blend — "
                "distance from market price is not a reason to drop it"
            )
        else:
            assert bv["dcf_included"] is False, \
                "a DCF that produced no usable price must be excluded"


# ---------------------------------------------------------------------------
# P2: Framework injection
# ---------------------------------------------------------------------------

def test_get_framework_for_sector():
    """get_framework_for_sector should return known frameworks for mapped sectors."""
    from app.engines.analyst_tools import get_framework_for_sector
    fw = get_framework_for_sector("Technology")
    assert fw is not None
    assert "primary_frameworks" in fw

    fw_bank = get_framework_for_sector("Financial Services")
    assert fw_bank is not None
    assert any("book" in f or "excess" in f for f in fw_bank["primary_frameworks"])

    assert get_framework_for_sector(None) is None


def test_system_prompt_includes_framework():
    """System prompt should include pre-selected framework when sector provided."""
    from app.engines.lead_analyst import _build_system_prompt
    from app.engines.analyst_tools import get_framework_for_sector

    fw = get_framework_for_sector("Technology")
    prompt = _build_system_prompt(
        sector="Technology", price=100.0, market_cap=50e9,
        calibration_context=None, max_iterations=12,
        framework_hint=fw,
    )
    assert "Pre-Selected Valuation Framework" in prompt
    assert "Technology" in prompt


def test_system_prompt_no_framework_when_none():
    """System prompt should not crash when no framework hint."""
    from app.engines.lead_analyst import _build_system_prompt

    prompt = _build_system_prompt(
        sector=None, price=None, market_cap=None,
        calibration_context=None, max_iterations=12,
        framework_hint=None,
    )
    assert "Pre-Selected Valuation Framework" not in prompt
    assert "Unknown" in prompt


# ---------------------------------------------------------------------------
# Bug fix: map_verdict_to_debate_format conviction field name
# ---------------------------------------------------------------------------

def test_map_verdict_conviction_score_key():
    """map_verdict_to_debate_format must output conviction_score, not conviction."""
    from app.engines.lead_analyst import map_verdict_to_debate_format

    verdict = {
        "view": "BUY",
        "conviction_score": 75,
        "quality_adjustment": 5,
        "thesis": "Strong buy thesis",
        "risks": ["risk1"],
    }
    mapped = map_verdict_to_debate_format(verdict)

    # Must use conviction_score (matching debate_agent output format)
    assert "conviction_score" in mapped, f"Missing conviction_score key: {mapped.keys()}"
    assert mapped["conviction_score"] == 75
    # BUY -> POSITIVE
    assert mapped["analyst_view"] == "POSITIVE"


def test_map_verdict_sell_to_negative():
    """SELL should map to NEGATIVE."""
    from app.engines.lead_analyst import map_verdict_to_debate_format

    verdict = {"view": "SELL", "conviction_score": 72}
    mapped = map_verdict_to_debate_format(verdict)
    assert mapped["analyst_view"] == "NEGATIVE"
    assert mapped["conviction_score"] == 72


def test_map_verdict_native_positive():
    """Native POSITIVE view should pass through without legacy mapping."""
    from app.engines.lead_analyst import map_verdict_to_debate_format

    verdict = {"view": "POSITIVE", "conviction_score": 80}
    mapped = map_verdict_to_debate_format(verdict)
    assert mapped["analyst_view"] == "POSITIVE"
    assert mapped["conviction_score"] == 80


def test_map_verdict_native_negative():
    """Native NEGATIVE view should pass through without legacy mapping."""
    from app.engines.lead_analyst import map_verdict_to_debate_format

    verdict = {"view": "NEGATIVE", "conviction_score": 65}
    mapped = map_verdict_to_debate_format(verdict)
    assert mapped["analyst_view"] == "NEGATIVE"
    assert mapped["conviction_score"] == 65


def test_map_verdict_native_neutral():
    """Native NEUTRAL view should pass through without legacy mapping."""
    from app.engines.lead_analyst import map_verdict_to_debate_format

    verdict = {"view": "NEUTRAL", "conviction_score": 50}
    mapped = map_verdict_to_debate_format(verdict)
    assert mapped["analyst_view"] == "NEUTRAL"
    assert mapped["conviction_score"] == 50


# ---------------------------------------------------------------------------
# Bug fix: blend_analyst_verdict reads correct conviction field
# ---------------------------------------------------------------------------

def test_blend_verdict_debate_reads_conviction_score():
    """Traditional debate: blend_analyst_verdict blends conviction with quant score."""
    from app.engines.analyst_modules.evidence import blend_analyst_verdict

    verdict = {
        "analyst_view": "POSITIVE",
        "conviction_score": 80,
        "quality_adjustment": 5,
        "thesis": "Strong thesis",
        "risks": ["r1"],
        "catalysts": [],
        # No debate.type = "lead_analyst" → traditional debate path
    }
    checklist = {}
    result = blend_analyst_verdict(
        verdict=verdict,
        quant_briefing=None,
        facts_out=None,
        checklist=checklist,
        merged_signals={},
        score_from_signals=lambda sigs: (50.0, "NEUTRAL"),
        heuristic_fallback=lambda **kw: {},
        filter_quotes=lambda quotes, **kw: [],
        json_safe=lambda x: x,
        symbol="TEST",
    )
    # With conviction 80 and POSITIVE, view should be POSITIVE (80 >= 65)
    assert result["view"] == "POSITIVE"
    # Traditional debate: blended score (0.5 * 50 + 0.5 * 80 = 65)
    assert result["score"] > 60, f"Score should be >60, got {result['score']}"
    assert checklist.get("blend_mode") == "blended"


def test_blend_verdict_debate_high_conviction_sell():
    """Traditional debate: high-conviction NEGATIVE should produce NEGATIVE view."""
    from app.engines.analyst_modules.evidence import blend_analyst_verdict

    verdict = {
        "analyst_view": "NEGATIVE",
        "conviction_score": 75,
        "quality_adjustment": -5,
        "thesis": "Overvalued",
        "risks": [],
        "catalysts": [],
    }
    result = blend_analyst_verdict(
        verdict=verdict,
        quant_briefing=None,
        facts_out=None,
        checklist={},
        merged_signals={},
        score_from_signals=lambda sigs: (50.0, "NEUTRAL"),
        heuristic_fallback=lambda **kw: {},
        filter_quotes=lambda quotes, **kw: [],
        json_safe=lambda x: x,
        symbol="TEST",
    )
    # 75 >= 65 and NEGATIVE → should be NEGATIVE
    assert result["view"] == "NEGATIVE", f"Expected NEGATIVE, got {result['view']}"


# ---------------------------------------------------------------------------
# Lead Analyst passthrough: no blend, conviction flows directly
# ---------------------------------------------------------------------------

def test_blend_lead_analyst_passthrough():
    """Lead Analyst verdict should pass through without blending."""
    from app.engines.analyst_modules.evidence import blend_analyst_verdict

    verdict = {
        "analyst_view": "POSITIVE",
        "conviction_score": 75,
        "quality_adjustment": 5,
        "thesis": "Strong buy based on DCF, comps, and cross-signal analysis",
        "risks": ["execution risk"],
        "catalysts": ["earnings beat"],
        "debate": {"type": "lead_analyst", "verdict": {}},
    }
    checklist = {}
    result = blend_analyst_verdict(
        verdict=verdict,
        quant_briefing=None,
        facts_out=None,
        checklist=checklist,
        merged_signals={},
        score_from_signals=lambda sigs: (40.0, "NEUTRAL"),  # Low quant score
        heuristic_fallback=lambda **kw: {},
        filter_quotes=lambda quotes, **kw: [],
        json_safe=lambda x: x,
        symbol="TEST",
    )
    # Lead Analyst: conviction passes through directly (not blended with 40)
    assert result["score"] == 75, f"Expected 75, got {result['score']}"
    assert result["view"] == "POSITIVE"
    assert checklist.get("blend_mode") == "passthrough"
    assert checklist.get("lead_analyst_used") is True
    assert "lead_analyst" in result["sources_used"]


def test_blend_lead_analyst_sell_passthrough():
    """Lead Analyst SELL should pass through as NEGATIVE with full conviction."""
    from app.engines.analyst_modules.evidence import blend_analyst_verdict

    verdict = {
        "analyst_view": "NEGATIVE",
        "conviction_score": 72,
        "quality_adjustment": -5,
        "thesis": "Overvalued per DCF and comps",
        "risks": [],
        "catalysts": [],
        "debate": {"type": "lead_analyst", "verdict": {}},
    }
    checklist = {}
    result = blend_analyst_verdict(
        verdict=verdict,
        quant_briefing=None,
        facts_out=None,
        checklist=checklist,
        merged_signals={},
        score_from_signals=lambda sigs: (60.0, "POSITIVE"),  # High quant score
        heuristic_fallback=lambda **kw: {},
        filter_quotes=lambda quotes, **kw: [],
        json_safe=lambda x: x,
        symbol="TEST",
    )
    # Lead Analyst SELL with 72 conviction → NEGATIVE, not diluted by quant 60
    assert result["score"] == 72, f"Expected 72, got {result['score']}"
    assert result["view"] == "NEGATIVE"
    assert checklist.get("blend_mode") == "passthrough"


def test_blend_lead_analyst_hold_passthrough():
    """Lead Analyst HOLD should pass through as NEUTRAL."""
    from app.engines.analyst_modules.evidence import blend_analyst_verdict

    verdict = {
        "analyst_view": "NEUTRAL",
        "conviction_score": 55,
        "quality_adjustment": 0,
        "thesis": "Fair value",
        "risks": ["macro"],
        "catalysts": [],
        "debate": {"type": "lead_analyst", "verdict": {}},
    }
    result = blend_analyst_verdict(
        verdict=verdict,
        quant_briefing=None,
        facts_out=None,
        checklist={},
        merged_signals={},
        score_from_signals=lambda sigs: (70.0, "POSITIVE"),  # High quant
        heuristic_fallback=lambda **kw: {},
        filter_quotes=lambda quotes, **kw: [],
        json_safe=lambda x: x,
        symbol="TEST",
    )
    # NEUTRAL passes through directly — not overridden by high quant score
    assert result["score"] == 55
    assert result["view"] == "NEUTRAL"


# ---------------------------------------------------------------------------
# P0: cross_signal_analysis — short_interest_pct + technical signals
# ---------------------------------------------------------------------------

def test_cross_signal_extracts_short_interest(db_engine):
    """cross_signal_analysis should read short_interest_pct from insider_signals."""
    with db_engine.begin() as conn:
        # Seed insider_signals with short_interest_pct
        conn.execute(text(
            "INSERT INTO insider_signals "
            "(symbol, region, run_ts, net_buy_90d_usd, short_interest_pct) "
            "VALUES ('AAPL', 'us', '2024-06-01', 500000, 0.08)"
        ))
        # Seed forensic_signals
        conn.execute(text(
            "INSERT INTO forensic_signals "
            "(symbol, region, run_ts, piotroski_f, beneish_flag, accruals_ratio) "
            "VALUES ('AAPL', 'us', '2024-06-01', 7, 0, 0.02)"
        ))

    with db_engine.connect() as conn:
        result = run_analyst_tool(
            "cross_signal_analysis",
            {"focus_areas": ["full_confluence"]},
            symbol="AAPL", conn=conn, db_engine=db_engine,
        )

    assert "short_interest_pct" in result["signals_available"], (
        f"short_interest_pct missing from signals: {result['signals_available']}"
    )


def test_cross_signal_technical_signals(db_engine):
    """cross_signal_analysis should compute RSI/momentum from price history."""
    import random
    from datetime import date, timedelta
    random.seed(42)
    with db_engine.begin() as conn:
        # Seed 200 days of price history with unique dates
        base = 100.0
        start = date(2023, 6, 1)
        for i in range(200):
            d = start + timedelta(days=i)
            price = base + i * 0.3 + random.uniform(-2, 2)
            conn.execute(text(
                "INSERT INTO market_price_daily (symbol, region, ts, close, volume) "
                "VALUES ('TECH', 'us', :ts, :p, 1000000)"
            ), {"ts": d.isoformat(), "p": price})

    with db_engine.connect() as conn:
        result = run_analyst_tool(
            "cross_signal_analysis",
            {"focus_areas": ["full_confluence"]},
            symbol="TECH", conn=conn, db_engine=db_engine,
        )

    sigs = result["signals_available"]
    assert "rsi_14" in sigs, f"rsi_14 missing: {sigs}"
    assert "price_momentum_3m" in sigs, f"price_momentum_3m missing: {sigs}"
    assert "net_signal_direction" in result


def test_cross_signal_net_direction(db_engine):
    """Net signal direction should aggregate bullish/bearish patterns."""
    with db_engine.begin() as conn:
        # Seed signals that trigger forensic_clean_bill (bullish)
        conn.execute(text(
            "INSERT INTO forensic_signals "
            "(symbol, region, run_ts, piotroski_f, beneish_flag, accruals_ratio) "
            "VALUES ('BULL', 'us', '2024-06-01', 8, 0, 0.02)"
        ))

    with db_engine.connect() as conn:
        result = run_analyst_tool(
            "cross_signal_analysis", {},
            symbol="BULL", conn=conn, db_engine=db_engine,
        )

    nsd = result["net_signal_direction"]
    assert "direction" in nsd
    assert "score" in nsd
    assert "bullish_patterns" in nsd
    # forensic_clean_bill should fire (piotroski>=7, beneish==False, accruals<0.05)
    pattern_ids = [p["id"] for p in result["patterns_detected"]]
    assert "forensic_clean_bill" in pattern_ids, f"Expected forensic_clean_bill, got {pattern_ids}"


# ---------------------------------------------------------------------------
# P1: Blended valuation — unreliable DCF restructuring
# ---------------------------------------------------------------------------

def test_dcf_unreliable_restructures_output(db_engine):
    """When DCF is unreliable, implied_price should move to dcf_raw and
    recommended_fair_value should be set from blended target."""
    with db_engine.connect() as conn:
        _seed_facts(conn, "XTEST", years=5, rev_base=5e9)
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('XTEST', 'Technology', 100e9, 200.0, '2024-01-01')"
        ))
        # Seed consensus for forward PE
        conn.execute(text(
            "INSERT INTO consensus_estimates "
            "(symbol, region, eps_est_mean, rev_est_mean, period_end, fetched_at) "
            "VALUES ('XTEST', 'us', 8.0, 50e9, '2027-12-31', '2026-04-01')"
        ))
        # Seed sell-side target
        conn.execute(text(
            "INSERT INTO sell_side_ratings "
            "(symbol, region, target_mean, consensus_rating, run_ts) "
            "VALUES ('XTEST', 'us', 250.0, 4.0, '2024-06-01')"
        ))
        conn.commit()

        result = run_analyst_tool(
            "run_custom_dcf", {},
            symbol="XTEST", conn=conn, db_engine=db_engine,
        )

    # The DCF for simple test data is often unreliable (ratio far from 1.0)
    if result.get("dcf_raw"):
        # Unreliable DCF was restructured
        assert "implied_price" not in result, "implied_price should be moved to dcf_raw"
        assert result["dcf_raw"]["status"] == "excluded_unreliable"
        assert result.get("recommended_fair_value") is not None
        assert result.get("blended_valuation") is not None
        assert result["blended_valuation"]["methods_count"] >= 1
    else:
        # DCF was reliable — blended should still exist with DCF included
        assert result.get("blended_valuation") is not None


def test_dcf_blended_includes_sell_side(db_engine):
    """Blended valuation should include sell-side consensus when available."""
    with db_engine.connect() as conn:
        _seed_facts(conn, "SST", years=5, rev_base=2e9)
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('SST', 'Technology', 50e9, 150.0, '2024-01-01')"
        ))
        conn.execute(text(
            "INSERT INTO consensus_estimates "
            "(symbol, region, eps_est_mean, rev_est_mean, period_end, fetched_at) "
            "VALUES ('SST', 'us', 6.0, 20e9, '2027-12-31', '2026-04-01')"
        ))
        conn.execute(text(
            "INSERT INTO sell_side_ratings "
            "(symbol, region, target_mean, consensus_rating, run_ts) "
            "VALUES ('SST', 'us', 180.0, 4.2, '2024-06-01')"
        ))
        conn.commit()

        result = run_analyst_tool(
            "run_custom_dcf", {},
            symbol="SST", conn=conn, db_engine=db_engine,
        )

    bv = result.get("blended_valuation")
    assert bv is not None, f"No blended_valuation in result: {list(result.keys())}"
    method_names = [m["method"] for m in bv.get("methods", [])]
    assert "Sell-side consensus" in method_names, f"Sell-side missing: {method_names}"


# ---------------------------------------------------------------------------
# Item 1: PEG valuation (replaces growth-adjusted forward PE)
# ---------------------------------------------------------------------------

def test_peg_high_growth(db_engine, monkeypatch):
    """High-growth company should get PEG valuation with undervalued signal."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_facts(conn, "GROW", years=5, rev_base=2e9)
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('GROW', 'Technology', 80e9, 200.0, '2024-01-01')"
        ))
        # Forward EPS = 10.0, trailing EPS from _seed_facts ≈ base EPS growing 5%/yr
        # We need trailing EPS in company_facts.  _seed_facts seeds revenue but
        # we need explicit EPS.  Seed a trailing EPS of 7.0 → growth = (10/7-1)*100 = 42.9%
        conn.execute(text(
            "INSERT INTO company_facts "
            "(symbol, concept, unit, value, period_end, fy, fp, form) "
            "VALUES ('GROW', 'EarningsPerShareDiluted', 'USD/shares', 7.0, "
            "'2025-12-31', '2025', 'FY', '10-K')"
        ))
        conn.execute(text(
            "INSERT INTO consensus_estimates "
            "(symbol, region, eps_est_mean, rev_est_mean, period_end, fetched_at) "
            "VALUES ('GROW', 'us', 10.0, 3e9, '2027-12-31', '2026-04-01')"
        ))
        conn.commit()

        result = run_analyst_tool(
            "run_custom_dcf", {},
            symbol="GROW", conn=conn, db_engine=db_engine,
        )

    fpe = result.get("forward_pe_valuation", {})
    assert fpe.get("peg_ratio") is not None, f"No peg_ratio: {fpe}"
    assert fpe.get("peg_fair_price") is not None
    assert fpe["eps_growth_pct"] > 5, f"Expected meaningful growth: {fpe['eps_growth_pct']}"
    # PEG fair price = eps_fwd * eps_growth_pct = 10 * 42.9 = 429
    assert fpe["peg_fair_price"] > 200, f"PEG fair price should exceed market: {fpe['peg_fair_price']}"


def test_peg_low_growth_excluded(db_engine, monkeypatch):
    """Low-growth company (≤5% EPS growth) should NOT get PEG valuation."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_facts(conn, "SLOW", years=5, rev_base=2e9)
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('SLOW', 'Technology', 50e9, 100.0, '2024-01-01')"
        ))
        # Trailing EPS 4.8, forward 5.0 → growth = 4.2% → below 5% threshold
        conn.execute(text(
            "INSERT INTO company_facts "
            "(symbol, concept, unit, value, period_end, fy, fp, form) "
            "VALUES ('SLOW', 'EarningsPerShareDiluted', 'USD/shares', 4.8, "
            "'2025-12-31', '2025', 'FY', '10-K')"
        ))
        conn.execute(text(
            "INSERT INTO consensus_estimates "
            "(symbol, region, eps_est_mean, rev_est_mean, period_end, fetched_at) "
            "VALUES ('SLOW', 'us', 5.0, 2.5e9, '2027-12-31', '2026-04-01')"
        ))
        conn.commit()

        result = run_analyst_tool(
            "run_custom_dcf", {},
            symbol="SLOW", conn=conn, db_engine=db_engine,
        )

    fpe = result.get("forward_pe_valuation", {})
    assert fpe.get("peg_ratio") is None, (
        f"Low-growth should not have peg_ratio but got {fpe.get('peg_ratio')}"
    )
    assert fpe.get("peg_fair_price") is None


def test_peg_signal_categories(db_engine, monkeypatch):
    """PEG signal should be 'undervalued' (<1.0), 'fair' (1.0-1.5), 'expensive' (>1.5)."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_facts(conn, "PEGS", years=5, rev_base=2e9)
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('PEGS', 'Technology', 80e9, 100.0, '2024-01-01')"
        ))
        # trailing EPS = 5.0, forward EPS = 10.0 → growth = 100%
        # current fwd PE = 100/10 = 10.  PEG = 10/100 = 0.10 → undervalued
        conn.execute(text(
            "INSERT INTO company_facts "
            "(symbol, concept, unit, value, period_end, fy, fp, form) "
            "VALUES ('PEGS', 'EarningsPerShareDiluted', 'USD/shares', 5.0, "
            "'2025-12-31', '2025', 'FY', '10-K')"
        ))
        conn.execute(text(
            "INSERT INTO consensus_estimates "
            "(symbol, region, eps_est_mean, rev_est_mean, period_end, fetched_at) "
            "VALUES ('PEGS', 'us', 10.0, 3e9, '2027-12-31', '2026-04-01')"
        ))
        conn.commit()

        result = run_analyst_tool(
            "run_custom_dcf", {},
            symbol="PEGS", conn=conn, db_engine=db_engine,
        )

    fpe = result.get("forward_pe_valuation", {})
    assert fpe.get("peg_signal") == "undervalued", f"Expected undervalued, got {fpe.get('peg_signal')}"
    assert fpe["peg_ratio"] < 1.0


def test_peg_used_in_blend(db_engine, monkeypatch):
    """Blended valuation should include PEG fair value as separate method."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_facts(conn, "BLND", years=5, rev_base=2e9)
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('BLND', 'Technology', 80e9, 200.0, '2024-01-01')"
        ))
        # trailing EPS 7.0, forward 10.0 → 42.9% growth → PEG kicks in
        conn.execute(text(
            "INSERT INTO company_facts "
            "(symbol, concept, unit, value, period_end, fy, fp, form) "
            "VALUES ('BLND', 'EarningsPerShareDiluted', 'USD/shares', 7.0, "
            "'2025-12-31', '2025', 'FY', '10-K')"
        ))
        conn.execute(text(
            "INSERT INTO consensus_estimates "
            "(symbol, region, eps_est_mean, rev_est_mean, period_end, fetched_at) "
            "VALUES ('BLND', 'us', 10.0, 3e9, '2027-12-31', '2026-04-01')"
        ))
        conn.commit()

        result = run_analyst_tool(
            "run_custom_dcf", {},
            symbol="BLND", conn=conn, db_engine=db_engine,
        )

    bv = result.get("blended_valuation")
    assert bv is not None, f"No blended_valuation: {list(result.keys())}"
    method_names = [m["method"] for m in bv.get("methods", [])]
    assert "PEG fair value" in method_names, (
        f"Blend should include PEG fair value: {method_names}"
    )


# ---------------------------------------------------------------------------
# Item 2: Peer median EV/EBITDA fallback
# ---------------------------------------------------------------------------

def test_peer_median_fallback(db_engine):
    """When regression_implied_value is NULL, use peer median EV/EBITDA ratio."""
    with db_engine.connect() as conn:
        _seed_facts(conn, "PEER", years=5, rev_base=3e9)
        conn.execute(text(
            "INSERT INTO screen_results (symbol, sector, market_cap, price, run_ts) "
            "VALUES ('PEER', 'Technology', 60e9, 100.0, '2024-01-01')"
        ))
        conn.execute(text(
            "INSERT INTO consensus_estimates "
            "(symbol, region, eps_est_mean, rev_est_mean, period_end, fetched_at) "
            "VALUES ('PEER', 'us', 5.0, 30e9, '2027-12-31', '2026-04-01')"
        ))
        # Seed comps_analysis with NULL regression but valid peer/subject multiples
        # peer_median = 18x EV/EBITDA, subject = 15x → implied = 100 * (18/15) = $120
        conn.execute(text(
            "INSERT INTO comps_analysis "
            "(symbol, region, run_ts, peer_median_multiples, subject_multiples, "
            " regression_implied_value, valuation_band) "
            "VALUES ('PEER', 'us', '2024-06-01', "
            " '{\"ev_ebitda\": 18.0, \"ev_revenue\": 5.0}', "
            " '{\"ev_ebitda\": 15.0, \"ev_revenue\": 4.0}', "
            " NULL, 'cheap')"
        ))
        conn.commit()

        result = run_analyst_tool(
            "run_custom_dcf", {},
            symbol="PEER", conn=conn, db_engine=db_engine,
        )

    bv = result.get("blended_valuation")
    assert bv is not None, f"No blended_valuation: {list(result.keys())}"
    method_names = [m["method"] for m in bv.get("methods", [])]
    assert "Peer median EV/EBITDA" in method_names, (
        f"Peer median fallback missing: {method_names}"
    )
    # Check the implied price: 100 * (18/15) = 120
    peer_method = [m for m in bv["methods"] if m["method"] == "Peer median EV/EBITDA"][0]
    assert abs(peer_method["price"] - 120.0) < 1.0, f"Expected ~$120, got {peer_method['price']}"


# ---------------------------------------------------------------------------
# Phase 3: submit_valuation_scorecard (6-dimension — added `optionality`
# 2026-04-18 as symmetric counterpart to `risk`)
# ---------------------------------------------------------------------------

def test_scorecard_strong_positive():
    """4+ POSITIVE of 6 dimensions → strong POSITIVE view (rank 70-90)."""
    result = run_analyst_tool(
        "submit_valuation_scorecard",
        {
            "valuation": "POSITIVE",
            "quality": "POSITIVE",
            "momentum": "POSITIVE",
            "consensus": "POSITIVE",
            "risk": "NEUTRAL",
            "optionality": "NEUTRAL",
        },
    )
    assert result["suggested_view"] == "POSITIVE"
    assert "4 POSITIVE" in result["vote_summary"]
    assert int(result["suggested_rank_range"].split("-")[0]) >= 70


def test_scorecard_soft_positive():
    """3 POSITIVE + ≤1 NEGATIVE → soft POSITIVE (rank 60-80)."""
    result = run_analyst_tool(
        "submit_valuation_scorecard",
        {
            "valuation": "POSITIVE",
            "quality": "POSITIVE",
            "momentum": "POSITIVE",
            "consensus": "NEUTRAL",
            "risk": "NEUTRAL",
            "optionality": "NEUTRAL",
        },
    )
    assert result["suggested_view"] == "POSITIVE"
    lo, hi = [int(x) for x in result["suggested_rank_range"].split("-")]
    assert 60 <= lo and hi <= 80


def test_scorecard_strong_negative():
    """4+ NEGATIVE of 6 → strong NEGATIVE (rank 10-30)."""
    result = run_analyst_tool(
        "submit_valuation_scorecard",
        {
            "valuation": "NEGATIVE",
            "quality": "NEGATIVE",
            "momentum": "NEGATIVE",
            "consensus": "NEGATIVE",
            "risk": "POSITIVE",
            "optionality": "NEUTRAL",
        },
    )
    assert result["suggested_view"] == "NEGATIVE"
    assert "4 NEGATIVE" in result["vote_summary"]
    assert int(result["suggested_rank_range"].split("-")[1]) <= 30


def test_scorecard_soft_negative():
    """3 NEGATIVE + ≤1 POSITIVE → soft NEGATIVE (rank 20-40)."""
    result = run_analyst_tool(
        "submit_valuation_scorecard",
        {
            "valuation": "NEGATIVE",
            "quality": "NEGATIVE",
            "momentum": "NEGATIVE",
            "consensus": "NEUTRAL",
            "risk": "NEUTRAL",
            "optionality": "NEUTRAL",
        },
    )
    assert result["suggested_view"] == "NEGATIVE"


def test_scorecard_mixed_neutral():
    """Mixed signals without a majority → NEUTRAL."""
    result = run_analyst_tool(
        "submit_valuation_scorecard",
        {
            "valuation": "POSITIVE",
            "quality": "NEUTRAL",
            "momentum": "NEGATIVE",
            "consensus": "NEUTRAL",
            "risk": "NEUTRAL",
            "optionality": "NEUTRAL",
        },
    )
    assert result["suggested_view"] == "NEUTRAL"
    assert "instruction" in result


def test_scorecard_optionality_flips_marginal_to_positive():
    """The 6th dimension `optionality` should be able to move a
    marginal 2-pos case to POSITIVE. This is the whole reason we added
    it — secular-tailwind winners would previously get stuck at NEUTRAL
    because they can look average on valuation/quality/momentum but
    materially positive on forward optionality."""
    result = run_analyst_tool(
        "submit_valuation_scorecard",
        {
            "valuation": "POSITIVE",
            "quality": "POSITIVE",
            "momentum": "NEUTRAL",
            "consensus": "NEUTRAL",
            "risk": "NEUTRAL",
            "optionality": "POSITIVE",  # <-- the 3rd POSITIVE vote
        },
    )
    # 3 POS + 0 NEG → soft POSITIVE
    assert result["suggested_view"] == "POSITIVE"


def test_scorecard_optionality_negative_flips_bear():
    """Symmetric: HIGH disruption_flag → NEGATIVE optionality, which
    can flip a marginal 2-neg case to soft NEGATIVE."""
    result = run_analyst_tool(
        "submit_valuation_scorecard",
        {
            "valuation": "NEGATIVE",
            "quality": "NEGATIVE",
            "momentum": "NEUTRAL",
            "consensus": "NEUTRAL",
            "risk": "NEUTRAL",
            "optionality": "NEGATIVE",  # <-- 3rd NEGATIVE vote
        },
    )
    assert result["suggested_view"] == "NEGATIVE"


def test_scorecard_tool_registered():
    """submit_valuation_scorecard should be in the tool registry."""
    tools = get_analyst_tool_definitions()
    names = [t["name"] for t in tools]
    assert "submit_valuation_scorecard" in names


def test_scorecard_instruction_matches_view():
    """Instruction text should reference the suggested view."""
    result = run_analyst_tool(
        "submit_valuation_scorecard",
        {
            "valuation": "POSITIVE",
            "quality": "POSITIVE",
            "momentum": "POSITIVE",
            "consensus": "POSITIVE",
            "risk": "NEUTRAL",
        },
    )
    assert result["suggested_view"] == "POSITIVE"
    assert "POSITIVE" in result["instruction"]
    assert "High conviction" in result["conviction_guidance"] or "high" in result["conviction_guidance"].lower()


# ---------------------------------------------------------------------------
# Phase 5.5 — five professional-parity quick wins
# ---------------------------------------------------------------------------

def test_finalize_report_requires_variant_perception():
    """5.5a: variant_perception is a required field on finalize_report."""
    defs = get_analyst_tool_definitions()
    fr = next((d for d in defs if d["name"] == "finalize_report"), None)
    assert fr is not None
    props = fr["input_schema"].get("properties", {})
    req = fr["input_schema"].get("required", [])
    for fld in ("variant_perception", "risk_reward_ratio", "time_to_catalyst_days"):
        assert fld in props, f"{fld} missing from finalize_report properties"
    assert "variant_perception" in req, (
        "variant_perception must be in finalize_report.required"
    )


def test_run_reverse_dcf_registered():
    """5.5d: run_reverse_dcf must be in the tool catalog."""
    defs = get_analyst_tool_definitions()
    names = {d["name"] for d in defs}
    assert "run_reverse_dcf" in names
    rd = next(d for d in defs if d["name"] == "run_reverse_dcf")
    # Schema accepts optional current_price + wacc
    props = rd["input_schema"].get("properties", {})
    assert "current_price" in props
    assert "wacc" in props
    assert rd["input_schema"].get("required", []) == []  # all optional


def test_lead_analyst_signature_accepts_phase_5_5_context():
    """5.5c + 5.5e: run_lead_analyst signature must accept upcoming_catalysts
    + guidance_track_record (the LA call site in analyst.py passes them)."""
    import inspect
    from app.engines.lead_analyst import run_lead_analyst
    sig = inspect.signature(run_lead_analyst)
    assert "upcoming_catalysts" in sig.parameters
    assert "guidance_track_record" in sig.parameters
    # Both must default to None for backward compatibility
    assert sig.parameters["upcoming_catalysts"].default is None
    assert sig.parameters["guidance_track_record"].default is None


def test_get_upcoming_catalysts_returns_empty_on_missing_table():
    """5.5c: helper degrades gracefully when DB has no earnings_calendar row."""
    from sqlalchemy import create_engine, text as _t
    from app.engines.quant_briefing import get_upcoming_catalysts
    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as c:
        c.execute(_t(
            "CREATE TABLE earnings_calendar (symbol TEXT, report_date TEXT, "
            "period_type TEXT, period_end TEXT)"
        ))
    with eng.connect() as c:
        out = get_upcoming_catalysts("AAPL", c, limit=4)
    assert out == []


def test_get_upcoming_catalysts_returns_future_dates():
    """5.5c: helper returns rows shaped for the LA prompt with days_out."""
    from datetime import date, timedelta
    from sqlalchemy import create_engine, text as _t
    from app.engines.quant_briefing import get_upcoming_catalysts
    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as c:
        c.execute(_t(
            "CREATE TABLE earnings_calendar (symbol TEXT, report_date TEXT, "
            "period_type TEXT, period_end TEXT)"
        ))
        future = (date.today() + timedelta(days=14)).isoformat()
        c.execute(_t(
            "INSERT INTO earnings_calendar VALUES ('AAPL', :d, 'Q2', '2026-03-31')"
        ), {"d": future})
    with eng.connect() as c:
        out = get_upcoming_catalysts("AAPL", c, limit=4)
    assert len(out) == 1
    assert out[0]["date"] == future
    assert out[0]["type"] == "earnings"
    assert out[0]["days_out"] == 14


def test_get_guidance_track_record_classifies_quarters():
    """5.5e: helper aggregates beat/met/miss into reliability_score + band."""
    from sqlalchemy import create_engine, text as _t
    from app.engines.quant_briefing import get_guidance_track_record
    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as c:
        c.execute(_t(
            "CREATE TABLE earnings_events (symbol TEXT, report_date TEXT, "
            "actual_json TEXT, review_json TEXT, thesis_impact TEXT)"
        ))
        # 4 quarters: 3 beats + 1 miss → reliability 0.75 → MEDIUM band
        rows = [
            {"s": "AAPL", "d": "2026-01-31", "a": '{"beat_consensus": true}'},
            {"s": "AAPL", "d": "2025-10-31", "a": '{"beat_consensus": true}'},
            {"s": "AAPL", "d": "2025-07-31", "a": '{"beat_consensus": true}'},
            {"s": "AAPL", "d": "2025-04-30", "a": '{"beat_consensus": false}'},
        ]
        for r in rows:
            c.execute(_t(
                "INSERT INTO earnings_events (symbol, report_date, actual_json) "
                "VALUES (:s, :d, :a)"
            ), r)
    with eng.connect() as c:
        tr = get_guidance_track_record("AAPL", c, lookback_quarters=8)
    assert tr["quarters_evaluated"] == 4
    assert tr["n_beat"] == 3
    assert tr["n_miss"] == 1
    assert tr["reliability_score"] == 0.75
    assert tr["guidance_credibility_band"] == "MEDIUM"
    # 3 most recent are beats → streak = "3 consecutive beats"
    assert tr["recent_streak"] is not None
    assert "beat" in tr["recent_streak"]


def test_get_guidance_track_record_empty_returns_insufficient():
    """5.5e: zero-quarter case returns INSUFFICIENT band, not a crash."""
    from sqlalchemy import create_engine, text as _t
    from app.engines.quant_briefing import get_guidance_track_record
    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as c:
        c.execute(_t(
            "CREATE TABLE earnings_events (symbol TEXT, report_date TEXT, "
            "actual_json TEXT, review_json TEXT, thesis_impact TEXT)"
        ))
    with eng.connect() as c:
        tr = get_guidance_track_record("AAPL", c)
    assert tr["quarters_evaluated"] == 0
    assert tr["guidance_credibility_band"] == "INSUFFICIENT"


# ---------------------------------------------------------------------------
# Phase 6 — pre-batch upgrades
# ---------------------------------------------------------------------------

def test_get_guidance_track_record_reads_earnings_actuals_first():
    """6.0b: when earnings_actuals has data, it's preferred over earnings_events.

    Seeds 4 rows in earnings_actuals (3 beat + 1 miss) and conflicting
    rows in earnings_events (all beat) — assert helper picks earnings_actuals
    and returns data_source='earnings_actuals'.
    """
    from sqlalchemy import create_engine, text as _t
    from app.engines.quant_briefing import get_guidance_track_record
    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as c:
        c.execute(_t(
            "CREATE TABLE earnings_actuals (symbol TEXT, period_end TEXT, "
            "actual_eps REAL, estimated_eps REAL, surprise_pct REAL, "
            "surprise_dir TEXT)"
        ))
        c.execute(_t(
            "CREATE TABLE earnings_events (symbol TEXT, report_date TEXT, "
            "actual_json TEXT, review_json TEXT, thesis_impact TEXT)"
        ))
        # earnings_actuals: 3 beat + 1 miss → reliability 0.75 → MEDIUM
        for d, sd in [("2026-01-31", "beat"), ("2025-10-31", "beat"),
                      ("2025-07-31", "beat"), ("2025-04-30", "miss")]:
            c.execute(_t(
                "INSERT INTO earnings_actuals (symbol, period_end, surprise_dir) "
                "VALUES (:s, :d, :sd)"
            ), {"s": "AAPL", "d": d, "sd": sd})
        # Conflicting earnings_events rows that should be IGNORED.
        for d in ("2026-01-31", "2025-10-31", "2025-07-31", "2025-04-30"):
            c.execute(_t(
                "INSERT INTO earnings_events (symbol, report_date, actual_json) "
                "VALUES (:s, :d, :a)"
            ), {"s": "AAPL", "d": d, "a": '{"beat_consensus": true}'})
    with eng.connect() as c:
        tr = get_guidance_track_record("AAPL", c, lookback_quarters=8)
    assert tr["data_source"] == "earnings_actuals"
    assert tr["quarters_evaluated"] == 4
    assert tr["n_beat"] == 3
    assert tr["n_miss"] == 1
    assert tr["reliability_score"] == 0.75
    assert tr["guidance_credibility_band"] == "MEDIUM"


def test_get_guidance_track_record_reads_eps_beat_miss_review_field():
    """6.0b: legacy earnings_events fallback uses review_json.eps_beat_miss
    and the full thesis_impact value set written by process_earnings_actuals."""
    from sqlalchemy import create_engine, text as _t
    from app.engines.quant_briefing import get_guidance_track_record
    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as c:
        c.execute(_t(
            "CREATE TABLE earnings_events (symbol TEXT, report_date TEXT, "
            "actual_json TEXT, review_json TEXT, thesis_impact TEXT)"
        ))
        # Mix of review_json.eps_beat_miss and thesis_impact rows
        rows = [
            # Newest two via review_json.eps_beat_miss
            {"s": "X", "d": "2026-01", "a": '{"actual_eps": 1.0}',
             "rj": '{"eps_beat_miss": "beat"}', "ti": None},
            {"s": "X", "d": "2025-10", "a": '{"actual_eps": 0.9}',
             "rj": '{"eps_beat_miss": "in_line"}', "ti": None},
            # Older two via thesis_impact column ("strongly_confirms" → beat,
            # "thesis_broken" → miss)
            {"s": "X", "d": "2025-07", "a": '{"actual_eps": 0.8}',
             "rj": None, "ti": "strongly_confirms"},
            {"s": "X", "d": "2025-04", "a": '{"actual_eps": 0.7}',
             "rj": None, "ti": "thesis_broken"},
        ]
        for r in rows:
            c.execute(_t(
                "INSERT INTO earnings_events "
                "(symbol, report_date, actual_json, review_json, thesis_impact) "
                "VALUES (:s, :d, :a, :rj, :ti)"
            ), r)
    with eng.connect() as c:
        tr = get_guidance_track_record("X", c, lookback_quarters=8)
    assert tr["data_source"] == "earnings_events"
    assert tr["quarters_evaluated"] == 4
    assert tr["n_beat"] == 2     # one review_json + one thesis_impact
    assert tr["n_met"] == 1      # in_line
    assert tr["n_miss"] == 1     # thesis_broken
    assert tr["reliability_score"] == 0.75
    assert tr["guidance_credibility_band"] == "MEDIUM"


def test_consensus_delta_annotator_skips_priced_in_bear_items():
    """6.1c: when revision_momentum_90d < -3 AND consensus_priced_in=true,
    risks get _skipped_due_to_consensus=True before the LLM sees them."""
    from app.engines.assumptions_researcher import _annotate_consensus_suppression
    ctx = {
        "consensus": {"revision_momentum_90d": -5.0},  # negative → bear-aligned
        "forward_risks": {
            "technology_risk": [
                {"title": "A", "consensus_priced_in": True},   # should suppress
                {"title": "B", "consensus_priced_in": False},  # should NOT
            ],
            "regulatory_risk": [
                {"title": "C", "consensus_priced_in": True},   # should suppress
            ],
        },
        "forward_opportunities": {
            "demand_tailwind": [
                {"title": "D", "consensus_priced_in": True},   # bull, NOT suppressed (rev < +3)
            ],
        },
    }
    _annotate_consensus_suppression(ctx)
    assert ctx["forward_risks"]["technology_risk"][0]["_skipped_due_to_consensus"] is True
    assert "_skipped_due_to_consensus" not in ctx["forward_risks"]["technology_risk"][1]
    assert ctx["forward_risks"]["regulatory_risk"][0]["_skipped_due_to_consensus"] is True
    assert "_skipped_due_to_consensus" not in ctx["forward_opportunities"]["demand_tailwind"][0]


def test_consensus_delta_annotator_skips_priced_in_bull_items():
    """6.1c: when revision_momentum_90d > +3 AND consensus_priced_in=true,
    opportunities get suppressed (mirror of bear case)."""
    from app.engines.assumptions_researcher import _annotate_consensus_suppression
    ctx = {
        "consensus": {"revision_momentum_90d": 7.5},  # positive → bull-aligned
        "forward_risks": {
            "technology_risk": [
                {"title": "A", "consensus_priced_in": True},   # bear, NOT suppressed
            ],
        },
        "forward_opportunities": {
            "market_expansion": [
                {"title": "B", "consensus_priced_in": True},   # should suppress
                {"title": "C", "consensus_priced_in": False},  # should NOT
            ],
        },
    }
    _annotate_consensus_suppression(ctx)
    assert "_skipped_due_to_consensus" not in ctx["forward_risks"]["technology_risk"][0]
    assert ctx["forward_opportunities"]["market_expansion"][0]["_skipped_due_to_consensus"] is True
    assert "_skipped_due_to_consensus" not in ctx["forward_opportunities"]["market_expansion"][1]


def test_consensus_delta_annotator_noop_when_revision_missing():
    """6.1c: missing revision_momentum_90d is a safe no-op (no annotations)."""
    from app.engines.assumptions_researcher import _annotate_consensus_suppression
    ctx = {
        "consensus": {},  # no revision momentum
        "forward_risks": {
            "technology_risk": [
                {"title": "A", "consensus_priced_in": True},
            ],
        },
    }
    _annotate_consensus_suppression(ctx)
    assert "_skipped_due_to_consensus" not in ctx["forward_risks"]["technology_risk"][0]


def test_summarize_tool_results_captures_phase_6_blocks():
    """6.1b: _summarize_tool_results captures tornado, stress, reverse_dcf."""
    from app.integrations.openai_llm import _summarize_tool_results
    tool_results = {
        "run_tornado_analysis": {
            "baseline_price": 80.0,
            "shock_pct": 0.10,
            "top_sensitivity": "base_growth",
            "confidence_band_pct": 0.18,
            "interpretation": "growth dominates",
            "sensitivities_ranked": [
                {"assumption": "base_growth", "span_pct": 0.18},
                {"assumption": "wacc", "span_pct": 0.12},
            ],
        },
        "run_scenario_stress": {
            "summary": {
                "expected_price": 75.0,
                "risk_reward_ratio": 1.4,
                "upside_pct": 0.20,
                "downside_pct": 0.14,
                "probability_weights": {"bull": 0.3, "base": 0.5, "bear": 0.2},
            },
        },
        "run_reverse_dcf": {
            "implied_growth_5y": 0.18,
            "consensus_growth_ntm": 0.10,
            "implied_minus_consensus_bps": 800,
            "current_price": 80.0,
            "interpretation": "market prices in 8pp above consensus",
        },
    }
    summary = _summarize_tool_results(tool_results)
    # Tornado block
    assert "sensitivity_analysis" in summary
    sa = summary["sensitivity_analysis"]
    assert sa["top_sensitivity"] == "base_growth"
    assert sa["confidence_band_pct"] == 0.18
    assert len(sa["ranked"]) == 2
    # Stress summary block (Phase 5.5b risk/reward fields preserved)
    assert summary["stress_summary"]["risk_reward_ratio"] == 1.4
    assert summary["stress_summary"]["upside_pct"] == 0.20
    # Reverse DCF block
    assert summary["reverse_dcf"]["implied_minus_consensus_bps"] == 800


def test_blend_analyst_verdict_persists_phase_6_diagnostics():
    """6.1b: blend_analyst_verdict copies _tool_derived blocks into checklist."""
    from app.engines.analyst_modules.evidence import blend_analyst_verdict

    # Minimal verdict — _tool_derived is what Phase 6.1b reads.
    verdict = {
        "view": "POSITIVE",
        "analyst_view": "POSITIVE",
        "conviction_score": 60,
        "thesis": "Test",
        "risks": [],
        "catalysts": [],
        "bull_cases": ["b"],
        "bear_cases": [],
        "_tool_derived": {
            "sensitivity_analysis": {"top_sensitivity": "base_growth"},
            "stress_summary": {"risk_reward_ratio": 1.4, "expected_price": 75.0},
            "reverse_dcf": {"implied_growth_5y": 0.18},
        },
    }
    checklist: dict = {}

    # Stubs for required callables — the Phase 6.1b path only depends on
    # `verdict["_tool_derived"]` and mutates `checklist` in place.
    def _score_stub(*a, **k):
        return (50.0, "NEUTRAL")

    def _heuristic_stub(*a, **k):
        return {"view": "NEUTRAL", "score": 50.0, "thesis": "stub"}

    def _filter_quotes_stub(*a, **k):
        return []

    def _identity(x):
        return x

    blend_analyst_verdict(
        verdict=verdict,
        quant_briefing=None,
        facts_out=None,
        checklist=checklist,
        merged_signals={},
        score_from_signals=_score_stub,
        heuristic_fallback=_heuristic_stub,
        filter_quotes=_filter_quotes_stub,
        json_safe=_identity,
        symbol="TEST",
    )
    assert checklist.get("sensitivity_analysis") == {"top_sensitivity": "base_growth"}
    assert checklist.get("stress_summary", {}).get("risk_reward_ratio") == 1.4
    assert checklist.get("reverse_dcf", {}).get("implied_growth_5y") == 0.18


# ---------------------------------------------------------------------------
# Macro Research Desk — Track A1: scenario-tilt provenance persistence.
# The regime-conditional tilt records provenance on the runtime-only key
# verdict["_macro_tilt"]; like _tool_derived it must be explicitly routed
# into the durable checklist so it survives into thesis_json. These tests
# pin that routing on BOTH persist paths (blend_analyst_verdict for the
# batch/read path, persist_verdict's checklist literal for the direct LA
# path) and confirm it's absent + never raises when no tilt was applied.
# ---------------------------------------------------------------------------

_MACRO_TILT_FIXTURE = {
    "pre": {"bull": 0.30, "base": 0.45, "bear": 0.25},
    "post": {"bull": 0.27, "base": 0.43, "bear": 0.30},
    "delta_bear_pp": 5.0,
    "rationale": "late-cycle slowdown: 5pp bear tilt for a high-beta cyclical Energy name",
    "signals": ["curve_inverted_3m", "epu_elevated"],
}


def _blend_stubs():
    """Minimal callable stubs for the blend_analyst_verdict signature."""
    return dict(
        score_from_signals=lambda *a, **k: (50.0, "NEUTRAL"),
        heuristic_fallback=lambda *a, **k: {"view": "NEUTRAL", "score": 50.0, "thesis": "stub"},
        filter_quotes=lambda *a, **k: [],
        json_safe=lambda x: x,
    )


def test_blend_analyst_verdict_persists_macro_tilt_provenance():
    """Track A1: blend_analyst_verdict routes verdict['_macro_tilt'] into the
    durable checklist['macro_tilt'] with provenance intact."""
    from app.engines.analyst_modules.evidence import blend_analyst_verdict

    verdict = {
        "view": "NEUTRAL",
        "analyst_view": "NEUTRAL",
        "conviction_score": 55,
        "thesis": "Test",
        "risks": [],
        "catalysts": [],
        "bull_cases": [],
        "bear_cases": [],
        "scenario_probabilities": {"bull": 0.27, "base": 0.43, "bear": 0.30},
        "_macro_tilt": dict(_MACRO_TILT_FIXTURE),
    }
    checklist: dict = {}

    blend_analyst_verdict(
        verdict=verdict,
        quant_briefing=None,
        facts_out=None,
        checklist=checklist,
        merged_signals={},
        symbol="EOG",
        **_blend_stubs(),
    )

    mt = checklist.get("macro_tilt")
    assert isinstance(mt, dict), "macro_tilt must persist into the checklist"
    assert mt.get("delta_bear_pp") == 5.0
    assert mt.get("rationale") == _MACRO_TILT_FIXTURE["rationale"]
    assert mt.get("signals") == ["curve_inverted_3m", "epu_elevated"]
    assert mt.get("pre") == _MACRO_TILT_FIXTURE["pre"]
    assert mt.get("post") == _MACRO_TILT_FIXTURE["post"]


def test_blend_analyst_verdict_absent_macro_tilt_is_omitted():
    """No _macro_tilt (flag off / no tilt applied) → no macro_tilt key, no raise."""
    from app.engines.analyst_modules.evidence import blend_analyst_verdict

    verdict = {
        "view": "NEUTRAL",
        "analyst_view": "NEUTRAL",
        "conviction_score": 50,
        "thesis": "Test",
        "risks": [],
        "catalysts": [],
        "bull_cases": [],
        "bear_cases": [],
        "scenario_probabilities": {"bull": 0.30, "base": 0.45, "bear": 0.25},
    }
    checklist: dict = {}

    blend_analyst_verdict(
        verdict=verdict,
        quant_briefing=None,
        facts_out=None,
        checklist=checklist,
        merged_signals={},
        symbol="EOG",
        **_blend_stubs(),
    )

    assert "macro_tilt" not in checklist

    # An empty-dict _macro_tilt is also treated as "no tilt" (guarded by the
    # `and _macro_tilt` truthiness check) — must not persist an empty block.
    verdict["_macro_tilt"] = {}
    checklist2: dict = {}
    blend_analyst_verdict(
        verdict=verdict,
        quant_briefing=None,
        facts_out=None,
        checklist=checklist2,
        merged_signals={},
        symbol="EOG",
        **_blend_stubs(),
    )
    assert "macro_tilt" not in checklist2


def test_map_verdict_to_debate_format_carries_macro_tilt():
    """The verdict→debate-format mapping (direct LA path) must whitelist
    _macro_tilt so blend_analyst_verdict downstream can route it."""
    from app.engines.lead_analyst import map_verdict_to_debate_format

    verdict = {
        "analyst_view": "NEUTRAL",
        "conviction_score": 55,
        "thesis": "t",
        "_macro_tilt": dict(_MACRO_TILT_FIXTURE),
    }
    mapped = map_verdict_to_debate_format(verdict)
    assert mapped.get("_macro_tilt") == _MACRO_TILT_FIXTURE

    # Absent → None passthrough (never raises, no key fabrication).
    mapped_absent = map_verdict_to_debate_format({"analyst_view": "NEUTRAL", "thesis": "t"})
    assert mapped_absent.get("_macro_tilt") is None


# ---------------------------------------------------------------------------
# Phase 6.1e — WACC term structure (per-year premium curve)
# ---------------------------------------------------------------------------

def _wacc_curve_test_historical():
    """Synthetic historical row for _project_scenario unit tests."""
    return {
        "rev_cagr_5y": 0.10, "rev_std_dev": 0.05, "ebitda_margin_avg": 0.20,
        "ebitda_margin_latest": 0.20, "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.05, "nwc_delta_approx": 0.02,
        "effective_tax_rate": 0.21, "share_growth_annual": 0.0,
        "latest_revenue": 1e9, "shares_outstanding": 1e8,
        "total_debt": 0, "cash_and_equivalents": 0,
    }


def test_wacc_curve_none_is_bit_identical_to_scalar_path():
    """6.1e: passing wacc_curve_bps=None must produce the exact same price
    as the pre-curve code path (backward-compat invariant)."""
    from app.engines.forward_model import _project_scenario
    h = _wacc_curve_test_historical()
    r0 = _project_scenario(h, "base", None, wacc=0.09)
    r1 = _project_scenario(h, "base", None, wacc=0.09, wacc_curve_bps=None)
    r2 = _project_scenario(h, "base", None, wacc=0.09, wacc_curve_bps=[])
    assert r0["implied_price"] == r1["implied_price"]
    assert r0["implied_price"] == r2["implied_price"]


def test_wacc_curve_flat_matches_scalar_premium():
    """6.1e: a flat curve [25,25,25,25,25] must equal scalar wacc + 25 bps."""
    from app.engines.forward_model import _project_scenario
    h = _wacc_curve_test_historical()
    flat_scalar = _project_scenario(h, "base", None, wacc=0.0925)
    flat_curve = _project_scenario(h, "base", None, wacc=0.09,
                                   wacc_curve_bps=[25, 25, 25, 25, 25])
    # Should match within float noise.
    assert abs(flat_scalar["implied_price"] - flat_curve["implied_price"]) < 0.01


def test_wacc_curve_tapered_outperforms_flat_mean():
    """6.1e: a front-loaded premium [75,50,25,0,0] (mean=30bps) prices HIGHER
    than the equivalent-mean flat scalar — terminal years (highest cashflows)
    get a lower discount in the tapered case. This is the modelling reason
    decaying-risk curves are useful."""
    from app.engines.forward_model import _project_scenario
    h = _wacc_curve_test_historical()
    tapered = _project_scenario(h, "base", None, wacc=0.09,
                                wacc_curve_bps=[75, 50, 25, 0, 0])
    flat_mean = _project_scenario(h, "base", None, wacc=0.093)  # 30 bps
    assert tapered["implied_price"] > flat_mean["implied_price"]


def test_wacc_curve_intensifying_underperforms_flat_mean():
    """6.1e: a back-loaded premium [0,0,25,50,75] (mean=30bps) prices LOWER
    than the equivalent-mean flat scalar — terminal years get a higher
    discount. Symmetric counterpart to the tapered test."""
    from app.engines.forward_model import _project_scenario
    h = _wacc_curve_test_historical()
    intensifying = _project_scenario(h, "base", None, wacc=0.09,
                                     wacc_curve_bps=[0, 0, 25, 50, 75])
    flat_mean = _project_scenario(h, "base", None, wacc=0.093)
    assert intensifying["implied_price"] < flat_mean["implied_price"]


def test_wacc_curve_clamped_to_300_bps():
    """6.1e: extreme curve values are clamped to ±300 bps; a curve of [9999]
    should price the same as a curve of [300]."""
    from app.engines.forward_model import _project_scenario
    h = _wacc_curve_test_historical()
    extreme = _project_scenario(h, "base", None, wacc=0.09,
                                wacc_curve_bps=[9999, 9999, 9999, 9999, 9999])
    clamped = _project_scenario(h, "base", None, wacc=0.09,
                                wacc_curve_bps=[300, 300, 300, 300, 300])
    assert abs(extreme["implied_price"] - clamped["implied_price"]) < 0.01


def test_wacc_curve_short_list_pads_with_final_value():
    """6.1e: a curve shorter than n_years pads with its final value."""
    from app.engines.forward_model import _project_scenario
    h = _wacc_curve_test_historical()
    short = _project_scenario(h, "base", None, wacc=0.09, wacc_curve_bps=[25])
    flat = _project_scenario(h, "base", None, wacc=0.09,
                             wacc_curve_bps=[25, 25, 25, 25, 25])
    assert abs(short["implied_price"] - flat["implied_price"]) < 0.01


def test_run_custom_dcf_schema_includes_wacc_curve():
    """6.1e: run_custom_dcf input schema exposes wacc_risk_premium_curve."""
    defs = get_analyst_tool_definitions()
    rd = next((d for d in defs if d["name"] == "run_custom_dcf"), None)
    assert rd is not None
    props = rd["input_schema"].get("properties", {})
    assert "wacc_risk_premium_curve" in props
    curve_schema = props["wacc_risk_premium_curve"]
    assert curve_schema["type"] == "array"
    assert curve_schema["items"]["type"] == "number"


# ---------------------------------------------------------------------------
# Phase 6.1f — Multi-quarter guidance trajectory
# ---------------------------------------------------------------------------

def _seed_transcript_signals(eng, rows: list[dict]):
    """Seed earnings_transcript_signals rows for trajectory tests.

    Each row dict: {symbol, quarter_label, call_date, revenue_direction}.
    """
    import json as _json
    from sqlalchemy import text as _t
    with eng.begin() as c:
        c.execute(_t(
            "CREATE TABLE earnings_transcript_signals ("
            " symbol TEXT, quarter_label TEXT, call_date TEXT, "
            " forward_guidance TEXT, qna_concerns TEXT, "
            " secular_narrative TEXT, confidence_signals TEXT, "
            " raised_topics TEXT, summary TEXT, raw_transcript_hash TEXT, "
            " model_version TEXT, extracted_at TEXT, created_at TEXT, "
            " analyst_endorsements TEXT)"
        ))
        for r in rows:
            c.execute(_t(
                "INSERT INTO earnings_transcript_signals "
                "(symbol, quarter_label, call_date, forward_guidance) "
                "VALUES (:s, :q, :cd, :fg)"
            ), {
                "s": r["symbol"], "q": r["quarter_label"],
                "cd": r["call_date"],
                "fg": _json.dumps({"revenue_direction": r["revenue_direction"]}),
            })


def test_get_guidance_trajectory_durable_raise(monkeypatch):
    """6.1f: 4 raises in a row → pattern='durable_raise'."""
    from sqlalchemy import create_engine
    from app.engines import transcript_extraction as te
    eng = create_engine("sqlite:///:memory:")
    from app import db as _db
    monkeypatch.setattr(_db, "get_engine", lambda: eng)
    _seed_transcript_signals(eng, [
        {"symbol": "AAPL", "quarter_label": "2026Q1", "call_date": "2026-02-01",
         "revenue_direction": "raised"},
        {"symbol": "AAPL", "quarter_label": "2025Q4", "call_date": "2025-11-01",
         "revenue_direction": "raised"},
        {"symbol": "AAPL", "quarter_label": "2025Q3", "call_date": "2025-08-01",
         "revenue_direction": "raised"},
        {"symbol": "AAPL", "quarter_label": "2025Q2", "call_date": "2025-05-01",
         "revenue_direction": "raised"},
    ])
    gt = te.get_guidance_trajectory("AAPL", n_quarters=4)
    assert gt["n_quarters"] == 4
    assert gt["pattern"] == "durable_raise"
    assert gt["consecutive_raises"] == 4
    assert gt["consecutive_cuts"] == 0
    assert gt["directions"] == ["raised", "raised", "raised", "raised"]


def test_get_guidance_trajectory_durable_cut(monkeypatch):
    """6.1f: 3 cuts + 1 maintained (no raises) → durable_cut."""
    from sqlalchemy import create_engine
    from app.engines import transcript_extraction as te
    eng = create_engine("sqlite:///:memory:")
    from app import db as _db
    monkeypatch.setattr(_db, "get_engine", lambda: eng)
    _seed_transcript_signals(eng, [
        {"symbol": "X", "quarter_label": "2026Q1", "call_date": "2026-02-01",
         "revenue_direction": "lowered"},
        {"symbol": "X", "quarter_label": "2025Q4", "call_date": "2025-11-01",
         "revenue_direction": "lowered"},
        {"symbol": "X", "quarter_label": "2025Q3", "call_date": "2025-08-01",
         "revenue_direction": "lowered"},
        {"symbol": "X", "quarter_label": "2025Q2", "call_date": "2025-05-01",
         "revenue_direction": "maintained"},
    ])
    gt = te.get_guidance_trajectory("X", n_quarters=4)
    assert gt["pattern"] == "durable_cut"
    assert gt["consecutive_cuts"] == 3


def test_get_guidance_trajectory_mixed(monkeypatch):
    """6.1f: 2 raises + 2 cuts → pattern='mixed' (no trajectory rule fires)."""
    from sqlalchemy import create_engine
    from app.engines import transcript_extraction as te
    eng = create_engine("sqlite:///:memory:")
    from app import db as _db
    monkeypatch.setattr(_db, "get_engine", lambda: eng)
    _seed_transcript_signals(eng, [
        {"symbol": "X", "quarter_label": "2026Q1", "call_date": "2026-02-01",
         "revenue_direction": "raised"},
        {"symbol": "X", "quarter_label": "2025Q4", "call_date": "2025-11-01",
         "revenue_direction": "lowered"},
        {"symbol": "X", "quarter_label": "2025Q3", "call_date": "2025-08-01",
         "revenue_direction": "raised"},
        {"symbol": "X", "quarter_label": "2025Q2", "call_date": "2025-05-01",
         "revenue_direction": "lowered"},
    ])
    gt = te.get_guidance_trajectory("X", n_quarters=4)
    assert gt["pattern"] == "mixed"


def test_get_guidance_trajectory_insufficient(monkeypatch):
    """6.1f: only 1 quarter → 'insufficient' (per-quarter rule still fires
    elsewhere; trajectory rule no-ops)."""
    from sqlalchemy import create_engine
    from app.engines import transcript_extraction as te
    eng = create_engine("sqlite:///:memory:")
    from app import db as _db
    monkeypatch.setattr(_db, "get_engine", lambda: eng)
    _seed_transcript_signals(eng, [
        {"symbol": "Z", "quarter_label": "2026Q1", "call_date": "2026-02-01",
         "revenue_direction": "raised"},
    ])
    gt = te.get_guidance_trajectory("Z", n_quarters=4)
    assert gt["pattern"] == "insufficient"
    assert gt["n_quarters"] == 1


def test_get_guidance_trajectory_handles_empty_db(monkeypatch):
    """6.1f: no rows for symbol → empty insufficient result, no crash."""
    from sqlalchemy import create_engine
    from app.engines import transcript_extraction as te
    eng = create_engine("sqlite:///:memory:")
    from app import db as _db
    monkeypatch.setattr(_db, "get_engine", lambda: eng)
    _seed_transcript_signals(eng, [])  # creates the table, no rows
    gt = te.get_guidance_trajectory("UNKNOWN", n_quarters=4)
    assert gt["pattern"] == "insufficient"
    assert gt["n_quarters"] == 0
    assert gt["directions"] == []


# ---------------------------------------------------------------------------
# Phase 6.1a — Segment data engine (FMP-primary, company_segments table)
# ---------------------------------------------------------------------------

def _seed_company_segments(eng, rows: list[dict]):
    """Helper: seed the company_segments table with rows shaped like the
    Phase 6.1a migration."""
    from sqlalchemy import text as _t
    with eng.begin() as c:
        c.execute(_t(
            "CREATE TABLE company_segments ("
            " symbol TEXT, period_end TEXT, segment_name TEXT, "
            " revenue REAL, operating_income REAL, ebitda REAL, "
            " capex REAL, assets REAL, source TEXT, "
            " accession_no TEXT, fy INTEGER, fp TEXT, updated_at TEXT, "
            " PRIMARY KEY (symbol, period_end, segment_name))"
        ))
        for r in rows:
            c.execute(_t(
                "INSERT INTO company_segments "
                "(symbol, period_end, segment_name, revenue, source, fy, fp) "
                "VALUES (:s, :pe, :n, :rev, :src, :fy, :fp)"
            ), r)


def test_get_segment_historicals_returns_latest_period():
    """6.1a: helper returns the most-recent period's segments sorted by revenue."""
    from sqlalchemy import create_engine
    from app.engines.segment_engine import get_segment_historicals
    eng = create_engine("sqlite:///:memory:")
    _seed_company_segments(eng, [
        # FY2024 (older)
        {"s": "UBER", "pe": "2024-12-31", "n": "Mobility",
         "rev": 25.0e9, "src": "fmp", "fy": 2024, "fp": "FY"},
        {"s": "UBER", "pe": "2024-12-31", "n": "Delivery",
         "rev": 13.7e9, "src": "fmp", "fy": 2024, "fp": "FY"},
        {"s": "UBER", "pe": "2024-12-31", "n": "Freight",
         "rev": 5.1e9, "src": "fmp", "fy": 2024, "fp": "FY"},
        # FY2025 (newest — should be returned)
        {"s": "UBER", "pe": "2025-12-31", "n": "Mobility",
         "rev": 29.7e9, "src": "fmp", "fy": 2025, "fp": "FY"},
        {"s": "UBER", "pe": "2025-12-31", "n": "Delivery",
         "rev": 17.2e9, "src": "fmp", "fy": 2025, "fp": "FY"},
        {"s": "UBER", "pe": "2025-12-31", "n": "Freight",
         "rev": 5.1e9, "src": "fmp", "fy": 2025, "fp": "FY"},
    ])
    with eng.connect() as c:
        segs = get_segment_historicals("UBER", c, axis="product")
    # 3 segments, newest period
    assert len(segs) == 3
    names = [s["name"] for s in segs]
    assert "Mobility" in names
    # Sorted by revenue desc — Mobility (29.7) is largest
    assert segs[0]["name"] == "Mobility"
    assert segs[0]["fy"] == 2025
    # Fractions sum to ~1.0
    total_frac = sum(s["fraction_of_revenue"] for s in segs)
    assert abs(total_frac - 1.0) < 0.001


def test_get_segment_historicals_excludes_geo_when_axis_product():
    """6.1a: axis='product' filters out geo:* rows; axis='geo' includes only those."""
    from sqlalchemy import create_engine
    from app.engines.segment_engine import get_segment_historicals
    eng = create_engine("sqlite:///:memory:")
    _seed_company_segments(eng, [
        {"s": "UBER", "pe": "2025-12-31", "n": "Mobility",
         "rev": 29.7e9, "src": "fmp", "fy": 2025, "fp": "FY"},
        {"s": "UBER", "pe": "2025-12-31", "n": "Delivery",
         "rev": 17.2e9, "src": "fmp", "fy": 2025, "fp": "FY"},
        {"s": "UBER", "pe": "2025-12-31", "n": "geo:United States And Canada",
         "rev": 50.2e9, "src": "fmp_geo", "fy": 2025, "fp": "FY"},
        {"s": "UBER", "pe": "2025-12-31", "n": "geo:EMEA",
         "rev": 27.0e9, "src": "fmp_geo", "fy": 2025, "fp": "FY"},
    ])
    with eng.connect() as c:
        product_segs = get_segment_historicals("UBER", c, axis="product")
        geo_segs = get_segment_historicals("UBER", c, axis="geo")

    assert len(product_segs) == 2
    assert all(not s["name"].startswith("geo:") for s in product_segs)
    assert len(geo_segs) == 2
    assert all(s["name"].startswith("geo:") for s in geo_segs)


def test_get_segment_historicals_returns_empty_for_single_segment():
    """6.1a: single-segment companies don't benefit from sum-of-parts; empty list."""
    from sqlalchemy import create_engine
    from app.engines.segment_engine import get_segment_historicals
    eng = create_engine("sqlite:///:memory:")
    _seed_company_segments(eng, [
        {"s": "MONO", "pe": "2025-12-31", "n": "All",
         "rev": 1.0e9, "src": "fmp", "fy": 2025, "fp": "FY"},
    ])
    with eng.connect() as c:
        segs = get_segment_historicals("MONO", c, axis="product")
    assert segs == []


def test_get_segment_history_multi_period_returns_top_n():
    """6.1a: multi-period helper returns up to N periods, newest first."""
    from sqlalchemy import create_engine
    from app.engines.segment_engine import get_segment_history_multi_period
    eng = create_engine("sqlite:///:memory:")
    rows = []
    for fy in (2021, 2022, 2023, 2024, 2025):
        rows.append({"s": "X", "pe": f"{fy}-12-31", "n": "A",
                     "rev": 100.0 * (fy - 2020), "src": "fmp",
                     "fy": fy, "fp": "FY"})
        rows.append({"s": "X", "pe": f"{fy}-12-31", "n": "B",
                     "rev": 50.0 * (fy - 2020), "src": "fmp",
                     "fy": fy, "fp": "FY"})
    _seed_company_segments(eng, rows)
    with eng.connect() as c:
        history = get_segment_history_multi_period("X", c, n_periods=3, axis="product")
    assert len(history) == 3
    assert sorted(history.keys(), reverse=True) == list(history.keys())
    for pe, segs in history.items():
        assert len(segs) == 2  # A + B


def test_segment_model_required_field_dropped_for_auto_seed():
    """6.1a: schema no longer requires `segments` so the agent can call with
    nothing and rely on auto_seed."""
    defs = get_analyst_tool_definitions()
    sm = next((d for d in defs if d["name"] == "segment_model"), None)
    assert sm is not None
    assert "segments" not in sm["input_schema"].get("required", [])
    assert "auto_seed" in sm["input_schema"]["properties"]


def test_segment_model_explicit_segments_path_unchanged():
    """6.1a: when LA passes explicit segments, behavior is the legacy
    sum-of-parts (auto_seed_meta reports auto_seeded=False)."""
    from app.engines.analyst_tools import _handle_segment_model
    result = _handle_segment_model({
        "segments": [
            {"name": "A", "current_revenue": 1000, "growth_rate": 0.10,
             "ebitda_margin": 0.20},
            {"name": "B", "current_revenue": 500, "growth_rate": 0.05,
             "ebitda_margin": 0.30},
        ],
        "wacc": 0.10,
        "shares_outstanding": 100,
        "net_debt": 0,
    })
    assert "error" not in result
    assert result["auto_seed_meta"]["auto_seeded"] is False
    assert len(result["segments"]) == 2


def test_segment_engine_no_segments_returns_empty():
    """6.1a: refresh_segments handles empty universe cleanly."""
    from app.engines.segment_engine import refresh_segments
    out = refresh_segments(symbols=[])
    assert out["ok"] is True
    assert out["count"] == 0


def test_segment_engine_disabled_short_circuits(monkeypatch):
    """6.1a: SEGMENTS_ENGINE_ENABLED=False short-circuits everything."""
    from app.engines import segment_engine as se
    monkeypatch.setattr(se, "SEGMENTS_ENGINE_ENABLED", False)
    out = se.refresh_segments(symbols=["UBER"])
    assert out["ok"] is True
    assert out.get("skipped") is True
    assert se.get_segment_historicals("UBER") == []
    assert se.get_segment_history_multi_period("UBER") == {}


# ---------------------------------------------------------------------------
# Phase 6.1d — Segment-aware scenario stress testing
# ---------------------------------------------------------------------------

def test_run_scenario_stress_schema_includes_segment_field():
    """6.1d: each scenario can carry a `segment` field for per-segment stress."""
    defs = get_analyst_tool_definitions()
    rs = next((d for d in defs if d["name"] == "run_scenario_stress"), None)
    assert rs is not None
    item_schema = rs["input_schema"]["properties"]["scenarios"]["items"]
    assert "segment" in item_schema["properties"]
    assert item_schema["properties"]["segment"]["type"] == "string"
    # `segment` is optional (not in required list)
    assert "segment" not in item_schema.get("required", [])


def test_segment_aware_stress_attributes_delta_to_segment_fraction(monkeypatch):
    """6.1d: when a scenario names a segment, the delta is multiplied by
    that segment's fraction_of_revenue before applying to the aggregate
    DCF — a 5% growth cut to a 30%-of-revenue segment shows up as a
    1.5% aggregate cut."""
    from app.engines import segment_engine as se
    monkeypatch.setattr(se, "SEGMENTS_ENGINE_ENABLED", True)

    # Stub get_segment_historicals to return a known split without a DB.
    monkeypatch.setattr(
        se, "get_segment_historicals",
        lambda sym, conn=None, **kw: [
            {"name": "Mobility", "current_revenue": 30e9,
             "fraction_of_revenue": 0.5, "fy": 2025, "fp": "FY"},
            {"name": "Delivery", "current_revenue": 18e9,
             "fraction_of_revenue": 0.3, "fy": 2025, "fp": "FY"},
            {"name": "Freight", "current_revenue": 12e9,
             "fraction_of_revenue": 0.2, "fy": 2025, "fp": "FY"},
        ],
    )

    # Stub _extract_historical / _compute_wacc / _fetch_market_cap to avoid DB.
    from app.engines import analyst_tools as at
    from app.engines import forward_model as fm

    monkeypatch.setattr(fm, "_extract_historical", lambda sym, conn: {
        "rev_cagr_5y": 0.10, "rev_std_dev": 0.05, "ebitda_margin_avg": 0.20,
        "ebitda_margin_latest": 0.20, "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.05, "nwc_delta_approx": 0.02,
        "effective_tax_rate": 0.21, "share_growth_annual": 0.0,
        "latest_revenue": 60e9, "shares_outstanding": 2e9,
        "total_debt": 0, "cash_and_equivalents": 0,
    })
    monkeypatch.setattr(fm, "_compute_wacc", lambda sym, conn, mc, **kw: {"wacc": 0.10, "beta": 1.0})
    monkeypatch.setattr(at, "_fetch_market_cap", lambda sym, conn: 100e9)

    # Use a stub conn — handler uses kwargs.get("conn"), and we already
    # stubbed all the functions that touch it. Pass a sentinel object.
    from app.engines.analyst_tools import _handle_run_scenario_stress

    class _StubConn:
        def execute(self, *a, **kw):
            class _R:
                def fetchone(_self): return None
            return _R()
        def close(self): pass

    # Compare: 5% growth cut to "Mobility" (50% of rev) should equal a
    # 2.5% aggregate cut applied directly.
    result_segment = _handle_run_scenario_stress(
        {"scenarios": [{
            "name": "mobility_competition",
            "segment": "Mobility",
            "revenue_growth_delta": -0.05,
        }]},
        symbol="UBER", conn=_StubConn(),
    )
    result_aggregate = _handle_run_scenario_stress(
        {"scenarios": [{
            "name": "agg_cut",
            "revenue_growth_delta": -0.025,  # 5% × 0.5 = 2.5%
        }]},
        symbol="UBER", conn=_StubConn(),
    )

    seg_price = result_segment["scenarios"][0].get("implied_price")
    agg_price = result_aggregate["scenarios"][0].get("implied_price")
    assert seg_price is not None and agg_price is not None
    # Should be very close (within $0.10 — pure attribution math is identical)
    assert abs(seg_price - agg_price) < 0.10

    # Attribution metadata is present
    attrib = result_segment["scenarios"][0].get("segment_attribution")
    assert attrib is not None
    assert attrib["matched"] is True
    assert attrib["fraction_of_revenue"] == 0.5
    assert abs(attrib["scaled_growth_delta"] - (-0.025)) < 1e-9


def test_segment_aware_stress_falls_back_when_segment_not_found(monkeypatch):
    """6.1d: unknown segment name → fallback to aggregate stress with
    matched=False in attribution metadata."""
    from app.engines import segment_engine as se
    monkeypatch.setattr(se, "SEGMENTS_ENGINE_ENABLED", True)
    monkeypatch.setattr(
        se, "get_segment_historicals",
        lambda sym, conn=None, **kw: [
            {"name": "Mobility", "current_revenue": 30e9,
             "fraction_of_revenue": 0.5, "fy": 2025, "fp": "FY"},
        ],
    )

    from app.engines import analyst_tools as at
    from app.engines import forward_model as fm
    monkeypatch.setattr(fm, "_extract_historical", lambda sym, conn: {
        "rev_cagr_5y": 0.10, "rev_std_dev": 0.05, "ebitda_margin_avg": 0.20,
        "ebitda_margin_latest": 0.20, "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.05, "nwc_delta_approx": 0.02,
        "effective_tax_rate": 0.21, "share_growth_annual": 0.0,
        "latest_revenue": 60e9, "shares_outstanding": 2e9,
        "total_debt": 0, "cash_and_equivalents": 0,
    })
    monkeypatch.setattr(fm, "_compute_wacc", lambda sym, conn, mc, **kw: {"wacc": 0.10, "beta": 1.0})
    monkeypatch.setattr(at, "_fetch_market_cap", lambda sym, conn: 100e9)

    from app.engines.analyst_tools import _handle_run_scenario_stress

    class _StubConn:
        def execute(self, *a, **kw):
            class _R:
                def fetchone(_self): return None
            return _R()
        def close(self): pass

    result = _handle_run_scenario_stress(
        {"scenarios": [{
            "name": "unknown_segment_test",
            "segment": "AWS",  # not in stubbed list
            "revenue_growth_delta": -0.05,
        }]},
        symbol="UBER", conn=_StubConn(),
    )
    attrib = result["scenarios"][0].get("segment_attribution")
    assert attrib is not None
    assert attrib["matched"] is False
    assert attrib["fallback"] == "aggregate"
    assert "Mobility" in [s.lower() for s in attrib["available_segments"]] or \
           "mobility" in attrib["available_segments"]


def test_segment_aware_stress_no_segment_unchanged(monkeypatch):
    """6.1d: scenarios without a `segment` field behave exactly as today."""
    from app.engines import analyst_tools as at
    from app.engines import forward_model as fm
    monkeypatch.setattr(fm, "_extract_historical", lambda sym, conn: {
        "rev_cagr_5y": 0.10, "rev_std_dev": 0.05, "ebitda_margin_avg": 0.20,
        "ebitda_margin_latest": 0.20, "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.05, "nwc_delta_approx": 0.02,
        "effective_tax_rate": 0.21, "share_growth_annual": 0.0,
        "latest_revenue": 60e9, "shares_outstanding": 2e9,
        "total_debt": 0, "cash_and_equivalents": 0,
    })
    monkeypatch.setattr(fm, "_compute_wacc", lambda sym, conn, mc, **kw: {"wacc": 0.10, "beta": 1.0})
    monkeypatch.setattr(at, "_fetch_market_cap", lambda sym, conn: 100e9)

    from app.engines.analyst_tools import _handle_run_scenario_stress

    class _StubConn:
        def execute(self, *a, **kw):
            class _R:
                def fetchone(_self): return None
            return _R()
        def close(self): pass

    result = _handle_run_scenario_stress(
        {"scenarios": [{"name": "x", "revenue_growth_delta": -0.05}]},
        symbol="UBER", conn=_StubConn(),
    )
    # No segment_attribution emitted when no segment field present
    assert "segment_attribution" not in result["scenarios"][0]


# ---------------------------------------------------------------------------
# Phase 7.29 — _sec_search_url emits browsable EDGAR URLs, never JSON APIs
# ---------------------------------------------------------------------------
#
# Regression: previous implementation pointed at
# `https://efts.sec.gov/LATEST/search-index?q=...`, which is EDGAR's
# internal JSON API. Users clicking citation pills on the Research
# card saw raw JSON hits-aggregations objects. New implementation
# builds a direct Archives filing-index URL (browsable HTML) from the
# accession number's embedded CIK.


def test_sec_search_url_from_dashed_accession_builds_archives_link():
    from app.engines.analyst_tools import _sec_search_url
    # ADBE 10-K accession shape: 10-digit CIK + 2-digit year + 6-digit seq
    url = _sec_search_url("0000796343-26-000003", "ADBE")
    assert url is not None
    assert "efts.sec.gov" not in url, "must not point at the JSON API"
    assert "/Archives/edgar/data/796343/" in url, "CIK stripped of leading zeros"
    assert "/000079634326000003/" in url, "folder uses no-dash accession"
    assert url.endswith("0000796343-26-000003-index.htm"), "browsable index page"


def test_sec_search_url_from_no_dash_accession_matches_dashed_form():
    from app.engines.analyst_tools import _sec_search_url
    # Same accession, no dashes — should yield the same URL.
    u1 = _sec_search_url("0000796343-26-000003", "ADBE")
    u2 = _sec_search_url("000079634326000003", "ADBE")
    assert u1 == u2


def test_sec_search_url_falls_back_to_ticker_listing_on_bad_accession():
    from app.engines.analyst_tools import _sec_search_url
    # Garbage accession → must not emit a broken Archives URL; drop to
    # the ticker-based browse-edgar listing, which IS browsable.
    url = _sec_search_url("not-a-real-accession", "ADBE")
    assert url is not None
    assert "efts.sec.gov" not in url
    assert "cgi-bin/browse-edgar" in url
    assert "CIK=ADBE" in url


def test_sec_search_url_ticker_only_without_accession():
    from app.engines.analyst_tools import _sec_search_url
    url = _sec_search_url(None, "ADBE")
    assert url is not None
    assert "cgi-bin/browse-edgar" in url
    assert "CIK=ADBE" in url


def test_sec_search_url_returns_none_on_empty_inputs():
    from app.engines.analyst_tools import _sec_search_url
    assert _sec_search_url(None, None) is None
