"""Tests for quant_briefing.py — QuantBriefing dataclass and builder."""
from __future__ import annotations

import pytest
from app.engines.quant_briefing import QuantBriefing, build_quant_briefing


def test_quant_briefing_defaults():
    """QuantBriefing with no data should serialize without error."""
    qb = QuantBriefing(symbol="AAPL")
    assert qb.symbol == "AAPL"
    assert qb.current_price is None
    assert qb.valuation_methods == []
    d = qb.to_dict()
    assert isinstance(d, dict)
    assert d["symbol"] == "AAPL"


def test_quant_briefing_to_llm_context_minimal():
    """to_llm_context should produce readable text even with minimal data."""
    qb = QuantBriefing(symbol="AAPL", name="Apple Inc", sector="Technology",
                       current_price=185.50)
    ctx = qb.to_llm_context()
    assert "AAPL" in ctx
    assert "Apple Inc" in ctx
    assert "$185.50" in ctx


def test_quant_briefing_to_llm_context_with_valuation():
    """Valuation methods and dispersion should render properly."""
    qb = QuantBriefing(
        symbol="AAPL",
        current_price=185.50,
        valuation_methods=[
            {"method": "sector_pe", "target": 200.0, "weight": 1.0},
            {"method": "dcf_lite", "target": 220.0, "weight": 0.85},
        ],
        target_range={
            "available": True,
            "target_base": 210.0,
            "target_low": 195.0,
            "target_high": 225.0,
            "confidence": 0.65,
        },
        dispersion={
            "spread_pct": 0.10,
            "anchor_count": 2,
            "min_method": "sector_pe",
            "min_target": 200.0,
            "max_method": "dcf_lite",
            "max_target": 220.0,
        },
        upside_to_base=0.132,
    )
    ctx = qb.to_llm_context()
    assert "sector_pe" in ctx
    assert "dcf_lite" in ctx
    assert "$210.00" in ctx
    assert "13.2%" in ctx
    assert "DISPERSION" in ctx


def test_quant_briefing_to_llm_context_with_forensic():
    """Forensic section should render with red flags."""
    qb = QuantBriefing(
        symbol="XYZ",
        forensic={
            "piotroski_f": 3,
            "beneish_m": -1.5,
            "beneish_flag": True,
            "accruals_ratio": 0.12,
            "cash_conversion_ratio": 0.4,
        },
    )
    ctx = qb.to_llm_context()
    assert "Piotroski F-score: 3/9" in ctx
    assert "MANIPULATION RISK" in ctx
    assert "Accruals ratio: 0.120" in ctx


def test_quant_briefing_to_llm_context_with_insider():
    """Insider cluster buy should render with special indicator."""
    qb = QuantBriefing(
        symbol="XYZ",
        insider={
            "net_buy_90d_usd": 2500000,
            "cluster_buy_flag": True,
            "cluster_buy_count": 4,
            "cluster_buy_window_days": 10,
            "short_interest_pct": 12.5,
            "short_interest_trend": "increasing",
        },
    )
    ctx = qb.to_llm_context()
    assert "Cluster buy" in ctx
    assert "$2,500,000" in ctx
    assert "12.5%" in ctx
    assert "increasing" in ctx


def test_build_quant_briefing_minimal(monkeypatch):
    """Builder should work with minimal prepared dict and no DB access."""
    # Mock out all DB-dependent fetch functions to return None
    monkeypatch.setattr("app.engines.quant_briefing.QUANT_BRIEFING_ENABLED", True)

    def _mock_forensic(sym):
        return None
    def _mock_consensus(sym):
        return None
    def _mock_sentiment(sym):
        return None
    def _mock_insider(sym):
        return None
    def _mock_comps(sym):
        return None

    monkeypatch.setattr("app.engines.forensic_signals.fetch_forensic_signals", _mock_forensic)
    monkeypatch.setattr("app.engines.consensus_engine.fetch_consensus_signals", _mock_consensus)
    monkeypatch.setattr("app.engines.filing_sentiment.fetch_filing_sentiment", _mock_sentiment)
    monkeypatch.setattr("app.engines.insider_engine.fetch_insider_signals", _mock_insider)
    monkeypatch.setattr("app.engines.comps_engine.fetch_comps", _mock_comps)

    prepared = {
        "price_snapshot": {"price": 100.0},
        "price_signals": {"rsi_14": 55.0, "ma_cross": "neutral", "ann_vol": 0.25},
        "sell_side_consensus": {"counts": {"buy": 10, "hold": 5, "sell": 2}},
        "valuation": {"pe_fwd": 18.5, "ps_fwd": 3.2},
        "upside_pct": 0.15,
    }
    target_range = {
        "available": True,
        "target_base": 115.0,
        "target_low": 105.0,
        "target_high": 125.0,
        "confidence": 0.60,
        "methods": ["sector_pe", "dcf_lite"],
        "anchors_detail": [
            {"method": "sector_pe", "target": 110.0, "weight": 1.0},
            {"method": "dcf_lite", "target": 120.0, "weight": 0.85},
        ],
        "dispersion_pct": 0.091,
    }

    qb = build_quant_briefing(
        symbol="TEST", name="Test Corp", sector="Technology",
        prepared=prepared, checklist={}, target_range=target_range,
        facts_out=None,
    )
    assert qb.symbol == "TEST"
    assert qb.current_price == 100.0
    assert len(qb.valuation_methods) == 2
    assert qb.upside_to_base == 0.15
    assert qb.technicals.get("rsi_14") == 55.0

    ctx = qb.to_llm_context()
    assert "TEST" in ctx
    assert "sector_pe" in ctx


def test_blend_analyst_verdict_basic():
    """blend_analyst_verdict should produce correct blended scores."""
    from app.engines.analyst_modules.evidence import blend_analyst_verdict

    def mock_score_from_signals(signals):
        return 60.0, "NEUTRAL"

    def mock_heuristic(*a, **kw):
        return {}

    def mock_filter(*a, **kw):
        return []

    def mock_json_safe(x):
        return x

    verdict = {
        "analyst_view": "POSITIVE",
        "conviction_score": 80,
        "quality_adjustment": 10,
        "thesis": "Strong growth story with improving margins.",
        "risks": ["Competition intensifying"],
        "explanation_short": "Buy on margin expansion catalysts.",
        "catalysts": ["Q2 earnings beat"],
        "debate": {"bull": {}, "bear": {}, "adjudication": {}},
        "probability_bull": 0.70,
    }

    result = blend_analyst_verdict(
        verdict=verdict,
        quant_briefing=None,
        facts_out=None,
        checklist={},
        merged_signals={},
        score_from_signals=mock_score_from_signals,
        heuristic_fallback=mock_heuristic,
        filter_quotes=mock_filter,
        json_safe=mock_json_safe,
        symbol="AAPL",
    )

    # Blended score: 0.5 * 60 + 0.5 * 80 = 70
    assert result["score"] == pytest.approx(70.0)
    assert result["view"] == "POSITIVE"  # LLM conviction 80 >= 65 → POSITIVE
    assert result["quality_adjustment"] == 10
    assert result["thesis"] == "Strong growth story with improving margins."


def test_debate_agent_legacy_imports():
    """Legacy debate functions should still be importable."""
    from app.engines.debate_agent import (
        run_debate, argue_bull_case, argue_bear_case, adjudicate,
        is_debate_eligible, ANALYST_USE_DEBATE,
    )
    assert callable(run_debate)
    assert callable(is_debate_eligible)


def test_debate_agent_adversarial_imports():
    """New adversarial debate functions should be importable."""
    from app.engines.debate_agent import (
        run_adversarial_debate, run_single_pass_analysis,
        argue_bull_case_v2, argue_bear_case_v2, adjudicate_v2,
        ANALYST_ADVERSARIAL_DEBATE, DEBATE_BULL_MODEL, DEBATE_BEAR_MODEL,
        DEBATE_ARBITRATOR_MODEL,
    )
    assert callable(run_adversarial_debate)
    assert callable(run_single_pass_analysis)
    # Phase 7.8+: ANALYST_ADVERSARIAL_DEBATE is env-driven (cold fallback for
    # Lead Analyst v2). Only assert the value is a bool — default shipped as 1.
    assert isinstance(ANALYST_ADVERSARIAL_DEBATE, bool)
    assert "haiku" in DEBATE_BULL_MODEL
    assert "haiku" in DEBATE_BEAR_MODEL
    assert "sonnet" in DEBATE_ARBITRATOR_MODEL
