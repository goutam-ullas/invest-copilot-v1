# app/engines/filing_sentiment.py
"""Filing sentiment engine — NLP extraction from 8-K and 10-K/Q filings.

Uses Claude (sonnet) to extract structured sentiment signals from SEC filing text
already stored in company_docs. No external data subscriptions needed.

Output signals: management_tone, guidance_direction, forward/risk language scores,
key themes, sentiment score, confidence.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings

log = logging.getLogger(__name__)

FILING_SENTIMENT_ENABLED = os.getenv("FILING_SENTIMENT_ENABLED", "1").lower() in ("1", "true", "yes")
FILING_SENTIMENT_MODEL = os.getenv("FILING_SENTIMENT_MODEL", "claude-sonnet-4-20250514")
FILING_SENTIMENT_MAX_CHARS = int(os.getenv("FILING_SENTIMENT_MAX_CHARS", "4000"))
FILING_SENTIMENT_TIMEOUT = float(os.getenv("FILING_SENTIMENT_TIMEOUT", "30"))

_SYSTEM_PROMPT = """You are a senior equity analyst reading an SEC filing excerpt.
Extract structured sentiment signals. Be specific — cite exact phrases or numbers.

Rules:
- management_tone: "confident" if language is assertive/optimistic with specific targets;
  "cautious" if hedged/qualified; "defensive" if excuses/blaming externals; "neutral" if factual/dry.
- guidance_direction: "raised" if explicit upward revision; "lowered" if downward;
  "maintained" if reaffirmed; "not_given" if no forward guidance found.
- forward_language_score (0-100): % of text that is forward-looking vs backward-looking.
  100 = entirely about future plans/projections; 0 = entirely about past results.
- risk_language_score (0-100): density of risk/uncertainty language (e.g., "may", "could",
  "risk", "uncertainty", "challenging", "headwinds"). 100 = saturated with risk language.
- key_themes: top 3-5 business themes mentioned (e.g., "AI investment", "margin expansion",
  "international growth", "supply chain normalization").
- sentiment_score: -1.0 (very negative) to 1.0 (very positive). 0 = neutral.
- reasoning: 1-2 sentences explaining your assessment with evidence from the text."""

_TOOL = {
    "name": "filing_sentiment",
    "description": "Submit structured sentiment analysis of the SEC filing excerpt.",
    "input_schema": {
        "type": "object",
        "required": ["management_tone", "guidance_direction", "forward_language_score",
                      "risk_language_score", "key_themes", "sentiment_score", "reasoning"],
        "properties": {
            "management_tone": {
                "type": "string",
                "enum": ["confident", "cautious", "defensive", "neutral"],
            },
            "guidance_direction": {
                "type": "string",
                "enum": ["raised", "maintained", "lowered", "not_given"],
            },
            "forward_language_score": {"type": "number", "minimum": 0, "maximum": 100},
            "risk_language_score": {"type": "number", "minimum": 0, "maximum": 100},
            "key_themes": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
            "sentiment_score": {"type": "number", "minimum": -1, "maximum": 1},
            "reasoning": {"type": "string"},
        },
    },
}


# ---------------------------------------------------------------------------
# LLM call
# ---------------------------------------------------------------------------

def _analyze_filing_text(symbol: str, text_content: str, doc_type: str) -> dict[str, Any] | None:
    """Call Claude to extract structured sentiment from filing text."""
    if not text_content or len(text_content.strip()) < 200:
        return None

    excerpt = text_content[:FILING_SENTIMENT_MAX_CHARS]
    user_msg = json.dumps({
        "symbol": symbol,
        "doc_type": doc_type,
        "excerpt": excerpt,
    })

    # Try Claude first
    if (settings.ANTHROPIC_API_KEY or "").strip():
        try:
            import anthropic
            client = anthropic.Anthropic(
                api_key=settings.ANTHROPIC_API_KEY,
                timeout=FILING_SENTIMENT_TIMEOUT,
            )
            resp = client.messages.create(
                model=FILING_SENTIMENT_MODEL,
                max_tokens=800,
                system=_SYSTEM_PROMPT,
                tools=[_TOOL],
                tool_choice={"type": "tool", "name": "filing_sentiment"},
                messages=[{"role": "user", "content": user_msg}],
            )
            for block in resp.content:
                if block.type == "tool_use":
                    return dict(block.input)
        except Exception as e:
            log.warning("filing_sentiment Claude call failed for %s: %s", symbol, e)

    # Fallback to OpenAI
    if (settings.OPENAI_API_KEY or "").strip():
        try:
            from openai import OpenAI
            client = OpenAI(api_key=settings.OPENAI_API_KEY)
            resp = client.chat.completions.create(
                model=settings.OPENAI_FALLBACK_MODEL,
                messages=[
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": user_msg},
                ],
                max_completion_tokens=800,
                response_format={"type": "json_object"},
            )
            txt = resp.choices[0].message.content
            return json.loads(txt) if txt else None
        except Exception as e:
            log.warning("filing_sentiment OpenAI fallback failed for %s: %s", symbol, e)

    return None


# ---------------------------------------------------------------------------
# DB operations
# ---------------------------------------------------------------------------

def _get_latest_filing_text(conn, symbol: str) -> tuple[str | None, str | None]:
    """Get the most recent 8-K or 10-K MD&A text for a symbol from company_docs."""
    # Prefer 8-K (earnings press releases) over 10-K
    for doc_type in ("8-K", "financial_results", "10-K", "20-F", "10-Q"):
        row = conn.execute(text("""
            SELECT content, doc_type FROM company_docs
            WHERE symbol = :sym AND doc_type = :dt
              AND content IS NOT NULL AND LENGTH(content) > 200
            ORDER BY published_at DESC NULLS LAST, ingested_at DESC NULLS LAST
            LIMIT 1
        """), {"sym": symbol, "dt": doc_type}).fetchone()
        if row:
            return str(row[0]), str(row[1])
    return None, None


def _persist_sentiment(conn, symbol: str, region: str, run_ts: str,
                        doc_type: str, result: dict[str, Any]) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    conn.execute(text("""
        INSERT INTO filing_sentiment
          (symbol, region, doc_type, management_tone, guidance_direction,
           forward_language_score, risk_language_score, key_themes,
           sentiment_score, confidence, reasoning, analyzed_at, run_ts)
        VALUES
          (:sym, :reg, :dt, :mt, :gd, :fls, :rls, :kt,
           :ss, :conf, :reason, :at, :rts)
    """), {
        "sym": symbol,
        "reg": region,
        "dt": doc_type,
        "mt": result.get("management_tone"),
        "gd": result.get("guidance_direction"),
        "fls": result.get("forward_language_score"),
        "rls": result.get("risk_language_score"),
        "kt": json.dumps(result.get("key_themes") or []),
        "ss": result.get("sentiment_score"),
        "conf": min(1.0, len(result.get("reasoning", "")) / 100.0),  # rough confidence
        "reason": result.get("reasoning"),
        "at": datetime.now(timezone.utc).isoformat(),
        "rts": run_ts,
    })


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_filing_sentiment(symbols: list[str], region: str = "us") -> dict:
    """Batch compute filing sentiment for symbols. Returns {"ok": bool, "count": int}."""
    if not FILING_SENTIMENT_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    if not symbols:
        return {"ok": True, "count": 0, "errors": 0}

    count = 0
    errors = 0
    run_ts = datetime.now(timezone.utc).isoformat()

    try:
        eng = get_engine()
        for symbol in symbols:
            try:
                with eng.connect() as conn:
                    # Check if already analyzed recently (within 7 days)
                    existing = conn.execute(text("""
                        SELECT 1 FROM filing_sentiment
                        WHERE symbol = :sym AND region = :reg
                          AND analyzed_at > :cutoff
                        LIMIT 1
                    """), {
                        "sym": symbol, "reg": region,
                        "cutoff": (datetime.now(timezone.utc).__str__()[:10]),
                    }).fetchone()
                    if existing:
                        continue

                    filing_text, doc_type = _get_latest_filing_text(conn, symbol)

                if not filing_text:
                    continue

                result = _analyze_filing_text(symbol, filing_text, doc_type or "unknown")
                if not result:
                    continue

                with eng.connect() as conn:
                    _persist_sentiment(conn, symbol, region, run_ts, doc_type or "unknown", result)
                    conn.commit()

                # Upsert to knowledge base
                try:
                    from .knowledge_base import upsert_knowledge
                    tone = result.get("management_tone", "neutral")
                    themes = ", ".join(result.get("key_themes", [])[:3])
                    direction = result.get("guidance_direction", "not_given")
                    upsert_knowledge(
                        symbol=symbol,
                        knowledge_type="management_tone",
                        content=f"Management tone: {tone}. Guidance: {direction}. Themes: {themes}.",
                        confidence=min(1.0, abs(result.get("sentiment_score", 0)) + 0.3),
                        evidence_refs={"doc_type": doc_type, "analyzed_at": run_ts},
                    )
                except Exception as e:
                    log.debug("knowledge_base upsert failed for %s: %s", symbol, e)

                count += 1

            except Exception as e:
                log.warning("filing_sentiment: error processing %s: %s", symbol, e)
                errors += 1

        return {"ok": True, "count": count, "errors": errors}

    except Exception as e:
        log.exception("run_filing_sentiment failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_filing_sentiment(symbol: str) -> dict[str, Any] | None:
    """Fetch latest filing sentiment for a symbol. Returns None if not available."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT management_tone, guidance_direction, forward_language_score,
                       risk_language_score, key_themes, sentiment_score, confidence,
                       reasoning, doc_type, analyzed_at
                FROM filing_sentiment
                WHERE symbol = :sym
                ORDER BY analyzed_at DESC LIMIT 1
            """), {"sym": sym}).fetchone()
        if not row:
            return None
        themes = row[4]
        try:
            themes = json.loads(themes) if isinstance(themes, str) else themes
        except Exception:
            themes = []
        return {
            "management_tone": row[0],
            "guidance_direction": row[1],
            "forward_language_score": row[2],
            "risk_language_score": row[3],
            "key_themes": themes,
            "sentiment_score": row[5],
            "confidence": row[6],
            "reasoning": row[7],
            "doc_type": row[8],
            "analyzed_at": str(row[9]) if row[9] else None,
        }
    except Exception as e:
        log.warning("fetch_filing_sentiment(%s) failed: %s", sym, e)
        return None
