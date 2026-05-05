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
FILING_SENTIMENT_DEPTH_ENABLED = os.getenv("FILING_SENTIMENT_DEPTH_ENABLED", "1").lower() in ("1", "true", "yes")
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

_BASE_PROPERTIES = {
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
}

_DEPTH_PROPERTIES = {
    "guidance_metric": {
        "type": "string",
        "enum": ["revenue", "eps", "ebitda", "other", "none"],
        "description": "What metric does the guidance refer to. 'none' if no numeric guidance.",
    },
    "guidance_range_low": {
        "type": "number",
        "description": "Low end of guidance range (e.g. $95B). Omit if not given.",
    },
    "guidance_range_high": {
        "type": "number",
        "description": "High end of guidance range (e.g. $97B). Omit if not given.",
    },
    "guidance_period": {
        "type": "string",
        "description": "Period guidance applies to (e.g. 'FY26', 'Q2 FY26'). Omit if not given.",
    },
    "legal_proceedings_flag": {
        "type": "boolean",
        "description": "True if filing mentions new/ongoing legal proceedings, lawsuits, settlements.",
    },
    "management_change_flag": {
        "type": "boolean",
        "description": "True if filing mentions executive appointment, resignation, or departure.",
    },
    "material_weakness_flag": {
        "type": "boolean",
        "description": "True if filing mentions material weakness in internal controls.",
    },
}

_DEPTH_PROMPT_ADDENDUM = """

Additionally extract:
- guidance_metric: if numeric guidance is given, what metric (revenue/eps/ebitda/other/none).
- guidance_range_low/high: the numeric guidance range (in millions USD unless stated otherwise).
- guidance_period: the fiscal period the guidance covers (e.g. "FY26", "Q2 FY26").
- legal_proceedings_flag: true if any legal proceedings, lawsuits, or settlements mentioned.
- management_change_flag: true if any executive changes (new CEO/CFO, departures) mentioned.
- material_weakness_flag: true if material weakness in internal controls mentioned.
These fields are optional — only include them when clearly present in the text."""


def _get_tool_schema() -> dict:
    """Build tool schema — extended if depth is enabled."""
    props = dict(_BASE_PROPERTIES)
    if FILING_SENTIMENT_DEPTH_ENABLED:
        props.update(_DEPTH_PROPERTIES)
    return {
        "name": "filing_sentiment",
        "description": "Submit structured sentiment analysis of the SEC filing excerpt.",
        "input_schema": {
            "type": "object",
            "required": ["management_tone", "guidance_direction", "forward_language_score",
                          "risk_language_score", "key_themes", "sentiment_score", "reasoning"],
            "properties": props,
        },
    }


# Keep _TOOL for backward compatibility
_TOOL = _get_tool_schema()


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

    # Build prompt and tool schema — extend when depth enabled
    system_prompt = _SYSTEM_PROMPT
    if FILING_SENTIMENT_DEPTH_ENABLED:
        system_prompt += _DEPTH_PROMPT_ADDENDUM
    tool_schema = _get_tool_schema()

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
                max_tokens=1024,
                system=system_prompt,
                tools=[tool_schema],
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
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_msg},
                ],
                max_completion_tokens=1024,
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


def _compute_risk_factor_delta(conn, symbol: str, current_result: dict[str, Any]) -> dict[str, Any]:
    """Compare current filing sentiment to prior row — compute risk score delta and theme diffs."""
    delta: dict[str, Any] = {}
    try:
        prior = conn.execute(text("""
            SELECT risk_language_score, key_themes FROM filing_sentiment
            WHERE symbol = :sym
            ORDER BY analyzed_at DESC LIMIT 1
        """), {"sym": symbol}).fetchone()
        if prior:
            prior_risk = prior[0]
            current_risk = current_result.get("risk_language_score")
            if prior_risk is not None and current_risk is not None:
                delta["risk_score_delta"] = round(float(current_risk) - float(prior_risk), 2)

            # Theme diff
            prior_themes_raw = prior[1]
            try:
                prior_themes = json.loads(prior_themes_raw) if isinstance(prior_themes_raw, str) else (prior_themes_raw or [])
            except Exception:
                prior_themes = []
            current_themes = current_result.get("key_themes") or []
            prior_set = set(t.lower().strip() for t in prior_themes if t)
            current_set = set(t.lower().strip() for t in current_themes if t)
            new_themes = list(current_set - prior_set)
            removed_themes = list(prior_set - current_set)
            if new_themes:
                delta["new_themes"] = new_themes
            if removed_themes:
                delta["removed_themes"] = removed_themes
    except Exception as e:
        log.debug("_compute_risk_factor_delta(%s) failed: %s", symbol, e)
    return delta


def _persist_sentiment(conn, symbol: str, region: str, run_ts: str,
                        doc_type: str, result: dict[str, Any],
                        risk_delta: dict[str, Any] | None = None) -> None:
    rd = risk_delta or {}
    conn.execute(text("""
        INSERT INTO filing_sentiment
          (symbol, region, doc_type, management_tone, guidance_direction,
           forward_language_score, risk_language_score, key_themes,
           sentiment_score, confidence, reasoning, analyzed_at, run_ts,
           guidance_metric, guidance_range_low, guidance_range_high, guidance_period,
           risk_score_delta, new_themes, removed_themes,
           legal_proceedings_flag, management_change_flag, material_weakness_flag)
        VALUES
          (:sym, :reg, :dt, :mt, :gd, :fls, :rls, :kt,
           :ss, :conf, :reason, :at, :rts,
           :gm, :grl, :grh, :gp,
           :rsd, :nt, :rt,
           :lpf, :mcf, :mwf)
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
        "conf": min(1.0, len(result.get("reasoning", "")) / 100.0),
        "reason": result.get("reasoning"),
        "at": datetime.now(timezone.utc).isoformat(),
        "rts": run_ts,
        # Depth fields — from LLM result
        "gm": result.get("guidance_metric"),
        "grl": result.get("guidance_range_low"),
        "grh": result.get("guidance_range_high"),
        "gp": result.get("guidance_period"),
        # Depth fields — from risk delta computation
        "rsd": rd.get("risk_score_delta"),
        "nt": json.dumps(rd.get("new_themes")) if rd.get("new_themes") else None,
        "rt": json.dumps(rd.get("removed_themes")) if rd.get("removed_themes") else None,
        # Depth fields — material flags from LLM result. Stored as native
        # bool because the production column is BOOLEAN; previously this
        # wrote 1/0 ints which Postgres rejects with DatatypeMismatch
        # (SQLite is forgiving and accepts the int → boolean coercion,
        # masking the bug in tests).
        "lpf": bool(result["legal_proceedings_flag"]) if "legal_proceedings_flag" in result and result["legal_proceedings_flag"] is not None else None,
        "mcf": bool(result["management_change_flag"]) if "management_change_flag" in result and result["management_change_flag"] is not None else None,
        "mwf": bool(result["material_weakness_flag"]) if "material_weakness_flag" in result and result["material_weakness_flag"] is not None else None,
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
                    # No filing text available — mark freshness so we don't retry
                    # every cycle, but there's nothing to analyze
                    try:
                        from .symbol_priority import mark_refreshed
                        mark_refreshed(symbol, "sentiment", region)
                    except Exception:
                        pass
                    continue

                result = _analyze_filing_text(symbol, filing_text, doc_type or "unknown")
                if not result:
                    continue

                with eng.connect() as conn:
                    # Compute risk factor delta vs prior filing (before inserting new row)
                    risk_delta = {}
                    if FILING_SENTIMENT_DEPTH_ENABLED:
                        risk_delta = _compute_risk_factor_delta(conn, symbol, result)
                    _persist_sentiment(conn, symbol, region, run_ts, doc_type or "unknown", result, risk_delta)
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
                # Track freshness
                try:
                    from .symbol_priority import mark_refreshed
                    mark_refreshed(symbol, "sentiment", region)
                except Exception:
                    pass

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
                       reasoning, doc_type, analyzed_at,
                       guidance_metric, guidance_range_low, guidance_range_high,
                       guidance_period, risk_score_delta, new_themes, removed_themes,
                       legal_proceedings_flag, management_change_flag, material_weakness_flag
                FROM filing_sentiment
                WHERE symbol = :sym
                ORDER BY analyzed_at DESC LIMIT 1
            """), {"sym": sym}).fetchone()
        if not row:
            return None

        def _parse_json(val):
            if val is None:
                return None
            try:
                return json.loads(val) if isinstance(val, str) else val
            except Exception:
                return None

        themes = _parse_json(row[4]) or []
        result: dict[str, Any] = {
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

        # Depth fields — only include when present
        if row[10] is not None:
            result["guidance_metric"] = row[10]
        if row[11] is not None:
            result["guidance_range_low"] = row[11]
        if row[12] is not None:
            result["guidance_range_high"] = row[12]
        if row[13] is not None:
            result["guidance_period"] = row[13]
        if row[14] is not None:
            result["risk_score_delta"] = row[14]
        new_themes = _parse_json(row[15])
        if new_themes:
            result["new_themes"] = new_themes
        removed_themes = _parse_json(row[16])
        if removed_themes:
            result["removed_themes"] = removed_themes
        if row[17] is not None:
            result["legal_proceedings_flag"] = bool(row[17])
        if row[18] is not None:
            result["management_change_flag"] = bool(row[18])
        if row[19] is not None:
            result["material_weakness_flag"] = bool(row[19])

        return result
    except Exception as e:
        log.warning("fetch_filing_sentiment(%s) failed: %s", sym, e)
        return None
