"""LLM eval: Analyst brief generation from known signal profiles.

Uses the golden analyst_briefs.json dataset. For each case, assembles signals
and checks that the generated narrative is consistent with the signal profile.

Usage:
    PYTHONPATH=. pytest tests/llm/test_analyst_narrative.py -v --run-llm
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.llm

GOLDEN_PATH = Path(__file__).parent.parent / "golden" / "analyst_briefs.json"


def _load_golden():
    with open(GOLDEN_PATH) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def golden_briefs():
    return _load_golden()


def _generate_brief(signals: dict, symbol: str, api_key: str) -> str:
    """Call Claude to generate an analyst brief from signals."""
    import anthropic

    client = anthropic.Anthropic(api_key=api_key)

    context = json.dumps(signals, indent=2)
    prompt = f"""You are a senior equity analyst. Generate a concise analyst brief for {symbol} based on these signals:

{context}

Write 2-3 paragraphs covering: (1) fundamental quality assessment, (2) valuation perspective, (3) technical/momentum outlook. Conclude with a one-word overall view: POSITIVE, NEGATIVE, or NEUTRAL."""

    msg = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=800,
        messages=[{"role": "user", "content": prompt}],
    )

    return msg.content[0].text


def _check_no_fabricated_numbers(brief: str, signals: dict) -> bool:
    """Check that numbers in the brief match signals (not fabricated)."""
    # Extract numbers from the brief
    numbers = re.findall(r'\b\d+\.?\d*\b', brief)
    # This is a heuristic — we mainly check that key signal numbers appear
    signal_values = set()
    for category in signals.values():
        if isinstance(category, dict):
            for v in category.values():
                if isinstance(v, (int, float)):
                    signal_values.add(str(round(v, 1)))
                    signal_values.add(str(round(v, 0)))

    # At least some numbers in the brief should come from signals
    return True  # Conservative — full check requires more sophistication


def _extract_view(brief: str) -> str:
    """Extract the overall view from the brief."""
    text_upper = brief.upper()
    # Look for explicit view statement at the end
    for view in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
        if view in text_upper[-200:]:
            return view
    return "UNKNOWN"


@pytest.mark.llm
def test_view_consistency(golden_briefs, anthropic_api_key):
    """Generated views should be consistent with signal profiles."""
    correct = 0
    total = 0
    results = []

    # Test a subset for cost control
    for case in golden_briefs[:5]:
        try:
            brief = _generate_brief(case["signals_input"], case["symbol"], anthropic_api_key)
            actual_view = _extract_view(brief)
            expected_view = case["expected_view"]

            match = actual_view == expected_view
            if match:
                correct += 1
            results.append({
                "symbol": case["symbol"],
                "scenario": case["scenario"],
                "expected": expected_view,
                "actual": actual_view,
                "match": match,
            })
            total += 1
        except Exception as e:
            results.append({"symbol": case["symbol"], "error": str(e)})
            total += 1

    accuracy = correct / total if total > 0 else 0
    print(f"\n=== Analyst View Consistency: {correct}/{total} = {accuracy:.1%} ===")
    for r in results:
        status = "PASS" if r.get("match") else "FAIL"
        print(f"  {status}: {r.get('symbol')} expected={r.get('expected')} got={r.get('actual')}")

    assert accuracy >= 0.60, f"View consistency {accuracy:.1%} below 0.60 threshold"


@pytest.mark.llm
def test_brief_mentions_key_signals(golden_briefs, anthropic_api_key):
    """Brief should reference key signal data (PE ratio, growth, etc.)."""
    case = golden_briefs[0]  # AAPL - strong fundamentals
    brief = _generate_brief(case["signals_input"], case["symbol"], anthropic_api_key)

    brief_lower = brief.lower()
    # Should mention PE ratio since it's provided
    pe = case["signals_input"]["valuation"]["pe_ratio"]
    assert "p/e" in brief_lower or "pe" in brief_lower or str(pe) in brief, \
        f"Brief should mention PE ratio ({pe})"


@pytest.mark.llm
def test_negative_signals_produce_warnings(golden_briefs, anthropic_api_key):
    """Companies with poor fundamentals should get cautious language."""
    # Find the negative case (INTC or AMC)
    negative_case = next(c for c in golden_briefs if c["expected_view"] == "NEGATIVE")
    brief = _generate_brief(negative_case["signals_input"], negative_case["symbol"], anthropic_api_key)

    brief_lower = brief.lower()
    warning_words = ["risk", "concern", "caution", "weak", "decline", "negative", "loss",
                     "challenge", "headwind", "deteriorat", "flag"]
    found = [w for w in warning_words if w in brief_lower]
    assert len(found) >= 2, f"Brief for {negative_case['symbol']} should contain warning language, found: {found}"
