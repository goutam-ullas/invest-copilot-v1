# app/engines/goal_alignment.py
"""Phase 7.23g — LLM-scored alignment between an LA opportunity and the
user's investment goals / risk profile / methodology.

Purpose
-------
The opportunities engine wants to surface "goal alignment" as a first-
class channel (alongside highest_upside / portfolio_fit / contrarian).
Rule-based matching (e.g. "is sector defensive?") is brittle — real
alignment depends on context the rules can't capture (a POSITIVE
verdict on PFE is quality/defensive; on RUN it's aggressive growth).
This module uses Haiku 3.5 as a cheap judge: feed it the LA row's
thesis + scenario catalysts + sector + key metrics + the user's
methodology + timeline + risk tolerance, ask for an alignment score
0.0–1.0 with a one-sentence rationale.

Cost
----
~800 input tokens + ~80 output tokens per opportunity → ~$0.002/opp
with Haiku 3.5. On a 20-opp surface: ~$0.04/page-load. Acceptable.

Caching
-------
Per-(user_id, row_id) cache hits avoid re-scoring on every page load.
Results persist ~1 day; cleared when the user updates goals or when LA
produces a fresh row for that symbol.

Fallback
--------
If the LLM call fails or the response is malformed, returns score=0.5
(neutral) with reason='unavailable'. Never raises — the caller uses
`aligned=False` (score < 0.6) to mean "no goal_alignment badge".
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from ..core.config import settings
from ..integrations.openai_llm import _call_claude, _call_openai, LLMError

log = logging.getLogger(__name__)

GOAL_ALIGNMENT_ENABLED = os.getenv("GOAL_ALIGNMENT_ENABLED", "1").lower() in (
    "1", "true", "yes",
)
# Haiku 3.5: cheap + fast, adequate for a single-sentence alignment judgment.
GOAL_ALIGNMENT_MODEL = os.getenv("GOAL_ALIGNMENT_MODEL", "claude-haiku-4-5")
GOAL_ALIGNMENT_THRESHOLD = float(os.getenv("GOAL_ALIGNMENT_THRESHOLD", "0.60"))


# ---------------------------------------------------------------------------
# In-memory TTL cache (per-process; a proper Redis-backed layer is a
# separate Phase). Keyed by (user_id, symbol, row_ts). Invalidated when
# any of the three components changes.
# ---------------------------------------------------------------------------

import time

_CACHE: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_SEC = 3600  # 1 hour


def _cache_get(key: tuple[str, str, str]) -> dict[str, Any] | None:
    hit = _CACHE.get(key)
    if not hit:
        return None
    ts, val = hit
    if time.time() - ts > _CACHE_TTL_SEC:
        _CACHE.pop(key, None)
        return None
    return val


def _cache_set(key: tuple[str, str, str], val: dict[str, Any]) -> None:
    _CACHE[key] = (time.time(), val)


# ---------------------------------------------------------------------------
# DB-backed L2 cache (cross-process + restart-durable). The L1 cache above is
# per-process; with uvicorn --workers 2 × 2 app machines (4 processes) + the
# frequent restarts, L1 alone re-scored the same (uid, sym, run_key) on nearly
# every Opportunities computation — a sustained Haiku-call leak. The L2 row is
# keyed identically and naturally invalidated when a fresh LA verdict changes
# run_key. TTL bounds rows whose run_key is stable/empty. Never raises.
# ---------------------------------------------------------------------------

# 14 days: run_key (LA run_ts) is the primary invalidator; TTL is just a floor.
_DB_CACHE_TTL_DAYS = int(os.getenv("GOAL_ALIGNMENT_DB_CACHE_TTL_DAYS", "14"))


def _db_cache_get(key: tuple[str, str, str]) -> dict[str, Any] | None:
    uid, sym, run_key = key
    try:
        from ..db import get_engine
        from sqlalchemy import text
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT score, aligned, rationale, model FROM goal_alignment_cache "
                "WHERE user_id = :u AND symbol = :s AND run_key = :rk "
                "AND created_at >= :cut"
            ), {
                "u": uid, "s": sym, "rk": run_key,
                "cut": datetime.now(timezone.utc) - timedelta(days=_DB_CACHE_TTL_DAYS),
            }).fetchone()
        if not row:
            return None
        return {
            "score": float(row[0]) if row[0] is not None else 0.5,
            "aligned": bool(row[1]),
            "rationale": row[2] or "",
            "model": row[3] or GOAL_ALIGNMENT_MODEL,
            "_ok": True,
        }
    except Exception as e:
        log.debug("goal_alignment: db cache get failed for %s: %s", sym, e)
        return None


def _db_cache_set(key: tuple[str, str, str], val: dict[str, Any]) -> None:
    uid, sym, run_key = key
    try:
        from ..db import get_engine
        from sqlalchemy import text
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        if is_sqlite:
            sql = (
                "INSERT OR REPLACE INTO goal_alignment_cache "
                "(user_id, symbol, run_key, score, aligned, rationale, model, created_at) "
                "VALUES (:u, :s, :rk, :sc, :al, :ra, :mo, :now)"
            )
        else:
            sql = (
                "INSERT INTO goal_alignment_cache "
                "(user_id, symbol, run_key, score, aligned, rationale, model, created_at) "
                "VALUES (:u, :s, :rk, :sc, :al, :ra, :mo, :now) "
                "ON CONFLICT (user_id, symbol, run_key) DO UPDATE SET "
                "score = EXCLUDED.score, aligned = EXCLUDED.aligned, "
                "rationale = EXCLUDED.rationale, model = EXCLUDED.model, "
                "created_at = EXCLUDED.created_at"
            )
        with eng.connect() as conn:
            conn.execute(text(sql), {
                "u": uid, "s": sym, "rk": run_key,
                "sc": val.get("score"), "al": bool(val.get("aligned")),
                "ra": val.get("rationale"), "mo": val.get("model"),
                "now": datetime.now(timezone.utc),
            })
            conn.commit()
    except Exception as e:
        log.debug("goal_alignment: db cache set failed for %s: %s", sym, e)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def score_opportunity_alignment(
    opportunity: dict[str, Any],
    user_profile: dict[str, Any],
) -> dict[str, Any]:
    """Score how well a single LA opportunity aligns with the user's goals.

    Returns:
        {
          "score": float,          # 0.0-1.0, higher = better aligned
          "aligned": bool,         # score >= GOAL_ALIGNMENT_THRESHOLD
          "rationale": str,        # 1-2 sentences, suitable for UI tooltip
          "model": str,            # model used
          "_ok": bool,             # True if LLM call succeeded, False on fallback
        }
    """
    if not GOAL_ALIGNMENT_ENABLED:
        return _fallback("disabled")

    # No profile signal → neutral, not aligned.
    if not user_profile or not (
        user_profile.get("methodology")
        or user_profile.get("goals")
        or user_profile.get("risk_tolerance")
    ):
        return _fallback("no_user_profile")

    sym = opportunity.get("symbol") or ""
    run_ts = str(opportunity.get("run_ts") or opportunity.get("last_updated") or "")
    uid = str(user_profile.get("user_id") or "default")
    cache_key = (uid, sym, run_ts)
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    # L2: cross-process / restart-durable cache. Populates L1 on hit so
    # repeated reads in this process stay free.
    db_cached = _db_cache_get(cache_key)
    if db_cached is not None:
        _cache_set(cache_key, db_cached)
        return db_cached

    try:
        payload = _build_payload(opportunity, user_profile)
    except Exception as e:
        log.warning("goal_alignment: payload build failed for %s: %s", sym, e)
        return _fallback(f"payload_error: {e}")

    schema_hint = {
        "score": "float: 0.0 to 1.0, how well this opportunity aligns with the user's goals",
        "rationale": "str: 1-2 sentences explaining WHY, suitable for a UI badge tooltip",
    }

    try:
        if GOAL_ALIGNMENT_MODEL.startswith("claude-") and settings.ANTHROPIC_API_KEY:
            raw = _call_claude(
                system=_SYSTEM_PROMPT,
                user=payload,
                schema_hint=schema_hint,
                model=GOAL_ALIGNMENT_MODEL,
            )
        elif settings.OPENAI_API_KEY:
            raw = _call_openai(
                system=_SYSTEM_PROMPT,
                user=payload,
                schema_hint=schema_hint,
                model=getattr(settings, "OPENAI_FALLBACK_MODEL", "gpt-4o-mini"),
            )
        else:
            return _fallback("no_api_key")
    except LLMError as e:
        log.warning("goal_alignment: LLM error for %s: %s", sym, e)
        return _fallback(f"llm_error: {e}")
    except Exception as e:
        log.warning("goal_alignment: unexpected error for %s: %s", sym, e)
        return _fallback(f"llm_exception: {e}")

    # Parse + validate.
    try:
        score = float(raw.get("score", 0.5))
        score = max(0.0, min(1.0, score))
        rationale = str(raw.get("rationale") or "").strip()[:280]
    except Exception as e:
        log.warning("goal_alignment: parse failed for %s: %s", sym, e)
        return _fallback(f"parse_error: {e}")

    result = {
        "score": round(score, 3),
        "aligned": score >= GOAL_ALIGNMENT_THRESHOLD,
        "rationale": rationale,
        "model": GOAL_ALIGNMENT_MODEL,
        "_ok": True,
    }
    _cache_set(cache_key, result)
    _db_cache_set(cache_key, result)
    log.info(
        "goal_alignment: sym=%s score=%.2f aligned=%s rationale=%r",
        sym, score, result["aligned"], rationale[:80],
    )
    return result


def batch_score_alignment(
    opportunities: list[dict[str, Any]],
    user_profile: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Score opportunities in parallel, keyed by symbol.

    Parallel execution is critical for first-call latency: each Haiku
    invocation is ~1-2s, so a sequential batch of 20-25 candidates
    blocks the /opportunities route for 30-50s and the frontend times
    out before getting a response (UI then sticks on "Scanning the
    market for opportunities..."). With 8-way parallelism the same
    batch finishes in ~3-5s.

    Cache hits (subsequent runs) are essentially free — the per-call
    cache lookup happens inside score_opportunity_alignment before any
    API call, so cached symbols return immediately.
    """
    from concurrent.futures import ThreadPoolExecutor

    out: dict[str, dict[str, Any]] = {}
    pairs: list[tuple[str, dict[str, Any]]] = []
    for opp in opportunities:
        sym = opp.get("symbol")
        if not sym:
            continue
        pairs.append((sym, opp))

    if not pairs:
        return out

    parallelism = int(os.getenv("GOAL_ALIGNMENT_PARALLELISM", "8"))
    parallelism = max(1, min(parallelism, len(pairs)))

    if parallelism == 1:
        for sym, opp in pairs:
            out[sym] = score_opportunity_alignment(opp, user_profile)
        return out

    with ThreadPoolExecutor(max_workers=parallelism) as ex:
        futures = {
            ex.submit(score_opportunity_alignment, opp, user_profile): sym
            for sym, opp in pairs
        }
        for fut in futures:
            sym = futures[fut]
            try:
                out[sym] = fut.result(timeout=30)
            except Exception as e:
                log.warning("goal_alignment: parallel score for %s failed: %s", sym, e)
                out[sym] = _fallback(f"parallel_error: {e}")
    return out


# ---------------------------------------------------------------------------
# Prompt + payload construction
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """You are a senior investment advisor judging how well a specific stock opportunity aligns with a particular client's investment profile.

Your job is to output a single alignment score 0.0-1.0 and a one-to-two sentence rationale.

HIGH ALIGNMENT (0.75-1.0): the opportunity's characteristics directly match the client's stated strategy, risk tolerance, and timeline. Example: client wants growth with 15-year horizon → a POSITIVE verdict on a high-growth tech name with durable compounders.

MODERATE ALIGNMENT (0.55-0.75): compatible but not a direct match. Example: client wants defensive + short timeline → a quality name (Piotroski 8/9) that happens to be in a cyclical sector.

LOW ALIGNMENT (0.0-0.55): mismatched. Example: client wants defensive + short timeline → an aggressive growth name with 10-year payoff horizon.

SCORING RULES:
- Weight the strategy fit HEAVIEST (growth/value/quality/defensive/momentum/balanced)
- Weight risk tolerance: aggressive clients accept high-vol; conservative clients avoid it
- Weight timeline: short timeline → prefer near-term catalysts + defensive; long timeline → tolerate higher vol / patient compounders
- Don't double-punish: a single mismatch drops the score a tier, not two.

RATIONALE STYLE:
- One or two crisp sentences
- Cite the specific dimension of alignment or mismatch (e.g., "Aligns with your growth methodology — strong revenue CAGR and durable moat" OR "Mismatched with your defensive preference — high-beta with a multi-year payoff horizon")
- No hedging, no generic phrasing
- Max 200 characters

Return ONLY the structured result via the json_result tool."""


def _build_payload(
    opportunity: dict[str, Any],
    user_profile: dict[str, Any],
) -> str:
    """Compose the user-message payload with opportunity + user context."""
    sym = opportunity.get("symbol", "")
    view = opportunity.get("view") or "POSITIVE"
    conviction = opportunity.get("conviction") or opportunity.get("conviction_score")
    sector = opportunity.get("sector", "Unknown")
    upside_pct = opportunity.get("upside_pct")
    thesis = (opportunity.get("thesis") or opportunity.get("summary") or "")[:800]
    catalysts_list = opportunity.get("catalysts") or []
    catalysts = "; ".join(str(c) for c in catalysts_list[:4]) or "(none)"
    primary_risk = (opportunity.get("primary_risk") or "")[:200]
    time_to_cat = opportunity.get("time_to_catalyst_days")
    psa = opportunity.get("per_scenario_assumptions") or {}
    if isinstance(psa, dict) and psa:
        bull = psa.get("bull") or {}
        base = psa.get("base") or {}
        scen_summary = (
            f"BULL: {bull.get('catalyst') or '?'} (growth_cagr={bull.get('growth_cagr')})\n"
            f"BASE: {base.get('catalyst') or '?'} (growth_cagr={base.get('growth_cagr')})"
        )
    else:
        scen_summary = "(no scenario bundles)"

    methodology = user_profile.get("methodology") or "balanced"
    risk_tol = user_profile.get("risk_tolerance") or "moderate"
    timeline = user_profile.get("timeline_years") or 10
    goals = user_profile.get("goals") or []
    goals_str = ", ".join(
        f"{g.get('goal_type','?')} ({g.get('timeline_years','?')}y)"
        for g in goals[:3]
    ) or "(none)"

    upside_str = (
        f"{upside_pct*100:+.1f}% (fraction: {upside_pct})"
        if isinstance(upside_pct, (int, float))
        else "n/a"
    )

    return f"""## Opportunity
Symbol: {sym}
Sector: {sector}
View: {view}
Conviction: {conviction}
Upside (probability-weighted vs current): {upside_str}
Time to next catalyst: {time_to_cat} days

## Thesis
{thesis}

## Scenario catalysts
{scen_summary}

## Primary risk
{primary_risk}

## Catalysts
{catalysts}

## Client profile
Methodology: {methodology}
Risk tolerance: {risk_tol}
Investment horizon: {timeline} years
Active goals: {goals_str}

## Task
Score how well THIS opportunity aligns with THIS client's stated profile. Return score 0.0-1.0 + rationale.
"""


# ---------------------------------------------------------------------------
# Fallback helper
# ---------------------------------------------------------------------------


def _fallback(reason: str) -> dict[str, Any]:
    """Neutral fallback when scoring is unavailable."""
    return {
        "score": 0.5,
        "aligned": False,
        "rationale": "",
        "model": GOAL_ALIGNMENT_MODEL,
        "_ok": False,
        "_fallback_reason": reason,
    }


# ---------------------------------------------------------------------------
# User profile loader
# ---------------------------------------------------------------------------


def load_user_profile(user_id: str, region: str = "us") -> dict[str, Any]:
    """Load the user's methodology + goals + risk + timeline into a single dict.

    Returns {} when we have no signal (treated as 'no profile' and skips
    the Haiku call entirely — keeps cost at zero for users who haven't
    configured goals).
    """
    profile: dict[str, Any] = {"user_id": user_id}

    # Methodology (derived from goals + risk_tolerance).
    try:
        from .user_rankings import _resolve_user_methodology
        profile["methodology"] = _resolve_user_methodology(user_id, region)
    except Exception as e:
        log.debug("goal_alignment: methodology resolution failed for %s: %s", user_id, e)

    # Goals (if any).
    try:
        from .investment_goals import fetch_goals
        goals = fetch_goals(user_id)
        if goals:
            profile["goals"] = goals
            # Use the shortest-timeline goal as the dominant horizon.
            timelines = [
                float(g.get("timeline_years") or 0)
                for g in goals
                if g.get("timeline_years")
            ]
            if timelines:
                profile["timeline_years"] = min(timelines)
            # Risk tolerance: use the most conservative active goal.
            _risk_order = {"conservative": 0, "moderate": 1, "aggressive": 2}
            risks = [
                g.get("risk_tolerance", "moderate")
                for g in goals
                if g.get("risk_tolerance")
            ]
            if risks:
                profile["risk_tolerance"] = min(
                    risks, key=lambda r: _risk_order.get(r, 1)
                )
    except Exception as e:
        log.debug("goal_alignment: goals fetch failed for %s: %s", user_id, e)

    return profile
