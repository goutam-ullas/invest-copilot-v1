"""A failed run must not replace a real analysis.

When the agentic loop hits its iteration cap it still writes a row: view
NEUTRAL, conviction 40, and a triad that is the DCF scaled by 0.85 and 1.15.
Nothing about it looks manufactured on the read path, which orders by run_ts
and takes the newest. On 2026-08-28 four symbols — AVGO, GOOGL, MSFT, NVDA —
were served exactly that, and the API then ran out of credit so they could not
simply be re-run.

An older real verdict, clearly dated, beats a fresh fabricated one.
"""
from __future__ import annotations

import json

import pytest


def test_the_manufactured_verdict_declares_itself():
    from app.integrations.openai_llm import _fallback_verdict_from_tools
    v = _fallback_verdict_from_tools({"run_custom_dcf": {"implied_price": 100.0}})
    assert v["_analysis_degraded"] is True
    assert v["_degraded_reason"] == "max_iterations"
    # and it is otherwise indistinguishable, which is why the flag is needed
    assert v["view"] == "NEUTRAL" and v["conviction_score"] == 40
    assert v["target_low"] == pytest.approx(85.0)
    assert v["target_high"] == pytest.approx(115.0)


from app.engines.analyst import is_degraded_verdict as _degraded   # noqa: E402


def test_the_predicate_catches_both_the_flag_and_the_legacy_tell():
    assert _degraded({"analysis_degraded": True})
    # rows written before the flag existed
    assert _degraded({"methodology_used": ["timeout_fallback"]})
    assert _degraded({"methodology_used": ["error_fallback"]})
    assert _degraded(json.dumps({"methodology_used": ["timeout_fallback"]}))


def test_a_real_verdict_is_not_mistaken_for_a_degraded_one():
    assert not _degraded({"methodology_used": ["revenue_dcf", "forward_pe"]})
    assert not _degraded({"analysis_degraded": False})
    assert not _degraded({})
    assert not _degraded("not json at all")     # must not raise
    assert not _degraded(None)


def test_the_read_path_takes_a_window_rather_than_the_newest_row():
    """LIMIT 1 is what let a manufactured row win by being newer."""
    import pathlib
    src = pathlib.Path(__file__).resolve().parent.parent / "app" / "engines" / "analyst.py"
    text = src.read_text()
    assert "run_ts DESC LIMIT 6" in text
    assert "is_degraded_verdict(r.get(\"checklist_json\"))" in text
    # and a blank page is worse than a flagged one
    assert "Every row in the window is degraded" in text
