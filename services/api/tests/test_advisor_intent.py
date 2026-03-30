from __future__ import annotations

import pytest


def test_extract_symbols_basic():
    from app.engines.advisor_intent import _extract_symbols

    result = _extract_symbols("What about AAPL and MSFT?")
    assert "AAPL" in result
    assert "MSFT" in result
    assert _extract_symbols(None) == []
    assert _extract_symbols("") == []


def test_extract_symbols_filters_common_words():
    from app.engines.advisor_intent import _extract_symbols

    result = _extract_symbols("Should I BUY TSLA or SELL it in USD?")
    assert "BUY" not in result
    assert "SELL" not in result
    assert "USD" not in result
    assert "TSLA" in result


def test_extract_symbols_max_eight():
    from app.engines.advisor_intent import _extract_symbols

    result = _extract_symbols("A B C D E F G H I J K")
    assert len(result) <= 8


def test_extract_symbols_deduplicates():
    from app.engines.advisor_intent import _extract_symbols

    result = _extract_symbols("AAPL is great, AAPL is the best")
    assert result.count("AAPL") == 1


def test_deterministic_intent_empty():
    from app.engines.advisor_intent import _deterministic_intent

    result = _deterministic_intent("")
    assert result["intent"] == "clarify"
    assert result["source"] == "deterministic"


def test_deterministic_intent_orchestrate():
    from app.engines.advisor_intent import _deterministic_intent

    result = _deterministic_intent("run the analyst pipeline")
    assert result["intent"] == "orchestrate_pipeline"


def test_deterministic_intent_status():
    from app.engines.advisor_intent import _deterministic_intent

    result = _deterministic_intent("what's the status of the current run?")
    assert result["intent"] == "status_check"


def test_deterministic_intent_comparison():
    from app.engines.advisor_intent import _deterministic_intent

    result = _deterministic_intent("compare AAPL vs MSFT")
    assert result["intent"] == "symbol_comparison"
    assert len(result["entities"]["symbols"]) == 2


def test_deterministic_intent_recommendation():
    from app.engines.advisor_intent import _deterministic_intent

    result = _deterministic_intent("what should I buy?")
    assert result["intent"] == "recommendation_request"


def test_deterministic_intent_strategy():
    from app.engines.advisor_intent import _deterministic_intent

    result = _deterministic_intent("change my risk profile to conservative")
    assert result["intent"] == "strategy_tuning"


def test_deterministic_intent_general():
    from app.engines.advisor_intent import _deterministic_intent

    result = _deterministic_intent("what is the PE ratio of AAPL?")
    assert result["intent"] == "general_qna"
    assert result["source"] == "deterministic"


def test_to_float():
    from app.engines.advisor_intent import _to_float

    assert _to_float(3.14) == 3.14
    assert _to_float("42") == 42.0
    assert _to_float(None) is None
    assert _to_float("not a number") is None


def test_parse_intent_packet_no_llm(monkeypatch):
    """Without LLM, parse_intent_packet returns deterministic result."""
    # Settings is frozen — mock _llm_intent to return None instead
    monkeypatch.setattr("app.engines.advisor_intent._llm_intent", lambda q: None)
    from app.engines.advisor_intent import parse_intent_packet

    result = parse_intent_packet("what should I buy?")
    assert result["source"] == "deterministic"
    assert result["intent"] == "recommendation_request"


def test_build_execution_plan_orchestrate():
    from app.engines.advisor_intent import build_execution_plan

    intent = {"intent": "orchestrate_pipeline", "entities": {"symbols": ["AAPL"]}}
    plan = build_execution_plan(intent, region="us", top_n=5)
    assert isinstance(plan, dict)
    assert "plan_type" in plan


def test_build_execution_plan_recommendation():
    from app.engines.advisor_intent import build_execution_plan

    intent = {"intent": "recommendation_request", "entities": {"symbols": []}}
    plan = build_execution_plan(intent, region="us", top_n=5)
    assert isinstance(plan, dict)
    assert "plan_type" in plan


def test_evaluate_recommendation_policy_no_rows():
    from app.engines.advisor_intent import evaluate_recommendation_policy

    intent = {"intent": "recommendation_request"}
    result = evaluate_recommendation_policy(intent_packet=intent, analyst_rows=None)
    assert isinstance(result, dict)
    assert result["ready"] is False


def test_evaluate_recommendation_policy_good_rows():
    from app.engines.advisor_intent import evaluate_recommendation_policy

    intent = {"intent": "recommendation_request"}
    rows = [
        {
            "symbol": "AAPL",
            "analyst_view": "POSITIVE",
            "conviction": 80,
            "checklist_json": {"evidence_count": 3},
            "analyst_score": 85,
        }
    ]
    result = evaluate_recommendation_policy(intent_packet=intent, analyst_rows=rows)
    assert isinstance(result, dict)
    assert result["ready"] is True
    assert result["ready_rows"] >= 1


def test_build_definitive_recommendations():
    from app.engines.advisor_intent import build_definitive_recommendations

    rows = [
        {
            "symbol": "AAPL",
            "analyst_view": "POSITIVE",
            "conviction": 85,
            "analyst_score": 90,
            "upside_pct": 0.15,
            "target_range": {"target_low": 140, "target_base": 160, "target_high": 180},
            "checklist_json": {},
            "evidence_ids": ["e1"],
        },
        {
            "symbol": "GOOG",
            "analyst_view": "NEUTRAL",
            "conviction": 60,
            "analyst_score": 70,
            "upside_pct": 0.05,
            "target_range": {},
            "checklist_json": {},
            "evidence_ids": [],
        },
    ]
    recs = build_definitive_recommendations(rows)
    assert isinstance(recs, list)
    if recs:
        assert recs[0]["symbol"] == "AAPL"  # Higher conviction first
        assert "action" in recs[0]
