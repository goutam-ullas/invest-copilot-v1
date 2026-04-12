"""Tests for the get_opportunities copilot tool."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from app.migrations.runner import run_migrations
from app.engines.copilot_tools import run_tool, get_anthropic_tool_definitions
from app.engines.opportunities import get_compact_opportunities_for_context


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ---------- compact helper tests ----------

def test_compact_returns_empty_on_no_data(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    result = get_compact_opportunities_for_context(user_id=None, region="us", limit=5)
    assert result == []


def test_compact_strips_heavy_fields(monkeypatch):
    """Mock get_unified_opportunities to verify field filtering."""
    fake_opps = {
        "ok": True,
        "opportunities": [
            {
                "symbol": "AAPL",
                "sector": "Technology",
                "asset_type": "us_stock",
                "held": False,
                "opportunity_score": 78.5,
                "channel": "conviction",
                "channel_reason": "High analyst conviction",
                "conviction": 85,
                "upside_pct": 22.3,
                "summary": "Strong growth ahead",
                "why_now": "AI tailwinds",
                "portfolio_fit_score": 0.65,
                "portfolio_tags": ["fills_gap"],
                # Heavy fields that should be stripped:
                "bull_cases": [{"title": "AI", "body": "growth"}],
                "bear_cases": [{"title": "PE", "body": "high"}],
                "evidence_quotes": ["quote1"],
                "decision_card": {"action": "buy"},
                "probability_bull": 0.72,
                "key_risks": ["valuation"],
                "signals": {"rsi": 55},
                "price_snapshot": {"close": 180},
            }
        ],
        "meta": {},
    }
    monkeypatch.setattr(
        "app.engines.opportunities.get_unified_opportunities",
        lambda **kw: fake_opps,
    )
    result = get_compact_opportunities_for_context(user_id=None, limit=5)
    assert len(result) == 1
    opp = result[0]
    # Allowed fields present
    assert opp["symbol"] == "AAPL"
    assert opp["conviction"] == 85
    assert opp["upside_pct"] == 22.3
    assert opp["why_now"] == "AI tailwinds"
    # Heavy fields stripped
    assert "bull_cases" not in opp
    assert "bear_cases" not in opp
    assert "evidence_quotes" not in opp
    assert "decision_card" not in opp
    assert "probability_bull" not in opp
    assert "key_risks" not in opp
    assert "signals" not in opp
    assert "price_snapshot" not in opp


def test_compact_respects_limit(monkeypatch):
    fake_opps = {
        "ok": True,
        "opportunities": [
            {"symbol": f"SYM{i}", "conviction": 50 + i}
            for i in range(10)
        ],
        "meta": {},
    }
    monkeypatch.setattr(
        "app.engines.opportunities.get_unified_opportunities",
        lambda **kw: fake_opps,
    )
    result = get_compact_opportunities_for_context(user_id=None, limit=3)
    assert len(result) == 3


def test_compact_handles_failure(monkeypatch):
    def _boom(**kw):
        raise RuntimeError("db down")
    monkeypatch.setattr(
        "app.engines.opportunities.get_unified_opportunities",
        _boom,
    )
    result = get_compact_opportunities_for_context(user_id=None)
    assert result == []


# ---------- tool registration tests ----------

def test_get_opportunities_tool_registered():
    defs = get_anthropic_tool_definitions()
    names = [d["name"] for d in defs]
    assert "get_opportunities" in names


def test_get_opportunities_tool_schema():
    defs = get_anthropic_tool_definitions()
    tool = next(d for d in defs if d["name"] == "get_opportunities")
    assert "limit" in tool["input_schema"]["properties"]


# ---------- tool execution tests ----------

def test_run_tool_empty(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    result = run_tool("get_opportunities", {}, user_id=None)
    assert result["ok"] is True
    assert result["result"]["type"] == "opportunities"
    assert result["result"]["count"] == 0
    assert result["result"]["opportunities"] == []


def test_run_tool_with_limit(monkeypatch):
    fake_opps = {
        "ok": True,
        "opportunities": [
            {"symbol": "AAPL", "conviction": 85, "channel": "conviction"},
            {"symbol": "MSFT", "conviction": 80, "channel": "quality"},
        ],
        "meta": {},
    }
    monkeypatch.setattr(
        "app.engines.opportunities.get_unified_opportunities",
        lambda **kw: fake_opps,
    )
    result = run_tool("get_opportunities", {"limit": 1}, user_id=None)
    assert result["ok"] is True
    assert result["result"]["count"] == 1
    assert result["result"]["opportunities"][0]["symbol"] == "AAPL"
