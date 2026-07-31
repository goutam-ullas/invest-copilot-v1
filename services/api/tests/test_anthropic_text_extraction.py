"""Reasoning models put a ThinkingBlock first; `content[0].text` raises on it.

Measured 2026-07-31: this silently killed 6 of 12 arm samples and explains the
4-of-9 losses in the first live ledger accrual. It presents as "the model returned
nothing usable", not as an error, so it costs data without surfacing anything.
Two of the three call sites were PRODUCT paths already resolving to 5-series models.
"""
from __future__ import annotations

import pytest

from app.integrations.anthropic_text import extract_text


class _Block:
    def __init__(self, type_, text=None, thinking=None):
        self.type = type_
        if text is not None:
            self.text = text
        if thinking is not None:
            self.thinking = thinking


class _Thinking:
    """No `.text` attribute at all — the exact shape that raised AttributeError."""
    type = "thinking"

    def __init__(self, thinking):
        self.thinking = thinking


class _Resp:
    def __init__(self, content):
        self.content = content


def test_the_actual_failure_a_thinking_block_FIRST():
    r = _Resp([_Thinking("let me reason about this"), _Block("text", '{"ordinal_score": 1}')])
    assert extract_text(r) == '{"ordinal_score": 1}'


def test_the_old_expression_really_would_have_raised():
    """Pins the defect itself, so the fix cannot be quietly reverted to
    content[0].text by someone who thinks it is equivalent."""
    r = _Resp([_Thinking("..."), _Block("text", "answer")])
    with pytest.raises(AttributeError):
        _ = r.content[0].text


def test_reasoning_text_is_NEVER_substituted_for_the_answer():
    """A thinking block is not an answer. Falling back to it would turn a lookup
    bug into fabricated content, which is worse than returning nothing."""
    r = _Resp([_Thinking("the answer is probably 5")])
    assert extract_text(r) is None


def test_plain_text_first_still_works():
    assert extract_text(_Resp([_Block("text", "hello")])) == "hello"


def test_multiple_text_blocks_are_joined_in_order():
    r = _Resp([_Thinking("x"), _Block("text", '{"a":'), _Block("text", ' 1}')])
    assert extract_text(r) == '{"a": 1}'


def test_tool_use_blocks_are_skipped():
    r = _Resp([_Block("tool_use"), _Block("text", "final")])
    assert extract_text(r) == "final"


def test_no_text_returns_None_not_empty_string():
    """None vs "" is the missing-vs-empty distinction. Collapsing them is what
    turns a lookup bug into a phantom data shortage."""
    assert extract_text(_Resp([])) is None
    assert extract_text(_Resp(None)) is None
    assert extract_text(None) is None
    assert extract_text(_Resp([_Block("text", "")])) is None


def test_dict_and_bare_shapes_are_tolerated():
    """The same defect must not return through a different response wrapper."""
    assert extract_text([{"type": "thinking"}, {"type": "text", "text": "ok"}]) == "ok"
    assert extract_text([{"text": "ok"}]) == "ok"
    assert extract_text(_Resp(_Block("text", "single"))) == "single"


def test_no_call_site_still_indexes_content_zero():
    """Three sites shared the bug and two were product paths. A regression here is
    invisible in normal operation — it just loses samples."""
    import pathlib
    api = pathlib.Path(__file__).resolve().parents[1]
    for rel in ("app/evals/variant_expectations.py",
                "app/engines/advisor_insights.py",
                "app/engines/portfolio_strategy.py"):
        # CODE only. The first version of this test grepped raw source and failed
        # on the comments explaining the fix -- a lint that cannot tell code from
        # prose reports the cure as the disease.
        code = "\n".join(ln for ln in (api / rel).read_text().splitlines()
                         if not ln.lstrip().startswith("#"))
        assert "content[0].text" not in code, f"{rel} still indexes content[0]"


def test_a_shape_error_is_not_retried_as_if_it_were_transient():
    """The costlier half. The AttributeError was caught by the retry handler,
    judged non-transient, and re-sent FIVE MORE TIMES — every failed name burned
    5 paid calls to reproduce a deterministic bug. Extraction must sit outside
    the retry block."""
    import pathlib, re
    src = (pathlib.Path(__file__).resolve().parents[1]
           / "app/evals/variant_expectations.py").read_text()
    fn = src[src.index("def _anthropic_chat"):]
    fn = fn[:fn.index("\ndef ")]
    body = fn[fn.index("for _attempt"):]
    # the extraction must come AFTER the except handler closes
    assert body.index("except Exception") < body.index("extract_text"), (
        "extraction is back inside the try — a shape bug will burn 5 calls again")
