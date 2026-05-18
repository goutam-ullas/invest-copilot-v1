"""Policy statement classification — Phase B of Phase 4.

Consumes rows from `policy_statements_raw` where classification_status
is 'pending'. Runs a Haiku 4.5 call per row to score hawkish/dovish
stance and extract key topics, then writes the result to
`policy_statements` and flips the raw row's status to 'classified'.

Cost model: ~5-10 statements/week across the 5 covered central banks
(US/EU/GB/JP/CN). Each call is ~600-1,000 input tokens + 200 output
tokens ≈ $0.003-0.005. Monthly steady-state ~$2-5. Budget cap is
enforced via POLICY_BUDGET_USD_MONTHLY env var.

Returns hawkish_dovish_score in [-1.0, +1.0] where:
  -1.0 = unambiguously dovish (rate cuts, easing, growth support)
   0.0 = neutral / data-dependent
  +1.0 = unambiguously hawkish (rate hikes, restrictive policy)

tone_shift_vs_prior:
  more_hawkish | unchanged | more_dovish | unknown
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
from .policy_ingestion import _region_for_institution, get_pending_statements

log = logging.getLogger(__name__)

POLICY_EXTRACT_ENABLED = os.getenv("POLICY_EXTRACT_ENABLED", "1").lower() in ("1", "true", "yes")
POLICY_HAIKU_MODEL = os.getenv("POLICY_HAIKU_MODEL", getattr(settings, "NEWS_CLASSIFIER_HAIKU_MODEL", "claude-haiku-4-5-20251001"))
POLICY_MAX_PER_RUN = int(os.getenv("POLICY_MAX_PER_RUN", "20"))

# Haiku 4.5 pricing per 1M tokens (USD).
_PRICE_INPUT = 1.00
_PRICE_OUTPUT = 5.00
_PRICE_CACHE_READ = 0.10
_PRICE_CACHE_CREATE = 1.25

_TOOL_SCHEMA: dict[str, Any] = {
    "name": "submit_policy_classification",
    "description": (
        "Score the central-bank speech / policy statement for stance "
        "(hawkish vs dovish), tone shift vs the speaker's prior known "
        "communication, and extract 2-5 key topics."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "hawkish_dovish_score": {
                "type": "number",
                "minimum": -1.0,
                "maximum": 1.0,
                "description": (
                    "Stance on a unit scale. -1.0 = unambiguously dovish "
                    "(rate cuts, accommodation, growth support); 0.0 = "
                    "neutral / data-dependent; +1.0 = unambiguously hawkish "
                    "(rate hikes, restrictive policy, inflation focus). "
                    "Use the full range; do not anchor on 0."
                ),
            },
            "tone_shift_vs_prior": {
                "type": "string",
                "enum": ["more_hawkish", "unchanged", "more_dovish", "unknown"],
                "description": (
                    "How does this statement compare to recent communications "
                    "from the same speaker / institution? 'unknown' is "
                    "acceptable when there's no clear baseline."
                ),
            },
            "language_tone": {
                "type": "string",
                "enum": ["optimistic", "cautious", "concerned", "neutral"],
                "description": "Overall emotional cast of the language used.",
            },
            "confidence_band": {
                "type": "string",
                "enum": ["high", "medium", "low"],
                "description": (
                    "Confidence in the scoring. Low when text is too short "
                    "to score reliably or the speaker is junior."
                ),
            },
            "key_topics": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
                "maxItems": 5,
                "description": (
                    "2-5 short topic strings (inflation outlook, labor market, "
                    "balance sheet, financial stability, exchange rate, etc.)."
                ),
            },
            "rationale": {
                "type": "string",
                "description": (
                    "<=200 chars plain English: why this stance score? "
                    "Cite specific phrases from the statement when possible."
                ),
            },
        },
        "required": [
            "hawkish_dovish_score",
            "tone_shift_vs_prior",
            "language_tone",
            "confidence_band",
            "key_topics",
            "rationale",
        ],
    },
}


_SYSTEM_PROMPT = (
    "You are a central-bank policy analyst. Your job is to read one "
    "central-bank speech or policy statement and score it on a "
    "hawkish/dovish scale, identify tone shifts vs the speaker's prior "
    "communication, and extract 2-5 key policy topics.\n\n"
    "Scoring guidance:\n"
    "- Hawkish (positive score): rate hikes, restrictive policy, "
    "  inflation focus, balance-sheet runoff, warnings about overheating.\n"
    "- Dovish (negative score): rate cuts, accommodation, growth/labor "
    "  support, balance-sheet expansion, downside risks emphasized.\n"
    "- Neutral (~0): data-dependent, balanced, no clear directional bias.\n\n"
    "Be precise. Use the full -1.0 to +1.0 range; do not anchor on 0. "
    "Cite specific phrases in your rationale."
)


def _build_prompt(row: dict[str, Any]) -> tuple[str, str]:
    title = (row.get("title") or "").strip()
    speaker = (row.get("speaker") or "").strip() or "unknown speaker"
    role = (row.get("role") or "").strip() or ""
    institution = (row.get("institution") or "").strip() or "unknown institution"
    body = (row.get("body_excerpt") or "").strip()

    user_msg = (
        f"Title: {title}\n"
        f"Speaker: {speaker}"
        + (f" — {role}" if role else "")
        + f"\nInstitution: {institution}\n"
        f"Date: {row.get('statement_date', '')}\n\n"
        "Excerpt:\n"
        f"{body if body else '(no excerpt available — score from title alone)'}\n"
    )
    return _SYSTEM_PROMPT, user_msg


def _call_haiku(row: dict[str, Any], *, client: Any | None = None) -> dict[str, Any]:
    """Single Haiku call. Returns parsed view + cost telemetry. Never raises."""
    if client is None:
        try:
            import anthropic
        except Exception as e:
            return {"ok": False, "reason": f"anthropic_sdk_missing:{e}",
                    "haiku_cost_usd": 0.0, "haiku_input_tokens": 0, "haiku_output_tokens": 0}
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            return {"ok": False, "reason": "anthropic_api_key_missing",
                    "haiku_cost_usd": 0.0, "haiku_input_tokens": 0, "haiku_output_tokens": 0}
        try:
            client = anthropic.Anthropic(api_key=api_key, timeout=60.0)
        except Exception as e:
            return {"ok": False, "reason": f"anthropic_client_init:{e}",
                    "haiku_cost_usd": 0.0, "haiku_input_tokens": 0, "haiku_output_tokens": 0}

    system, user_msg = _build_prompt(row)
    tool_arg = dict(_TOOL_SCHEMA)
    tool_arg["cache_control"] = {"type": "ephemeral"}

    try:
        response = client.messages.create(
            model=POLICY_HAIKU_MODEL,
            max_tokens=500,
            system=system,
            tools=[tool_arg],
            tool_choice={"type": "tool", "name": "submit_policy_classification"},
            messages=[{"role": "user", "content": user_msg}],
        )
    except Exception as e:
        log.warning("policy_extraction api error: %s", e)
        return {"ok": False, "reason": f"api_error:{e}",
                "haiku_cost_usd": 0.0, "haiku_input_tokens": 0, "haiku_output_tokens": 0}

    raw_view: dict[str, Any] = {}
    for block in getattr(response, "content", []) or []:
        if getattr(block, "type", "") == "tool_use":
            raw_view = dict(getattr(block, "input", {}) or {})
            break

    usage_obj = getattr(response, "usage", None)
    in_t = int(getattr(usage_obj, "input_tokens", 0) or 0)
    out_t = int(getattr(usage_obj, "output_tokens", 0) or 0)
    cr_t = int(getattr(usage_obj, "cache_read_input_tokens", 0) or 0)
    cc_t = int(getattr(usage_obj, "cache_creation_input_tokens", 0) or 0)
    cost_usd = (
        in_t * _PRICE_INPUT
        + out_t * _PRICE_OUTPUT
        + cr_t * _PRICE_CACHE_READ
        + cc_t * _PRICE_CACHE_CREATE
    ) / 1_000_000.0

    if not raw_view:
        return {"ok": False, "reason": "no_tool_use_block",
                "haiku_cost_usd": cost_usd, "haiku_input_tokens": in_t, "haiku_output_tokens": out_t}

    return {
        "ok": True,
        "raw_view": raw_view,
        "haiku_cost_usd": cost_usd,
        "haiku_input_tokens": in_t,
        "haiku_output_tokens": out_t,
    }


def _clean_view(view: dict[str, Any]) -> dict[str, Any]:
    """Validate + coerce Haiku output."""
    try:
        score = float(view.get("hawkish_dovish_score") or 0.0)
    except (TypeError, ValueError):
        score = 0.0
    score = max(-1.0, min(1.0, score))

    tone_shift = (view.get("tone_shift_vs_prior") or "unknown").lower()
    if tone_shift not in ("more_hawkish", "unchanged", "more_dovish", "unknown"):
        tone_shift = "unknown"

    language_tone = (view.get("language_tone") or "neutral").lower()
    if language_tone not in ("optimistic", "cautious", "concerned", "neutral"):
        language_tone = "neutral"

    confidence = (view.get("confidence_band") or "medium").lower()
    if confidence not in ("high", "medium", "low"):
        confidence = "medium"

    topics_raw = view.get("key_topics") or []
    if isinstance(topics_raw, str):
        topics_raw = [topics_raw]
    topics = [str(t).strip() for t in topics_raw if str(t).strip()][:5]

    rationale = str(view.get("rationale") or "")[:200]

    return {
        "hawkish_dovish_score": score,
        "tone_shift_vs_prior": tone_shift,
        "language_tone": language_tone,
        "confidence_band": confidence,
        "key_topics": topics,
        "rationale": rationale,
    }


def _persist_classification(
    conn,
    statement_id: int,
    region: str,
    classified: dict[str, Any],
    cost: dict[str, Any],
) -> bool:
    """Insert into policy_statements + flip raw row's status. Returns True on success."""
    try:
        conn.execute(
            text("""
                INSERT INTO policy_statements
                    (statement_id, region, hawkish_dovish_score,
                     tone_shift_vs_prior, language_tone, confidence_band,
                     key_topics, rationale,
                     haiku_cost_usd, haiku_input_tokens, haiku_output_tokens)
                VALUES
                    (:sid, :region, :score, :tone, :lang, :conf,
                     :topics, :rationale, :cost, :in_t, :out_t)
                ON CONFLICT (statement_id) DO UPDATE SET
                    region               = EXCLUDED.region,
                    hawkish_dovish_score = EXCLUDED.hawkish_dovish_score,
                    tone_shift_vs_prior  = EXCLUDED.tone_shift_vs_prior,
                    language_tone        = EXCLUDED.language_tone,
                    confidence_band      = EXCLUDED.confidence_band,
                    key_topics           = EXCLUDED.key_topics,
                    rationale            = EXCLUDED.rationale,
                    haiku_cost_usd       = EXCLUDED.haiku_cost_usd,
                    haiku_input_tokens   = EXCLUDED.haiku_input_tokens,
                    haiku_output_tokens  = EXCLUDED.haiku_output_tokens
            """),
            {
                "sid": statement_id,
                "region": region,
                "score": classified["hawkish_dovish_score"],
                "tone": classified["tone_shift_vs_prior"],
                "lang": classified["language_tone"],
                "conf": classified["confidence_band"],
                "topics": json.dumps(classified["key_topics"]),
                "rationale": classified["rationale"],
                "cost": cost.get("haiku_cost_usd", 0.0),
                "in_t": cost.get("haiku_input_tokens", 0),
                "out_t": cost.get("haiku_output_tokens", 0),
            },
        )
        conn.execute(
            text("UPDATE policy_statements_raw SET classification_status = 'classified' WHERE id = :sid"),
            {"sid": statement_id},
        )
        return True
    except Exception as e:
        log.warning("policy_extraction persist failed for sid=%s: %s", statement_id, e)
        return False


def classify_pending(*, max_items: int | None = None) -> dict[str, Any]:
    """Classify up to `max_items` pending policy statements. Idempotent.
    Returns {"ok": bool, "n_classified": int, "n_failed": int, "total_cost_usd": float}.
    """
    if not POLICY_EXTRACT_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    cap = max_items if max_items is not None else POLICY_MAX_PER_RUN
    pending = get_pending_statements(limit=cap)
    if not pending:
        return {"ok": True, "n_classified": 0, "n_failed": 0, "total_cost_usd": 0.0}

    eng = get_engine()
    n_ok = 0
    n_fail = 0
    total_cost = 0.0
    with eng.connect() as conn:
        for row in pending:
            result = _call_haiku(row)
            cost = {
                "haiku_cost_usd": result.get("haiku_cost_usd", 0.0),
                "haiku_input_tokens": result.get("haiku_input_tokens", 0),
                "haiku_output_tokens": result.get("haiku_output_tokens", 0),
            }
            total_cost += cost["haiku_cost_usd"]
            if not result.get("ok"):
                log.info("policy_extraction: skip sid=%s reason=%s", row.get("id"), result.get("reason"))
                # Mark as failed so we don't retry forever.
                try:
                    conn.execute(
                        text("UPDATE policy_statements_raw SET classification_status = 'failed' WHERE id = :sid"),
                        {"sid": row.get("id")},
                    )
                except Exception:
                    pass
                n_fail += 1
                continue
            classified = _clean_view(result["raw_view"])
            region = _region_for_institution(row.get("institution"))
            if _persist_classification(conn, row["id"], region, classified, cost):
                n_ok += 1
            else:
                n_fail += 1
        conn.commit()

    log.info(
        "policy_extraction: classified=%d failed=%d total_cost=$%.4f",
        n_ok, n_fail, total_cost,
    )
    return {"ok": True, "n_classified": n_ok, "n_failed": n_fail, "total_cost_usd": total_cost}


def get_policy_stance(region: str | None = None, lookback_days: int = 30, limit: int = 20) -> list[dict[str, Any]]:
    """Return recent classified policy statements for a region, ordered
    by statement_date DESC. Joins raw row for the headline + URL."""
    from datetime import timedelta
    since = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
    eng = get_engine()
    try:
        with eng.connect() as conn:
            where = "WHERE r.statement_date >= :since"
            params: dict[str, Any] = {"since": since, "lim": limit}
            if region:
                where += " AND p.region = :region"
                params["region"] = region.upper()
            rows = conn.execute(
                text(f"""
                    SELECT p.statement_id, p.region, p.hawkish_dovish_score,
                           p.tone_shift_vs_prior, p.language_tone,
                           p.confidence_band, p.key_topics, p.rationale,
                           p.classified_at,
                           r.title, r.url, r.source, r.speaker, r.role,
                           r.institution, r.statement_date
                      FROM policy_statements p
                      JOIN policy_statements_raw r ON r.id = p.statement_id
                     {where}
                     ORDER BY r.statement_date DESC
                     LIMIT :lim
                """),
                params,
            ).fetchall()
    except Exception as e:
        log.debug("policy_extraction.get_policy_stance: %s", e)
        return []
    return [dict(r._mapping) for r in rows]
