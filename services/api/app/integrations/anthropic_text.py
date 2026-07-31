# app/integrations/anthropic_text.py
"""Pull the assistant text out of an Anthropic response, whatever blocks it holds.

WHY THIS EXISTS. `resp.content[0].text` is correct only while the FIRST content
block is a text block. Reasoning-capable models (claude-opus-5 and the rest of the
5 series) may return a `ThinkingBlock` first, and then `content[0].text` raises

    AttributeError: 'ThinkingBlock' object has no attribute 'text'

Measured 2026-07-31: this silently killed **6 of 12** arm samples, and explains the
otherwise-unexplained 4-of-9 losses in the first live ledger accrual. It reads as
"the model returned nothing usable" rather than "we looked in the wrong slot", so
it costs data without producing an error anyone sees.

Three separate call sites had the same line. Two of them (`advisor_insights`,
`portfolio_strategy`) are PRODUCT paths, not eval paths, and both now resolve to
5-series models — so this was live, not confined to the research code.

Deliberately tolerant of shape: accepts the SDK object, a list of blocks, dicts, or
anything exposing `.type`/`.text`, because the same defect should not come back
through a slightly different response wrapper.
"""
from __future__ import annotations

from typing import Any


def _block_text(block: Any) -> str | None:
    """Text of ONE content block, or None if it carries none (thinking, tool_use)."""
    if isinstance(block, str):
        return block or None
    if isinstance(block, dict):
        if block.get("type") in (None, "text"):
            t = block.get("text")
            return t if isinstance(t, str) and t else None
        return None
    btype = getattr(block, "type", None)
    # Only a text block is claimed. A thinking/tool_use block has no assistant
    # prose in it, and quietly substituting its contents would be worse than
    # returning nothing — reasoning text is not an answer.
    if btype is not None and btype != "text":
        return None
    t = getattr(block, "text", None)
    return t if isinstance(t, str) and t else None


def extract_text(resp: Any, *, join: str = "") -> str | None:
    """Concatenate every TEXT block of an Anthropic response. None if there are none.

    Returns None rather than "" so a caller can tell "the model produced no text"
    apart from "the model produced an empty string" — the missing-vs-empty
    distinction that keeps turning a lookup bug into a phantom data shortage.
    """
    if resp is None:
        return None
    blocks = getattr(resp, "content", resp)
    if blocks is None:
        return None
    if not isinstance(blocks, (list, tuple)):
        blocks = [blocks]
    parts = [t for t in (_block_text(b) for b in blocks) if t]
    return join.join(parts) if parts else None
