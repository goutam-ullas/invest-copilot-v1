"""The loop must say WHY it stopped, not always blame the iteration cap.

Measured on MSFT 2026-08-30 with tool-name logging: the run used 9 of 24
iterations and stopped because the model returned text instead of calling a
tool. The post-loop handler logged "max iterations reached" and stamped
`_degraded_reason: "max_iterations"` regardless.

That mislabel had a cost. lead_analyst.py:40-49 records the response to these
failures being a cap raise, 12 -> 14; production then ran 24. The cap was never
the binding constraint, so no increment could have worked — and two rounds of
effort went into the wrong lever.
"""
from __future__ import annotations

import inspect

from app.integrations import openai_llm


def test_the_break_records_a_distinct_reason():
    src = inspect.getsource(openai_llm)
    assert '_stop_reason = "no_tool_call"' in src, (
        "the no-tool-call break no longer records its own reason"
    )
    assert '_stop_reason = "max_iterations"' in src, "no default stop reason"


def test_the_fallback_carries_the_real_reason():
    """`_fallback_verdict_from_tools` hardcodes "max_iterations". The caller must
    overwrite it, or every early break is reported as budget exhaustion."""
    src = inspect.getsource(openai_llm)
    assert 'fallback["_degraded_reason"] = _stop_reason' in src

    made = openai_llm._fallback_verdict_from_tools({})
    assert made["_degraded_reason"] == "max_iterations", (
        "the hardcoded default changed; the override above may now be a no-op"
    )


def test_the_cap_warning_is_not_logged_on_an_early_break():
    """Logging 'max iterations reached' when 9 of 24 were used is what sent the
    diagnosis to the wrong lever twice."""
    src = inspect.getsource(openai_llm)
    idx = src.index('agentic loop: max iterations (%d) reached')
    guard = src[max(0, idx - 200):idx]
    assert '_stop_reason == "max_iterations"' in guard, (
        "the cap warning is unconditional again"
    )
