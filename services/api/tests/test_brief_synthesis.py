"""Tests for the Analyst's Note synthesis engine (brief_synthesis.py).

Covers the safety contract: feature-flag gating, empty-portfolio + invalid-
schema fallbacks, the advice-verb post-filter, evidence_refs wiring, and
persistence/round-trip. The LLM call and context assembly are mocked so the
tests are deterministic and offline.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

import app.engines.brief_synthesis as bs


@pytest.fixture(autouse=True)
def _clear_cache():
    bs._note_cache.clear()
    bs._market_note_cache.clear()
    yield
    bs._note_cache.clear()
    bs._market_note_cache.clear()


_VALID_RAW = {
    "headline": "Margin pressure is the week's thread",
    "market_take": "Late-cycle signals are firming while you sit 35% in growth — the overweight, not the tape, is the real risk this week.",
    "portfolio_read": "Margin compression touches NVDA and AMD; your utilities sleeve is the offset.",
    "stock_notes": [
        {"symbol": "NVDA", "body": "The beat validates the datacenter thesis; the next test is the March roadmap."},
        {"symbol": "AMD", "body": "Consensus is anchored to a soft guide the variant view says is too conservative."},
    ],
    "idea_pitch": {"symbol": "META", "body": "Estimates just turned and it fills your communication-services gap."},
    "watch_items": [
        {"symbol": "NVDA", "body": "Earnings in 12 days is the test; a margin miss would change the view."},
    ],
}


def test_disabled_returns_fallback(monkeypatch):
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", False)
    res = bs.generate_analyst_note("u1")
    assert res["ok"] is False
    assert res["reason"] == "feature_disabled"


def test_no_positions_falls_back(monkeypatch):
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(bs, "_assemble_note_context", lambda uid: None)
    res = bs.generate_analyst_note("u-empty")
    assert res["ok"] is False
    assert res["reason"] == "no_positions"


def test_invalid_schema_falls_back(monkeypatch):
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(bs, "_assemble_note_context", lambda uid: ("CTX", {"insight_by_symbol": {}}))
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", lambda **kw: {"headline": "x"})
    res = bs.generate_analyst_note("u-bad")
    # No market_take / portfolio_read → normalize returns None → fallback.
    assert res["ok"] is False
    assert res["reason"] == "invalid_response_schema"


def test_llm_error_falls_back(monkeypatch):
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(bs, "_assemble_note_context", lambda uid: ("CTX", {"insight_by_symbol": {}}))

    def _boom(**kw):
        raise RuntimeError("api down")
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", _boom)
    res = bs.generate_analyst_note("u-err")
    assert res["ok"] is False
    assert res["reason"].startswith("llm_error")


def test_advice_filter_strips_offending_note():
    raw = {
        "market_take": "The macro backdrop is firming.",
        "portfolio_read": "Your book leans growth.",
        "stock_notes": [
            {"symbol": "NVDA", "body": "You should buy NVDA now before earnings."},  # banned → dropped
            {"symbol": "AMD", "body": "The variant view says consensus is too cautious."},  # kept
        ],
        "idea_pitch": {},
        "watch_items": [],
    }
    note = bs._normalize_note(raw, {"insight_by_symbol": {}})
    assert note is not None
    syms = [n["symbol"] for n in note["stock_notes"]]
    assert syms == ["AMD"], f"advice note should be stripped, got {syms}"


def test_advice_filter_keeps_analysis_verbs():
    assert bs._contains_advice("we would lean into the datacenter thesis") is False
    assert bs._contains_advice("the thesis is under pressure") is False
    assert bs._contains_advice("you should sell your position") is True
    assert bs._contains_advice("price target of $420") is True


# --- Market-only note (no-holdings users) ---------------------------------

_MARKET_RAW = {
    "headline": "Rates settle, tech firms, energy leads",
    "market_take": "Yields eased after a cooler CPI print, lifting rate-sensitive growth while energy held the bid.",
    "market_news": [
        {"headline": "CPI cooler than expected", "analysis": "Eases the rate path; supports duration-sensitive growth."},
    ],
    "portfolio_read": "",
    "stock_notes": [],
    "idea_pitch": {},
    "watch_items": [{"symbol": None, "body": "Fed minutes Wednesday set the next leg for rates."}],
}


def test_market_only_disabled(monkeypatch):
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", False)
    res = bs.generate_market_only_note()
    assert res["ok"] is False and res["reason"] == "feature_disabled"


def test_market_only_note_authors_and_caches(monkeypatch):
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(bs, "_assemble_market_only_context", lambda region="us": "CTX")
    calls = {"n": 0}

    def _llm(**kw):
        calls["n"] += 1
        return dict(_MARKET_RAW)
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", _llm)

    res = bs.generate_market_only_note()
    assert res["ok"] is True
    n = res["narrative"]
    assert n["market_take"]
    assert len(n["market_news"]) >= 1
    assert n["stock_notes"] == [] and n["portfolio_read"] == ""  # portfolio fields empty
    # Second call hits the shared market-wide cache (no second LLM call).
    res2 = bs.generate_market_only_note()
    assert res2.get("cached") is True
    assert calls["n"] == 1


def test_successful_note_persists_and_refs(db_engine, monkeypatch):
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(bs, "get_engine", lambda: db_engine)
    monkeypatch.setattr(bs, "_assemble_note_context",
                        lambda uid: ("CTX", {"insight_by_symbol": {"NVDA": 42}, "held": ["NVDA", "AMD"]}))
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", lambda **kw: dict(_VALID_RAW))

    res = bs.generate_analyst_note("u-ok")
    assert res["ok"] is True
    note = res["narrative"]
    assert note["headline"].startswith("Margin pressure")
    assert len(note["stock_notes"]) == 2
    # evidence_refs carry the symbol + mapped insight id (NVDA → 42).
    nvda = next(n for n in note["stock_notes"] if n["symbol"] == "NVDA")
    assert nvda["evidence_refs"][0]["symbol"] == "NVDA"
    assert nvda["evidence_refs"][0]["insight_id"] == 42
    assert note["idea_pitch"]["symbol"] == "META"

    # Persisted + round-trippable for the email renderer.
    persisted = bs.get_persisted_note("u-ok")
    assert persisted is not None
    assert persisted["headline"].startswith("Margin pressure")
    assert len(persisted["stock_notes"]) == 2
    assert persisted["cadence"] == "weekly"
    assert persisted["period_start"] == bs.narrative_period_start()
    assert persisted["period_end"] == bs.narrative_period_end()


def test_weekly_period_starts_on_monday():
    assert bs.narrative_period_start(date(2026, 10, 13)) == "2026-10-12"
    assert bs.narrative_period_end("2026-10-12") == "2026-10-18"


def test_persisted_week_prevents_reauthor_after_cache_loss(db_engine, monkeypatch):
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(bs, "get_engine", lambda: db_engine)
    monkeypatch.setattr(bs, "_assemble_note_context", lambda uid: ("CTX", {"insight_by_symbol": {}}))
    calls = {"n": 0}

    def _llm(**kwargs):
        calls["n"] += 1
        return dict(_VALID_RAW)

    monkeypatch.setattr("app.integrations.openai_llm._call_claude", _llm)
    first = bs.generate_analyst_note("u-week")
    assert first["ok"] is True
    bs._note_cache.clear()  # simulate a deploy or worker restart
    second = bs.generate_analyst_note("u-week")
    assert second["ok"] is True
    assert second.get("persisted") is True
    assert calls["n"] == 1


def test_demo_perspective_is_stable_within_week_and_rotates_next_week():
    from app.engines.demo_seeder import demo_weekly_note

    monday = demo_weekly_note(datetime(2026, 10, 12, tzinfo=timezone.utc))
    sunday = demo_weekly_note(datetime(2026, 10, 18, tzinfo=timezone.utc))
    next_monday = demo_weekly_note(datetime(2026, 10, 19, tzinfo=timezone.utc))

    assert monday["week_key"] == sunday["week_key"] == "2026-W42"
    assert monday["headline"] == sunday["headline"]
    assert next_monday["week_key"] == "2026-W43"
    assert next_monday["headline"] != monday["headline"]


def test_market_news_normalized():
    raw = {
        "market_take": "lede", "portfolio_read": "read",
        "stock_notes": [], "idea_pitch": {}, "watch_items": [],
        "market_news": [
            {"headline": "Fed holds rates", "analysis": "Signals a pause; supports duration."},
            {"headline": "", "analysis": "no headline → dropped"},
            {"headline": "Oil spikes", "analysis": "You should buy energy now"},  # advice → dropped
            {"headline": "Jobs report hot", "analysis": "Pushes cut expectations out."},
            {"headline": "CPI cools", "analysis": "Risk-on for growth."},
            {"headline": "Extra story", "analysis": "capped out beyond three"},
        ],
    }
    note = bs._normalize_note(raw, {"insight_by_symbol": {}})
    titles = [m["headline"] for m in note["market_news"]]
    assert "Fed holds rates" in titles
    assert "Oil spikes" not in titles   # advice analysis dropped
    assert "" not in titles             # empty headline dropped
    assert len(note["market_news"]) <= 3   # capped at 3
    for m in note["market_news"]:
        assert m["headline"] and m["analysis"]


def test_normalize_caps_lists():
    raw = {
        "market_take": "lede",
        "portfolio_read": "read",
        "stock_notes": [{"symbol": f"S{i}", "body": f"note {i}"} for i in range(8)],
        "idea_pitch": {},
        "watch_items": [{"symbol": None, "body": f"watch {i}"} for i in range(6)],
    }
    note = bs._normalize_note(raw, {"insight_by_symbol": {}})
    assert len(note["stock_notes"]) == 4   # capped
    assert len(note["watch_items"]) == 3   # capped
    assert note["idea_pitch"] is None      # empty {} → None
