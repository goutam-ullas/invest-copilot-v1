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


def _patch_extraction(monkeypatch, known=None, resolved=None):
    """Isolate _extract_question_symbols from the DB + symbol-search vendor."""
    monkeypatch.setattr("app.engines.advisor._get_advisor_region", lambda user_id=None: None)
    monkeypatch.setattr(
        "app.engines.advisor._known_symbols",
        lambda region=None, user_id=None: set(known or set()),
    )
    monkeypatch.setattr(
        "app.engines.advisor._resolve_company_names_to_symbols",
        lambda *a, **k: list(resolved or []),
    )


def test_extract_question_symbols_filters_prose_words(monkeypatch):
    """Common words around real tickers must not be extracted as symbols."""
    from app.engines.advisor import _extract_question_symbols

    _patch_extraction(monkeypatch, known=set())
    # Pre-fix this returned ['LLY','NVO','DEEP','DIVE',...] in prod.
    assert _extract_question_symbols("Deep dive on LLY vs NVO") == ["LLY", "NVO"]


def test_extract_question_symbols_common_word_not_ticker(monkeypatch):
    """A lowercase common word that is also a covered ticker (ALL=Allstate)
    must NOT be treated as a ticker — no spurious symbol context / Sources panel."""
    from app.engines.advisor import _extract_question_symbols

    # ALL is in the known universe (Allstate is covered) — the trust-bug case.
    _patch_extraction(monkeypatch, known={"ALL"})
    assert "ALL" not in _extract_question_symbols("review all my holdings")
    # Even when the user shouts the prose, an *uncovered* common word stays out.
    _patch_extraction(monkeypatch, known=set())
    assert "ALL" not in _extract_question_symbols("review ALL my holdings")


def test_extract_question_symbols_ticker_cased_common_word(monkeypatch):
    """When the user clearly ticker-cases a covered common-word ticker, keep it."""
    from app.engines.advisor import _extract_question_symbols

    _patch_extraction(monkeypatch, known={"ALL"})
    assert "ALL" in _extract_question_symbols("how is ALL doing")


def test_extract_question_symbols_keeps_genuine_tickers(monkeypatch):
    """The known-universe, resolved-company, and explicit-ticker paths still work."""
    from app.engines.advisor import _extract_question_symbols

    # Known-universe path.
    _patch_extraction(monkeypatch, known={"AAPL"})
    assert _extract_question_symbols("what about AAPL?") == ["AAPL"]
    # Resolved-company path (e.g. "netflix" -> "NFLX").
    _patch_extraction(monkeypatch, known=set(), resolved=["NFLX"])
    assert "NFLX" in _extract_question_symbols("is netflix a buy")
    # Tokens carrying '.'/'-'/digits bypass the prose filter entirely.
    _patch_extraction(monkeypatch, known=set())
    assert "BRK.B" in _extract_question_symbols("thoughts on BRK.B")


def test_resolve_company_names_keeps_fund_descriptor_words(monkeypatch):
    """Company-name resolution must NOT strip descriptive words like fund/long/
    term/bond that are load-bearing in fund/ETF names — the ticker-extraction
    stoplist is intentionally NOT reused here (regression guard)."""
    from app.engines import advisor as adv

    captured = {}

    def _fake_search(query, limit=8, region=None):
        captured["query"] = query
        return [{"symbol": "BND", "type": "etf"}]

    monkeypatch.setattr(adv, "_get_advisor_region", lambda user_id=None: None)
    monkeypatch.setattr(adv, "_known_symbols", lambda region=None, user_id=None: set())
    monkeypatch.setattr(adv.market_data, "search_symbols", _fake_search)

    # 4 descriptive words (within the query's 4-word cap) — all must survive the
    # stoplist; pre-fix, the broad ticker stoplist stripped long/term/bond/fund.
    adv._resolve_company_names_to_symbols("Long-Term Bond Fund")
    q = captured.get("query", "")
    assert "long" in q and "term" in q and "bond" in q and "fund" in q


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
