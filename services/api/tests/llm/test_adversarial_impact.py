"""LLM eval: Adversarial challenge quality.

Tests that the bear challenger produces substantive, data-grounded counterarguments
rather than rubber-stamp agreements.

Usage:
    PYTHONPATH=. pytest tests/llm/test_adversarial_impact.py -v --run-llm
"""
from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.llm


# ---------------------------------------------------------------------------
# Module-scoped fixture: call adversarial_challenge once and cache
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def adversarial_result(anthropic_api_key):
    """Call the bear challenger once and cache across tests."""
    os.environ["ANTHROPIC_API_KEY"] = anthropic_api_key

    from app.engines.analyst_tools import _handle_adversarial_challenge

    result = _handle_adversarial_challenge(
        {
            "current_thesis": (
                "AAPL is significantly undervalued at 30x PE with 8% revenue growth, "
                "strong margins (30% operating), pristine balance sheet, and a massive "
                "services ecosystem growing at 15%. The stock should trade at 35x forward "
                "earnings given its quality premium and recurring revenue flywheel."
            ),
            "key_assumptions": {
                "revenue_growth": "8%",
                "services_growth": "15%",
                "margin_expansion": "50bps/yr",
                "terminal_pe": 25,
                "buyback_yield": "3%",
            },
        },
        quant_context=(
            "PE: 30.2, Forward PE: 27.5, EV/EBITDA: 22.8, Rev growth: 8.1%, "
            "FCF yield: 3.2%, Insider net buy 90d: -$12M (net selling), "
            "RSI: 58, Piotroski: 7/9, Beneish: -2.8 (clean), "
            "Sell-side: 28 Buy / 8 Hold / 2 Sell, Mean target: $205"
        ),
    )
    return result


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@pytest.mark.llm
def test_adversarial_produces_rebuttals(adversarial_result):
    """Adversarial challenge should produce non-empty rebuttals or thesis challenge."""
    result = adversarial_result

    has_rebuttals = (
        isinstance(result.get("rebuttals"), list)
        and len(result["rebuttals"]) > 0
    )
    has_challenge = (
        isinstance(result.get("thesis_challenge"), str)
        and len(result["thesis_challenge"]) > 20
    )
    assert has_rebuttals or has_challenge, \
        f"Expected rebuttals or thesis_challenge, got keys: {list(result.keys())}"


@pytest.mark.llm
def test_adversarial_references_data(adversarial_result):
    """Challenge should reference actual data points, not just generic concerns."""
    result = adversarial_result

    # Collect all text from the response
    all_text = str(result).lower()

    data_keywords = [
        "pe", "p/e", "30", "8%", "growth", "margin", "fcf",
        "insider", "selling", "revenue", "valuation", "multiple",
        "earnings", "buyback", "services",
    ]
    found = [kw for kw in data_keywords if kw in all_text]
    assert len(found) >= 2, \
        f"Challenge should reference data points. Found: {found}"


@pytest.mark.llm
def test_adversarial_not_rubber_stamp(adversarial_result):
    """Response should contain disagreement language, not just agreement."""
    result = adversarial_result

    all_text = str(result).lower()

    disagreement_words = [
        "however", "risk", "concern", "overestimat", "challenge",
        "question", "unlikely", "downside", "vulnerable", "weak",
        "threat", "slow", "declin", "compress", "erode", "unsustain",
        "overval", "expensive", "premium", "justify",
    ]
    found = [w for w in disagreement_words if w in all_text]
    assert len(found) >= 2, \
        f"Bear challenger should use disagreement language. Found only: {found}"
