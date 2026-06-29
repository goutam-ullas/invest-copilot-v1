"""Fix 1 — mid-synthesis continuation on max_tokens.

Drives _stream_agentic_analysis with a mocked Anthropic async stream that
truncates (stop_reason=max_tokens) on turn 1, to assert the loop CONTINUES
(streams the rest) instead of dead-ending — and that continuation is bounded.
"""

from __future__ import annotations

import asyncio
import json
import types

import pytest


class _Ev:
    def __init__(self, text: str):
        self.type = "content_block_delta"
        self.delta = types.SimpleNamespace(type="text_delta", text=text)


class _Msg:
    def __init__(self, text: str, stop_reason: str):
        self.content = [types.SimpleNamespace(type="text", text=text)]
        self.stop_reason = stop_reason
        self.usage = None


class _FakeStream:
    def __init__(self, text: str, stop_reason: str):
        self._text = text
        self._final = _Msg(text, stop_reason)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def __aiter__(self):
        yield _Ev(self._text)

    async def get_final_message(self):
        return self._final


def _make_client(turns: list[tuple[str, str]], counter: dict):
    """turns = [(text, stop_reason), ...] consumed one per stream() call."""
    it = iter(turns)

    class _Messages:
        def stream(self, **kwargs):
            counter["calls"] += 1
            try:
                text, stop = next(it)
            except StopIteration:
                text, stop = ("(no more)", "end_turn")
            return _FakeStream(text, stop)

    class _Client:
        def __init__(self, *a, **k):
            self.messages = _Messages()

    return _Client


def _drive(monkeypatch, turns):
    import anthropic
    import app.routes.advisor as adv
    counter = {"calls": 0}
    monkeypatch.setattr(anthropic, "AsyncAnthropic", _make_client(turns, counter))
    monkeypatch.setattr(adv, "_build_full_user_context", lambda uid: "")

    async def _collect():
        out = []
        async for chunk in adv._stream_agentic_analysis("Diagnose my portfolio", "user-1", history=[]):
            out.append(chunk)
        return out

    chunks = asyncio.run(_collect())
    tokens = []
    for c in chunks:
        for line in c.splitlines():
            if line.startswith("data: "):
                try:
                    ev = json.loads(line[6:])
                    if ev.get("type") == "token":
                        tokens.append(ev.get("token", ""))
                except Exception:
                    pass
    return "".join(tokens), counter["calls"]


def test_continues_past_max_tokens_truncation(monkeypatch):
    # Turn 1 truncates mid-synthesis; turn 2 completes. Continuation must stitch them.
    text, calls = _drive(monkeypatch, [
        ("Observation 1: NVDA concentration. Tradeoff A.", "max_tokens"),
        (" Observation 2: factor tilts. Observation 3: missing sectors. [SUGGEST: dig in]", "end_turn"),
    ])
    assert "Observation 1" in text
    assert "Observation 2" in text and "Observation 3" in text  # continuation worked
    assert calls == 2  # one continuation, not a dead-end


def test_continuation_is_bounded(monkeypatch):
    # Always max_tokens → must stop after MAX_CONTINUATIONS (no infinite loop).
    import app.routes.advisor as adv  # noqa
    text, calls = _drive(monkeypatch, [("chunk max", "max_tokens")] * 6)
    # 1 initial + MAX_CONTINUATIONS continuations = 3 stream calls, then break.
    assert calls == 3
    assert "chunk max" in text
