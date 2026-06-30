from __future__ import annotations

import json
import logging
import os
import re
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

CATALYST_ENGINE_ENABLED = os.getenv("CATALYST_ENGINE_ENABLED", "1").lower() in ("1", "true", "yes")
CATALYST_EXTRACTION_MAX_CHARS = int(os.getenv("CATALYST_EXTRACTION_MAX_CHARS", "15000"))

_VALID_EVENT_TYPES = {
    "product_launch",
    "regulatory_decision",
    "contract_renewal",
    "capacity_addition",
    "management_transition",
    "capital_raise",
    "strategic_review",
    "litigation_resolution",
    "earnings",
    "analyst_day",
}
_VALID_RELEVANCE = {"high", "medium", "low", "unrelated"}
_VALID_CONFIDENCE = {"confirmed", "estimated", "tentative"}

try:
    from ..integrations.openai_llm import call_openai_json, LLMError
except ImportError:
    call_openai_json = None  # type: ignore[assignment]

    class LLMError(RuntimeError):  # type: ignore[no-redef]
        pass


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_utc() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _today_str() -> str:
    return date.today().isoformat()


def _date_within_days(expected_date: str | None, days: int) -> bool:
    """Return True if expected_date falls within today + days."""
    if not expected_date:
        return True  # include events without a date
    cutoff = date.today() + timedelta(days=days)

    # Exact date: YYYY-MM-DD
    try:
        d = datetime.strptime(expected_date, "%Y-%m-%d").date()
        return d <= cutoff
    except ValueError:
        pass

    # Quarter format: YYYY-Q1 through YYYY-Q4
    m = re.match(r"^(\d{4})-Q([1-4])$", expected_date)
    if m:
        year, quarter = int(m.group(1)), int(m.group(2))
        end_month = quarter * 3
        last_day = monthrange(year, end_month)[1]
        d = date(year, end_month, last_day)
        return d <= cutoff

    # Year only: YYYY
    try:
        d = date(int(expected_date[:4]), 12, 31)
        return d <= cutoff
    except Exception:
        pass

    return True  # include if unparseable


def _extract_filing_sections(content: str, max_chars: int) -> str:
    """Extract MD&A and Risk Factors sections from filing text."""
    headers = [
        "Management's Discussion",
        "MANAGEMENT'S DISCUSSION",
        "Management Discussion",
        "MD&A",
        "Risk Factors",
        "RISK FACTORS",
        "Item 1A",
        "ITEM 1A",
        "Item 7",
        "ITEM 7",
    ]
    chunk_size = max_chars // 2
    found: list[str] = []
    for header in headers:
        idx = content.find(header)
        if idx != -1:
            found.append(content[idx : idx + chunk_size])
        if len(found) >= 2:
            break

    if found:
        return " ".join(found)[:max_chars]
    return content[:max_chars]


# ---------------------------------------------------------------------------
# Core functions
# ---------------------------------------------------------------------------

def _fetch_filing_excerpts(symbol: str, conn, max_chars: int = 15000) -> str:
    """
    Query company_docs for the most recent 10-K or 10-Q for symbol.
    Extract MD&A and Risk Factors sections, truncated to max_chars.
    Returns empty string if no filing found.
    """
    sym = (symbol or "").upper().strip()
    try:
        row = conn.execute(
            text("""
                SELECT content
                FROM company_docs
                WHERE symbol = :sym
                  AND doc_type IN ('10-K', '10-Q', '10-k', '10-q')
                ORDER BY published_at DESC
                LIMIT 1
            """),
            {"sym": sym},
        ).fetchone()
        if row is None:
            return ""
        content = str(row[0] or "")
        return _extract_filing_sections(content, max_chars)
    except Exception as e:
        log.warning("_fetch_filing_excerpts(%s) failed: %s", sym, e)
        return ""


def extract_catalysts_from_filing(symbol: str, filing_text: str) -> list[dict]:
    """
    LLM call to extract upcoming company-specific catalysts from filing text.
    Returns empty list on LLM failure (graceful).
    """
    if not filing_text:
        return []
    if call_openai_json is None:
        log.warning("extract_catalysts_from_filing: LLM integration not available")
        return []

    system_prompt = (
        "You are an equity research analyst. Extract upcoming company-specific events from "
        "the provided filing text. Focus on events with specific dates or timeframes that "
        "could materially affect the company's financial results or stock price."
    )

    schema_hint = {
        "catalysts": [
            {
                "event_type": (
                    "string - one of: product_launch, regulatory_decision, contract_renewal, "
                    "capacity_addition, management_transition, capital_raise, strategic_review, "
                    "litigation_resolution, earnings, analyst_day"
                ),
                "expected_date": "string - YYYY-MM-DD if known, YYYY-QN if approximate, omit if unknown",
                "date_confidence": "string - confirmed | estimated | tentative",
                "description": "string - concise description of the event",
                "thesis_relevance": "string - high | medium | low | unrelated",
            }
        ]
    }

    text_snippet = filing_text[:CATALYST_EXTRACTION_MAX_CHARS]
    user_prompt = (
        f"Symbol: {symbol}\n\n"
        f"Filing excerpt:\n{text_snippet}\n\n"
        "Extract all upcoming catalyst events. Return an empty catalysts list if none found."
    )

    try:
        result = call_openai_json(system_prompt, user_prompt, schema_hint, use_case="generic_json")
    except LLMError as e:
        log.warning("extract_catalysts_from_filing(%s): LLM error: %s", symbol, e)
        return []
    except Exception as e:
        log.warning("extract_catalysts_from_filing(%s): unexpected error: %s", symbol, e)
        return []

    if not isinstance(result, dict):
        log.warning("extract_catalysts_from_filing(%s): LLM returned non-dict: %r", symbol, type(result))
        return []

    raw_catalysts = result.get("catalysts") or []
    if not isinstance(raw_catalysts, list):
        return []

    validated: list[dict] = []
    for item in raw_catalysts:
        if not isinstance(item, dict):
            continue
        event_type = str(item.get("event_type") or "").strip()
        description = str(item.get("description") or "").strip()
        if not event_type or not description:
            continue

        # Normalize / default fields
        if event_type not in _VALID_EVENT_TYPES:
            event_type = "strategic_review"  # fallback

        date_confidence = str(item.get("date_confidence") or "estimated").strip()
        if date_confidence not in _VALID_CONFIDENCE:
            date_confidence = "estimated"

        thesis_relevance = str(item.get("thesis_relevance") or "medium").strip()
        if thesis_relevance not in _VALID_RELEVANCE:
            thesis_relevance = "medium"

        validated.append(
            {
                "event_type": event_type,
                "expected_date": item.get("expected_date"),
                "date_confidence": date_confidence,
                "description": description,
                "thesis_relevance": thesis_relevance,
            }
        )

    return validated


def assess_thesis_relevance(
    catalyst_desc: str,
    thesis_json: dict | None,
) -> tuple[str, str]:
    """
    Assess thesis relevance of a catalyst description against the active thesis.
    Returns (thesis_relevance, relevance_reason).
    Uses keyword matching; no LLM call.
    """
    if not thesis_json:
        return ("medium", "no_thesis_available")

    desc_lower = (catalyst_desc or "").lower()

    # Check against monitoring_signals (high-priority match)
    monitoring_signals = thesis_json.get("monitoring_signals") or []
    for signal in monitoring_signals:
        signal_lower = str(signal).lower()
        # Extract key nouns from signal and check overlap
        signal_words = set(re.findall(r"\b\w{4,}\b", signal_lower))
        desc_words = set(re.findall(r"\b\w{4,}\b", desc_lower))
        overlap = signal_words & desc_words
        if len(overlap) >= 2:
            return ("high", f"directly relates to monitoring signal: {signal[:80]}")

    # Check against thesis_breakers
    breakers = thesis_json.get("thesis_breakers") or []
    for breaker in breakers:
        breaker_lower = str(breaker).lower()
        breaker_words = set(re.findall(r"\b\w{4,}\b", breaker_lower))
        desc_words = set(re.findall(r"\b\w{4,}\b", desc_lower))
        overlap = breaker_words & desc_words
        if len(overlap) >= 2:
            return ("high", f"may trigger thesis breaker: {breaker[:80]}")

    # Check against key business terms from thesis statement / bull case narrative
    thesis_stmt = str(thesis_json.get("thesis_statement") or "").lower()
    bull_narrative = str((thesis_json.get("bull_case") or {}).get("narrative") or "").lower()
    combined_thesis_text = thesis_stmt + " " + bull_narrative

    thesis_key_words = set(re.findall(r"\b\w{5,}\b", combined_thesis_text))
    desc_words = set(re.findall(r"\b\w{5,}\b", desc_lower))
    segment_overlap = thesis_key_words & desc_words
    if len(segment_overlap) >= 3:
        return ("medium", "affects key business segment mentioned in thesis")

    return ("low", "no direct thesis connection identified")


def _persist_catalysts(
    symbol: str,
    user_id: str | None,
    region: str,
    catalysts: list[dict],
    conn,
) -> int:
    """
    Persist catalysts to catalyst_calendar.
    - Marks old upcoming events with expected_date < today as 'passed'.
    - Deletes stale upcoming filing_extraction events to avoid accumulation.
    - Inserts new catalysts.
    Returns count of rows inserted.
    """
    sym = symbol.upper().strip()
    today = _today_str()
    now = _now_utc()

    # Mark past-due events as 'passed'
    conn.execute(
        text("""
            UPDATE catalyst_calendar
            SET status = 'passed', updated_at = :now
            WHERE symbol = :sym
              AND status = 'upcoming'
              AND expected_date IS NOT NULL
              AND expected_date < :today
        """),
        {"sym": sym, "now": now, "today": today},
    )

    # Remove stale upcoming filing_extraction events for this symbol
    # so each weekly run starts fresh (avoids unbounded growth)
    if user_id:
        conn.execute(
            text("""
                DELETE FROM catalyst_calendar
                WHERE symbol = :sym
                  AND (user_id = :uid OR user_id IS NULL)
                  AND source = 'filing_extraction'
                  AND status = 'upcoming'
            """),
            {"sym": sym, "uid": user_id},
        )
    else:
        conn.execute(
            text("""
                DELETE FROM catalyst_calendar
                WHERE symbol = :sym
                  AND user_id IS NULL
                  AND source = 'filing_extraction'
                  AND status = 'upcoming'
            """),
            {"sym": sym},
        )

    # Insert new catalysts
    count = 0
    for cat in catalysts:
        desc = str(cat.get("description") or "").strip()
        event_type = str(cat.get("event_type") or "strategic_review").strip()
        if not desc or not event_type:
            continue

        thesis_relevance = str(cat.get("thesis_relevance") or "medium")
        relevance_reason = cat.get("relevance_reason")

        conn.execute(
            text("""
                INSERT INTO catalyst_calendar
                  (symbol, user_id, region, event_type, expected_date, date_confidence,
                   description, thesis_relevance, relevance_reason,
                   source, status, created_at, updated_at)
                VALUES
                  (:sym, :uid, :region, :event_type, :expected_date, :date_confidence,
                   :description, :thesis_relevance, :relevance_reason,
                   'filing_extraction', 'upcoming', :now, :now)
            """),
            {
                "sym": sym,
                "uid": user_id,
                "region": region,
                "event_type": event_type,
                "expected_date": cat.get("expected_date"),
                "date_confidence": str(cat.get("date_confidence") or "estimated"),
                "description": desc,
                "thesis_relevance": thesis_relevance,
                "relevance_reason": relevance_reason,
                "now": now,
            },
        )
        count += 1

    return count


# ---------------------------------------------------------------------------
# Public batch / fetch functions
# ---------------------------------------------------------------------------

def run_catalyst_extraction(
    symbols: list[str],
    user_id: str | None = None,
    region: str = "us",
) -> dict:
    """
    Batch entry point. For each symbol:
      1. Fetch filing excerpts from company_docs
      2. Extract catalysts via LLM
      3. Assess thesis relevance for each catalyst
      4. Upsert to catalyst_calendar
    Returns {"ok": True, "count": N, "catalysts_extracted": M}.
    Never raises.
    """
    if not CATALYST_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    if not symbols:
        return {"ok": True, "count": 0, "catalysts_extracted": 0}

    total_extracted = 0
    processed = 0

    try:
        eng = get_engine()
        for sym in symbols:
            sym = (sym or "").upper().strip()
            if not sym:
                continue
            try:
                with eng.connect() as conn:
                    filing_text = _fetch_filing_excerpts(
                        sym, conn, max_chars=CATALYST_EXTRACTION_MAX_CHARS
                    )
                if not filing_text:
                    continue

                catalysts = extract_catalysts_from_filing(sym, filing_text)
                if not catalysts:
                    continue

                # Assess thesis relevance per catalyst
                thesis_json: dict | None = None
                if user_id:
                    try:
                        from .thesis_manager import fetch_thesis
                        thesis_row = fetch_thesis(sym, user_id)
                        if thesis_row:
                            thesis_json = thesis_row.get("thesis_json")
                    except Exception as te:
                        log.warning("thesis fetch failed for %s: %s", sym, te)

                enriched: list[dict] = []
                for cat in catalysts:
                    relevance, reason = assess_thesis_relevance(
                        cat.get("description", ""), thesis_json
                    )
                    cat["thesis_relevance"] = relevance
                    cat["relevance_reason"] = reason
                    enriched.append(cat)

                with eng.connect() as conn:
                    inserted = _persist_catalysts(sym, user_id, region, enriched, conn)
                    conn.commit()

                total_extracted += inserted
                processed += 1

            except Exception as e:
                log.warning("catalyst extraction failed for %s: %s", sym, e)

        return {"ok": True, "count": processed, "catalysts_extracted": total_extracted}

    except Exception as e:
        log.exception("run_catalyst_extraction failed: %s", e)
        return {"ok": False, "error": str(e)}


def get_upcoming_catalysts(
    symbol: str | None = None,
    user_id: str | None = None,
    days: int = 90,
    region: str = "us",
) -> list[dict]:
    """
    Query catalyst_calendar WHERE status='upcoming'.
    Filter by symbol and/or user_id if provided.
    Filter by expected_date <= today + days.
    Order by: thesis_relevance (high first), then expected_date ASC.
    Returns list of catalyst dicts. Never raises.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conditions = ["status = 'upcoming'", "region = :region"]
            params: dict = {"region": region}
            if symbol:
                conditions.append("symbol = :sym")
                params["sym"] = symbol.upper().strip()
            if user_id:
                conditions.append("(user_id = :uid OR user_id IS NULL)")
                params["uid"] = user_id

            where_clause = " AND ".join(conditions)
            rows = conn.execute(
                text(f"""
                    SELECT id, symbol, user_id, region, event_type,
                           expected_date, date_confidence, description,
                           thesis_relevance, relevance_reason, source,
                           status, outcome, created_at, updated_at
                    FROM catalyst_calendar
                    WHERE {where_clause}
                    ORDER BY
                        CASE thesis_relevance
                            WHEN 'high'      THEN 1
                            WHEN 'medium'    THEN 2
                            WHEN 'low'       THEN 3
                            ELSE 4
                        END ASC,
                        expected_date ASC
                """),
                params,
            ).fetchall()

        results: list[dict] = []
        for row in rows:
            d = dict(row._mapping)
            if _date_within_days(d.get("expected_date"), days):
                results.append(d)
        return results

    except Exception as e:
        log.warning("get_upcoming_catalysts failed: %s", e)
        return []


def mark_catalyst_outcome(catalyst_id: int, outcome_text: str, conn) -> dict:
    """
    Mark a catalyst as triggered with an outcome description.
    Returns {"ok": True} on success.
    """
    try:
        conn.execute(
            text("""
                UPDATE catalyst_calendar
                SET status = 'triggered',
                    outcome = :outcome,
                    updated_at = :now
                WHERE id = :cid
            """),
            {"outcome": outcome_text, "now": _now_utc(), "cid": catalyst_id},
        )
        return {"ok": True}
    except Exception as e:
        log.warning("mark_catalyst_outcome(%s) failed: %s", catalyst_id, e)
        return {"ok": False, "error": str(e)}
