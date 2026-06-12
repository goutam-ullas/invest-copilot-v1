"""Tests for IPO analyst engine."""
from __future__ import annotations

import json
import pytest
from datetime import datetime, timedelta, timezone
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.ipo_analyst import (
    build_ipo_quant_briefing,
    get_ipo_tool_definitions,
    handle_ipo_tool,
    _handle_assess_ipo_pricing,
    _handle_analyze_lockup_schedule,
    _map_to_unified_view,
    _process_ipo_verdict,
    get_latest_ipo_research,
    get_ipo_research_for_opportunities,
    get_unanalyzed_ipo_symbols,
    run_ipo_analyst_batch,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _insert_ipo_research(conn, symbol, view="POSITIVE", pricing_view="FAIR",
                         conviction=65, run_ts=None):
    run_ts = run_ts or datetime.now(timezone.utc).isoformat()
    conn.execute(text("""
        INSERT INTO ipo_research (
            symbol, region, run_ts, model_version, view, conviction,
            pricing_view, first_trade_view, post_lockup_view, thesis
        ) VALUES (
            :sym, 'us', :ts, 'ipo_analyst:v1', :view, :conv,
            :pv, 'POSITIVE', 'POSITIVE', 'Test thesis'
        )
    """), {
        "sym": symbol, "ts": run_ts, "view": view, "conv": conviction,
        "pv": pricing_view,
    })


def _insert_calendar(conn, symbol, ipo_date="2026-07-01", status="upcoming",
                     sector="Technology"):
    conn.execute(text("""
        INSERT INTO ipo_calendar (symbol, region, ipo_date, status, sector, source, fetched_at)
        VALUES (:sym, 'us', :date, :status, :sector, 'test', :now)
    """), {
        "sym": symbol, "date": ipo_date, "status": status, "sector": sector,
        "now": datetime.now(timezone.utc).isoformat(),
    })


def _insert_prospectus(conn, symbol):
    conn.execute(text("""
        INSERT INTO ipo_prospectus (symbol, region, business_description, extracted_at)
        VALUES (:sym, 'us', 'Test company', :now)
    """), {"sym": symbol, "now": datetime.now(timezone.utc).isoformat()})


# ---------------------------------------------------------------------------
# Quant briefing
# ---------------------------------------------------------------------------

class TestBuildIpoQuantBriefing:
    def test_basic_briefing(self):
        ipo_info = {
            "company_name": "NewCo Inc.",
            "exchange": "NASDAQ",
            "ipo_date": "2026-07-15",
            "status": "upcoming",
            "price_range_low": 14.0,
            "price_range_high": 16.0,
            "shares_offered": 5000000,
            "sector": "Technology",
            "industry": "Software",
        }
        result = build_ipo_quant_briefing("NEWCO", ipo_info, None)
        assert "NewCo Inc." in result
        assert "NASDAQ" in result
        assert "$14.00" in result
        assert "Technology" in result

    def test_with_prospectus(self):
        ipo_info = {"company_name": "TestCo", "sector": "Tech"}
        prospectus = {
            "business_description": "Cloud analytics platform",
            "financials_summary": {"revenue_latest_fy": 50000000, "revenue_growth_pct": 80},
            "cap_table_summary": {"lockup_period_days": 180, "public_float_pct": 15},
            "risk_factors": [{"title": "Competition", "severity": "HIGH", "body": "Intense"}],
            "use_of_proceeds": "R&D 40%, marketing 30%, working capital 30%",
        }
        result = build_ipo_quant_briefing("TEST", ipo_info, prospectus)
        assert "Cloud analytics" in result
        assert "lockup_period_days" in result
        assert "Competition" in result
        assert "R&D 40%" in result

    def test_with_peer_comps(self):
        ipo_info = {"company_name": "TestCo", "sector": "Tech"}
        peers = [
            {"symbol": "PEER1", "ipo_date": "2026-01-15", "offer_price": 20, "total_raised_usd": 300000000},
        ]
        result = build_ipo_quant_briefing("TEST", ipo_info, None, peers)
        assert "PEER1" in result
        assert "PEER IPO COMPARISONS" in result

    def test_peer_comps_with_none_fields(self):
        # Regression: peers frequently have None offer_price/total_raised_usd
        # (the FMP calendar omits them); formatting must not crash on None.
        ipo_info = {"company_name": "TestCo", "sector": "Industrials"}
        peers = [
            {"symbol": "AADX", "ipo_date": "2026-06-03", "offer_price": None,
             "total_raised_usd": None, "market_cap_at_ipo": 6.5e8},
            {"symbol": "EROC", "ipo_date": "2026-05-01", "offer_price": 18,
             "total_raised_usd": None},
        ]
        result = build_ipo_quant_briefing("TEST", ipo_info, None, peers)
        assert "AADX" in result and "EROC" in result
        assert "PEER IPO COMPARISONS" in result

    def test_with_fmp_enrichment(self):
        ipo_info = {"company_name": "SpaceCo", "exchange": "NASDAQ", "status": "upcoming"}
        fmp_profile = {
            "sector": "Industrials",
            "industry": "Aerospace",
            "description": "Spacecraft manufacturer and operator",
            "fullTimeEmployees": 13000,
            "ceo": "Jane Doe",
            "country": "US",
        }
        fmp_quote = {
            "price": 135.0,
            "marketCap": 605000000000,
            "volume": 1234567,
            "changesPercentage": 2.5,
        }
        result = build_ipo_quant_briefing(
            "SPCO", ipo_info, None,
            fmp_profile=fmp_profile, fmp_quote=fmp_quote,
        )
        assert "Industrials" in result
        assert "Aerospace" in result
        assert "$135" in result
        assert "$605.0B" in result
        assert "Spacecraft manufacturer" in result
        assert "13,000" in result
        assert "Jane Doe" in result

    def test_fmp_enrichment_string_values(self):
        """FMP sometimes returns numeric fields as strings."""
        ipo_info = {"company_name": "StrCo"}
        fmp_profile = {"fullTimeEmployees": "8500", "sector": "Tech"}
        fmp_quote = {"marketCap": "2000000000", "volume": "999999", "changesPercentage": "-1.5"}
        result = build_ipo_quant_briefing("STR", ipo_info, None,
                                          fmp_profile=fmp_profile, fmp_quote=fmp_quote)
        assert "8,500" in result
        assert "$2.0B" in result
        assert "999,999" in result
        assert "-1.50%" in result

    def test_fmp_enrichment_fills_missing_sector(self):
        ipo_info = {"company_name": "TestCo"}
        fmp_profile = {"sector": "Healthcare", "industry": "Biotech"}
        result = build_ipo_quant_briefing("TEST", ipo_info, None, fmp_profile=fmp_profile)
        assert "Healthcare" in result
        assert "Biotech" in result


# ---------------------------------------------------------------------------
# Tool definitions
# ---------------------------------------------------------------------------

class TestToolDefinitions:
    def test_returns_three_tools(self):
        tools = get_ipo_tool_definitions()
        assert len(tools) == 3
        names = {t["name"] for t in tools}
        assert "assess_ipo_pricing" in names
        assert "analyze_lockup_schedule" in names
        assert "finalize_ipo_report" in names

    def test_tool_schemas_valid(self):
        for t in get_ipo_tool_definitions():
            assert "input_schema" in t
            assert t["input_schema"]["type"] == "object"
            assert "required" in t["input_schema"]


# ---------------------------------------------------------------------------
# assess_ipo_pricing tool
# ---------------------------------------------------------------------------

class TestAssessIpoPricing:
    def test_cheap_pricing(self):
        result = _handle_assess_ipo_pricing({
            "offer_price": 20,
            "shares_outstanding": 100000000,
            "revenue_ttm": 500000000,
            "sector_median_ps": 5.0,
            "revenue_growth_pct": 30,
        })
        assert result["implied_ps"] == 4.0
        assert result["pricing_assessment"] == "CHEAP"

    def test_fair_pricing(self):
        result = _handle_assess_ipo_pricing({
            "offer_price": 25,
            "shares_outstanding": 100000000,
            "revenue_ttm": 500000000,
            "sector_median_ps": 5.0,
            "revenue_growth_pct": 30,
        })
        assert result["pricing_assessment"] == "FAIR"

    def test_expensive_pricing(self):
        result = _handle_assess_ipo_pricing({
            "offer_price": 50,
            "shares_outstanding": 100000000,
            "revenue_ttm": 500000000,
            "sector_median_ps": 5.0,
            "revenue_growth_pct": 10,
        })
        assert result["pricing_assessment"] == "EXPENSIVE"

    def test_growth_adjustment(self):
        result = _handle_assess_ipo_pricing({
            "offer_price": 35,
            "shares_outstanding": 100000000,
            "revenue_ttm": 500000000,
            "sector_median_ps": 5.0,
            "revenue_growth_pct": 80,
        })
        assert result["pricing_assessment"] == "FAIR"

    def test_with_pe(self):
        result = _handle_assess_ipo_pricing({
            "offer_price": 25,
            "shares_outstanding": 100000000,
            "revenue_ttm": 500000000,
            "net_income_ttm": 50000000,
            "sector_median_ps": 5.0,
            "sector_median_pe": 30,
            "revenue_growth_pct": 25,
        })
        assert result["implied_pe"] == 50.0
        assert "pe_premium_pct" in result

    def test_invalid_inputs(self):
        result = _handle_assess_ipo_pricing({
            "offer_price": 0,
            "shares_outstanding": 0,
            "revenue_ttm": 0,
            "sector_median_ps": 5.0,
        })
        assert "error" in result


# ---------------------------------------------------------------------------
# analyze_lockup_schedule tool
# ---------------------------------------------------------------------------

class TestAnalyzeLockupSchedule:
    def test_high_risk(self):
        ipo_date = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%d")
        result = _handle_analyze_lockup_schedule({
            "public_float_shares": 10000000,
            "total_shares_outstanding": 100000000,
            "lockup_period_days": 180,
            "ipo_date": ipo_date,
            "founder_ownership_pct": 40,
            "vc_ownership_pct": 35,
        }, "TEST")
        assert result["risk_level"] == "HIGH"
        assert result["float_expansion_ratio"] == 10.0
        assert "float_pct_at_ipo" in result
        assert "lockup_expiry_date" in result
        assert "founder" in result["narrative"].lower()

    def test_medium_risk(self):
        result = _handle_analyze_lockup_schedule({
            "public_float_shares": 30000000,
            "total_shares_outstanding": 100000000,
            "lockup_period_days": 180,
            "ipo_date": "2026-06-01",
        }, "TEST")
        assert result["risk_level"] == "MEDIUM"

    def test_low_risk(self):
        result = _handle_analyze_lockup_schedule({
            "public_float_shares": 60000000,
            "total_shares_outstanding": 100000000,
            "lockup_period_days": 180,
            "ipo_date": "2026-06-01",
        }, "TEST")
        assert result["risk_level"] == "LOW"

    def test_invalid_inputs(self):
        result = _handle_analyze_lockup_schedule({
            "public_float_shares": 0,
            "total_shares_outstanding": 0,
            "lockup_period_days": 180,
            "ipo_date": "2026-06-01",
        }, "TEST")
        assert "error" in result


class TestHandleIpoTool:
    def test_dispatches_pricing(self):
        result = handle_ipo_tool("assess_ipo_pricing", {
            "offer_price": 20,
            "shares_outstanding": 100000000,
            "revenue_ttm": 400000000,
            "sector_median_ps": 5.0,
        }, "TEST")
        assert "pricing_assessment" in result

    def test_dispatches_lockup(self):
        result = handle_ipo_tool("analyze_lockup_schedule", {
            "public_float_shares": 20000000,
            "total_shares_outstanding": 100000000,
            "lockup_period_days": 180,
            "ipo_date": "2026-06-01",
        }, "TEST")
        assert "risk_level" in result

    def test_unknown_tool(self):
        result = handle_ipo_tool("nonexistent_tool", {}, "TEST")
        assert "error" in result


# ---------------------------------------------------------------------------
# Verdict mapping
# ---------------------------------------------------------------------------

class TestMapToUnifiedView:
    def test_cheap_positive_positive(self):
        assert _map_to_unified_view("CHEAP", "POSITIVE", "POSITIVE", 70) == "POSITIVE"

    def test_cheap_positive_neutral(self):
        assert _map_to_unified_view("CHEAP", "POSITIVE", "NEUTRAL", 60) == "POSITIVE"

    def test_expensive_low_conviction(self):
        assert _map_to_unified_view("EXPENSIVE", "POSITIVE", "POSITIVE", 50) == "NEGATIVE"

    def test_expensive_high_conviction_post_positive(self):
        assert _map_to_unified_view("EXPENSIVE", "NEUTRAL", "POSITIVE", 75) == "POSITIVE"

    def test_both_negative(self):
        assert _map_to_unified_view("FAIR", "NEGATIVE", "NEGATIVE", 40) == "NEGATIVE"

    def test_both_positive(self):
        assert _map_to_unified_view("FAIR", "POSITIVE", "POSITIVE", 60) == "POSITIVE"

    def test_neutral_case(self):
        assert _map_to_unified_view("FAIR", "NEUTRAL", "NEUTRAL", 50) == "NEUTRAL"

    def test_post_lockup_negative(self):
        assert _map_to_unified_view("FAIR", "POSITIVE", "NEGATIVE", 60) == "NEGATIVE"


# ---------------------------------------------------------------------------
# Read helpers
# ---------------------------------------------------------------------------

class TestGetLatestIpoResearch:
    def test_found(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_analyst.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            _insert_ipo_research(conn, "RIPO")
            conn.commit()

        result = get_latest_ipo_research("RIPO")
        assert result is not None
        assert result["symbol"] == "RIPO"
        assert result["view"] == "POSITIVE"

    def test_not_found(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_analyst.get_engine", lambda: db_engine)
        assert get_latest_ipo_research("NOPE") is None


class TestGetIpoResearchForOpportunities:
    def test_returns_positive_only(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_analyst.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            _insert_calendar(conn, "GIPO", "2026-07-01", "upcoming")
            _insert_calendar(conn, "BIPO", "2026-07-01", "upcoming")
            _insert_ipo_research(conn, "GIPO", "POSITIVE", conviction=75)
            _insert_ipo_research(conn, "BIPO", "NEGATIVE", conviction=40)
            conn.commit()

        results = get_ipo_research_for_opportunities()
        symbols = [r["symbol"] for r in results]
        assert "GIPO" in symbols
        assert "BIPO" not in symbols

    def test_empty_when_no_data(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_analyst.get_engine", lambda: db_engine)
        assert get_ipo_research_for_opportunities() == []


class TestGetUnanalyzedIpoSymbols:
    def test_finds_unanalyzed(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_analyst.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            _insert_calendar(conn, "DONE", "2026-07-01", "upcoming")
            _insert_calendar(conn, "TODO", "2026-07-01", "upcoming")
            _insert_prospectus(conn, "DONE")
            _insert_prospectus(conn, "TODO")
            _insert_ipo_research(conn, "DONE")
            conn.commit()

        result = get_unanalyzed_ipo_symbols()
        assert "TODO" in result
        assert "DONE" not in result


class TestRunIpoAnalystBatch:
    def test_disabled(self, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_analyst.IPO_ANALYST_ENABLED", False)
        result = run_ipo_analyst_batch()
        assert result["ok"] is True
        assert result["skipped"] is True

    def test_none_pending(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_analyst.get_engine", lambda: db_engine)
        monkeypatch.setattr("app.engines.ipo_analyst.IPO_ANALYST_ENABLED", True)
        result = run_ipo_analyst_batch()
        assert result["ok"] is True
        assert result["count"] == 0


class TestProcessVerdictTargetRange:
    """Regression: the finalize schema emits FLAT target_base/low/high, but the
    persistence code read a nested `target_range` that never existed — so
    target_range and upside_pct were always empty on the research card."""

    def _verdict(self, **extra):
        v = {
            "pricing_view": "EXPENSIVE",
            "first_trade_view": "POSITIVE",
            "post_lockup_view": "NEUTRAL",
            "conviction_score": 75,
            "thesis": "x",
            "target_6m": 118.0,
        }
        v.update(extra)
        return v

    def test_builds_target_range_from_flat_fields(self, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_analyst._persist_ipo_research", lambda *a, **k: None)
        verdict = self._verdict(target_base=120.0, target_low=90.0, target_high=160.0)
        result = _process_ipo_verdict("SPCX", "us", {}, verdict, price=100.0)
        assert result["target_range"] == {"base": 120.0, "low": 90.0, "high": 160.0}
        assert result["upside_pct"] == pytest.approx(0.20)

    def test_falls_back_to_nested_target_range(self, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_analyst._persist_ipo_research", lambda *a, **k: None)
        verdict = self._verdict(target_range={"base": 50.0, "low": 40.0, "high": 70.0})
        result = _process_ipo_verdict("X", "us", {}, verdict, price=40.0)
        assert result["target_range"]["base"] == 50.0
        assert result["upside_pct"] == pytest.approx(0.25)

    def test_no_target_yields_empty_range(self, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_analyst._persist_ipo_research", lambda *a, **k: None)
        result = _process_ipo_verdict("X", "us", {}, self._verdict(), price=40.0)
        assert result["target_range"] == {}
        assert result["upside_pct"] is None


def test_pre_pricing_strips_fabricated_valuation(monkeypatch):
    # Anthropic case: no S-1, no offer price → the LLM fabricated a CHEAP verdict
    # with a 9.4x P/S, $32 target, etc. The pre-pricing backstop must strip it.
    monkeypatch.setattr("app.engines.ipo_analyst._persist_ipo_research", lambda *a, **k: None)
    verdict = {
        "pricing_view": "CHEAP", "first_trade_view": "POSITIVE", "post_lockup_view": "NEUTRAL",
        "conviction_score": 75, "thesis": "Leading AI lab.",
        "target_base": 35.0, "target_low": 22.0, "target_high": 45.0, "target_6m": 32.0,
        "valuation_vs_peers": {"implied_ps": 9.4, "peer_median_ps": 12.0, "premium_pct": -22},
        "first_trade_range": {"low_pct": 15, "mid_pct": 35, "high_pct": 60},
        "bull_cases": [{"title": "AI duopoly"}],
    }
    result = _process_ipo_verdict("ANTR", "us", {}, verdict, price=None, pre_pricing=True)
    assert result["view"] == "NEUTRAL"
    assert result["pricing_view"] is None
    assert result["valuation_vs_peers"] is None
    assert result["target_range"] == {}
    assert result["target_6m"] is None
    assert result["first_trade_range"] is None
    assert result["conviction"] <= 45
    assert result["pre_pricing"] is True
    # The qualitative narrative is kept.
    assert result["thesis"] == "Leading AI lab."
    assert result["bull_cases"]


def test_priced_ipo_keeps_valuation(monkeypatch):
    # Regression: a priced IPO (SpaceX) must be unaffected by the guard.
    monkeypatch.setattr("app.engines.ipo_analyst._persist_ipo_research", lambda *a, **k: None)
    verdict = {
        "pricing_view": "EXPENSIVE", "first_trade_view": "POSITIVE", "post_lockup_view": "NEUTRAL",
        "conviction_score": 75, "thesis": "x",
        "target_base": 195.0, "target_low": 140.0, "target_high": 250.0,
        "valuation_vs_peers": {"implied_ps": 94.5},
    }
    result = _process_ipo_verdict("SPCX", "us", {}, verdict, price=165.0, pre_pricing=False)
    assert result["pricing_view"] == "EXPENSIVE"
    assert result["valuation_vs_peers"] == {"implied_ps": 94.5}
    assert result["target_range"]["base"] == 195.0
    assert result.get("pre_pricing") is None
