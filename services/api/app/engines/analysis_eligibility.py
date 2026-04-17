# app/engines/analysis_eligibility.py
"""
Analysis Eligibility — single source of truth for the analysis pipeline.

Two responsibilities:
  1. `get_analysis_eligible_symbols(region)` — who gets nightly Lead Analyst
     via the scheduler. Union of Pro-user holdings and top-N from screener.
  2. `ensure_analysis_for_click(user_id, symbol)` — click-to-trigger for
     symbols not in the nightly set. Handles Pro/Starter tier + daily quota.

Policy (2026-04-17):
  - Pro holdings → nightly Lead Analyst (automatic)
  - Pro clicks → enqueue on miss (no quota)
  - Starter clicks → enqueue on miss, counts against 1/day; cached views free
  - Opportunity surface → top N from screen_results, Pro-only audience
"""
from __future__ import annotations

import logging
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

ANALYSIS_OPPORTUNITIES_TOP_N = int(os.getenv("ANALYSIS_OPPORTUNITIES_TOP_N", "50"))


def get_analysis_eligible_symbols(region: str = "us") -> list[str]:
    """Single source of truth for what gets nightly Lead Analyst.

    Union of:
      1. Pro-user holdings — distinct symbols from `portfolio_positions`
         joined on users with active Pro subscription.
      2. Opportunity surface — top N symbols from the latest `universe_scores`
         run ordered by `score_composite` DESC.

    Note on source choice: `universe_scores` is the production composite-score
    pipeline (populated daily by `job_universe_scoring` → `universe_scorer.py`,
    ~500 fully-scored symbols). The legacy `screen_results` table from the
    hybrid screener is not on a scheduler and has stale/null scores, so it is
    not used here.

    Returns a sorted list (dedup via set). Empty list on error rather than
    raising — the scheduler should keep running.
    """
    top_n = ANALYSIS_OPPORTUNITIES_TOP_N
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # ── Set 1: Pro user holdings ─────────────────────────────────
            pro_rows = conn.execute(text("""
                SELECT DISTINCT pp.symbol
                FROM portfolio_positions pp
                JOIN user_subscriptions us ON us.user_id = pp.user_id
                WHERE us.plan_tier = 'pro'
                  AND us.status IN ('active', 'trialing')
                  AND pp.symbol IS NOT NULL
                  AND pp.symbol <> ''
            """)).fetchall()
            holdings = {r[0] for r in pro_rows}

            # ── Set 2: Top N from latest universe_scores run ─────────────
            # Tolerate schemas that don't have `region` (dev SQLite) by
            # catching and logging — the holdings set alone is still useful.
            opp_rows = []
            try:
                opp_rows = conn.execute(text("""
                    SELECT symbol FROM universe_scores
                    WHERE region = :region
                      AND run_ts = (
                          SELECT MAX(run_ts) FROM universe_scores
                          WHERE region = :region
                      )
                      AND symbol IS NOT NULL
                      AND symbol <> ''
                    ORDER BY score_composite DESC NULLS LAST
                    LIMIT :n
                """), {"region": region, "n": top_n}).fetchall()
            except Exception as e:
                log.debug("universe_scores query failed: %s", e)
            opportunities = {r[0] for r in opp_rows}

            result = sorted(holdings | opportunities)
            log.info(
                "analysis_eligibility: %d eligible (%d pro_holdings + %d top_%d opps, %d overlap)",
                len(result), len(holdings), len(opportunities), top_n,
                len(holdings & opportunities),
            )
            return result

    except Exception as e:
        log.exception("get_analysis_eligible_symbols failed: %s", e)
        return []


def get_symbols_needing_analysis(region: str = "us") -> list[str]:
    """Eligible symbols that don't yet have any Lead Analyst output.

    Used by the `job_lead_analyst_new_eligible` scheduler job to catch
    newly-eligible symbols (e.g. a user just added a holding, or the
    screener surfaced a new name) without re-analyzing everything.

    Returns a sorted list. Infinite-cache semantics: once a symbol has any
    analyst_research row for this region, it's considered "analyzed" and
    excluded. Full refresh is driven by the separate `job_analyst` batch.
    """
    eligible = set(get_analysis_eligible_symbols(region=region))
    if not eligible:
        return []

    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT DISTINCT symbol FROM analyst_research "
                "WHERE symbol IS NOT NULL"
            )).fetchall()
            analyzed = {r[0] for r in rows}
    except Exception as e:
        log.debug("get_symbols_needing_analysis: lookup failed: %s", e)
        return sorted(eligible)

    missing = sorted(eligible - analyzed)
    log.info(
        "analysis_eligibility: %d symbols need analysis (%d eligible, %d already analyzed)",
        len(missing), len(eligible), len(eligible & analyzed),
    )
    return missing


def ensure_analysis_for_click(
    user_id: str,
    symbol: str,
    region: str = "us",
) -> dict[str, Any]:
    """Ensure Lead Analyst output exists for (user_id, symbol).

    Policy:
      - Pro users: no quota; enqueue if data is missing.
      - Starter users: check daily 'research' quota; if blocked, return
        without enqueueing. If allowed AND data is missing, increment the
        counter and enqueue. Viewing previously-cached rows never counts.

    Returns one of:
      {'status': 'ready',   'cached': True}              — data exists
      {'status': 'pending', 'enqueued': True}            — job submitted
      {'status': 'blocked', 'reason': 'starter_quota'}   — Starter over limit

    Never raises — callers get a structured response they can translate into
    200 / 202 / 429.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"status": "blocked", "reason": "invalid_symbol"}

    # 1. Cache check — if Lead Analyst output already exists, no trigger needed.
    #    The function in analyst.py is `get_research`; the route module re-exports
    #    it as `get_analyst_research`. Use the original name here.
    try:
        from .analyst import get_research as _get_research
        cached = _get_research(symbol=sym, region=region, user_id=user_id)
    except Exception as e:
        log.debug("ensure_analysis_for_click: cache check failed for %s: %s", sym, e)
        cached = None

    if cached:
        return {"status": "ready", "cached": True}

    # 2. Tier check + Starter quota
    is_pro = False
    try:
        from .billing import is_plan_at_least as _is_at_least
        is_pro = bool(_is_at_least(user_id, "pro"))
    except Exception as e:
        log.debug("ensure_analysis_for_click: tier check failed for %s: %s", user_id, e)

    if not is_pro:
        try:
            from .usage_tracker import check_limit as _check_limit, increment as _increment
            limit_state = _check_limit(user_id, "research")
            if not limit_state.get("allowed", False):
                return {
                    "status": "blocked",
                    "reason": "starter_quota",
                    "used": limit_state.get("used"),
                    "limit": limit_state.get("limit"),
                }
            # Allowed: record the consumption *before* enqueueing so a crash
            # between increment and submit doesn't give the user a free retry.
            _increment(user_id, "research")
        except Exception as e:
            log.warning("ensure_analysis_for_click: quota check failed for %s: %s", user_id, e)
            return {"status": "blocked", "reason": "quota_check_failed"}

    # 3. Enqueue the Lead Analyst run. Reuses the durable-jobs queue pattern
    #    already used throughout routes/engines.py (e.g. /analyst/run-with-ideas).
    try:
        from ..workers.durable_jobs import queue as _queue
        from .analyst import run_analyst_latest as _run_latest

        def _run():
            return _run_latest(symbols_override=[sym], user_id=user_id, region=region)

        state = _queue.submit(
            job_name=f"analyst.click.{sym}",
            fn=_run,
            max_attempts=2,
        )
        return {
            "status": "pending",
            "enqueued": True,
            "run_id": getattr(state, "run_id", None),
        }
    except Exception as e:
        log.exception("ensure_analysis_for_click: enqueue failed for %s/%s: %s",
                      user_id, sym, e)
        return {"status": "blocked", "reason": "enqueue_failed"}
