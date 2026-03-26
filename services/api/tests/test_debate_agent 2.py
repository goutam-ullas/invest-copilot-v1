from __future__ import annotations

import json
import pytest

from app.engines.debate_agent import (
    argue_bull_case,
    argue_bear_case,
    adjudicate,
    run_debate,
    is_debate_eligible,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_BULL_RESPONSE = {
    "narrative": "AAPL is a dominant platform with strong FCF.",
    "key_arguments": ["Services revenue growing 15% YoY", "iPhone installed base 1B+"],
    "conviction_score": 78,
    "target_upside_pct": 0.30,
    "key_risks_acknowledged": ["High P/E limits multiple expansion"],
}

_BEAR_RESPONSE = {
    "narrative": "AAPL faces China revenue risk and slowing hardware growth.",
    "key_risks": ["China ban risk on 30% of revenue", "iPhone saturation"],
    "conviction_score": 55,
    "downside_target_pct": -0.20,
    "bull_arguments_rebutted": ["Services growth already priced in at 30x"],
}

_ADJUDICATION_RESPONSE = {
    "net_view": "BUY",
    "conviction": 70,
    "net_thesis": "AAPL's services moat justifies a modest premium; China risk caps upside.",
    "key_disagreements": ["Services growth durability"],
    "probability_bull": 0.65,
    "why_bull_wins": "Services margin expansion is structural",
    "why_bear_wins": None,
    "action": "BUY",
    "target_upside_pct": 0.18,
    "primary_risk": "China regulatory action",
}


def _make_llm_mock(*responses):
    """Returns a mock that cycles through the given response dicts."""
    calls = list(responses)
    idx = {"i": 0}

    def _mock(system, user, schema_hint):
        resp = calls[idx["i"] % len(calls)]
        idx["i"] += 1
        return resp

    return _mock


# ---------------------------------------------------------------------------
# 1. argue_bull_case returns dict with narrative and conviction_score
# ---------------------------------------------------------------------------

def test_argue_bull_case_returns_dict(monkeypatch):
    monkeypatch.setattr("app.engines.debate_agent.call_openai_json", _make_llm_mock(_BULL_RESPONSE))
    result = argue_bull_case("AAPL", "Revenue: 400B", "Facts: strong")
    assert isinstance(result, dict)
    assert "narrative" in result
    assert "conviction_score" in result
    assert result["conviction_score"] == 78


# ---------------------------------------------------------------------------
# 2. argue_bear_case receives bull case in user prompt
# ---------------------------------------------------------------------------

def test_argue_bear_case_includes_bull_rebuttal(monkeypatch):
    captured = {}

    def _mock_llm(system, user, schema_hint):
        captured["user"] = user
        return _BEAR_RESPONSE

    monkeypatch.setattr("app.engines.debate_agent.call_openai_json", _mock_llm)
    argue_bear_case("AAPL", "Revenue: 400B", "Facts: strong", _BULL_RESPONSE)
    assert "Bull case to rebut" in captured["user"]
    assert json.dumps(_BULL_RESPONSE)[:20] in captured["user"]


# ---------------------------------------------------------------------------
# 3. adjudicate returns valid net_view
# ---------------------------------------------------------------------------

def test_adjudicate_returns_valid_view(monkeypatch):
    monkeypatch.setattr("app.engines.debate_agent.call_openai_json", _make_llm_mock(_ADJUDICATION_RESPONSE))
    result = adjudicate("AAPL", _BULL_RESPONSE, _BEAR_RESPONSE, "Revenue: 400B")
    assert result["net_view"] in ("BUY", "HOLD", "SELL")
    assert isinstance(result.get("conviction"), int)


# ---------------------------------------------------------------------------
# 4. run_debate full pipeline → merged dict has analyst_view, conviction, debate key
# ---------------------------------------------------------------------------

def test_run_debate_full_pipeline(monkeypatch):
    monkeypatch.setattr(
        "app.engines.debate_agent.call_openai_json",
        _make_llm_mock(_BULL_RESPONSE, _BEAR_RESPONSE, _ADJUDICATION_RESPONSE),
    )
    result = run_debate("AAPL", "Revenue: 400B", "Facts: strong")
    assert "analyst_view" in result
    assert result["analyst_view"] in ("BUY", "HOLD", "SELL")
    assert "conviction" in result
    assert isinstance(result["conviction"], int)
    assert "debate" in result
    debate = result["debate"]
    assert "bull" in debate
    assert "bear" in debate
    assert "adjudication" in debate
    assert "probability_bull" in debate
    assert isinstance(debate["probability_bull"], float)


# ---------------------------------------------------------------------------
# 5. run_debate: bull parse failure → graceful fallback, no crash
# ---------------------------------------------------------------------------

def test_run_debate_bull_parse_failure(monkeypatch):
    def _bad_llm(system, user, schema_hint):
        raise ValueError("bad JSON from LLM")

    monkeypatch.setattr("app.engines.debate_agent.call_openai_json", _bad_llm)
    result = run_debate("AAPL", "Revenue: 400B", "Facts: strong")
    # Must not crash; returns a valid dict
    assert isinstance(result, dict)
    # Fallback bull_case has conviction_score=60
    if result.get("debate"):
        assert result["debate"]["bull"]["conviction_score"] == 60


# ---------------------------------------------------------------------------
# 6. is_debate_eligible: active_coverage → True when ANALYST_USE_DEBATE=True
# ---------------------------------------------------------------------------

def test_is_debate_eligible_active_coverage(monkeypatch):
    monkeypatch.setattr("app.engines.debate_agent.ANALYST_USE_DEBATE", True)
    monkeypatch.setattr("app.engines.debate_agent.DEBATE_ACTIVE_COVERAGE_ONLY", True)
    assert is_debate_eligible("AAPL", "active_coverage") is True


# ---------------------------------------------------------------------------
# 7. is_debate_eligible: watching tier → False (active_coverage_only=True)
# ---------------------------------------------------------------------------

def test_is_debate_eligible_watching(monkeypatch):
    monkeypatch.setattr("app.engines.debate_agent.ANALYST_USE_DEBATE", True)
    monkeypatch.setattr("app.engines.debate_agent.DEBATE_ACTIVE_COVERAGE_ONLY", True)
    assert is_debate_eligible("AAPL", "watching") is False


# ---------------------------------------------------------------------------
# 8. ANALYST_USE_DEBATE=False → is_debate_eligible returns False regardless of tier
# ---------------------------------------------------------------------------

def test_debate_disabled(monkeypatch):
    monkeypatch.setattr("app.engines.debate_agent.ANALYST_USE_DEBATE", False)
    # Even with active_coverage, debate should be disabled
    assert is_debate_eligible("AAPL", "active_coverage") is False

    # run_debate should still return a safe dict (not crash) even if called directly
    monkeypatch.setattr(
        "app.engines.debate_agent.call_openai_json",
        _make_llm_mock(_BULL_RESPONSE, _BEAR_RESPONSE, _ADJUDICATION_RESPONSE),
    )
    result = run_debate("AAPL", "Revenue: 400B", "Facts: strong")
    assert isinstance(result, dict)
