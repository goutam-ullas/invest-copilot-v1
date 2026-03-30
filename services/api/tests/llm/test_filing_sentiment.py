"""LLM eval: Filing sentiment engine vs Financial PhraseBank golden data.

Runs each labeled financial sentence through the sentiment engine's LLM prompt
and measures classification accuracy.

Usage:
    PYTHONPATH=. pytest tests/llm/test_filing_sentiment.py -v --run-llm
"""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.llm

GOLDEN_PATH = Path(__file__).parent.parent / "golden" / "financial_phrasebank_sample.csv"

LABEL_MAP = {
    "positive": lambda s: s > 0.2,
    "negative": lambda s: s < -0.2,
    "neutral": lambda s: -0.2 <= s <= 0.2,
}


def _load_golden():
    rows = []
    with open(GOLDEN_PATH) as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append((row["sentence"], row["label"]))
    return rows


@pytest.fixture(scope="module")
def golden_sentences():
    return _load_golden()


def _call_sentiment(text: str, api_key: str) -> dict:
    """Call the filing sentiment LLM with a single sentence."""
    import anthropic

    client = anthropic.Anthropic(api_key=api_key)

    from app.engines.filing_sentiment import _SYSTEM_PROMPT, _BASE_PROPERTIES

    msg = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=500,
        system=_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": f"Analyze this filing excerpt:\n\n{text}"}],
        tools=[{
            "name": "extract_sentiment",
            "description": "Extract structured sentiment signals",
            "input_schema": {
                "type": "object",
                "properties": _BASE_PROPERTIES,
                "required": list(_BASE_PROPERTIES.keys()),
            },
        }],
        tool_choice={"type": "tool", "name": "extract_sentiment"},
    )

    for block in msg.content:
        if block.type == "tool_use":
            return block.input
    return {}


@pytest.mark.llm
def test_sentiment_accuracy(golden_sentences, anthropic_api_key):
    """Classification accuracy should be >= 0.75 on the golden dataset."""
    correct = 0
    total = 0
    errors = []

    for sentence, expected_label in golden_sentences[:20]:  # Subset for cost control
        try:
            result = _call_sentiment(sentence, anthropic_api_key)
            score = result.get("sentiment_score", 0)
            checker = LABEL_MAP[expected_label]
            if checker(score):
                correct += 1
            else:
                errors.append({
                    "sentence": sentence[:80],
                    "expected": expected_label,
                    "got_score": score,
                })
            total += 1
        except Exception as e:
            errors.append({"sentence": sentence[:80], "error": str(e)})
            total += 1

    accuracy = correct / total if total > 0 else 0
    print(f"\n=== Sentiment Accuracy: {correct}/{total} = {accuracy:.1%} ===")
    if errors:
        print(f"Misclassifications: {json.dumps(errors[:5], indent=2)}")

    assert accuracy >= 0.75, f"Accuracy {accuracy:.1%} below 0.75 threshold"


@pytest.mark.llm
def test_sentiment_tone_consistency(anthropic_api_key):
    """Strongly positive text should have management_tone='confident'."""
    text = "Revenue surged 40% year-over-year to a record $15 billion. We are raising full-year guidance and expect continued momentum across all segments."
    result = _call_sentiment(text, anthropic_api_key)

    assert result.get("management_tone") == "confident"
    assert result.get("guidance_direction") == "raised"
    assert result.get("sentiment_score", 0) > 0.5


@pytest.mark.llm
def test_sentiment_negative_detection(anthropic_api_key):
    """Strongly negative text should be detected correctly."""
    text = "The company reported a net loss of $500 million and lowered full-year guidance by 20%. Management cited severe macroeconomic headwinds and announced a 25% workforce reduction."
    result = _call_sentiment(text, anthropic_api_key)

    assert result.get("management_tone") in ("cautious", "defensive")
    assert result.get("guidance_direction") == "lowered"
    assert result.get("sentiment_score", 0) < -0.3
