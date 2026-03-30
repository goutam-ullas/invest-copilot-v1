from __future__ import annotations

import pytest

from app.engines.advisor_rules import rule_based_answer


_SAMPLE_ROWS = [
    {"symbol": "AAPL", "name": "Apple", "risk_band": "low", "score_total": 85, "score_growth": 70, "score_value": 60},
    {"symbol": "TSLA", "name": "Tesla", "risk_band": "high", "score_total": 78, "score_growth": 95, "score_value": 30},
    {"symbol": "JNJ", "name": "J&J", "risk_band": "low", "score_total": 72, "score_growth": 40, "score_value": 80},
    {"symbol": "NVDA", "name": "Nvidia", "risk_band": "medium", "score_total": 90, "score_growth": 88, "score_value": 45},
]


def test_basic_structure():
    result = rule_based_answer("show me picks", _SAMPLE_ROWS)
    assert result["mode"] == "rules"
    assert isinstance(result["candidates"], list)
    assert isinstance(result["key_points"], list)
    assert "insight" in result


def test_low_risk_filter():
    result = rule_based_answer("show me low risk stocks", _SAMPLE_ROWS)
    for c in result["candidates"]:
        assert c["risk_band"] in ("low", "medium")


def test_growth_sort():
    result = rule_based_answer("I want growth stocks", _SAMPLE_ROWS)
    scores = [c["score_total"] for c in result["candidates"]]
    # First candidate should be highest growth scorer
    assert result["candidates"][0]["symbol"] == "TSLA"


def test_value_sort():
    result = rule_based_answer("value investing picks", _SAMPLE_ROWS)
    assert result["candidates"][0]["symbol"] == "JNJ"


def test_portfolio_overlap_rationale():
    result = rule_based_answer("picks", _SAMPLE_ROWS, portfolio_symbols={"AAPL"})
    aapl = [c for c in result["candidates"] if c["symbol"] == "AAPL"]
    if aapl:
        assert "portfolio" in aapl[0]["rationale"].lower()


def test_max_five_candidates():
    big_rows = [{"symbol": f"SYM{i}", "risk_band": "low", "score_total": i} for i in range(20)]
    result = rule_based_answer("show all", big_rows)
    assert len(result["candidates"]) <= 5


def test_empty_rows():
    result = rule_based_answer("picks", [])
    assert result["candidates"] == []
    assert result["mode"] == "rules"
