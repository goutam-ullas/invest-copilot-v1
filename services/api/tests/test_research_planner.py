"""Tests for research_planner."""
from __future__ import annotations

import json
import pytest
from app.engines.research_planner import (
    ResearchPlan,
    _parse_plan,
    plan_research,
    VALID_SIGNALS,
    VALID_FRAMINGS,
)


def test_parse_plan_valid_json():
    raw = json.dumps({
        "symbols": ["TSLA"],
        "signals": ["consensus", "valuation", "technical"],
        "peers": ["RIVN", "GM"],
        "depth": "full",
        "framing": "buy_decision",
    })
    plan = _parse_plan(raw)
    assert plan.symbols == ["TSLA"]
    assert plan.signals == ["consensus", "valuation", "technical"]
    assert plan.peers == ["RIVN", "GM"]
    assert plan.depth == "full"
    assert plan.framing == "buy_decision"


def test_parse_plan_with_markdown_fences():
    raw = '```json\n{"symbols": ["AAPL"], "signals": ["risk"], "depth": "quick", "framing": "risk_review"}\n```'
    plan = _parse_plan(raw)
    assert plan.symbols == ["AAPL"]
    assert plan.signals == ["risk"]
    assert plan.depth == "quick"


def test_parse_plan_invalid_json():
    plan = _parse_plan("not json at all")
    assert plan.symbols == []
    assert plan.signals == []


def test_parse_plan_filters_invalid_signals():
    raw = json.dumps({
        "symbols": ["AAPL"],
        "signals": ["consensus", "bogus_signal", "valuation", "another_fake"],
    })
    plan = _parse_plan(raw)
    assert plan.signals == ["consensus", "valuation"]


def test_parse_plan_caps_signals_at_6():
    raw = json.dumps({
        "symbols": ["AAPL"],
        "signals": list(VALID_SIGNALS)[:8],
    })
    plan = _parse_plan(raw)
    assert len(plan.signals) <= 6


def test_parse_plan_invalid_framing_defaults():
    raw = json.dumps({
        "symbols": ["AAPL"],
        "signals": ["consensus"],
        "framing": "invalid_frame",
    })
    plan = _parse_plan(raw)
    assert plan.framing == "general_research"


def test_parse_plan_invalid_depth_defaults():
    raw = json.dumps({
        "symbols": ["AAPL"],
        "signals": ["consensus"],
        "depth": "ultra_deep",
    })
    plan = _parse_plan(raw)
    assert plan.depth == "full"


def test_parse_plan_symbols_uppercased():
    raw = json.dumps({
        "symbols": ["aapl", "msft"],
        "signals": ["consensus"],
    })
    plan = _parse_plan(raw)
    assert plan.symbols == ["AAPL", "MSFT"]


def test_parse_plan_peers_uppercased():
    raw = json.dumps({
        "symbols": ["TSLA"],
        "signals": ["valuation"],
        "peers": ["rivn", "gm"],
    })
    plan = _parse_plan(raw)
    assert plan.peers == ["RIVN", "GM"]


def test_parse_plan_caps_peers_at_3():
    raw = json.dumps({
        "symbols": ["AAPL"],
        "signals": ["valuation"],
        "peers": ["MSFT", "GOOG", "AMZN", "META", "NVDA"],
    })
    plan = _parse_plan(raw)
    assert len(plan.peers) <= 3


def test_plan_research_disabled(monkeypatch):
    monkeypatch.setattr("app.engines.research_planner.PLANNER_ENABLED", False)
    plan = plan_research("Should I buy TSLA?", symbols_hint=["TSLA"])
    assert plan.symbols == ["TSLA"]
    assert len(plan.signals) > 0
    assert plan.framing == "general_research"


def test_plan_research_with_cache(monkeypatch):
    monkeypatch.setattr("app.engines.research_planner.PLANNER_ENABLED", False)
    plan1 = plan_research("Should I buy AAPL?", symbols_hint=["AAPL"])
    plan2 = plan_research("Should I buy AAPL?", symbols_hint=["AAPL"])
    assert plan1.symbols == plan2.symbols


def test_research_plan_to_dict():
    plan = ResearchPlan(
        symbols=["AAPL"],
        signals=["consensus", "valuation"],
        peers=["MSFT"],
        depth="full",
        framing="buy_decision",
    )
    d = plan.to_dict()
    assert d["symbols"] == ["AAPL"]
    assert d["signals"] == ["consensus", "valuation"]
    assert d["framing"] == "buy_decision"


def test_valid_signals_has_required():
    required = {"consensus", "valuation", "technical", "risk", "sell_side", "forensic"}
    assert required <= VALID_SIGNALS


def test_valid_framings_has_required():
    required = {"buy_decision", "sell_decision", "risk_review", "portfolio_review"}
    assert required <= VALID_FRAMINGS
