# app/engines/expectations/pack_leak_check.py
"""Expectations Engine Phase 3 (PR-3.3, Stage B) — the LLM leak-check BACKSTOP.

The blind-pack regex firewall (quant_briefing._blind_pack_lint + the
retrieval scrubber + the spot-proximity redactor) catches the overwhelming
majority of price/target/valuation leaks — but a regex firewall has an
INFINITE tail: rare exotic phrasings far from spot ("premium north of 320",
"our number is 350", "worth a good deal more than the current handle") can
still slip through. Chasing pattern completeness is a losing game, and
aggressively stripping all prose numbers would kill the legitimate
fundamentals a grader NEEDS (margins, growth rates, segment fractions).

This module is the robust close: a cheap **Haiku single-shot** that reads a
blind pack's free text and returns any PRICE / TARGET / VALUATION number it
sees — the semantic backstop the regex can't be. It runs BEFORE any LLM seat
consumes a pack:

  - If it flags tokens → we REDACT those exact substrings from the pack (a
    fresh, deep-copied pack; the caller passes the redacted pack to the seats),
    and the caller may choose to abstain the LLM seats for that symbol if the
    leak was severe. The DETERMINISTIC seats are unaffected (they never read
    the pack text).
  - If Haiku is unavailable (no key / error) → degrade to "pass" and log a
    WARNING (the regex firewall still ran; this is the belt-and-suspenders
    layer, so its absence is a downgrade, not an open door).

The price-blind invariant is load-bearing: a seat that sees a price defeats
the whole architecture. This module is the FINAL gate before that never
happens.

Gated by XE_PACK_LEAK_CHECK_ENABLED (default ON when a seat runs) — but the
whole seat path is dark, so it never fires in prod until a seat runs.

Engine contract: returns a dict, NEVER raises. Reads only the pack + Haiku.
"""
from __future__ import annotations

import copy
import json
import logging
import re
from typing import Any

from ...core.config import settings

log = logging.getLogger(__name__)

LEAK_CHECK_VERSION = "pack_leak_check:v1"

# The free-text surfaces of a blind pack a price could hide in. Structured
# numeric fields (fundamentals ratios, segment fractions, consensus GROWTH) are
# blind-safe BY CONSTRUCTION (the assembler whitelists them) and are NOT scanned
# — scanning them would risk redacting the legitimate fundamentals the grader
# needs. Only free prose (snippet text/title, sector/name strings) is checked.
_TEXT_FIELDS = ("text", "title")

# Haiku is instructed to exclude percentages/margins/bps, but occasionally slips
# (flags "5.8%"). A bare percentage / bps / fraction is a legitimate fundamental,
# NOT a price — dropping it keeps the growth signal in the pack. Keep anything
# with a currency symbol or a price-context word.
_PCT_ONLY = re.compile(r'^\s*[-+]?\d[\d,\.]*\s*%\s*$')
_HAS_PCT = re.compile(r'\d\s*%')
_HAS_BPS = re.compile(r'\bbps\b|basis\s*points?', re.I)
_PRICE_CTX = re.compile(r'price|target|per\s*share|worth|valued|fair\s*value|objective|\$|€|£|¥', re.I)


def _is_false_positive_token(token: str) -> bool:
    s = token.strip()
    if _PRICE_CTX.search(s):
        return False  # currency / explicit price context → a real price, keep
    if _PCT_ONLY.match(s):
        return True
    if _HAS_PCT.search(s) or _HAS_BPS.search(s):
        return True   # a percentage/bps expression → fundamental, not a price
    return False


def _flag_enabled() -> bool:
    return bool(getattr(settings, "XE_PACK_LEAK_CHECK_ENABLED", True))


def _leak_model() -> str:
    return getattr(settings, "XE_PACK_LEAK_CHECK_MODEL",
                   "claude-haiku-4-5-20251001")


# ── Pack → checkable text ────────────────────────────────────────────────────

def _collect_texts(pack: dict) -> list[str]:
    """Gather the free-prose strings a price could hide in: snippet text +
    title + the sector/name metadata. Deliberately EXCLUDES structured numeric
    fields (they're blind-safe by construction). Deduped, bounded."""
    ev = (pack or {}).get("evidence") or {}
    out: list[str] = []
    for key in ("name", "sector"):
        v = ev.get(key)
        if isinstance(v, str) and v.strip():
            out.append(v.strip())
    for s in (ev.get("snippets") or []):
        if not isinstance(s, dict):
            continue
        for f in _TEXT_FIELDS:
            v = s.get(f)
            if isinstance(v, str) and v.strip():
                out.append(v.strip())
    # de-dup, preserve order, bound total to keep the Haiku call cheap
    seen: set[str] = set()
    deduped: list[str] = []
    for t in out:
        if t not in seen:
            seen.add(t)
            deduped.append(t[:800])
        if len(deduped) >= 40:
            break
    return deduped


_LEAK_SYSTEM = """You are a strict compliance scanner. You are given short text
excerpts from a company research pack that MUST NOT contain any stock price,
analyst price target, per-share valuation, or dollar-value valuation number.

Your ONLY job: return the exact numeric TOKENS in the text that state or imply
such a value. This includes:
  - a share price or price target (e.g. "$320", "320 a share", "premium north
    of 350", "our number is 400", "worth 250")
  - a per-share intrinsic/fair value ("fair value of 280", "intrinsic value 190")
  - a market cap or enterprise value dollar figure
  - a valuation MULTIPLE stated together with an implied price

Do NOT flag:
  - growth rates, margins, percentages, or basis points ("grew 20%", "35% margin")
  - years / dates ("in 2026", "Q3 2025")
  - segment revenue FRACTIONS ("Cloud is 40% of revenue")
  - unit counts, headcounts, or non-monetary quantities

Return the offending substrings VERBATIM as they appear (so they can be located
and redacted). If there are none, return an empty list."""

_LEAK_SCHEMA = {
    "leaked_tokens": "list of str — the exact price/target/valuation substrings found, verbatim; empty if none",
}


def check_pack(pack: dict) -> dict:
    """Run the Haiku leak-check backstop over a blind pack's free text.

    Returns:
        {
          "ok": bool,                 # False only on a hard internal error
          "checked": bool,            # did Haiku actually run?
          "leaked": bool,             # did Haiku flag any token?
          "tokens": [str, ...],       # verbatim offending substrings
          "degraded": bool,           # True when Haiku was unavailable → passed
          "model_id": str | None,
          "version": str,
        }
    Never raises. When disabled or Haiku is unavailable it returns
    leaked=False + degraded=True (the regex firewall already ran).
    """
    base = {"ok": True, "checked": False, "leaked": False, "tokens": [],
            "degraded": False, "model_id": None, "version": LEAK_CHECK_VERSION}
    if not isinstance(pack, dict):
        return {**base, "ok": False}
    if not _flag_enabled():
        return {**base, "degraded": True}

    texts = _collect_texts(pack)
    if not texts:
        # nothing free-prose to check → trivially clean
        return {**base, "checked": True}

    model = _leak_model()
    try:
        from ...integrations.openai_llm import _call_claude
        user = (
            "Scan these excerpts. Return every price/target/valuation number "
            "token you find, verbatim.\n\nEXCERPTS:\n" +
            "\n---\n".join(f"[{i}] {t}" for i, t in enumerate(texts))
        )
        raw = _call_claude(_LEAK_SYSTEM, user, _LEAK_SCHEMA, model)
    except Exception as e:
        # Haiku unavailable → degrade to PASS + warn (the regex firewall ran).
        log.warning("pack_leak_check degraded to pass (Haiku unavailable): %s", e)
        return {**base, "degraded": True, "model_id": model}

    toks = raw.get("leaked_tokens") if isinstance(raw, dict) else None
    if isinstance(toks, str):
        try:
            toks = json.loads(toks)
        except json.JSONDecodeError:
            toks = [toks]
    tokens: list[str] = []
    for t in (toks or []):
        s = str(t or "").strip()
        if s and not _is_false_positive_token(s):
            tokens.append(s[:120])
    tokens = tokens[:50]
    if tokens:
        log.warning("pack_leak_check flagged %d leaked token(s) in %s: %s",
                    len(tokens), pack.get("symbol"), tokens[:8])
    return {**base, "checked": True, "leaked": bool(tokens),
            "tokens": tokens, "model_id": model}


# ── Redaction ────────────────────────────────────────────────────────────────

def redact_pack(pack: dict, tokens: list[str]) -> dict:
    """Return a DEEP-COPIED pack with each flagged token substring replaced by
    `[redacted]` in every free-prose field. The original is untouched. Matching
    is literal + case-insensitive (a token Haiku returned verbatim). Never
    raises — on any failure returns the input pack unchanged."""
    if not tokens or not isinstance(pack, dict):
        return pack
    try:
        out = copy.deepcopy(pack)
    except Exception:
        return pack
    # Build one case-insensitive alternation of the (escaped) tokens, longest
    # first so a token that is a superstring of another wins.
    escaped = sorted((re.escape(t) for t in tokens if t), key=len, reverse=True)
    if not escaped:
        return out
    try:
        pat = re.compile("|".join(escaped), re.I)
    except re.error:
        return out

    def _scrub(s: Any) -> Any:
        if isinstance(s, str) and s:
            return pat.sub("[redacted]", s)
        return s

    ev = out.get("evidence")
    if isinstance(ev, dict):
        for key in ("name", "sector"):
            if isinstance(ev.get(key), str):
                ev[key] = _scrub(ev[key])
        for s in (ev.get("snippets") or []):
            if isinstance(s, dict):
                for f in _TEXT_FIELDS:
                    if isinstance(s.get(f), str):
                        s[f] = _scrub(s[f])
    out["_leak_check_redacted"] = True
    return out


def guard_pack_for_seats(pack: dict) -> dict:
    """The one call an LLM seat's runner makes BEFORE handing a pack to Haiku/
    Sonnet/OpenAI. Runs the leak-check backstop; if it flags tokens, returns a
    REDACTED copy of the pack + the finding. The returned pack is ALWAYS safe to
    hand an LLM seat (any flagged price is redacted).

    Returns:
        {
          "pack": dict,               # the pack to hand the seat (redacted if needed)
          "leak_check": dict,         # the check_pack() result
          "redacted": bool,           # was anything redacted?
          "abstain_recommended": bool # severe leak → caller may abstain LLM seats
        }
    Never raises.
    """
    result = {"pack": pack, "leak_check": {"ok": True, "checked": False,
              "leaked": False, "tokens": [], "degraded": not _flag_enabled()},
              "redacted": False, "abstain_recommended": False}
    try:
        check = check_pack(pack)
        result["leak_check"] = check
        if check.get("leaked") and check.get("tokens"):
            result["pack"] = redact_pack(pack, check["tokens"])
            result["redacted"] = True
            # A large number of distinct leaked tokens suggests the whole pack
            # is contaminated (redaction may have gutted the evidence) — let the
            # caller decide to abstain the LLM seats rather than grade mush.
            result["abstain_recommended"] = len(check["tokens"]) >= 8
    except Exception as e:
        log.warning("guard_pack_for_seats failed (passing through): %s", e)
    return result
