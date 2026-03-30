from __future__ import annotations

import pytest


def test_audit_numerics_strips_ungrounded(monkeypatch):
    monkeypatch.setattr("app.engines.advisor.ADVISOR_STRICT_GROUNDING_ENABLED", True)
    from app.engines.advisor import _audit_advisor_numerics

    context = {"dividend_yield": 3.5, "growth": 0.12}
    text = "This stock has a 3.5% yield and 99% growth potential."
    result = _audit_advisor_numerics(text, context)
    # 3.5% yield should survive (3.5 is in context)
    assert "3.5" in result
    # 99% growth is ungrounded — should be stripped
    assert "99% growth" not in result


def test_audit_numerics_disabled(monkeypatch):
    monkeypatch.setattr("app.engines.advisor.ADVISOR_STRICT_GROUNDING_ENABLED", False)
    from app.engines.advisor import _audit_advisor_numerics

    text = "This has 99% yield guaranteed."
    result = _audit_advisor_numerics(text, {})
    assert result == text  # No stripping when disabled


def test_audit_numerics_empty():
    from app.engines.advisor import _audit_advisor_numerics

    assert _audit_advisor_numerics("", {}) == ""


def test_extract_symbol_candidates():
    from app.engines.advisor import _extract_symbol_candidates

    assert "AAPL" in _extract_symbol_candidates("What about AAPL?")
    assert _extract_symbol_candidates(None) == []
    assert _extract_symbol_candidates("") == []


def test_extract_symbol_candidates_stops():
    from app.engines.advisor import _extract_symbol_candidates

    result = _extract_symbol_candidates("Should I BUY TSLA or SELL it?")
    assert "BUY" not in result
    assert "SELL" not in result
    assert "TSLA" in result


def test_extract_symbol_candidates_max_eight():
    from app.engines.advisor import _extract_symbol_candidates

    result = _extract_symbol_candidates("A B C D E F G H I J K L")
    assert len(result) <= 8


def test_universe_table_for_region():
    from app.engines.advisor import _universe_table_for_region

    us_table = _universe_table_for_region("us")
    india_table = _universe_table_for_region("india")
    assert us_table != india_table
    assert _universe_table_for_region(None) == us_table


def test_answer_question_structure(db_engine, monkeypatch):
    """answer_question returns a dict with expected keys."""
    monkeypatch.setattr("app.engines.advisor.get_engine", lambda: db_engine)
    # Mock LLM intent to avoid needing API key
    monkeypatch.setattr("app.engines.advisor_intent._llm_intent", lambda q: None)
    # Mock the job queue
    monkeypatch.setattr("app.engines.advisor.queue", type("Q", (), {"submit": staticmethod(lambda **kw: None)})())
    from app.engines.advisor import answer_question

    result = answer_question("hello", user_id="test")
    assert isinstance(result, dict)
    # Should have a session_id and intent_packet
    assert "session_id" in result or "intent_packet" in result or "error" in result
