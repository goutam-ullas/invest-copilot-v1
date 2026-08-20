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
    """Who gets nightly Lead Analyst.

    Phase 7.16a: now a thin wrapper over `covered_universe.get_covered_universe()`
    so every consumer reads from a single canonical definition. The analyst
    pipeline uses a tighter opportunity cap (ANALYSIS_OPPORTUNITIES_TOP_N=50)
    than the refresh orchestrator (COVERED_UNIVERSE_REFRESH_OPPORTUNITIES_TOP_N=100)
    because LA runs cost ~$2.50/symbol vs. a provider fetch cost of ~$0.

    Returns a sorted list. Empty list on error rather than raising — the
    scheduler should keep running.
    """
    from .covered_universe import get_covered_universe

    cu = get_covered_universe(region=region, opportunities_top_n=ANALYSIS_OPPORTUNITIES_TOP_N)
    log.info(
        "analysis_eligibility: %d eligible (%d pro_holdings + %d top_%d opps + "
        "%d recently_researched, %d overlap_held_opps)",
        len(cu["all"]), cu["n_held"], cu["n_opportunities"],
        ANALYSIS_OPPORTUNITIES_TOP_N, cu["n_recently_researched"],
        cu["n_overlap_held_opps"],
    )
    return cu["all"]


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


def _is_ipo_symbol(symbol: str, region: str = "us") -> bool:
    """Check if a symbol is in the ipo_calendar (upcoming/priced/trading)."""
    try:
        from .ipo_calendar_engine import get_ipo_info
        info = get_ipo_info(symbol, region)
        return info is not None and info.get("status") in ("upcoming", "priced", "trading")
    except Exception:
        return False


def _ensure_ipo_analysis(
    user_id: str,
    symbol: str,
    region: str = "us",
) -> dict[str, Any]:
    """IPO-specific analysis path — routes to run_ipo_analyst instead of the
    standard Lead Analyst pipeline."""
    from .ipo_analyst import get_latest_ipo_research, run_ipo_analyst

    existing = get_latest_ipo_research(symbol, region)
    if existing:
        return {"status": "ready", "cached": True, "is_ipo": True}

    try:
        result = run_ipo_analyst(symbol, region)
        if result.get("ok"):
            return {"status": "ready", "cached": False, "is_ipo": True}
        return {"status": "blocked", "reason": result.get("error", "ipo_analyst_failed"), "is_ipo": True}
    except Exception as e:
        log.warning("_ensure_ipo_analysis(%s) failed: %s", symbol, e)
        return {"status": "blocked", "reason": "ipo_analyst_error", "is_ipo": True}


# Hybrid research (2026-07-24): when ON, a deep-dive open on a name whose winning
# row is a THIN engine row triggers a hybrid depth pass (LA narrative re-rooted on
# the engine's valuation) instead of being treated as an already-satisfied cache
# hit. Default OFF → the click path behaves byte-identically to today.
HYBRID_RESEARCH_ENABLED = os.getenv("HYBRID_RESEARCH_ENABLED", "0").lower() in ("1", "true", "yes")


def _is_deep_row(cached: Any) -> bool:
    """True unless the cached research is a THIN engine row lacking narrative depth.

    A row is 'deep' if its model_version is anything other than the thin
    expectations engine (hybrid:v1 / lead_analyst:v1 / etf_verdict / legacy), OR
    it actually carries LA-grade narrative (bull_cases / scorecard). Only a bare
    expectations_engine:v1 row without those is 'thin'."""
    from .expectations.read_pref import ENGINE_MV
    if not isinstance(cached, dict):
        return True
    mv = cached.get("model_version")
    if mv and mv != ENGINE_MV:
        return True
    cl = cached.get("checklist_json")
    if isinstance(cl, str):
        try:
            import json as _json
            cl = _json.loads(cl)
        except Exception:
            cl = {}
    if not isinstance(cl, dict):
        cl = {}
    return bool(cl.get("bull_cases") or cl.get("scorecard"))


def ensure_analysis_for_click(
    user_id: str,
    symbol: str,
    region: str = "us",
) -> dict[str, Any]:
    """Ensure Lead Analyst output exists for (user_id, symbol).

    Policy:
      - IPO symbols (in ipo_calendar): route to IPO analyst pipeline.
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

    # 0. IPO routing — if symbol is in ipo_calendar, use the IPO pipeline.
    if _is_ipo_symbol(sym, region):
        return _ensure_ipo_analysis(user_id, sym, region)

    # 1. Cache check — if Lead Analyst output already exists, no trigger needed.
    #    The function in analyst.py is `get_research`; the route module re-exports
    #    it as `get_analyst_research`. Use the original name here.
    try:
        from .analyst import get_research as _get_research
        cached = _get_research(symbol=sym, region=region, user_id=user_id)
    except Exception as e:
        log.debug("ensure_analysis_for_click: cache check failed for %s: %s", sym, e)
        cached = None

    # Hybrid: a thin engine row is NOT "deep-ready" — fall through to enqueue a
    # hybrid depth pass. Without hybrid, any cached row = ready (unchanged).
    _needs_hybrid = False
    if cached:
        if not HYBRID_RESEARCH_ENABLED or _is_deep_row(cached):
            return {"status": "ready", "cached": True}
        try:
            from .hybrid_valuation import anchor_supports_hybrid, engine_anchor_from_row
            _needs_hybrid = anchor_supports_hybrid(engine_anchor_from_row(cached))
        except Exception as exc:
            log.warning("hybrid preflight failed for %s; routing plain LA: %s", sym, exc)
            _needs_hybrid = False

    # 1b. Lead Analyst paused (e.g. beta cost-control window) — short-circuit
    #     before quota/wallet so users see a graceful "refreshing daily"
    #     message instead of "Refresh queued ✓" that silently no-ops because
    #     run_lead_analyst returns {ok: False, reason: 'feature_disabled'}.
    if not os.getenv("LEAD_ANALYST_ENABLED", "0").lower() in ("1", "true", "yes"):
        return {"status": "blocked", "reason": "la_paused"}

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
    #
    # 2026-05-22 fix — use the STATIC job_name "analyst.click" with the
    # symbol carried on the payload. The previous dynamic naming
    # (f"analyst.click.{sym}") meant that every (symbol) generated a
    # distinct job_name, and the worker's claim_next filter
    # (`job_name IN (...handler_keys)`) listed only static names — so the
    # worker NEVER claimed these jobs (status='queued' forever). Under
    # the current production config DURABLE_QUEUE_INLINE_EXECUTION=0 the
    # inline-execution path is also disabled, so the route couldn't fall
    # back to in-process execution either. Result: every user click for
    # a symbol whose Lead Analyst output was missing piled up an
    # orphaned queue row that the UI's "running analyses" badge polled
    # forever. The static job_name + handler registration in
    # workers/runner.py makes the worker claim + execute these jobs;
    # the per-user-per-symbol-per-day idempotency_key prevents a
    # polling UI from creating duplicate rows on repeat clicks within
    # the same calendar day.
    try:
        from datetime import datetime as _dt, timezone as _tz
        from ..workers.durable_jobs import queue as _queue

        # A thin engine row enters Hybrid only when its absolute-return contract
        # passes before quota-backed model work; otherwise use the plain LA path.
        if _needs_hybrid:
            from .analyst import run_hybrid_analyst as _run_hybrid

            def _run():
                return _run_hybrid(symbol=sym, user_id=user_id, region=region)
            _job_name = "analyst.hybrid"
            _idem_kind = "hybrid"
        else:
            from .analyst import run_analyst_latest as _run_latest

            def _run():
                return _run_latest(symbols_override=[sym], user_id=user_id, region=region)
            _job_name = "analyst.click"
            _idem_kind = "click"

        today_str = _dt.now(_tz.utc).strftime("%Y%m%d")
        idem = f"{_idem_kind}:{user_id}:{sym}:{region}:{today_str}"
        state = _queue.submit(
            job_name=_job_name,
            fn=_run,
            payload={"user_id": user_id, "symbol": sym, "region": region},
            max_attempts=2,
            idempotency_key=idem,
        )

        # 2026-05-20 Phase B — seed the analyst_run_progress row so the
        # frontend's /analyst/progress/{run_id} poll returns a 'queued'
        # state immediately, even before the worker thread starts. The
        # Lead Analyst loop will flip it to 'running' on its first
        # emit_stage call. Failure here is non-fatal — the LA can still
        # populate the row on first emit_stage thanks to defensive
        # upserts in analyst_progress.emit_stage.
        try:
            from .analyst_progress import start_run as _start_progress
            _start_progress(
                run_id=getattr(state, "run_id", None),
                symbol=sym,
                user_id=user_id,
            )
        except Exception as _pe:
            log.debug("ensure_analysis_for_click: start_run progress write failed: %s", _pe)

        # Phase 7.16f: on successful enqueue, add the symbol to the Pro
        # user's `recently_researched` tier so the 15-min refresh orchestrator
        # keeps it warm for 7 days. Starter clicks are intentionally NOT
        # persisted — see Phase 7.16 plan for the rationale.
        if is_pro:
            try:
                from .coverage_manager import upsert_recently_researched
                eng = get_engine()
                with eng.begin() as _conn:
                    upsert_recently_researched(
                        _conn, symbol=sym, region=region, user_id=user_id,
                    )
            except Exception as _e:
                # Don't let a universe-upkeep failure kill the analysis path.
                log.warning("ensure_analysis_for_click: recently_researched upsert "
                            "failed for %s/%s: %s", user_id, sym, _e)

        return {
            "status": "pending",
            "enqueued": True,
            "run_id": getattr(state, "run_id", None),
        }
    except Exception as e:
        log.exception("ensure_analysis_for_click: enqueue failed for %s/%s: %s",
                      user_id, sym, e)
        return {"status": "blocked", "reason": "enqueue_failed"}
