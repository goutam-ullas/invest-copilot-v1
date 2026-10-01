from __future__ import annotations
import logging
import os
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from ..core.config import settings
from ..engines.screener import run_hybrid_screener_configurable
from ..engines.docloader import run_doc_loader_latest, get_doc_ingestion_enabled
from ..engines.analyst import run_analyst_latest
from ..engines.phase1_sources import run_phase1_sources_refresh
from ..engines.production_validation import run_production_validation
from ..engines.eval_recommendation import run_recommendation_eval
from ..engines.eval_calibration import run_calibration_eval
from ..engines.eval_outcomes_pit import run_outcomes_pit_materialization
from ..engines.user_analyst_orchestrator import run_user_recommendations_history_backfill
from ..engines.eval_cohort_provision import get_eval_cohort_user_ids
from .durable_jobs import queue

log = logging.getLogger(__name__)
_scheduler: BackgroundScheduler | None = None
_DEFAULT_EVAL_MODEL_VERSION = str(os.getenv("EVAL_CONFIDENCE_MODEL_VERSION", "deterministic_action_v1") or "").strip() or "deterministic_action_v1"

# --- Analyst batching config ---
ANALYST_BATCH_ENABLED = os.getenv("ANALYST_BATCH_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_BATCH_SIZE = int(os.getenv("ANALYST_BATCH_SIZE", "50"))


def job_screener():
    """Phase 7.17a: submit via the durable queue so the screener run
    appears in `engine_run_state`. Pre-7.17 this called the screener
    directly — screener_runs + screen_results populated fine, but the
    dashboard's pipeline tile showed "unknown · no runs recorded" because
    nothing landed in the shared queue table.
    """
    state = queue.submit(
        job_name="screener.scheduled",
        fn=lambda: run_hybrid_screener_configurable(user_id=settings.DEFAULT_USER_ID),
        max_attempts=2,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_doc_loader():
    # Phase 7.17c: emit a terminal `skipped` row so the dashboard's pipeline
    # tile can distinguish "cron fired, toggle off" (amber) from "no run ever
    # recorded" (neutral). Double-check the toggle before writing the skipped
    # row — observed: during rolling deploys `get_doc_ingestion_enabled()` can
    # briefly return False while the control row is still populating even
    # though the row itself is True. A second read ~0.5s later reliably
    # returns the real value.
    def _read_toggle() -> bool:
        try:
            return bool(get_doc_ingestion_enabled())
        except Exception as e:
            log.warning("scheduler: get_doc_ingestion_enabled failed: %s", e)
            return True  # optimistic; real error will surface in queue.submit

    enabled = _read_toggle()
    if not enabled:
        # Confirm with a second read before writing a terminal skipped row.
        import time as _t
        _t.sleep(0.5)
        enabled = _read_toggle()

    if not enabled:
        log.info("Skipping scheduled doc ingestion: toggle is disabled.")
        try:
            state = queue.record_skipped(
                job_name="docloader.scheduled",
                reason="doc_ingestion_disabled",
            )
            return {"ok": False, "skipped": True, "reason": "doc_ingestion_disabled", "run_id": state.run_id, "status": state.status}
        except Exception as e:
            log.warning("scheduler: failed to record skipped docloader row: %s", e)
            return {"ok": False, "skipped": True, "reason": "doc_ingestion_disabled"}
    state = queue.submit(job_name="docloader.scheduled", fn=lambda: run_doc_loader_latest(), max_attempts=2)
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def _build_analyst_universe() -> list[str]:
    """Build analyst universe from analysis eligibility (Pro holdings + top N screener)."""
    try:
        from ..engines.analysis_eligibility import get_analysis_eligible_symbols
        eligible = get_analysis_eligible_symbols(region="us")
        ordered = sorted(eligible)
        log.info("analyst universe: %d symbols (pro_holdings + top_N_screener)", len(ordered))
        return ordered
    except Exception as e:
        log.warning("_build_analyst_universe via eligibility failed: %s — falling back", e)
        # Fallback to basic holdings query
        from ..db import get_engine as _get_engine
        from sqlalchemy import text as _text
        eng = _get_engine()
        with eng.connect() as conn:
            rows = conn.execute(_text(
                "SELECT DISTINCT symbol FROM portfolio_positions WHERE symbol IS NOT NULL"
            )).fetchall()
        ordered = sorted(r[0] for r in rows if r[0])
        log.info("analyst universe (fallback): %d symbols (holdings only)", len(ordered))
        return ordered


def _run_all_batches() -> dict:
    """Run analyst pipeline in sequential batches. Each batch writes independently."""
    universe = _build_analyst_universe()
    if not universe:
        log.warning("analyst batched: empty universe, nothing to do")
        return {"ok": True, "batches": 0, "completed": 0, "failed": 0, "total_symbols": 0}

    batches = [universe[i:i + ANALYST_BATCH_SIZE] for i in range(0, len(universe), ANALYST_BATCH_SIZE)]
    completed, failed = 0, 0

    for i, chunk in enumerate(batches):
        log.info("analyst batch %d/%d: %d symbols %s", i + 1, len(batches), len(chunk), chunk[:3])
        try:
            result = run_analyst_latest(
                user_id=settings.DEFAULT_USER_ID,
                symbols_override=chunk,
            )
            if result.get("ok"):
                completed += 1
            else:
                failed += 1
                log.warning("analyst batch %d failed: %s", i + 1, result.get("error"))
        except Exception as e:
            failed += 1
            log.exception("analyst batch %d exception: %s", i + 1, e)

    total = len(universe)
    log.info("analyst batched done: %d batches, %d ok, %d failed, %d symbols",
             len(batches), completed, failed, total)
    return {"ok": failed == 0, "batches": len(batches), "completed": completed, "failed": failed, "total_symbols": total}


def _job_analyst_batched():
    """Submit the batched analyst run as a single durable job with extended timeout."""
    state = queue.submit(
        job_name="analyst.batched",
        fn=_run_all_batches,
        max_attempts=1,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_analyst():
    # SPEND SAFETY (2026-05-25): the unconditional nightly batch was the main
    # autonomous LA spender (~39-46 Opus verdicts/night ≈ $160-190/day). When
    # REANALYSIS_MANUAL_GATE is on, do NOT auto-run it. Symbols that genuinely
    # need analysis still reach the founder dashboard for approval via the
    # already-gated job_lead_analyst_new_eligible (net-new) and
    # job_event_driven_reanalysis (material events) jobs, which ENQUEUE to
    # reanalysis_queue. Nothing runs the LA without explicit dashboard approval.
    if settings.REANALYSIS_MANUAL_GATE:
        log.info("scheduler: job_analyst SKIPPED — REANALYSIS_MANUAL_GATE on; "
                 "analysis requires dashboard approval (new-eligible/event-driven "
                 "jobs enqueue candidates for the operator to approve).")
        return {"ok": True, "skipped": True, "reason": "manual_approval_required"}

    # Log active_coverage symbols across all users for observability (Phase 2A).
    try:
        from ..engines.coverage_manager import get_all_active_coverage_symbols
        active_symbols = get_all_active_coverage_symbols(region="us")
        log.info("scheduler: active_coverage symbols: %d", len(active_symbols))
    except Exception as e:
        log.warning("scheduler: active_coverage symbol fetch failed: %s", e)

    if ANALYST_BATCH_ENABLED:
        log.info("scheduler: analyst batching enabled (batch_size=%d)", ANALYST_BATCH_SIZE)
        return _job_analyst_batched()

    # Legacy single-job path (ANALYST_BATCH_ENABLED=0)
    state = queue.submit(
        job_name="analyst.scheduled",
        fn=lambda: run_analyst_latest(user_id=settings.DEFAULT_USER_ID),
        max_attempts=2,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_etf_verdicts():
    """Run ETF verdicts for top equity ETFs so they appear in opportunities."""
    log.info("scheduler: etf_verdicts starting")
    try:
        from sqlalchemy import text
        from ..db import get_engine
        from ..engines.etf_verdict_engine import run_etf_verdict

        eng = get_engine()
        with eng.connect() as conn:
            # Top equity ETFs by AUM that don't have a recent verdict (7 days)
            etfs = conn.execute(text("""
                SELECT er.symbol FROM etf_reference er
                WHERE er.asset_class = 'Equity'
                  AND er.aum > 1000000000
                  AND er.symbol NOT IN (
                    SELECT DISTINCT symbol FROM analyst_research
                    WHERE run_ts > now() - interval '7 days'
                      AND sources_used LIKE '%etf%'
                  )
                ORDER BY er.aum DESC NULLS LAST
                LIMIT 30
            """)).fetchall()

        symbols = [r[0] for r in etfs]
        log.info("scheduler: etf_verdicts found %d ETFs needing verdicts", len(symbols))

        ok_count = 0
        for sym in symbols:
            try:
                result = run_etf_verdict(sym, region="us")
                if result.get("ok"):
                    ok_count += 1
            except Exception as e:
                log.warning("etf_verdict failed for %s: %s", sym, e)

        log.info("scheduler: etf_verdicts done: %d/%d succeeded", ok_count, len(symbols))
        return {"ok": True, "processed": ok_count, "total": len(symbols)}
    except Exception as e:
        log.exception("scheduler: etf_verdicts failed: %s", e)
        return {"ok": False, "error": str(e)}


def job_phase1_sources():
    state = queue.submit(
        job_name="phase1.sources.refresh",
        payload={"region": "us", "allow_external": True, "strict": False},
        fn=lambda: run_phase1_sources_refresh(region="us", allow_external=True, strict=False),
        max_attempts=1,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_production_validation():
    state = queue.submit(
        job_name="validation.production.run",
        payload={"region": "us", "strict": True, "run_scope": "ops"},
        fn=lambda: run_production_validation(region="us", strict=True, run_scope="ops"),
        max_attempts=1,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_eval_shadow_recommendation():
    state = queue.submit(
        job_name="eval.recommendation.backtest",
        payload={"region": "us", "max_rows": 3000, "mode": "shadow", "confidence_model_version": _DEFAULT_EVAL_MODEL_VERSION},
        fn=lambda: run_recommendation_eval(
            region="us",
            max_rows=3000,
            mode="shadow",
            confidence_model_version=_DEFAULT_EVAL_MODEL_VERSION,
        ),
        max_attempts=1,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_eval_outcomes_materialize():
    state = queue.submit(
        job_name="eval.outcomes.materialize",
        payload={"region": "us", "max_rows": 50000, "lookback_days": 730, "mature_only": False},
        fn=lambda: run_outcomes_pit_materialization(
            region="us",
            max_rows=50000,
            lookback_days=730,
            mature_only=False,
        ),
        max_attempts=1,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_eval_shadow_calibration():
    state = queue.submit(
        job_name="eval.calibration.run",
        payload={"region": "us", "max_rows": 3000, "mode": "shadow", "confidence_model_version": _DEFAULT_EVAL_MODEL_VERSION},
        fn=lambda: run_calibration_eval(
            region="us",
            max_rows=3000,
            mode="shadow",
            confidence_model_version=_DEFAULT_EVAL_MODEL_VERSION,
        ),
        max_attempts=1,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_eval_recs_backfill():
    """Daily recommendations history backfill for the canonical eval cohort.

    Runs before outcome materialization so new backdated recs have PIT
    outcomes ready for that night's offline eval.
    """
    eval_user_ids = get_eval_cohort_user_ids()
    state = queue.submit(
        job_name="user.recommendations.backfill",
        payload={
            "region": "us",
            "user_ids": eval_user_ids,
            "days": 240,
            "day_step": 7,
            "candidate_limit": 120,
            "recommendation_limit": 12,
            "run_gate": True,
            "confidence_model_version": _DEFAULT_EVAL_MODEL_VERSION,
        },
        fn=lambda: run_user_recommendations_history_backfill(
            region="us",
            user_ids=eval_user_ids,
            days=240,
            day_step=7,
            candidate_limit=120,
            recommendation_limit=12,
            run_gate=True,
            confidence_model_version=_DEFAULT_EVAL_MODEL_VERSION,
        ),
        max_attempts=1,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_eval_offline_recommendation():
    """Strict offline recommendation eval using matured PIT outcomes."""
    state = queue.submit(
        job_name="eval.recommendation.offline",
        payload={
            "region": "us",
            "max_rows": 3000,
            "mode": "offline",
            "confidence_model_version": _DEFAULT_EVAL_MODEL_VERSION,
            "strict_offline_active_segment_requirement": True,
        },
        fn=lambda: run_recommendation_eval(
            region="us",
            max_rows=3000,
            mode="offline",
            confidence_model_version=_DEFAULT_EVAL_MODEL_VERSION,
            strict_offline_active_segment_requirement=True,
        ),
        max_attempts=1,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_eval_offline_calibration():
    """Strict offline calibration eval using matured PIT outcomes."""
    state = queue.submit(
        job_name="eval.calibration.offline",
        payload={
            "region": "us",
            "max_rows": 3000,
            "mode": "offline",
            "confidence_model_version": _DEFAULT_EVAL_MODEL_VERSION,
            "strict_offline_active_segment_requirement": True,
        },
        fn=lambda: run_calibration_eval(
            region="us",
            max_rows=3000,
            mode="offline",
            confidence_model_version=_DEFAULT_EVAL_MODEL_VERSION,
            strict_offline_active_segment_requirement=True,
        ),
        max_attempts=1,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_predictive_accuracy_snapshot():
    """Daily predictive accuracy snapshot for external publishing."""
    log.info("scheduler: predictive_accuracy_snapshot starting")
    try:
        from app.evals.predictive_accuracy import run_predictive_accuracy_snapshot
        result = run_predictive_accuracy_snapshot(region="us")
        log.info("scheduler: predictive_accuracy_snapshot done: ready=%s/%s",
                 result.get("metrics_ready", 0), result.get("metrics_total", 0))
    except Exception as e:
        log.exception("scheduler: predictive_accuracy_snapshot failed: %s", e)


def job_strategy_eval_snapshot():
    """Record strategy recommendations for eval cohort users.

    Runs daily after analyst pipeline. Records trades + prices into
    strategy_eval_snapshots table for later outcome evaluation.
    """
    log.info("scheduler: strategy_eval_snapshot starting")
    try:
        from app.evals.eval_strategy_outcomes import record_strategy_snapshot
        eval_user_ids = get_eval_cohort_user_ids()
        results = []
        for uid in eval_user_ids:
            r = record_strategy_snapshot(uid, "us")
            results.append(r)
            log.info("strategy_eval_snapshot %s: %s", uid, r.get("recorded", r.get("error", "?")))
        log.info("scheduler: strategy_eval_snapshot done: %d users", len(results))
    except Exception as e:
        log.exception("scheduler: strategy_eval_snapshot failed: %s", e)


def job_acc_snapshot():
    """Nightly: snapshot each active user's ACC + brakes into acc_daily.
    Reads existing valuation_edits too (capture-before-surface), so ACC is
    non-zero from day one. Company headline = median ACC + %>=60 over the batch."""
    log.info("scheduler: acc_snapshot starting")
    try:
        from datetime import datetime, timezone
        from app.engines.examined_conviction import compute_acc
        from app.db import get_engine
        from sqlalchemy import text
        eng = get_engine()
        today = datetime.now(timezone.utc).date().isoformat()
        with eng.connect() as conn:
            # Idempotent: a re-run (manual trigger, redeploy, double-fire) REPLACES
            # today's snapshot rather than appending duplicate rows for the same day.
            conn.execute(text("DELETE FROM acc_daily WHERE snapshot_date = :d"), {"d": today})
            # ACC is the north star; counting demo sessions as users makes it
            # meaningless (581 "users" against 7 real accounts on prod).
            from ..core.demo_users import not_demo_subquery
            users = [r[0] for r in conn.execute(text(
                "SELECT DISTINCT user_id FROM portfolio_positions WHERE user_id IS NOT NULL "
                f"AND {not_demo_subquery('user_id')}")).fetchall()]
            accs = []
            for uid in users:
                m = compute_acc(uid)
                if not m.get("ok"):
                    continue
                accs.append(m["acc_weight_pct"])
                conn.execute(text("""
                    INSERT INTO acc_daily (user_id, snapshot_date, region, total_portfolio_value,
                      held_positions, examined_positions, acc_weight_pct, acc_count_pct,
                      price_triggered_share, median_grounding_depth)
                    VALUES (:u,:d,'us',:tv,:hp,:ep,:aw,:ac,:ps,:gd)
                """), {"u": uid, "d": today, "tv": m["total_portfolio_value"],
                       "hp": m["held_positions"], "ep": m["examined_positions"],
                       "aw": m["acc_weight_pct"], "ac": m["acc_count_pct"],
                       "ps": m["price_triggered_share"], "gd": m["median_grounding_depth"]})
            conn.commit()
        if accs:
            accs.sort()
            median = accs[len(accs) // 2]
            pct_ge60 = round(100.0 * sum(1 for a in accs if a >= 60) / len(accs), 1)
            log.info("scheduler: acc_snapshot done: %d users, median ACC %.1f%%, %%>=60 = %.1f",
                     len(accs), median, pct_ge60)
    except Exception as e:
        log.exception("scheduler: acc_snapshot failed: %s", e)


def job_portfolio_review():
    """Holistic-agentic build (2026-06-29) — nightly Portfolio Review Agent run
    per active user. Mirrors job_acc_snapshot's per-user enumeration; throttled
    so a user reviewed within PORTFOLIO_REVIEW_DEDUP_HOURS is skipped, and capped
    at PORTFOLIO_REVIEW_MAX_PER_RUN. run_portfolio_review self-gates on
    PORTFOLIO_REVIEW_AGENT_ENABLED and on no_holdings, so this is safe even if the
    agent flag is off (it'll just skip)."""
    log.info("scheduler: portfolio_review starting")
    try:
        import os as _os
        from datetime import datetime as _dt, timezone as _tz, timedelta as _td
        from app.engines.portfolio_review_agent import run_portfolio_review
        from app.db import get_engine
        from sqlalchemy import text
        dedup_hours = int(_os.getenv("PORTFOLIO_REVIEW_DEDUP_HOURS", "20"))
        max_per_run = settings.PORTFOLIO_REVIEW_MAX_PER_RUN
        eng = get_engine()
        # Compute the cutoff in Python as the SAME ISO format _persist writes
        # (isoformat with 'T'), bound as a parameter — so the string compare is
        # correct on BOTH dialects. (An SQLite `datetime('now',...)` cutoff is
        # space-separated and sorts wrong lexically vs the 'T'-separated rows.)
        cutoff_iso = (_dt.now(_tz.utc) - _td(hours=dedup_hours)).isoformat()
        with eng.connect() as conn:
            from ..core.demo_users import not_demo_subquery
            users = [r[0] for r in conn.execute(text(
                "SELECT DISTINCT user_id FROM portfolio_positions "
                "WHERE qty > 0 AND user_id IS NOT NULL "
                f"AND {not_demo_subquery('user_id')} LIMIT 500")).fetchall()]
            # Drop users whose review already ran inside the dedup window.
            fresh = set()
            for uid in users:
                row = conn.execute(text(
                    "SELECT 1 FROM portfolio_reviews WHERE user_id = :u "
                    "AND run_ts >= :cutoff LIMIT 1"), {"u": uid, "cutoff": cutoff_iso}).fetchone()
                if row is None:
                    fresh.add(uid)
        targets = [u for u in users if u in fresh][:max_per_run]
        ok = 0
        for uid in targets:
            r = run_portfolio_review(uid, region="us")
            if r.get("ok"):
                ok += 1
        log.info("scheduler: portfolio_review done: %d/%d ran ok (%d users, %d eligible)",
                 ok, len(targets), len(users), len(fresh))
    except Exception as e:
        log.exception("scheduler: portfolio_review failed: %s", e)


def job_market_read():
    """Holistic-agentic build (2026-06-29) — weekly Top-Down Orchestrator run
    (region-level, ONE agentic call per region; mirrors job_macro_view). Builds
    the regime → favored-sectors → name-shortlist market read. Self-gates on
    TOP_DOWN_AGENT_ENABLED."""
    log.info("scheduler: market_read starting")
    try:
        from ..engines.top_down_orchestrator import run_market_read
        result = run_market_read(region="us")
        log.info("scheduler: market_read done: ok=%s skipped=%s",
                 result.get("ok"), result.get("skipped"))
    except Exception as e:
        log.exception("scheduler: market_read failed: %s", e)


def job_assumption_refresh():
    """Level 1 — weekly refresh of per-symbol DCF assumptions.

    Deterministic. Pulls the same hot-symbol set as consensus/comps, runs
    the calibrator, and writes one row per symbol to symbol_assumptions
    plus an append-only entry to symbol_assumptions_history. Gated by
    ASSUMPTION_CALIBRATOR_ENABLED at the engine level so this no-ops
    safely when the flag is off.
    """
    log.info("scheduler: starting assumption_refresh")
    try:
        from ..engines.assumption_calibrator import run_assumption_calibration
        from ..engines.symbol_priority import get_hot_symbols, get_warm_symbols
        symbols = get_hot_symbols(region="us")
        warm = get_warm_symbols(region="us")
        # Dedupe, cap at 500 — matches the consensus_refresh budget so we
        # don't blow through more compute than any other weekly job.
        symbols = list(dict.fromkeys(symbols + warm))[:500]
        if not symbols:
            log.info("scheduler: assumption_refresh no symbols, skipping")
            return
        log.info("scheduler: assumption_refresh for %d symbols", len(symbols))
        result = run_assumption_calibration(symbols=symbols, region="us")
        log.info("scheduler: assumption_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: assumption_refresh failed: %s", e)


def job_transcripts_refresh():
    """Earnings-call transcript extraction — Haiku-backed structured
    forward signals (guidance direction, Q&A concerns, secular
    narrative, confidence signals, raised topics) from the configured
    transcript provider
    transcripts.

    Runs daily. The engine internally skips symbols that already have
    a row for the latest fetched quarter, so a daily cadence mostly
    no-ops except right after earnings releases. No-op when
    TRANSCRIPTS_ENABLED is unset or no transcript provider key is configured.
    """
    log.info("scheduler: starting transcripts_refresh")
    try:
        from ..engines.transcript_extraction import (
            run_transcript_refresh,
            TRANSCRIPTS_ENABLED,
        )
        if not TRANSCRIPTS_ENABLED:
            log.info("scheduler: transcripts_refresh flag off, skipping")
            return
        result = run_transcript_refresh(limit=120, region="us", n_quarters=1)
        log.info("scheduler: transcripts_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: transcripts_refresh failed: %s", e)


def job_splits_refresh():
    """Phase 7.33 — pull the stock-split history for every ticker in
    the user universe (portfolio_positions ∪ portfolio_lots ∪
    coverage_universe) from FMP and upsert into `stock_splits`.
    Drives the `avg_cost_adj` path in `enrich_holdings` so long-term
    holders of NVDA/GOOG/AMZN/TSLA don't see fake catastrophic losses
    from pre-split cost basis. Idempotent; cheap (1 FMP call per
    symbol per night)."""
    log.info("scheduler: starting splits_refresh")
    try:
        from ..engines.splits_engine import run_splits_refresh
        result = run_splits_refresh()
        nonzero = sum(1 for v in result.values() if v > 0)
        log.info("scheduler: splits_refresh done: %d symbols scanned, %d with splits on record",
                 len(result), nonzero)
    except Exception as e:
        log.exception("scheduler: splits_refresh failed: %s", e)


def job_segments_refresh():
    """Phase 6.1a — pull product + geographic segment revenue from FMP
    for the analysis-eligible universe; upsert into `company_segments`.
    Idempotent. No-op when SEGMENTS_ENGINE_ENABLED is unset.

    Drives the auto_seed path of `segment_model` and the segment-aware
    stress testing in 6.1d. ~$0 cost (FMP segment endpoints are free).
    """
    log.info("scheduler: starting segments_refresh")
    try:
        from ..engines.segment_engine import (
            run_segments_refresh,
            SEGMENTS_ENGINE_ENABLED,
        )
        if not SEGMENTS_ENGINE_ENABLED:
            log.info("scheduler: segments_refresh flag off, skipping")
            return
        result = run_segments_refresh(limit=150, region="us")
        log.info("scheduler: segments_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: segments_refresh failed: %s", e)


def job_reaction_priors_refresh():
    """Phase 1 — recompute per-symbol event-study reaction priors (how the
    stock has historically reacted, market-adjusted, to each catalyst type)
    for the analysis-eligible universe; upsert into `reaction_priors`.
    Deterministic — reads classified news + price history only, ~$0 cost.
    No-op when EVENT_STUDY_ENABLED is unset. Read by the LA's
    ## HISTORICAL CATALYST REACTIONS briefing block.
    """
    log.info("scheduler: starting reaction_priors_refresh")
    try:
        from ..engines.event_study import run_reaction_priors, EVENT_STUDY_ENABLED
        if not EVENT_STUDY_ENABLED:
            log.info("scheduler: reaction_priors_refresh flag off, skipping")
            return
        from ..engines.coverage_manager import get_all_active_coverage_symbols
        symbols = get_all_active_coverage_symbols(region="us")
        result = run_reaction_priors(symbols=symbols, region="us")
        log.info("scheduler: reaction_priors_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: reaction_priors_refresh failed: %s", e)


def job_informational_segments_refresh():
    """Phase H4 follow-up (2026-05-17) — informational alternate-axis
    revenue breakdowns (TSM technology nodes, JD product lines, NIO
    brand sub-marques, etc.) for filers with no useful FMP reportable
    segments.

    Runs Sunday 04:20 UTC, AFTER job_segments_refresh (03:50) so the
    FMP reportable data is fresh when the skip-heuristic counts
    `[member]`-stripped reportable rows. Cost ~$0.003/symbol × ~20
    actual extractions/run ≈ $0.06/week; skip-gate filters out the
    bulk of the eligible universe.
    """
    log.info("scheduler: starting informational_segments_refresh")
    try:
        from ..engines.informational_segments_extractor import (
            run_informational_segments_batch,
            INFORMATIONAL_SEGMENTS_ENABLED,
        )
        if not INFORMATIONAL_SEGMENTS_ENABLED:
            log.info("scheduler: informational_segments flag off, skipping")
            return
        try:
            from ..engines.analysis_eligibility import get_analysis_eligible_symbols
            symbols = list(get_analysis_eligible_symbols(region="us"))
        except Exception:
            from ..db import get_engine
            from sqlalchemy import text as _text
            with get_engine().connect() as conn:
                rows = conn.execute(_text(
                    "SELECT DISTINCT symbol FROM screen_results WHERE symbol IS NOT NULL"
                )).fetchall()
            symbols = [str(r[0]).upper() for r in rows if r[0]]
        result = run_informational_segments_batch(symbols=symbols, region="us")
        log.info("scheduler: informational_segments done: %s", result)
    except Exception as e:
        log.exception("scheduler: informational_segments failed: %s", e)


def job_subscription_cleanup():
    """Prune `user_subscriptions` rows whose user_id no longer exists in
    Supabase auth.users. Catches orphan rows that leak in via any path
    (historically: demo-session trial writes; now: stripe webhook race
    conditions, manual deletes, etc.). Idempotent + safe — refuses to
    DELETE if the Supabase admin fetch returns fewer than 3 real users
    (defensive bail-out for transient API hiccups).
    """
    log.info("scheduler: starting subscription_cleanup")
    try:
        from ..engines.subscription_cleanup import run_subscription_cleanup
        result = run_subscription_cleanup()
        log.info("scheduler: subscription_cleanup done: %s", result)
    except Exception as e:
        log.exception("scheduler: subscription_cleanup failed: %s", e)


def job_opportunities_refresh():
    """Item 7 MD&A + Item 1 Business opportunities extraction —
    Haiku-backed structured bull-side categorization. Counterpart to
    job_risk_factors_refresh. Produces rows in `filing_opportunities`
    that the assumptions researcher and the `bull_champion` tool read
    to surface forward-looking tailwinds (technology, regulatory,
    market expansion, demand, competitive advantage).

    No-op when OPPORTUNITIES_ENABLED is unset. The engine self-selects
    only symbols that have a fresh Item 7 row without a matching
    opportunities extraction, so re-running this job is idempotent.
    """
    log.info("scheduler: starting opportunities_refresh")
    try:
        from ..engines.opportunities_engine import (
            run_opportunities_refresh,
            OPPORTUNITIES_ENABLED,
        )
        if not OPPORTUNITIES_ENABLED:
            log.info("scheduler: opportunities_refresh flag off, skipping")
            return
        result = run_opportunities_refresh(limit=120, region="us")
        log.info("scheduler: opportunities_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: opportunities_refresh failed: %s", e)


def job_forward_pe_backtest_daily():
    """Phase Q8d (2026-05-13) — daily scoring of LA rows that hit a
    30d/90d/180d checkpoint today. Compares each row's chosen
    forward_pe.multiple against the realized market forward-PE at
    the checkpoint, optionally judged by Haiku for rationale quality.

    Persists to `forward_pe_backtest_runs`; founder dashboard reads
    via `ops_forward_pe_backtest_recent`. No-op when
    FORWARD_PE_BACKTEST_ENABLED is unset.
    """
    log.info("scheduler: starting forward_pe_backtest_daily")
    try:
        from ..engines.forward_pe_backtest import (
            run_daily_score_job,
            FORWARD_PE_BACKTEST_ENABLED,
        )
        if not FORWARD_PE_BACKTEST_ENABLED:
            log.info("scheduler: forward_pe_backtest_daily flag off, skipping")
            return
        result = run_daily_score_job(region="us")
        log.info("scheduler: forward_pe_backtest_daily done: %s", result)
    except Exception as e:
        log.exception("scheduler: forward_pe_backtest_daily failed: %s", e)


def job_risk_factors_refresh():
    """Item 1A Risk Factors extraction — Haiku-backed structured risk
    categorization for symbols with a new 10-K ingested. Produces rows
    in `filing_risk_factors` that the assumptions researcher and the
    adversarial_challenge tool read to surface forward-looking risks
    (technology, regulatory, competitive, etc.).

    No-op when RISK_FACTORS_ENABLED is unset. The engine also
    self-selects only symbols that have a fresh Item 1A row without a
    matching risk extraction, so re-running this job is idempotent.
    """
    log.info("scheduler: starting risk_factors_refresh")
    try:
        from ..engines.risk_factors_engine import (
            run_risk_factors_refresh,
            RISK_FACTORS_ENABLED,
        )
        if not RISK_FACTORS_ENABLED:
            log.info("scheduler: risk_factors_refresh flag off, skipping")
            return
        result = run_risk_factors_refresh(limit=120, region="us")
        log.info("scheduler: risk_factors_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: risk_factors_refresh failed: %s", e)


def job_risk_validity_active():
    """D6 V2 (2026-05-21) — active_coverage tier overlay refresh. Runs
    4×/day (every 6h). Validates news-confirmed supersession of each
    active-coverage symbol's filing risks + opportunities. ~20 symbols
    × ~5 items each → ~100 Haiku calls per cycle (~$0.10/day).
    """
    log.info("scheduler: starting risk_validity_active")
    try:
        from ..engines.risk_validity_engine import (
            run_validity_refresh_batch,
            RISK_VALIDITY_ENABLED,
        )
        if not RISK_VALIDITY_ENABLED:
            log.info("scheduler: risk_validity_active flag off, skipping")
            return
        result = run_validity_refresh_batch(tier="active_coverage", limit=50)
        log.info("scheduler: risk_validity_active done: %s", result)
    except Exception as e:
        log.exception("scheduler: risk_validity_active failed: %s", e)


def job_risk_validity_watching():
    """D6 V2 — watching tier weekly refresh. Mon 02:00 UTC.
    ~500 symbols × ~5 items → ~2500 Haiku calls/week (~$10/mo)."""
    log.info("scheduler: starting risk_validity_watching")
    try:
        from ..engines.risk_validity_engine import (
            run_validity_refresh_batch,
            RISK_VALIDITY_ENABLED,
        )
        if not RISK_VALIDITY_ENABLED:
            log.info("scheduler: risk_validity_watching flag off, skipping")
            return
        result = run_validity_refresh_batch(tier="watching", limit=600)
        log.info("scheduler: risk_validity_watching done: %s", result)
    except Exception as e:
        log.exception("scheduler: risk_validity_watching failed: %s", e)


def job_risk_validity_cold():
    """D6 V2 — cold tier monthly refresh. 1st of month, 03:00 UTC.
    ~900 symbols × ~5 items → ~4500 Haiku calls/month (~$5/mo)."""
    log.info("scheduler: starting risk_validity_cold")
    try:
        from ..engines.risk_validity_engine import (
            run_validity_refresh_batch,
            RISK_VALIDITY_ENABLED,
        )
        if not RISK_VALIDITY_ENABLED:
            log.info("scheduler: risk_validity_cold flag off, skipping")
            return
        result = run_validity_refresh_batch(tier="cold", limit=1500)
        log.info("scheduler: risk_validity_cold done: %s", result)
    except Exception as e:
        log.exception("scheduler: risk_validity_cold failed: %s", e)


def job_citation_health():
    """Phase 7.26/F1 — nightly citation URL health check.

    Samples source_url entries from bull_champion + adversarial_challenge
    items and HEAD-checks them. Alerts when >5% of the sample fails (which
    typically means the EDGAR URL format changed or our accession-to-URL
    builder is wrong). Never blocks other jobs.
    """
    log.info("scheduler: starting citation_health")
    try:
        from ..evals.citation_health_eval import run_citation_health_eval
        result = run_citation_health_eval()
        log.info("scheduler: citation_health done: %s", result)
    except Exception as e:
        log.exception("scheduler: citation_health failed: %s", e)


def job_macro_panel_refresh():
    """Macro overlay — daily refresh of panel + regime + geopolitics.

    Chains three engines:
      1. refresh_macro_panel  — pulls FRED + GPR into macro_panel
      2. refresh_macro_regime — classifies regime from latest panel
      3. refresh_geopolitics  — Haiku extraction of active themes

    Consumers: `_compute_wacc` (live RFR + ERP), `assumptions_researcher`
    (scenario probability tilts), `lead_analyst.build_macro_context_block`
    (LA prompt), `/engines/analyst/catalysts-plus` (UI). No-op when
    MACRO_PANEL_REFRESH_ENABLED is off.
    """
    log.info("scheduler: starting macro_panel_refresh")
    try:
        from ..engines.macro_panel import (
            refresh_macro_panel,
            MACRO_PANEL_REFRESH_ENABLED,
        )
        if not MACRO_PANEL_REFRESH_ENABLED:
            log.info("scheduler: macro_panel_refresh flag off, skipping")
            return
        result = refresh_macro_panel()
        log.info(
            "scheduler: macro_panel_refresh done: n_series=%s n_updates=%s",
            result.get("n_series"),
            result.get("n_updates"),
        )
        # Chain: regime classification (deterministic, cheap).
        try:
            from ..engines.macro_regime import refresh_macro_regime
            regime = refresh_macro_regime()
            log.info(
                "scheduler: macro_regime classified: %s · signals=%s",
                regime.get("regime"),
                regime.get("active_signals"),
            )
        except Exception as e:
            log.exception("scheduler: macro_regime failed: %s", e)
        # Chain: geopolitics (Haiku call, ~$0.10).
        try:
            from ..engines.geopolitics_engine import refresh_geopolitics
            geo = refresh_geopolitics()
            log.info(
                "scheduler: geopolitics done: stress=%s n_themes=%s",
                geo.get("stress_score"),
                geo.get("n_themes"),
            )
        except Exception as e:
            log.exception("scheduler: geopolitics failed: %s", e)
    except Exception as e:
        log.exception("scheduler: macro_panel_refresh failed: %s", e)


def job_macro_history():
    """Macro Research Desk Phase 0a — long-term cycle/regime substrate.

    Walks decades of FRED history, re-classifies each month with the live
    `macro_regime` classifier, and recomputes regime episodes + the transition
    matrix + conditional base rates (e.g. P(recession 12m | curve inverted)).
    History barely moves → monthly cadence. No-op when MACRO_HISTORY_ENABLED is
    off. Consumers: Macro Desk Phases 0c (regime-conditional outcomes) + 0d
    (the Dawo Macro View).
    """
    log.info("scheduler: starting macro_history")
    try:
        from ..engines.macro_history import (
            run_macro_history,
            MACRO_HISTORY_ENABLED,
        )
        if not MACRO_HISTORY_ENABLED:
            log.info("scheduler: macro_history flag off, skipping")
            return
        result = run_macro_history(region="us")
        log.info(
            "scheduler: macro_history done: episodes=%s transitions=%s base_rates=%s",
            result.get("episodes"),
            result.get("transitions"),
            result.get("base_rates"),
        )
    except Exception as e:
        log.exception("scheduler: macro_history failed: %s", e)


def job_regime_outcomes():
    """Macro Research Desk Phase 0c — regime-conditional outcome table.

    Reuses Phase 0a's monthly regime series, aligns it with real ETF / factor
    price history, and recomputes the expected forward return + realized vol by
    regime × (sector | region | factor). Like macro_history, the inputs barely
    move month-to-month → monthly cadence (runs after job_macro_history). No-op
    when MACRO_REGIME_OUTCOMES_ENABLED is off. Consumers: Track A (macro-driven
    scenarios) + Track B (top-down idea seeds).
    """
    log.info("scheduler: starting regime_outcomes")
    try:
        from ..engines.macro_regime_outcomes import (
            run_regime_outcomes,
            MACRO_REGIME_OUTCOMES_ENABLED,
        )
        if not MACRO_REGIME_OUTCOMES_ENABLED:
            log.info("scheduler: regime_outcomes flag off, skipping")
            return
        result = run_regime_outcomes(region="us")
        log.info(
            "scheduler: regime_outcomes done: rows=%s dimensions=%s factors_included=%s",
            result.get("rows"),
            result.get("dimensions"),
            result.get("factors_included"),
        )
    except Exception as e:
        log.exception("scheduler: regime_outcomes failed: %s", e)


def job_valuation_anchors():
    """Macro Research Desk Phase 0b — long-run valuation mean-reversion anchors.

    Pulls Shiller's monthly CAPE (canonical xls → multpl mirror), derives the
    cyclically-adjusted earnings yield + a proxy ERP (earnings yield − real 10Y
    yield via FRED DFII10), and computes each metric's current value vs its
    long-run mean / median / p25 / p75 / percentile. ERP is also grouped by
    Phase-0a's historical regime labels (ERP-by-regime). Like the rest of the
    desk's history layer the inputs barely move month-to-month → monthly cadence
    (runs after job_regime_outcomes). No-op when MACRO_VALUATION_ANCHORS_ENABLED
    is off. Consumers: Track A (regime-anchored "cheap/expensive") + the Dawo
    Macro View.
    """
    log.info("scheduler: starting valuation_anchors")
    try:
        from ..engines.macro_valuation_anchors import (
            run_valuation_anchors,
            MACRO_VALUATION_ANCHORS_ENABLED,
        )
        if not MACRO_VALUATION_ANCHORS_ENABLED:
            log.info("scheduler: valuation_anchors flag off, skipping")
            return
        result = run_valuation_anchors(region="us")
        log.info(
            "scheduler: valuation_anchors done: anchors=%s cape_source=%s deferred=%s",
            result.get("anchors"),
            result.get("cape_source"),
            result.get("deferred"),
        )
    except Exception as e:
        log.exception("scheduler: valuation_anchors failed: %s", e)


def job_macro_view():
    """Macro Research Desk Phase 0d — the Dawo Macro View (house thesis).

    Assembles the full substrate (0a regime history + base rates, 0b valuation
    anchors, 0c regime-conditional outcomes, plus the live regime + forward
    consensus + geopolitics) and authors ONE Sonnet house macro thesis whose
    signature element is the VARIANT VIEW (where Dawo differs from the Fed/SPF/
    CBO consensus). ONE shared region-level view, refreshed WEEKLY (Monday,
    after the substrate jobs). Falls back to a deterministic substrate view when
    the LLM is off/fails, so there is always a view. `generate_macro_view`
    no-ops the paid call (but still persists the deterministic view) when
    MACRO_VIEW_ENABLED is off.

    NOTE (follow-up, not built here): a regime-flip trigger could re-author the
    view off-cadence when `macro_regime` flips — wire that to the event-driven
    path later rather than a new cron.
    """
    log.info("scheduler: starting macro_view")
    try:
        from ..engines.macro_view import generate_macro_view
        result = generate_macro_view(region="us")
        view = result.get("view") or {}
        log.info(
            "scheduler: macro_view done: ok=%s fallback=%s regime=%s confidence=%s",
            result.get("ok"),
            result.get("fallback", False),
            view.get("regime"),
            view.get("confidence"),
        )
    except Exception as e:
        log.exception("scheduler: macro_view failed: %s", e)


def job_macro_sensitivities():
    """Macro Research Desk Track A2 — per-stock macro sensitivities.

    Computes each active-coverage name's rate / FX / credit betas (numpy
    multivariate OLS of weekly stock returns on weekly DGS10 / DTWEXBGS /
    BAMLH0A0HYM2 changes, ~3y lookback) and upserts one row per (symbol,
    region) into `macro_sensitivities`. These feed A1's scenario-tilt magnitude
    and A3's macro-fit sensitivity clause. Sensitivities move slowly, so WEEKLY
    cadence (Monday, alongside the other macro substrate jobs).
    """
    log.info("scheduler: starting macro_sensitivities")
    try:
        from ..engines.macro_sensitivity import run_macro_sensitivities
        result = run_macro_sensitivities(region="us")
        log.info("scheduler: macro_sensitivities done: %s", result)
    except Exception as e:
        log.exception("scheduler: macro_sensitivities failed: %s", e)


def job_macro_froth():
    """Macro Research Desk — composite froth/bubble score.

    Builds the regime-aware 0–100 froth composite (valuation CAPE+ERP, complacency
    VIX+HY-OAS inverted, breadth narrowness, best-effort leverage) from whichever
    sub-signals are reachable, and upserts one row per (region, asof_date) into
    `macro_froth`. The inputs are slow-moving long-history percentiles, so WEEKLY
    cadence (Monday — after the substrate + house-view + sensitivities jobs). Feeds
    the Dawo Macro View's risk/variant. No-op when MACRO_FROTH_ENABLED is off.
    """
    log.info("scheduler: starting macro_froth")
    try:
        from ..engines.macro_froth import run_macro_froth
        result = run_macro_froth(region="us")
        log.info(
            "scheduler: macro_froth done: score=%s band=%s covered=%s deferred=%s",
            result.get("froth_score"), result.get("band"),
            result.get("covered"), result.get("deferred"),
        )
    except Exception as e:
        log.exception("scheduler: macro_froth failed: %s", e)


def job_macro_tail_risk():
    """Macro Research Desk — regime-conditional tail / crash-risk model.

    Conditions the SEVERITY of the left tail of forward returns on the regime
    (late-cycle/recession come out fatter-tailed than expansion), and — calibrated
    on the full Ken French 1926+ market-return series — persists an
    ``all_history`` worst-case row whose max drawdown captures the 1929–32
    depression crash (≈ −80%+). Persists one row per (region, regime, cape_bucket)
    into ``macro_tail_risk``. The inputs are long-history return distributions that
    barely move week-to-week, so WEEKLY cadence (Monday — after the substrate +
    house-view + sensitivities + froth jobs). Feeds the Dawo Macro View's risk read.
    No-op when MACRO_TAIL_RISK_ENABLED is off.
    """
    log.info("scheduler: starting macro_tail_risk")
    try:
        from ..engines.macro_tail_risk import run_macro_tail_risk
        result = run_macro_tail_risk(region="us")
        log.info(
            "scheduler: macro_tail_risk done: rows=%s all_history_max_dd=%s "
            "cape_bucketed=%s deferred=%s",
            result.get("rows"), result.get("all_history_max_drawdown"),
            result.get("cape_bucketed"), result.get("deferred"),
        )
    except Exception as e:
        log.exception("scheduler: macro_tail_risk failed: %s", e)


def job_macro_country_cycle_state():
    """Dalio-engine Phases 0-1 — multi-country data spine + cycle state.

    Chains the four atomic sealed ingests (BIS credit/DSR/policy/CPI, per-country
    FRED indicator mirrors, US fiscal stack, IMF COFER) and then computes the
    per-country cycle STATE vectors (STDC phase, LTDC gauges, MP1/2/3 ladder,
    fiscal monitor, external/reserve monitor). The state run refuses to compute
    unless the ingest seals are fresh (<=7 days) and manifest-verified, and each
    sub-module is withheld unless its source group's seal verifies — so this job
    must run the ingests and the state computation together. Rows are research
    candidates (`governance_status='research_candidate_unaccepted'`); readers see
    nothing until acceptance. No-ops when MACRO_COUNTRY_INGEST_ENABLED /
    MACRO_CYCLE_STATE_ENABLED are off.
    """
    log.info("scheduler: starting macro_country_cycle_state")
    try:
        from ..engines.macro_sources.bis_client import run_bis_ingest
        from ..engines.macro_sources.country_indicators import run_country_indicator_ingest
        from ..engines.macro_sources.expectations_client import run_weo_ingest
        from ..engines.macro_sources.fiscal_client import run_fiscal_ingest
        from ..engines.macro_sources.imf_client import run_cofer_ingest
        from ..engines.macro_cycle_state import run_cycle_state
        from ..engines.macro_prob_claims import seal_claims, settle_claims

        results = {
            "bis": run_bis_ingest(),
            "country_indicators": run_country_indicator_ingest(),
            "fiscal": run_fiscal_ingest(),
            "imf_cofer": run_cofer_ingest(),
            "expectations": run_weo_ingest(),
        }
        for name, r in results.items():
            log.info("scheduler: macro ingest %s: ok=%s rows=%s", name, r.get("ok"), r.get("rows_written"))
        state = run_cycle_state()
        log.info("scheduler: macro_country_cycle_state done: %s", state)
        log.info("scheduler: macro_prob_claims seal: %s", seal_claims())
        log.info("scheduler: macro_prob_claims settle: %s", settle_claims())
    except Exception as e:
        log.exception("scheduler: macro_country_cycle_state failed: %s", e)


def job_policy_refresh():
    """Phase 4 of news/macro plan — central-bank speech ingestion + Haiku
    scoring.

    Pulls the BIS Central Bankers' Speeches RSS feed (free), dedupes
    against url_hash, then classifies pending rows with Haiku for
    hawkish/dovish scoring. Cost ~$0.005/call × ~5-10 statements/week.
    """
    log.info("scheduler: starting policy_refresh")
    try:
        from ..engines.policy_ingestion import refresh_policy_statements, POLICY_INGEST_ENABLED
        from ..engines.policy_extraction import classify_pending, POLICY_EXTRACT_ENABLED
        if not POLICY_INGEST_ENABLED and not POLICY_EXTRACT_ENABLED:
            log.info("scheduler: policy_refresh disabled, skipping")
            return
        if POLICY_INGEST_ENABLED:
            ingest = refresh_policy_statements()
            log.info(
                "scheduler: policy ingest ok=%s n_fetched=%s n_inserted=%s",
                ingest.get("ok"), ingest.get("n_fetched"), ingest.get("n_inserted"),
            )
        if POLICY_EXTRACT_ENABLED:
            classify = classify_pending()
            log.info(
                "scheduler: policy classify ok=%s n_classified=%s n_failed=%s cost=$%.4f",
                classify.get("ok"), classify.get("n_classified"),
                classify.get("n_failed"), classify.get("total_cost_usd", 0.0),
            )
    except Exception as e:
        log.exception("scheduler: policy_refresh failed: %s", e)


def job_regional_flow_refresh():
    """Phase 2 of news/macro plan — daily regional ETF flow proxy.

    Pulls SPY + 4 regional ETFs (EZU/EWU/EWJ/FXI) from Polygon daily
    aggregates, computes 30d/90d/YTD returns + RS vs SPY + volume z,
    upserts one row per region into `regional_flow_proxy`. Idempotent.
    """
    log.info("scheduler: starting regional_flow_refresh")
    try:
        from ..engines.regional_flow import refresh_regional_flow, REGIONAL_FLOW_ENABLED
        if not REGIONAL_FLOW_ENABLED:
            log.info("scheduler: regional_flow_refresh flag off, skipping")
            return
        result = refresh_regional_flow()
        log.info(
            "scheduler: regional_flow_refresh done: ok=%s n_regions=%s n_failed=%s",
            result.get("ok"),
            result.get("n_regions"),
            result.get("n_failed"),
        )
    except Exception as e:
        log.exception("scheduler: regional_flow_refresh failed: %s", e)


def job_macro_outlook_monthly():
    """Top-down Phase 1 — monthly macro outlook refresh.

    Pulls FRED series (GDP, CPI, PCE, unemployment, fed funds, the
    Treasury curve, STLFSI4), Atlanta Fed GDPNow nowcast, and the
    derived NY-Fed yield-curve recession probability. Persists to
    `macro_outlook` via idempotent upsert on the composite PK.

    No-op when MACRO_OUTLOOK_ENABLED is unset. Logs structured
    output (`rows_written`, per-source counts) so the scheduler-
    stability eval can verify fresh data flowing.
    """
    log.info("scheduler: starting macro_outlook_monthly")
    try:
        from ..engines.macro_outlook import (
            refresh_macro_outlook,
            MACRO_OUTLOOK_ENABLED,
        )
        if not MACRO_OUTLOOK_ENABLED:
            log.info("scheduler: macro_outlook_monthly flag off, skipping")
            return
        result = refresh_macro_outlook(monthly=True)
        log.info(
            "scheduler: macro_outlook_monthly done: rows_written=%d errors=%d per_source=%s",
            int(result.get("rows_written") or 0),
            len(result.get("errors") or []),
            result.get("per_source") or {},
        )
    except Exception as e:
        log.exception("scheduler: macro_outlook_monthly failed: %s", e)


def job_macro_outlook_quarterly_sep():
    """Top-down Phase 1 — quarterly forecast sources refresh.

    Pulls the latest FOMC Summary of Economic Projections, SPF
    medians (curated), and CBO Budget & Economic Outlook (curated).
    Runs on the 20th of Mar/Jun/Sep/Dec — close enough to the FOMC
    SEP release dates that the file is usually live by then.

    No-op when MACRO_OUTLOOK_ENABLED is unset.
    """
    log.info("scheduler: starting macro_outlook_quarterly_sep")
    try:
        from ..engines.macro_outlook import (
            refresh_macro_outlook,
            MACRO_OUTLOOK_ENABLED,
        )
        if not MACRO_OUTLOOK_ENABLED:
            log.info("scheduler: macro_outlook_quarterly_sep flag off, skipping")
            return
        result = refresh_macro_outlook(quarterly_sep=True)
        log.info(
            "scheduler: macro_outlook_quarterly_sep done: rows_written=%d errors=%d per_source=%s",
            int(result.get("rows_written") or 0),
            len(result.get("errors") or []),
            result.get("per_source") or {},
        )
    except Exception as e:
        log.exception("scheduler: macro_outlook_quarterly_sep failed: %s", e)


def job_industry_outlook_quarterly():
    """Top-down Phase 2 — quarterly industry outlook refresh.

    Runs ~5 days after the FOMC SEP cron so by the time we synthesize
    industry views the macro_outlook table holds the latest SEP central
    tendencies for cycle-position context. Calls Haiku 4.5 once per
    GICS industry-group (~25 calls per run, ~$2-3 each with prompt
    caching, ~$50-75/run total well under the $100 quarterly budget).

    No-op when INDUSTRY_OUTLOOK_ENABLED is unset.
    """
    log.info("scheduler: starting industry_outlook_quarterly")
    try:
        from ..engines.industry_outlook import (
            refresh_industry_outlook,
            INDUSTRY_OUTLOOK_ENABLED,
        )
        if not INDUSTRY_OUTLOOK_ENABLED:
            log.info("scheduler: industry_outlook flag off, skipping")
            return
        result = refresh_industry_outlook()
        log.info(
            "scheduler: industry_outlook done: industries=%d/%d cost_usd=%.2f errors=%d",
            int(result.get("industries_succeeded") or 0),
            int(result.get("industries_attempted") or 0),
            float(result.get("total_cost_usd") or 0.0),
            len(result.get("errors") or []),
        )
    except Exception as e:
        log.exception("scheduler: industry_outlook_quarterly failed: %s", e)


def _quarterly_catchup_on_startup() -> None:
    """A2-rev — fire missed quarterly jobs on worker startup.

    Quarterly engines (sector_strategy, theme_cascade) fire on month=3/6/9/12
    day=26/27. If the worker is down during that window, the fire is lost.
    On startup, check each engine's table for a row from the current
    quarter; if none exists AND the flag is on, invoke the engine once
    inline so the table catches up. Idempotent — each engine upserts.

    LLM-cost safety: theme_cascade uses Sonnet 4.6 (~$1+ per run). The
    user's standing rule is that no Opus/Sonnet runs fire without explicit
    dashboard approval. When REANALYSIS_MANUAL_GATE is on (default), the
    Sonnet engine is SKIPPED at startup — the dashboard's existing
    quarterly-job approve action is the manual path. sector_strategy
    (Haiku-only, ~$0.03 total) runs without gating since it doesn't trip
    the gate's cost threshold.

    This is defensive: missing one quarterly fire = 3-month data gap, which
    is exactly what the A0 audit caught (sector_strategy + theme_cascade
    were both empty despite the flags being on).
    """
    # Honor the standing manual-gate rule for Sonnet/Opus auto-fires.
    manual_gate_on = os.getenv("REANALYSIS_MANUAL_GATE", "1").lower() in (
        "1", "true", "yes"
    )
    from sqlalchemy import text
    from ..db import get_engine
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    # Current quarter's start: month 1 / 4 / 7 / 10, day 1.
    q_month = ((now.month - 1) // 3) * 3 + 1
    q_start_iso = now.replace(month=q_month, day=1, hour=0, minute=0,
                              second=0, microsecond=0).isoformat()
    eng = get_engine()

    def _needs_catchup(table: str, ts_col: str) -> bool:
        try:
            with eng.connect() as c:
                row = c.execute(text(
                    f"SELECT MAX({ts_col}) FROM {table}"
                )).fetchone()
            latest = row[0] if row else None
            if latest is None:
                return True
            # Cheap string compare for ISO timestamps; works for both
            # SQLite TEXT and Postgres TIMESTAMPTZ.
            latest_str = latest.isoformat() if hasattr(latest, "isoformat") else str(latest)
            return latest_str < q_start_iso
        except Exception as _e:
            log.debug("quarterly catchup: %s check failed: %s", table, _e)
            return False

    # Sector strategy
    if os.getenv("SECTOR_STRATEGY_ENABLED", "0").lower() in ("1", "true", "yes"):
        if _needs_catchup("sector_strategy", "run_ts"):
            log.info("scheduler: quarterly catchup firing sector_strategy")
            try:
                from ..engines.sector_strategy import refresh_sector_strategy
                r = refresh_sector_strategy()
                log.info("scheduler: sector_strategy catchup done: %s", r)
            except Exception as e:
                log.warning("scheduler: sector_strategy catchup failed: %s", e)

    # Theme cascade (depends on sector_strategy, run after). Sonnet-cost
    # safety: skip when the standing manual gate is on; the dashboard
    # operator can fire it explicitly. Without the gate we'd silently
    # spend ~$1+ on every worker restart that lands inside a fresh
    # quarter — exactly the kind of surprise-cost the gate exists to
    # prevent.
    if os.getenv("THEME_CASCADE_ENABLED", "0").lower() in ("1", "true", "yes"):
        if _needs_catchup("theme_cascade", "run_ts"):
            if manual_gate_on:
                log.info(
                    "scheduler: theme_cascade catchup SKIPPED — manual gate on "
                    "(operator must approve quarterly Sonnet refresh via dashboard)"
                )
            else:
                log.info("scheduler: quarterly catchup firing theme_cascade")
                try:
                    from ..engines.theme_cascade import refresh_theme_cascade
                    r = refresh_theme_cascade()
                    log.info("scheduler: theme_cascade catchup done: %s", r)
                except Exception as e:
                    log.warning("scheduler: theme_cascade catchup failed: %s", e)


def job_sector_strategy_quarterly():
    """Top-down Phase 4 — quarterly sector strategy refresh.

    Runs 24h after job_industry_outlook_quarterly (day=26 of Mar/Jun/Sep/Dec)
    so the latest industry_outlook rows are available for the rollup. ~11
    Haiku 4.5 calls/run with prompt caching, ~$10-20/run total well under
    the $30 quarterly budget.

    No-op when SECTOR_STRATEGY_ENABLED is unset.
    """
    log.info("scheduler: starting sector_strategy_quarterly")
    try:
        from ..engines.sector_strategy import (
            refresh_sector_strategy,
            SECTOR_STRATEGY_ENABLED,
        )
        if not SECTOR_STRATEGY_ENABLED:
            log.info("scheduler: sector_strategy flag off, skipping")
            return
        result = refresh_sector_strategy()
        log.info(
            "scheduler: sector_strategy done: sectors=%d/%d cost_usd=%.2f errors=%d",
            int(result.get("sectors_succeeded") or 0),
            int(result.get("sectors_attempted") or 0),
            float(result.get("total_cost_usd") or 0.0),
            len(result.get("errors") or []),
        )
    except Exception as e:
        log.exception("scheduler: sector_strategy_quarterly failed: %s", e)


def job_theme_cascade_quarterly():
    """Top-down Phase 5 — quarterly theme cascade refresh.

    Runs 24h after job_sector_strategy_quarterly (day=27 of Mar/Jun/Sep/Dec)
    so the latest sector_strategy + industry_outlook rows seed the
    identification call. Two Sonnet 4.6 stages: identify_active_themes
    (one call, ~15 themes) + trace_cascade per theme (~15 calls, ~$2-4
    each with prompt caching). Hard cap at $60 quarterly budget.

    No-op when THEME_CASCADE_ENABLED is unset.
    """
    log.info("scheduler: starting theme_cascade_quarterly")
    try:
        from ..engines.theme_cascade import (
            refresh_theme_cascade,
            THEME_CASCADE_ENABLED,
        )
        if not THEME_CASCADE_ENABLED:
            log.info("scheduler: theme_cascade flag off, skipping")
            return
        result = refresh_theme_cascade()
        log.info(
            "scheduler: theme_cascade done: themes=%d/%d edges=%d cost_usd=%.2f errors=%d",
            int(result.get("themes_succeeded") or 0),
            int(result.get("themes_attempted") or 0),
            int(result.get("edges_written") or 0),
            float(result.get("total_cost_usd") or 0.0),
            len(result.get("errors") or []),
        )
    except Exception as e:
        log.exception("scheduler: theme_cascade_quarterly failed: %s", e)


def job_news_ingest_market_hours():
    """News pipeline Phase A — 15-min market-hours raw news pull.

    Polls Yahoo per-symbol RSS, GDELT, PR/Business/GlobeNewswire, and
    Polygon news. Writes deduped rows (by url_hash) to
    `news_articles_raw` with `classification_status='pending'` so
    Phase B's Haiku classifier can pick them up.

    No-op when NEWS_INGESTION_ENABLED is unset.
    """
    log.info("scheduler: starting news_ingest_market_hours")
    try:
        from ..engines.news_ingestion import run_news_ingestion
        from ..core.config import settings as _settings
        if not _settings.NEWS_INGESTION_ENABLED:
            log.info("scheduler: news_ingest_market_hours flag off, skipping")
            return
        result = run_news_ingestion(market_hours=True)
        totals = result.get("totals") or {}
        log.info(
            "scheduler: news_ingest_market_hours done: fetched=%d written=%d duplicates=%d errors=%d",
            int(totals.get("fetched") or 0),
            int(totals.get("written") or 0),
            int(totals.get("duplicates") or 0),
            int(totals.get("errors") or 0),
        )
    except Exception as e:
        log.exception("scheduler: news_ingest_market_hours failed: %s", e)


def job_news_ingest_offhours():
    """News pipeline Phase A — hourly off-hours raw news pull.

    Same pipeline as the 15-min job, but with a 60-min lookback window
    appropriate for the slower off-hours cadence.

    No-op when NEWS_INGESTION_ENABLED is unset.
    """
    log.info("scheduler: starting news_ingest_offhours")
    try:
        from ..engines.news_ingestion import run_news_ingestion
        from ..core.config import settings as _settings
        if not _settings.NEWS_INGESTION_ENABLED:
            log.info("scheduler: news_ingest_offhours flag off, skipping")
            return
        result = run_news_ingestion(market_hours=False)
        totals = result.get("totals") or {}
        log.info(
            "scheduler: news_ingest_offhours done: fetched=%d written=%d duplicates=%d errors=%d",
            int(totals.get("fetched") or 0),
            int(totals.get("written") or 0),
            int(totals.get("duplicates") or 0),
            int(totals.get("errors") or 0),
        )
    except Exception as e:
        log.exception("scheduler: news_ingest_offhours failed: %s", e)


def job_news_classify():
    """News pipeline Phase B — Haiku classification of pending raw rows.

    Runs every 15 min at minutes 5/20/35/50, ~5 minutes after each
    Phase A ingestion tick. Reads `pending` rows from
    `news_articles_raw`, classifies via Haiku, persists material events
    to `news_events`, and fans out to `news_event_symbol_link`.

    No-op when NEWS_CLASSIFIER_ENABLED is unset.
    """
    log.info("scheduler: starting news_classify")
    try:
        from ..engines.news_classifier import run_news_classification
        from ..core.config import settings as _settings
        if not _settings.NEWS_CLASSIFIER_ENABLED:
            log.info("scheduler: news_classify flag off, skipping")
            return
        result = run_news_classification()
        log.info(
            "scheduler: news_classify done: processed=%d material=%d skipped=%d failed=%d cost_usd=%.4f",
            int(result.get("processed") or 0),
            int(result.get("material") or 0),
            int(result.get("skipped_count") or 0),
            int(result.get("failed") or 0),
            float(result.get("total_cost_usd") or 0.0),
        )
    except Exception as e:
        log.exception("scheduler: news_classify failed: %s", e)


def job_calibration_feedback():
    """Level 4 — quarterly feedback loop.

    Regresses ~1-year-old calibrator predictions against realized growth
    and upserts per-sector bias corrections into
    `assumption_bias_corrections`. The calibrator picks those up on its
    next run and subtracts the sector bias from its raw growth_base
    before clipping. Gated by CALIBRATION_FEEDBACK_ENABLED at the engine
    level — safe to run unconditionally from here.
    """
    log.info("scheduler: starting calibration_feedback")
    try:
        from ..engines.assumption_calibration_feedback import run_calibration_feedback
        result = run_calibration_feedback(lookback_quarters=4)
        log.info("scheduler: calibration_feedback done: %s", result)
    except Exception as e:
        log.exception("scheduler: calibration_feedback failed: %s", e)


def job_consensus_refresh():
    """Phase 1A: Refresh sell-side consensus estimates daily.

    Demand-driven: user holdings first, then active coverage, then top screened.
    Never wastes API calls on symbols nobody cares about.
    """
    log.info("scheduler: starting consensus_refresh (demand-driven)")
    try:
        from ..engines.consensus_engine import run_consensus_refresh
        from ..engines.symbol_priority import get_hot_symbols, get_warm_symbols
        # Hot symbols = user holdings + active coverage (highest priority)
        symbols = get_hot_symbols(region="us")
        # Add warm symbols (watching tier + recent analyst_rankings)
        warm = get_warm_symbols(region="us")
        # 2026-05-20 — Also include any symbol that landed in
        # `analyst_research` (Lead Analyst v1) within the opportunities
        # engine's lookback window. The Opportunities feed reads from
        # this table, so its symbols must have Street consensus to
        # render their Street row. Window matches
        # `LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS` (default 30) so we
        # cover the same universe the engine surfaces, not a narrower
        # 7-day slice.
        from ..core.config import settings as _settings
        _opp_lookback = getattr(_settings, "LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS", 30)
        opp_universe: list[str] = []
        try:
            from ..db import get_engine as _get_engine
            from sqlalchemy import text as _text
            from ..engines.expectations import read_pref
            with _get_engine().connect() as _conn:
                # Path 1: analyst_research deep-pool symbols (Lead Analyst v1).
                opp_rows = _conn.execute(_text(f"""
                    SELECT DISTINCT symbol FROM analyst_research
                    WHERE {read_pref.mv_filter()}
                      AND run_ts >= now() - interval '{int(_opp_lookback)} days'
                      AND symbol IS NOT NULL
                """)).fetchall()
                opp_universe.extend(str(r[0]) for r in opp_rows if r[0])
                # 2026-05-20 — Path 2: universe_scores POSITIVE-view
                # symbols. The opportunities engine pulls from both
                # analyst_research (deep pool) AND universe_scores
                # (wide pool). Without this, every wide-pool name
                # (large/mid caps with positive screener score but
                # no recent LA run) surfaced as an opportunity with
                # no Street consensus.
                try:
                    wide_rows = _conn.execute(_text("""
                        SELECT DISTINCT symbol FROM universe_scores
                        WHERE view = 'POSITIVE' AND region = 'us'
                          AND run_ts = (SELECT MAX(run_ts) FROM universe_scores WHERE region = 'us')
                          AND symbol IS NOT NULL
                    """)).fetchall()
                    opp_universe.extend(str(r[0]) for r in wide_rows if r[0])
                except Exception as _wide_e:
                    log.warning("scheduler: universe_scores wide-pool fetch failed: %s", _wide_e)
        except Exception as _opp_e:
            log.warning("scheduler: consensus_refresh opp-universe fetch failed: %s", _opp_e)
        # 2026-05-20 — raised cap 500 → 1000. Deep + wide pools combined
        # routinely exceed the prior 500 cap.
        symbols = list(dict.fromkeys(symbols + warm + opp_universe))[:1000]
        if not symbols:
            # Fallback: top screener symbols if no user data yet
            try:
                from ..db import get_engine as _get_engine
                from sqlalchemy import text as _text
                with _get_engine().connect() as _conn:
                    rows = _conn.execute(_text(
                        "SELECT DISTINCT symbol FROM portfolio_positions WHERE symbol IS NOT NULL LIMIT 50"
                    )).fetchall()
                    symbols = [str(r[0]) for r in rows if r[0]]
            except Exception as _e:
                log.warning("scheduler: consensus_refresh symbol fetch failed: %s", _e)
        log.info("scheduler: consensus_refresh for %d symbols (demand-driven)", len(symbols))
        result = run_consensus_refresh(symbols=symbols, region="us")
        log.info("scheduler: consensus_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: consensus_refresh failed: %s", e)


def job_forensic_signals():
    log.info("scheduler: starting forensic_signals")
    try:
        from app.engines.forensic_signals import run_forensic_signals
        from sqlalchemy import text
        from app.db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT symbol FROM screen_results ORDER BY rank LIMIT 500"
            )).fetchall()
        symbols = [str(r[0]) for r in rows if r[0]]
        result = run_forensic_signals(symbols=symbols, region="us")
        log.info("scheduler: forensic_signals done: %s", result)
    except Exception as e:
        log.exception("scheduler: forensic_signals failed: %s", e)


def job_comps_engine():
    """Phase 2B: Compute peer comps and regression-implied values weekly."""
    log.info("scheduler: starting comps_engine")
    try:
        from app.engines.comps_engine import run_comps_engine
        from app.engines.coverage_manager import get_all_active_coverage_symbols
        symbols = get_all_active_coverage_symbols(region="us")
        if not symbols:
            from sqlalchemy import text
            from app.db import get_engine
            with get_engine().connect() as conn:
                rows = conn.execute(text("SELECT symbol FROM screen_results ORDER BY rank LIMIT 200")).fetchall()
            symbols = [r[0] for r in rows]
        result = run_comps_engine(symbols=symbols, region="us")
        log.info("scheduler: comps_engine done: %s", result)
    except Exception as e:
        log.exception("scheduler: comps_engine failed: %s", e)


def job_lead_analyst_calibration():
    """Lead Analyst: Weekly calibration — fill actual prices, compute methodology accuracy."""
    log.info("scheduler: starting lead_analyst_calibration")
    try:
        from app.engines.analyst_calibration import run_calibration_update
        result = run_calibration_update(region="us")
        log.info("scheduler: lead_analyst_calibration done: %s", result)
    except Exception as e:
        log.exception("scheduler: lead_analyst_calibration failed: %s", e)


def job_insider_refresh():
    """Phase 1C: Refresh SEC Form 4 insider transaction signals weekly."""
    log.info("scheduler: starting insider_refresh")
    try:
        from app.engines.insider_engine import run_insider_refresh
        from sqlalchemy import text
        from app.db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT DISTINCT symbol FROM screen_results ORDER BY rank LIMIT 300"
            )).fetchall()
        symbols = [str(r[0]) for r in rows if r[0]]
        result = run_insider_refresh(symbols=symbols, region="us")
        log.info("scheduler: insider_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: insider_refresh failed: %s", e)


def job_institutional_refresh():
    """Refresh 13F institutional ownership (SEC EDGAR 13F-HR parser) weekly for
    active coverage. Short interest is handled by job_phase1_sources (FINRA)."""
    log.info("scheduler: starting institutional_refresh")
    try:
        from app.engines.institutional_engine import run_institutional_refresh
        from app.engines.coverage_manager import get_all_active_coverage_symbols
        symbols = get_all_active_coverage_symbols(region="us")
        result = run_institutional_refresh(symbols=symbols, region="us")
        log.info("scheduler: institutional_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: institutional_refresh failed: %s", e)


def job_forward_model():
    log.info("scheduler: starting forward_model")
    try:
        from ..engines.forward_model import run_forward_model
        from ..engines.coverage_manager import get_all_active_coverage_symbols
        symbols = get_all_active_coverage_symbols(region="us")
        result = run_forward_model(symbols=symbols, region="us")
        log.info("scheduler: forward_model done: %s", result)
    except Exception as e:
        log.exception("scheduler: forward_model failed: %s", e)


def job_earnings_calendar_refresh():
    log.info("scheduler: starting earnings_calendar_refresh")
    try:
        from ..engines.earnings_engine import refresh_earnings_calendar
        from ..engines.coverage_manager import get_all_active_coverage_symbols
        from sqlalchemy import text as _text
        from ..db import get_engine as _get_engine
        symbols = get_all_active_coverage_symbols(region="us")
        if not symbols:
            # Fall back to top screener symbols for deployments with no active coverage
            try:
                with _get_engine().connect() as _conn:
                    rows = _conn.execute(_text(
                        "SELECT symbol FROM screen_results ORDER BY score_total DESC NULLS LAST LIMIT 300"
                    )).fetchall()
                    symbols = [str(r[0]) for r in rows if r[0]]
                log.info("scheduler: earnings_calendar_refresh using %d screener symbols (no coverage)", len(symbols))
            except Exception as _e:
                log.warning("scheduler: earnings_calendar_refresh screener fallback failed: %s", _e)
        result = refresh_earnings_calendar(symbols=symbols, region="us")
        log.info("scheduler: earnings_calendar_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: earnings_calendar_refresh failed: %s", e)


def job_earnings_preview_generation():
    log.info("scheduler: starting earnings_preview")
    try:
        from ..engines.earnings_engine import generate_preview, get_upcoming_for_coverage
        from ..db import get_engine as _get_engine
        eng = _get_engine()
        with eng.connect() as conn:
            upcoming = get_upcoming_for_coverage(
                user_id="__system__", region="us",
                days=int(os.getenv("EARNINGS_PREVIEW_DAYS_AHEAD", "3")),
            )
            for item in upcoming:
                generate_preview(item["symbol"], "__system__", item["report_date"], conn)
            conn.commit()
        log.info("scheduler: earnings_preview done: %d previews", len(upcoming))
    except Exception as e:
        log.exception("scheduler: earnings_preview failed: %s", e)


def job_event_monitor():
    if not os.getenv("EVENT_MONITOR_ENABLED", "0").lower() in ("1", "true", "yes"):
        return
    log.info("scheduler: starting event_monitor")
    try:
        from app.workers.event_monitor import run_event_monitor_cycle
        result = run_event_monitor_cycle()
        log.info("scheduler: event_monitor done: %s", result)
    except Exception as e:
        log.exception("scheduler: event_monitor failed: %s", e)


def job_short_book():
    log.info("scheduler: starting short_book")
    try:
        from ..engines.short_book import generate_short_ideas
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            result = generate_short_ideas(user_id="system", account_id="system_us", region="us", conn=conn)
            conn.commit()
        log.info("scheduler: short_book done: %s", result)
    except Exception as e:
        log.exception("scheduler: short_book failed: %s", e)


def job_catalyst_extraction():
    """Phase 5A: Extract catalysts from SEC filings for active_coverage symbols — weekly Sunday 07:30 UTC."""
    log.info("scheduler: starting catalyst_extraction")
    try:
        from ..engines.catalyst_engine import run_catalyst_extraction
        from ..engines.coverage_manager import get_all_active_coverage_symbols
        symbols = get_all_active_coverage_symbols(region="us")
        result = run_catalyst_extraction(symbols=symbols, region="us")
        log.info("scheduler: catalyst_extraction done: %s", result)
    except Exception as e:
        log.exception("scheduler: catalyst_extraction failed: %s", e)


def job_attribution():
    """Phase 6C: Performance attribution — weekly Sunday 08:00 UTC (after factor exposure at 06:00)."""
    log.info("scheduler: starting attribution")
    try:
        from ..engines.attribution import run_attribution
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                __import__("sqlalchemy").text(
                    "SELECT DISTINCT account_id FROM portfolio_positions"
                )
            ).fetchall()
            account_ids = [str(r[0]) for r in rows if r[0]]
        if not account_ids:
            log.info("scheduler: attribution — no accounts found, skipping")
            return
        for account_id in account_ids:
            result = run_attribution(account_id=account_id)
            log.info("scheduler: attribution %s done: %s", account_id, result)
        log.info("scheduler: attribution done")
    except Exception as e:
        log.exception("scheduler: attribution failed: %s", e)


def job_user_rankings_refresh():
    """User screener rankings — daily 02:00 UTC (after screener at 01:00)."""
    log.info("scheduler: user_rankings refresh starting")
    try:
        from ..engines.user_rankings import refresh_all_users_rankings
        result = refresh_all_users_rankings(region="us")
        log.info("scheduler: user_rankings refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: user_rankings refresh failed: %s", e)


def job_advisor_insights():
    """Sprint 2 — B13: Daily proactive advisor insights for all active users (06:30 UTC)."""
    log.info("scheduler: starting advisor_insights")
    try:
        from ..engines.advisor_insights import generate_proactive_insights
        from ..db import get_engine
        from sqlalchemy import text
        with get_engine().connect() as conn:
            # `removed_at` doesn't exist on portfolio_positions in
            # production; rows are deleted, not soft-deleted. Filtering
            # for active users by qty>0 mirrors what other scheduler
            # jobs use (see ~line 1342).
            # 2026-07-30 — exclude demo sessions. There are ~575 of them against
            # ~5 real accounts, so an unfiltered LIMIT 500 spends the entire
            # budget on ephemeral UUIDs and can miss real users outright.
            from ..core.demo_users import not_demo_subquery
            rows = conn.execute(text(
                "SELECT DISTINCT user_id FROM portfolio_positions "
                "WHERE qty > 0 AND user_id IS NOT NULL "
                f"AND {not_demo_subquery('user_id')} "
                "LIMIT 500"
            )).fetchall()
        user_ids = [str(r[0]) for r in rows if r[0]]
        counts = []
        for uid in user_ids:
            result = generate_proactive_insights(uid)
            counts.append(result.get("count", 0))
        log.info("scheduler: advisor_insights done for %d users, total insights: %d", len(user_ids), sum(counts))
    except Exception as e:
        log.exception("scheduler: advisor_insights failed: %s", e)


def job_send_daily_digest():
    """2026-05-18 — daily email digest at 12:00 UTC (≈7am ET / 8am London).

    Sends the top-3 unviewed insights per opt-in active user via Resend.
    Suppression: users whose top picks are all already viewed get no
    email. Gated behind DIGEST_EMAIL_ENABLED env flag (default off).
    """
    log.info("scheduler: starting send_daily_digest")
    try:
        from ..engines.digest_email import run_daily_digest_batch
        result = run_daily_digest_batch(cadence="weekly")
        log.info("scheduler: send_daily_digest done: %s", result)
    except Exception as e:
        log.exception("scheduler: send_daily_digest failed: %s", e)


def job_send_brief_email_daily():
    """Daily email summary for users who chose the 'daily' cadence in
    Settings → Notifications (default is 'weekly', so this reaches only
    self-selected users). Same render as the weekly digest; daily dedup key.
    Gated behind DIGEST_EMAIL_ENABLED (default off)."""
    log.info("scheduler: starting send_brief_email_daily")
    try:
        from ..engines.digest_email import run_daily_digest_batch
        result = run_daily_digest_batch(cadence="daily")
        log.info("scheduler: send_brief_email_daily done: %s", result)
    except Exception as e:
        log.exception("scheduler: send_brief_email_daily failed: %s", e)


def job_decision_review_reminders():
    """Bring due authored decisions back into the in-app notification stream."""
    log.info("scheduler: starting decision_review_reminders")
    try:
        from ..engines.transition.reminders import enqueue_due_decision_notifications
        result = enqueue_due_decision_notifications()
        log.info("scheduler: decision_review_reminders done: %s", result)
    except Exception as e:
        log.exception("scheduler: decision_review_reminders failed: %s", e)


def job_morning_brief_prebuild():
    """Pre-generate morning briefs for active users (06:45 UTC, after insights at 06:30).

    Warms the per-user cache so the GET /brief/morning endpoint returns
    instantly instead of assembling on demand.
    """
    log.info("scheduler: starting morning_brief_prebuild")
    try:
        from ..engines.morning_brief import generate_morning_brief, MORNING_BRIEF_ENABLED
        if not MORNING_BRIEF_ENABLED:
            log.info("scheduler: morning_brief_prebuild skipped (disabled)")
            return
        from ..db import get_engine
        from sqlalchemy import text
        with get_engine().connect() as conn:
            # 2026-07-30 — exclude demo sessions. There are ~575 of them against
            # ~5 real accounts, so an unfiltered LIMIT 500 spends the entire
            # budget on ephemeral UUIDs and can miss real users outright.
            from ..core.demo_users import not_demo_subquery
            rows = conn.execute(text(
                "SELECT DISTINCT user_id FROM portfolio_positions "
                "WHERE qty > 0 AND user_id IS NOT NULL "
                f"AND {not_demo_subquery('user_id')} "
                "LIMIT 500"
            )).fetchall()
        user_ids = [str(r[0]) for r in rows if r[0]]
        for uid in user_ids:
            generate_morning_brief(uid)
        log.info("scheduler: morning_brief_prebuild done for %d users", len(user_ids))
    except Exception as e:
        log.exception("scheduler: morning_brief_prebuild failed: %s", e)


def job_advisor_insights_intraday():
    """2026-05-18 — intraday refresh during US market hours (every 3h).

    Re-runs `generate_proactive_insights` for all users with active
    positions so freshly classified material events, big price moves,
    new ratings/estimate revisions, and earnings actuals surface mid-day
    rather than waiting for the next 06:30 batch. Dedupe inside the
    engine + the `(user_id, insight_date, type, symbol)` semantics of
    persistence keep existing rows intact — newly qualifying tuples
    are appended.
    """
    log.info("scheduler: starting advisor_insights_intraday")
    try:
        from ..engines.advisor_insights import generate_proactive_insights
        from ..db import get_engine
        from sqlalchemy import text
        with get_engine().connect() as conn:
            # 2026-07-30 — exclude demo sessions. There are ~575 of them against
            # ~5 real accounts, so an unfiltered LIMIT 500 spends the entire
            # budget on ephemeral UUIDs and can miss real users outright.
            from ..core.demo_users import not_demo_subquery
            rows = conn.execute(text(
                "SELECT DISTINCT user_id FROM portfolio_positions "
                "WHERE qty > 0 AND user_id IS NOT NULL "
                f"AND {not_demo_subquery('user_id')} "
                "LIMIT 500"
            )).fetchall()
        user_ids = [str(r[0]) for r in rows if r[0]]
        counts = []
        for uid in user_ids:
            result = generate_proactive_insights(uid)
            counts.append(result.get("count", 0))
        log.info("scheduler: advisor_insights_intraday done for %d users, total insights: %d", len(user_ids), sum(counts))
    except Exception as e:
        log.exception("scheduler: advisor_insights_intraday failed: %s", e)


def job_broker_auto_sync():
    """Sprint 2 — B3: Auto-sync broker connections every 4 hours during market hours."""
    log.info("scheduler: starting broker_auto_sync")
    try:
        from ..db import get_engine
        from sqlalchemy import text
        from ..engines.action_loop import reconcile_broker_sync

        eng = get_engine()
        is_pg = eng.dialect.name != "sqlite"
        cutoff_clause = (
            "(last_sync_at IS NULL OR last_sync_at < NOW() - INTERVAL '4 hours')"
            if is_pg
            else "(last_sync_at IS NULL OR last_sync_at < datetime('now', '-4 hours'))"
        )
        with eng.connect() as conn:
            # Column is `broker`, not `provider` — production schema uses
            # the broker name directly (plaid / schwab / snaptrade).
            # Aliased to `provider` so the downstream loop's reads are
            # unchanged.
            rows = conn.execute(text(f"""
                SELECT DISTINCT user_id, connection_id, broker AS provider
                FROM broker_connections
                WHERE status = 'active'
                  AND {cutoff_clause}
                LIMIT 100
            """)).fetchall()

        synced = 0
        for r in rows:
            uid = str(r[0])
            conn_id = str(r[1])
            provider = str(r[2] or "")
            try:
                # Snapshot current positions before sync
                with eng.connect() as conn:
                    old_pos = [
                        dict(p) for p in conn.execute(text(
                            "SELECT symbol, qty FROM portfolio_positions "
                            "WHERE user_id = :uid AND qty > 0"
                        ), {"uid": uid}).mappings().all()
                    ]

                # Run sync based on provider
                if provider == "plaid":
                    from ..engines.broker_plaid import sync_plaid_connection
                    sync_plaid_connection(uid, conn_id)
                elif provider == "schwab":
                    from ..engines.broker_schwab import sync_schwab_connection
                    sync_schwab_connection(uid, conn_id)
                elif provider == "snaptrade":
                    from ..integrations.snaptrade.sync import sync_snaptrade_connection
                    sync_snaptrade_connection(conn_id, uid, engine=eng)
                else:
                    log.debug("broker_auto_sync: unknown provider %s for user %s", provider, uid)
                    continue

                # Snapshot new positions after sync
                with eng.connect() as conn:
                    new_pos = [
                        dict(p) for p in conn.execute(text(
                            "SELECT symbol, qty FROM portfolio_positions "
                            "WHERE user_id = :uid AND qty > 0"
                        ), {"uid": uid}).mappings().all()
                    ]

                # Reconcile pending actions
                reconcile_broker_sync(uid, old_pos, new_pos)
                synced += 1
            except Exception as e:
                log.warning("broker_auto_sync: sync failed for user %s conn %s: %s", uid, conn_id, e)

        log.info("scheduler: broker_auto_sync done, synced %d connections", synced)

        # --- Resolve stale pending SnapTrade connections ---
        # Async brokerages (e.g. IBKR) may complete authorization after the
        # frontend redirect, leaving orphaned pending rows.  Poll SnapTrade
        # for accounts and promote any that are now ready.
        _resolve_pending_snaptrade_connections(eng)

    except Exception as e:
        log.exception("scheduler: broker_auto_sync failed: %s", e)


def _resolve_pending_snaptrade_connections(eng) -> None:
    """Check if any pending SnapTrade connections now have accounts and activate them."""
    from sqlalchemy import text
    from ..integrations.broker_crypto import decrypt_token

    try:
        with eng.connect() as conn:
            # Find users with pending SnapTrade connections (>5 min old to
            # avoid racing with the normal callback flow)
            is_pg = eng.dialect.name != "sqlite"
            age_clause = (
                "created_at < NOW() - INTERVAL '5 minutes'"
                if is_pg
                else "created_at < datetime('now', '-5 minutes')"
            )
            pending_users = conn.execute(text(f"""
                SELECT DISTINCT bc.user_id, ss.snaptrade_user_id, ss.user_secret_enc
                FROM broker_connections bc
                JOIN snaptrade_user_secrets ss ON ss.user_id = bc.user_id
                WHERE bc.broker = 'snaptrade'
                  AND bc.status = 'pending'
                  AND bc.{age_clause}
            """)).fetchall()

        resolved = 0
        for row in pending_users:
            uid, snap_uid, secret_enc = str(row[0]), str(row[1]), row[2]
            try:
                user_secret = decrypt_token(secret_enc)

                from ..integrations.snaptrade.client import list_accounts
                accounts = list_accounts(snap_uid, user_secret)
                if not accounts:
                    continue

                # Get target_account from the most recent pending row
                with eng.connect() as conn:
                    pending = conn.execute(text(
                        "SELECT account_id FROM broker_connections "
                        "WHERE user_id = :uid AND broker = 'snaptrade' AND status = 'pending' "
                        "ORDER BY created_at DESC LIMIT 1"
                    ), {"uid": uid}).first()
                target_account = (pending[0] if pending else None) or settings.DEFAULT_ACCOUNT_ID

                # Get authorization id
                auth_id = None
                try:
                    from ..integrations.snaptrade.client import _client
                    client = _client()
                    auths = client.connections.list_brokerage_authorizations(
                        user_id=snap_uid, user_secret=user_secret,
                    )
                    if auths.body:
                        a = auths.body[0] if isinstance(auths.body[0], dict) else auths.body[0].to_dict()
                        auth_id = a.get("id") or a.get("ID") or ""
                except Exception:
                    auth_id = ""

                from datetime import datetime, timezone
                now = datetime.now(timezone.utc)

                with eng.begin() as conn:
                    # Delete pending rows
                    conn.execute(text(
                        "DELETE FROM broker_connections "
                        "WHERE user_id = :uid AND broker = 'snaptrade' AND status = 'pending'"
                    ), {"uid": uid})

                    # Upsert active connection for each account
                    for acct in accounts:
                        snap_acct_id = acct.get("id", "")
                        acct_name = acct.get("name", "")
                        inst = acct.get("institution_name", "SnapTrade")
                        display = f"{inst} – {acct_name}" if acct_name else inst
                        cid = f"snaptrade_{snap_acct_id}"

                        conn.execute(text(
                            "INSERT INTO broker_connections "
                            "  (connection_id, user_id, broker, display_name, account_id, "
                            "   broker_account_ref, snaptrade_account_id, snaptrade_authorization_id, "
                            "   status, created_at, updated_at) "
                            "VALUES "
                            "  (:cid, :uid, 'snaptrade', :display, :acct, "
                            "   :snap_acct_id, :snap_acct_id, :auth_id, "
                            "   'active', :now, :now) "
                            "ON CONFLICT (connection_id) DO UPDATE SET "
                            "  display_name = EXCLUDED.display_name, "
                            "  snaptrade_authorization_id = EXCLUDED.snaptrade_authorization_id, "
                            "  status = 'active', updated_at = EXCLUDED.updated_at"
                        ), {
                            "cid": cid, "uid": uid, "display": display,
                            "acct": target_account, "snap_acct_id": snap_acct_id,
                            "auth_id": auth_id or "", "now": now,
                        })

                # Trigger sync for each account
                from ..integrations.snaptrade.sync import sync_snaptrade_connection
                for acct in accounts:
                    cid = f"snaptrade_{acct.get('id', '')}"
                    try:
                        sync_snaptrade_connection(cid, uid, engine=eng)
                    except Exception as e:
                        log.warning("snaptrade pending resolve: sync failed for %s: %s", cid, e)

                resolved += 1
                log.info("snaptrade pending resolve: activated %d accounts for user %s", len(accounts), uid)

            except Exception as e:
                log.warning("snaptrade pending resolve: failed for user %s: %s", uid, e)

        if resolved:
            log.info("scheduler: resolved %d pending SnapTrade connections", resolved)

        # Clean up stale pending rows older than 72 hours — user started the
        # flow but never completed it (closed the SnapTrade portal, etc.)
        with eng.begin() as conn:
            stale_clause = (
                "created_at < NOW() - INTERVAL '72 hours'"
                if is_pg
                else "created_at < datetime('now', '-72 hours')"
            )
            cleaned = conn.execute(text(
                f"DELETE FROM broker_connections "
                f"WHERE broker = 'snaptrade' AND status = 'pending' AND {stale_clause}"
            )).rowcount
            if cleaned:
                log.info("scheduler: cleaned up %d stale pending SnapTrade rows (>72h)", cleaned)

    except Exception as e:
        log.warning("scheduler: _resolve_pending_snaptrade_connections failed: %s", e)


def job_refresh_mkt_values():
    """Refresh mkt_price and mkt_value for all portfolio positions using latest market prices."""
    log.info("scheduler: starting mkt_value refresh")
    try:
        from ..db import get_engine
        from sqlalchemy import text
        from ..integrations.csv_import import enrich_mkt_values

        eng = get_engine()
        with eng.connect() as conn:
            pairs = conn.execute(text(
                "SELECT DISTINCT account_id, user_id FROM portfolio_positions "
                "WHERE COALESCE(qty, 0) > 0"
            )).fetchall()

        total_enriched = 0
        for acct, uid in pairs:
            try:
                result = enrich_mkt_values(
                    account_id=str(acct or settings.DEFAULT_ACCOUNT_ID),
                    user_id=str(uid) if uid else None,
                )
                total_enriched += result.get("enriched", 0)
            except Exception as e:
                log.warning("mkt_value refresh failed for %s/%s: %s", acct, uid, e)

        log.info("scheduler: mkt_value refresh done, enriched %d positions", total_enriched)
    except Exception as e:
        log.exception("scheduler: mkt_value refresh failed: %s", e)


def job_orchestrated_refresh():
    """Demand-driven data refresh — processes user holdings first, then watchlist, then cold.

    Phase 7.17a: submitted via the durable queue so each 15-min cycle gets
    an `engine_run_state` row. Dashboard's Market Data pipeline tile reads
    from there. max_attempts=1 because a failed cycle should just wait for
    the next cron firing (15 min away) rather than retry-amplify.
    """
    log.info("scheduler: starting orchestrated_refresh")
    try:
        from ..engines.pipeline_orchestrator import run_orchestrated_refresh
        state = queue.submit(
            job_name="orchestrated_refresh.scheduled",
            fn=lambda: run_orchestrated_refresh(region="us"),
            max_attempts=1,
        )
        log.info("scheduler: orchestrated_refresh queued run_id=%s", state.run_id)
    except Exception as e:
        log.exception("scheduler: orchestrated_refresh failed: %s", e)


def job_expire_stale_actions():
    """Sprint 2 — B4: Expire pending actions older than 30 days."""
    log.info("scheduler: starting expire_stale_actions")
    try:
        from ..engines.action_loop import expire_stale_actions
        result = expire_stale_actions(days=30)
        log.info("scheduler: expire_stale_actions done: %s", result)
    except Exception as e:
        log.exception("scheduler: expire_stale_actions failed: %s", e)


FILING_SENTIMENT_ENABLED = os.getenv("FILING_SENTIMENT_ENABLED", "1").lower() in ("1", "true", "yes")
FILING_SENTIMENT_TOP_N = int(os.getenv("FILING_SENTIMENT_TOP_N", "150"))
PRICE_HISTORY_ENABLED = os.getenv("PRICE_HISTORY_REFRESH_ENABLED", "1").lower() in ("1", "true", "yes")
PRICE_HISTORY_TOP_N = int(os.getenv("PRICE_HISTORY_TOP_N", "300"))
PRICE_HISTORY_LOOKBACK = int(os.getenv("PRICE_HISTORY_LOOKBACK_DAYS", "400"))


def job_filing_sentiment():
    """Run NLP sentiment analysis on recent SEC filings."""
    if not FILING_SENTIMENT_ENABLED:
        log.info("filing_sentiment: disabled")
        return {"ok": True, "skipped": True}
    log.info("filing_sentiment: starting (top_n=%d)", FILING_SENTIMENT_TOP_N)
    try:
        from ..engines.filing_sentiment import run_filing_sentiment
        from ..db import get_engine
        from sqlalchemy import text as sa_text

        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(sa_text("""
                SELECT DISTINCT symbol FROM company_docs
                WHERE doc_type IN ('8-K', '10-K', '20-F', '10-Q', 'financial_results')
                ORDER BY symbol
                LIMIT :n
            """), {"n": FILING_SENTIMENT_TOP_N}).fetchall()
        symbols = [r[0] for r in rows if r[0]]

        if not symbols:
            log.info("filing_sentiment: no symbols with filings")
            return {"ok": True, "count": 0}

        result = run_filing_sentiment(symbols=symbols, region="us")
        log.info("filing_sentiment: done %s", result)
        return result
    except Exception as e:
        log.exception("filing_sentiment: failed: %s", e)
        return {"ok": False, "error": str(e)}


def job_price_history_refresh():
    """Batch-sync daily OHLCV for top screened symbols via Polygon/Finnhub/Stooq."""
    if not PRICE_HISTORY_ENABLED:
        log.info("price_history_refresh: disabled")
        return {"ok": True, "skipped": True}

    log.info("price_history_refresh: starting (top_n=%d, lookback=%dd)", PRICE_HISTORY_TOP_N, PRICE_HISTORY_LOOKBACK)
    try:
        from ..data.market_data import sync_daily_history
        from ..db import get_engine
        from sqlalchemy import text as sa_text

        eng = get_engine()
        with eng.connect() as conn:
            # Priority 1: User holdings (always sync these first)
            holding_symbols = []
            try:
                holding_rows = conn.execute(sa_text("""
                    SELECT DISTINCT symbol FROM portfolio_positions
                    WHERE symbol IS NOT NULL AND symbol != ''
                """)).fetchall()
                holding_symbols = [r[0] for r in holding_rows if r[0]]
                log.info("price_history_refresh: %d holding symbols found", len(holding_symbols))
            except Exception as e:
                log.warning("price_history_refresh: failed to fetch holdings: %s", e)

            # Priority 2: Top screened symbols
            screened_symbols = []
            try:
                rows = conn.execute(sa_text("""
                    SELECT symbol FROM screen_results
                    WHERE region = 'us'
                    ORDER BY score_total DESC NULLS LAST
                    LIMIT :n
                """), {"n": PRICE_HISTORY_TOP_N}).fetchall()
                screened_symbols = [r[0] for r in rows if r[0]]
            except Exception as e:
                log.warning("price_history_refresh: failed to fetch screen_results: %s", e)

        # Deduplicate: holdings first, then screened
        seen = set()
        symbols = []
        for s in holding_symbols + screened_symbols:
            if s not in seen:
                seen.add(s)
                symbols.append(s)

        if not symbols:
            log.warning("price_history_refresh: no symbols found")
            return {"ok": True, "count": 0}

        synced = 0
        errors = 0
        for sym in symbols:
            try:
                result = sync_daily_history(sym, lookback_days=PRICE_HISTORY_LOOKBACK, region="us")
                if result.get("ok"):
                    synced += 1
                else:
                    errors += 1
            except Exception as e:
                log.warning("price_history_refresh: %s failed: %s", sym, e)
                errors += 1

        log.info("price_history_refresh: done synced=%d errors=%d total=%d", synced, errors, len(symbols))
        return {"ok": True, "count": synced, "errors": errors}

    except Exception as e:
        log.exception("price_history_refresh: failed: %s", e)
        return {"ok": False, "error": str(e)}


def job_universe_scoring():
    """Score the full stock universe quantitatively (no LLM).

    Phase 7.17a: submit via the durable queue so each run lands in
    `engine_run_state` for dashboard observability parity.
    """
    log.info("scheduler: starting universe_scoring")
    try:
        from app.engines.universe_scorer import run_universe_scoring
        state = queue.submit(
            job_name="universe_scoring.scheduled",
            fn=lambda: run_universe_scoring(region="us"),
            max_attempts=2,
        )
        log.info("scheduler: universe_scoring queued run_id=%s status=%s", state.run_id, state.status)
    except Exception as e:
        log.exception("scheduler: universe_scoring failed: %s", e)


def job_factor_exposure():
    """Compute factor exposure for all users with active portfolios."""
    log.info("scheduler: starting factor_exposure")
    try:
        from app.engines.factor_exposure import run_factor_exposure
        from app.engines.coverage_manager import get_all_active_coverage_symbols
        from app.db import get_engine as _get_engine
        from sqlalchemy import text
        eng = _get_engine()
        with eng.connect() as conn:
            from app.core.demo_users import not_demo_subquery
            rows = conn.execute(text(
                "SELECT DISTINCT user_id FROM portfolio_positions WHERE qty > 0 "
                f"AND {not_demo_subquery('user_id')}")).fetchall()
        user_ids = [r[0] for r in rows] if rows else []
        for uid in user_ids[:20]:  # cap to avoid runaway — demo sessions would fill it
            try:
                run_factor_exposure(user_id=uid, region="us")
            except Exception as e:
                log.warning("factor_exposure failed for user %s: %s", uid, e)
        log.info("scheduler: factor_exposure done for %d users", len(user_ids))
    except Exception as e:
        log.exception("scheduler: factor_exposure failed: %s", e)


def job_signal_monitor():
    """Weekly signal degradation monitoring."""
    log.info("scheduler: starting signal_monitor")
    try:
        from app.engines.signal_monitor import run_signal_monitor
        result = run_signal_monitor()
        log.info("scheduler: signal_monitor done: %s", result)
    except Exception as e:
        log.exception("scheduler: signal_monitor failed: %s", e)


def job_reconcile_data_freshness_weekly():
    """Phase 7.15a — weekly cleanup of `data_freshness` ghost rows.

    Deletes rows whose symbol is no longer in the active universe
    (screener/portfolio/coverage) AND whose `last_refreshed` is >14d old.
    Prevents dropped-coverage tickers from silently dragging down the
    per-source fresh_pct in the dashboard staleness pill.
    """
    log.info("scheduler: starting reconcile_data_freshness_weekly")
    try:
        from app.engines.data_freshness_cleanup import cleanup_ghost_rows
        from app.db import get_engine as _get_engine
        eng = _get_engine()
        with eng.connect() as conn:
            result = cleanup_ghost_rows(conn, age_days=14, dry_run=False)
        log.info(
            "scheduler: data_freshness cleanup — active=%d, before=%d, ghosts=%d, deleted=%d, after=%d",
            result.get("active_universe_size", 0),
            result.get("total_before", 0),
            result.get("ghosts_identified", 0),
            result.get("deleted", 0),
            result.get("total_after", 0),
        )
    except Exception as e:
        log.exception("scheduler: reconcile_data_freshness_weekly failed: %s", e)


def job_pit_backtest_weekly():
    """Phase 7.14c — weekly PIT backtest refresh.

    Re-runs the anchor grid + auto-adds any new monthly anchor the grid
    has crossed. Idempotent upserts so re-executing is safe. Re-matures
    realized forward returns on rows that were computed but not yet at
    their 90d/180d/365d horizons.
    """
    log.info("scheduler: starting pit_backtest_weekly")
    try:
        from app.evals.pit_backtest import run_anchor
        from app.db import get_engine as _get_engine
        from sqlalchemy import text as _text
        from datetime import datetime as _dt, timezone as _tz

        # Base grid (from Phase 7.14 plan). Extended at runtime so each
        # first-of-month anchor rolls into the dataset automatically.
        base_anchors = [
            "2024-10-01",
            "2025-01-01",
            "2025-04-01",
            "2025-07-01",
            "2025-10-01",
            "2026-02-01",
        ]

        # Auto-append monthly anchors crossed since the base grid's tail.
        now_dt = _dt.now(_tz.utc)
        year, month = 2026, 3  # first auto-added anchor = 2026-03-01
        added = []
        while (year, month) <= (now_dt.year, now_dt.month):
            candidate = f"{year}-{month:02d}-01"
            if _dt.fromisoformat(candidate).replace(tzinfo=_tz.utc) < now_dt:
                added.append(candidate)
            month += 1
            if month > 12:
                year += 1
                month = 1
        anchors = sorted(set(base_anchors + added))

        # Universe: intersection of analyst_rankings + comps_analysis (same
        # 70 actively-tracked symbols the CLI uses by default).
        eng = _get_engine()
        with eng.connect() as conn:
            try:
                rows = conn.execute(_text("""
                    SELECT DISTINCT ar.symbol
                    FROM analyst_rankings ar
                    JOIN comps_analysis ca ON ca.symbol = ar.symbol
                """)).fetchall()
                symbols = [str(r[0]) for r in rows]
            except Exception:
                symbols = []

        if not symbols:
            log.warning("pit_backtest_weekly: empty universe, skipping")
            return

        totals = {"attempted": 0, "dcf_written": 0, "peer_written": 0}
        for anchor in anchors:
            stats = run_anchor(anchor_date=anchor, symbols=symbols)
            for k, v in stats.items():
                totals[k] = totals.get(k, 0) + v

        log.info(
            "scheduler: pit_backtest_weekly done — anchors=%d, symbols=%d, dcf=%d, peer=%d",
            len(anchors), len(symbols),
            totals.get("dcf_written", 0), totals.get("peer_written", 0),
        )
    except Exception as e:
        log.exception("scheduler: pit_backtest_weekly failed: %s", e)


def job_fx_rates_refresh():
    """Refresh FX rates for international holdings (GBP, EUR, JPY, HKD, SGD → USD)."""
    log.info("scheduler: starting fx_rates_refresh")
    try:
        from app.data.fx_rates import refresh_all_fx_rates
        result = refresh_all_fx_rates()
        log.info("scheduler: fx_rates_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: fx_rates_refresh failed: %s", e)


def job_trial_expiry_emails():
    """Send trial expiring/expired emails to users."""
    log.info("scheduler: starting trial_expiry_emails")
    try:
        from app.engines.email_sender import check_trial_expiry_emails
        result = check_trial_expiry_emails()
        log.info("scheduler: trial_expiry_emails done: %s", result)
    except Exception as e:
        log.exception("scheduler: trial_expiry_emails failed: %s", e)


def job_onboarding_reminder_emails():
    """Nudge users who haven't finished onboarding 24h after signup."""
    log.info("scheduler: starting onboarding_reminder_emails")
    try:
        from app.engines.email_sender import check_onboarding_reminder_emails
        result = check_onboarding_reminder_emails()
        log.info("scheduler: onboarding_reminder_emails done: %s", result)
    except Exception as e:
        log.exception("scheduler: onboarding_reminder_emails failed: %s", e)


def job_compute_implied_erp():
    """Refresh the daily implied equity risk premium used by forward_model
    for WACC. See ~/Desktop/dawo-dcf-vs-damodaran.md for the methodology
    rationale (audit fix #1)."""
    log.info("scheduler: starting compute_implied_erp")
    try:
        from app.engines.equity_risk_premium import compute_implied_erp
        result = compute_implied_erp(region="us", persist=True)
        log.info("scheduler: compute_implied_erp done: %s", result)
    except Exception as e:
        log.exception("scheduler: compute_implied_erp failed: %s", e)


def job_refresh_symbol_betas():
    """Monthly cron: refresh per-symbol levered beta for the active
    coverage universe via raw regression vs SPY (Damodaran's method).
    Audit fix #3."""
    log.info("scheduler: starting refresh_symbol_betas")
    try:
        from app.engines.symbol_beta import refresh_all_betas
        result = refresh_all_betas(region="us")
        log.info("scheduler: refresh_symbol_betas done: %s", result)
    except Exception as e:
        log.exception("scheduler: refresh_symbol_betas failed: %s", e)


def job_intraday_price_poll():
    """Poll Polygon for last-trade prices on the eligible universe (Pro
    holdings + top-50 opportunities) every 15 min during US market hours.
    Writes to market_price_intraday — feeds event_monitor's ≥5% move
    detection so big intraday moves surface within ~15 min instead of
    ~9 hours (EOD batch).

    Market-hours guard: 13:30–21:00 UTC (09:30–17:00 ET), Mon–Fri.
    Cron triggers within this window; job self-skips if somehow fired
    outside. ~97 symbols × 0.25s Polygon throttle ≈ 24s per cycle.
    """
    from datetime import datetime, timezone
    from ..engines.analysis_eligibility import get_analysis_eligible_symbols
    from ..integrations import polygon
    from ..db import get_engine
    from sqlalchemy import text as _text

    now = datetime.now(timezone.utc)
    hour_utc = now.hour + now.minute / 60.0
    if now.weekday() >= 5 or not (13.5 <= hour_utc <= 21.0):
        log.debug("intraday_price_poll: outside market hours, skipping")
        return {"ok": True, "skipped": True, "reason": "off_hours"}

    try:
        symbols = get_analysis_eligible_symbols(region="us")
    except Exception as e:
        log.warning("intraday_price_poll: eligible-symbols lookup failed: %s", e)
        return {"ok": False, "error": f"eligibility_failed: {e}"}

    if not symbols:
        return {"ok": True, "polled": 0, "reason": "no_symbols"}

    eng = get_engine()
    is_sqlite = eng.dialect.name == "sqlite"
    if is_sqlite:
        stmt = (
            "INSERT OR IGNORE INTO market_price_intraday "
            "(symbol, region, ts, price, volume, source) "
            "VALUES (:sym, 'us', :ts, :p, :v, 'polygon')"
        )
    else:
        stmt = (
            "INSERT INTO market_price_intraday "
            "(symbol, region, ts, price, volume, source) "
            "VALUES (:sym, 'us', :ts, :p, :v, 'polygon') "
            "ON CONFLICT (symbol, region, ts) DO NOTHING"
        )

    written = 0
    errors = 0
    for sym in symbols:
        try:
            trade = polygon.get_last_trade(sym)
            if not trade:
                continue
            # Polygon last-trade returns raw result dict: p=price, s=size,
            # t=SIP timestamp in nanoseconds.
            price_raw = trade.get("p")
            if price_raw is None:
                continue
            price = float(price_raw)
            volume_raw = trade.get("s")
            volume = float(volume_raw) if volume_raw is not None else None
            ts_ns = trade.get("t")
            if ts_ns:
                try:
                    ts = datetime.fromtimestamp(int(ts_ns) / 1_000_000_000, tz=timezone.utc)
                except (TypeError, ValueError, OSError):
                    ts = now
            else:
                ts = now
            with eng.begin() as conn:
                conn.execute(_text(stmt), {"sym": sym, "ts": ts, "p": price, "v": volume})
            written += 1
        except Exception as e:
            errors += 1
            log.debug("intraday_price_poll(%s) failed: %s", sym, e)

    log.info(
        "intraday_price_poll: %d/%d symbols written, %d errors",
        written, len(symbols), errors,
    )
    return {"ok": True, "polled": len(symbols), "written": written, "errors": errors}


def job_ipo_calendar_refresh():
    """Daily: refresh IPO calendar from FMP."""
    log.info("scheduler: starting ipo_calendar_refresh")
    try:
        from app.engines.ipo_calendar_engine import refresh_ipo_calendar
        result = refresh_ipo_calendar(region="us")
        log.info("scheduler: ipo_calendar_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: ipo_calendar_refresh failed: %s", e)


def job_s1_extraction():
    """Daily: extract S-1 prospectus for IPOs missing extraction."""
    log.info("scheduler: starting s1_extraction")
    try:
        from app.engines.ipo_prospectus_engine import run_s1_extraction_batch
        result = run_s1_extraction_batch(region="us")
        log.info("scheduler: s1_extraction done: %s", result)
    except Exception as e:
        log.exception("scheduler: s1_extraction failed: %s", e)


def job_ipo_analyst_batch():
    """Every 6h: run IPO analyst for unanalyzed IPOs with S-1 data."""
    log.info("scheduler: starting ipo_analyst_batch")
    try:
        from app.engines.ipo_analyst import run_ipo_analyst_batch
        result = run_ipo_analyst_batch(region="us")
        log.info("scheduler: ipo_analyst_batch done: %s", result)
    except Exception as e:
        log.exception("scheduler: ipo_analyst_batch failed: %s", e)


def job_s1_scanner():
    """Daily: scan SEC EDGAR for new S-1 filings not yet in ipo_calendar."""
    log.info("scheduler: starting s1_scanner")
    try:
        from app.engines.s1_scanner_engine import scan_s1_filings
        result = scan_s1_filings(region="us")
        log.info("scheduler: s1_scanner done: %s", result)
    except Exception as e:
        log.exception("scheduler: s1_scanner failed: %s", e)


def job_market_price_intraday_cleanup():
    """Retain 7 days of intraday polls — enough for post-hoc event replay,
    not so much that the table becomes a storage burden. Env-override
    INTRADAY_PRICE_RETENTION_DAYS; set to 0 to disable."""
    from datetime import datetime, timedelta, timezone
    from ..db import get_engine
    from sqlalchemy import text as _text

    retention_days = int(os.getenv("INTRADAY_PRICE_RETENTION_DAYS", "7"))
    if retention_days <= 0:
        log.info("intraday_price_cleanup: disabled (retention_days=%d)", retention_days)
        return {"ok": True, "skipped": True, "retention_days": retention_days}

    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    try:
        eng = get_engine()
        with eng.begin() as conn:
            result = conn.execute(
                _text("DELETE FROM market_price_intraday WHERE ts < :cutoff"),
                {"cutoff": cutoff},
            )
            deleted = int(result.rowcount or 0)
        log.info(
            "intraday_price_cleanup: deleted %d rows older than %s (retention=%dd)",
            deleted, cutoff.isoformat(), retention_days,
        )
        return {"ok": True, "deleted": deleted, "retention_days": retention_days}
    except Exception as e:
        log.exception("intraday_price_cleanup failed: %s", e)
        return {"ok": False, "error": str(e)}


def job_analyst_research_cleanup():
    """Delete analyst_research rows older than ANALYST_RESEARCH_RETENTION_DAYS.

    Default retention 30 days. Latest-per-symbol queries are unaffected —
    rows within 30 days cover the full eligible-universe refresh cycle
    several times over. Env var set to 0 disables deletion (safety valve).

    Four jobs append to analyst_research (daily analyst, 6h event-driven, 6h
    new-eligible, weekly ETF verdicts); without this, the table grows linearly
    without bound. Cleanup runs at 23:30 UTC, after all end-of-day writes.
    """
    from datetime import datetime, timedelta, timezone
    from ..db import get_engine
    from sqlalchemy import text as _text

    retention_days = int(os.getenv("ANALYST_RESEARCH_RETENTION_DAYS", "30"))
    if retention_days <= 0:
        log.info("analyst_research_cleanup: disabled (retention_days=%d)", retention_days)
        return {"ok": True, "skipped": True, "retention_days": retention_days}

    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    try:
        eng = get_engine()
        with eng.begin() as conn:
            result = conn.execute(
                _text("DELETE FROM analyst_research WHERE run_ts < :cutoff"),
                {"cutoff": cutoff},
            )
            deleted = int(result.rowcount or 0)
        log.info(
            "analyst_research_cleanup: deleted %d rows older than %s (retention=%dd)",
            deleted, cutoff.isoformat(), retention_days,
        )
        return {"ok": True, "deleted": deleted, "cutoff": cutoff.isoformat(),
                "retention_days": retention_days}
    except Exception as e:
        log.exception("analyst_research_cleanup failed: %s", e)
        return {"ok": False, "error": str(e)}


def job_resolve_forecast_assumptions():
    """Mark past forecasts against what the business actually did.

    Weekly is ample: fiscal data lands months after the period it describes, so
    nothing becomes resolvable quickly. Unlike sealing, a missed run here costs
    nothing — the actuals do not expire.
    """
    log.info("scheduler: resolve_forecast_assumptions starting")
    try:
        from app.engines.assumption_ledger import (
            forecast_accuracy, resolve_forecast_assumptions,
        )
        result = resolve_forecast_assumptions(region="us")
        log.info("scheduler: forecast assumptions resolved: %s", result)
        acc = forecast_accuracy(region="us")
        if acc.get("ok"):
            log.info("scheduler: forecast accuracy so far: %s", acc.get("by_scenario"))
    except Exception as e:
        log.exception("scheduler: resolve_forecast_assumptions failed: %s", e)


def job_seal_published_verdicts():
    """Commit a write-once digest of every freshly published verdict.

    `seal_published_verdicts` has existed and worked since 2026-07-30 and had
    NO caller — not here, not anywhere outside a __main__ dry-run. So the
    ledger stopped at the 48 verdicts sealed by hand that day, and every call
    published since was unsealed.

    This is the one job where a missed run is unrecoverable: a verdict can only
    be sealed BEFORE its outcome exists, so an unsealed call can never be
    retro-fitted into the track record. It is idempotent, costs no LLM spend,
    and refuses anything degenerate via its own hygiene gate, so running it
    often is free and running it late is not.
    """
    log.info("scheduler: seal_published_verdicts starting")
    try:
        from app.engines.verdict_seal import seal_published_verdicts
        result = seal_published_verdicts(region="us")
        log.info(
            "scheduler: verdict seal: candidates=%s sealed=%s already=%s refused=%s drifted=%s",
            result.get("n_candidates"), result.get("n_sealed"),
            result.get("n_already_sealed"), result.get("n_refused"),
            result.get("n_drifted"),
        )
        if result.get("n_drifted"):
            # A drift means a sealed verdict's content changed after commitment.
            # That is the tamper signal the ledger exists to surface.
            log.error("scheduler: verdict seal DRIFT detected: %s", result.get("drifted"))
    except Exception as e:
        log.exception("scheduler: seal_published_verdicts failed: %s", e)


def job_event_driven_reanalysis():
    """Check for material events and re-analyze triggered symbols via full debate."""
    log.info("scheduler: event_driven_reanalysis starting")
    # Self-heal orphaned analyst-progress rows (e.g. worker-restart casualties)
    # so the UI's "running"/"stuck" indicators don't linger past the result.
    try:
        from app.engines.analyst_progress import reconcile_stale_progress
        sweep = reconcile_stale_progress()
        if sweep.get("swept"):
            log.info("scheduler: progress sweep: %s", sweep)
    except Exception as e:
        log.warning("scheduler: progress sweep failed: %s", e)
    try:
        from app.engines.reanalysis_triggers import detect_reanalysis_candidates
        result = detect_reanalysis_candidates(region="us")
        if not result.get("ok"):
            log.warning("scheduler: trigger detection failed: %s", result.get("error"))
            return
        candidates = result.get("candidates", [])
        triggers = result.get("triggers", {})

        # Expectations-Engine falsifier watcher (Phase 4, PR-4.2, ship-dark behind
        # XE_SCENARIO_TRIGGERS_ENABLED): fire any engine-authored scenario trigger
        # whose metric has crossed its threshold → the symbol becomes a re-analysis
        # candidate AND any user conviction that adopted that trigger is resolved
        # (condition_fired = the ACC revisit). Own connection + commit; additive —
        # a no-op when the flag is off. Never breaks the job.
        try:
            from app.engines.expectations.scenario_watcher import run_scenario_watch
            watch = run_scenario_watch(region="us", fire=True)
            fired = watch.get("fired_symbols") or []
            if fired:
                triggers["scenario_trigger"] = fired
                candidates = sorted(set(candidates) | set(fired))
                log.info("scheduler: scenario watcher fired %d triggers (%d ACC "
                         "convictions resolved): %s",
                         watch.get("n_fired"), watch.get("n_acc_resolved"), fired)
        except Exception as e:
            log.warning("scheduler: scenario watcher failed (non-blocking): %s", e)

        log.info("scheduler: event_driven_reanalysis: %d candidates (triggers: %s)",
                 len(candidates), {k: len(v) for k, v in triggers.items() if v})

        # Trust-based engagement (2026-06-14): tell users a material event
        # happened on a symbol they hold/watch — INDEPENDENT of the cost
        # manual-gate below (the notice is "we're re-checking your thesis",
        # not the $4 re-analysis). Guard-railed + capped in the notifier;
        # ships dark behind EVENT_NOTIFY_ENABLED. Never breaks the job.
        try:
            from app.engines.engagement_notifier import maybe_notify_material_events
            nr = maybe_notify_material_events(triggers, region="us")
            if nr.get("notified"):
                log.info("scheduler: event_driven_reanalysis: notified %d users-events", nr.get("notified"))
        except Exception as e:
            log.warning("scheduler: engagement notify failed (non-blocking): %s", e)

        if not candidates:
            log.info("scheduler: no symbols need re-analysis")
            return

        # Driver model (2026-09-06): a material event refreshes the driver
        # model's inputs -- KPI observations, claim tags, the case -- through
        # the queue, whatever the Lead Analyst gate below decides. Bounded
        # spend per name, no Opus unless XE_CASE_V2 is on. Never breaks the job.
        try:
            from app.engines.drivers.refresh import enqueue_refresh
            _n = enqueue_refresh(list(candidates), "us", source="event_driven")
            log.info("scheduler: enqueued driver.refresh for %d names", _n)
        except Exception as e:
            log.warning("scheduler: driver.refresh enqueue failed (non-blocking): %s", e)

        # Manual gate (2026-05-24): instead of auto-running the Lead Analyst
        # on every triggered symbol (~$4-5 each on Opus, and a backlog can
        # hit all at once), surface them on the founder dashboard for a human
        # operator to approve/dismiss. Default ON; set REANALYSIS_MANUAL_GATE=0
        # to restore the legacy auto-run path below.
        if settings.REANALYSIS_MANUAL_GATE:
            from app.engines.reanalysis_queue import enqueue_candidates
            q = enqueue_candidates(candidates, triggers, source="event_driven", region="us")
            log.info("scheduler: event_driven_reanalysis MANUAL-GATED — enqueued %s (awaiting operator approval)", q)
            return

        # Force full debate for all triggered symbols
        import os as _os
        _os.environ["DEBATE_ACTIVE_COVERAGE_ONLY"] = "0"

        from app.engines.analyst import run_analyst_latest
        from app.engines.symbol_priority import mark_refreshed

        BATCH = 10
        total_ok = 0
        total_fail = 0
        for i in range(0, len(candidates), BATCH):
            batch = candidates[i:i + BATCH]
            try:
                r = run_analyst_latest(symbols_override=batch, region="us", user_id=None)
                if r.get("ok"):
                    total_ok += r.get("processed", 0)
                    # Note: mark_refreshed for analyst_debate is now handled
                    # inside analyst.py's debate loop, only when bull/bear
                    # cases are non-empty. No need to double-mark here —
                    # blind marking was causing symbols with failed debates
                    # to be skipped for 14 days.
                else:
                    total_fail += len(batch)
            except Exception as e:
                log.exception("scheduler: reanalysis batch failed: %s", e)
                total_fail += len(batch)

        log.info("scheduler: event_driven_reanalysis done: %d ok, %d failed", total_ok, total_fail)
    except Exception as e:
        log.exception("scheduler: event_driven_reanalysis failed: %s", e)


def job_lead_analyst_new_eligible():
    """Detect net-new eligible symbols and trigger Lead Analyst analysis."""
    log.info("scheduler: lead_analyst_new_eligible starting")
    try:
        from app.engines.analysis_eligibility import get_symbols_needing_analysis
        new_symbols = get_symbols_needing_analysis(region="us")
        if not new_symbols:
            log.info("scheduler: no net-new eligible symbols")
            return

        MAX_PER_RUN = int(os.getenv("NEW_ELIGIBLE_MAX_PER_RUN", "20"))
        batch = new_symbols[:MAX_PER_RUN]
        log.info("scheduler: %d net-new eligible symbols, selecting %d (cap=%d)",
                 len(new_symbols), len(batch), MAX_PER_RUN)

        # Manual gate (2026-05-24): same policy as event-driven reanalysis —
        # surface net-new-eligible symbols for operator approval instead of
        # auto-running the Lead Analyst. The "new_eligible" trigger marks why
        # they appeared. Default ON; REANALYSIS_MANUAL_GATE=0 restores auto-run.
        if settings.REANALYSIS_MANUAL_GATE:
            from app.engines.reanalysis_queue import enqueue_candidates
            q = enqueue_candidates(batch, {"new_eligible": batch}, source="new_eligible", region="us")
            log.info("scheduler: lead_analyst_new_eligible MANUAL-GATED — enqueued %s (awaiting operator approval)", q)
            return

        from app.engines.analyst import run_analyst_latest
        r = run_analyst_latest(symbols_override=batch, region="us", user_id=None)
        log.info("scheduler: lead_analyst_new_eligible done: %s", r)
    except Exception as e:
        log.exception("scheduler: lead_analyst_new_eligible failed: %s", e)


def job_regulatory_refresh():
    """Phase 3 — weekly refresh of independent regulatory/government signals
    (openFDA / USASpending / USPTO) into regulatory_signals. No-op unless
    REGULATORY_ENGINE_ENABLED. v1 covers the curated entity-override set."""
    log.info("scheduler: regulatory_refresh starting")
    try:
        from app.engines.regulatory_engine import run_regulatory_engine
        from app.engines.entity_resolution import iter_override_profiles
        result = run_regulatory_engine(iter_override_profiles(), region="us")
        log.info("scheduler: regulatory_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: regulatory_refresh failed: %s", e)


def job_short_seller_refresh():
    """B1.a — daily refresh of curated short-seller / activist-research feeds
    (Hindenburg, Muddy Waters, Kerrisdale, Bear Cave, Friendly Bear, etc.).
    No-op unless SHORT_SELLER_ENGINE_ENABLED. Sector-agnostic; symbol
    matching happens inside the engine. Daily because reports drop any day
    and the LA's next material-event reanalysis should see them."""
    log.info("scheduler: short_seller_refresh starting")
    try:
        from app.engines.short_seller_engine import run_short_seller_refresh
        result = run_short_seller_refresh(region="us")
        log.info("scheduler: short_seller_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: short_seller_refresh failed: %s", e)


def job_proxy_governance_refresh():
    """B2.b — weekly refresh of DEF 14A governance signals (Haiku-extracted
    board composition, exec comp, voting record, anti-takeover provisions,
    red flags). No-op unless PROXY_GOVERNANCE_ENABLED. Uses entity_resolution
    profiles for the coverage universe; idempotent via UNIQUE(symbol,
    accession_no) so weekly re-runs only spend Haiku on NEW proxies."""
    log.info("scheduler: proxy_governance_refresh starting")
    try:
        from app.engines.proxy_governance_engine import run_proxy_governance_refresh
        from app.engines.entity_resolution import iter_override_profiles
        result = run_proxy_governance_refresh(iter_override_profiles(), region="us")
        log.info("scheduler: proxy_governance_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: proxy_governance_refresh failed: %s", e)


def job_activist_refresh():
    """B2.a — daily EDGAR search for new Schedule 13D / 13D-A filings. No-op
    unless ACTIVIST_ENGINE_ENABLED. Persists matched (subject CIK → ticker)
    filings into activist_filings."""
    log.info("scheduler: activist_refresh starting")
    try:
        from app.engines.activist_engine import run_activist_refresh
        result = run_activist_refresh(region="us")
        log.info("scheduler: activist_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: activist_refresh failed: %s", e)


def job_pdufa_refresh():
    """B1.c — daily refresh of the BioPharmCatalyst PDUFA calendar (FDA
    decision dates on pending NDAs/BLAs). No-op unless PDUFA_ENGINE_ENABLED.
    Sponsor-name fuzzy-match happens at fetch time so the persistence layer
    stores the full calendar (re-runs are idempotent via UNIQUE)."""
    log.info("scheduler: pdufa_refresh starting")
    try:
        from app.engines.pdufa_engine import run_pdufa_refresh
        result = run_pdufa_refresh(region="us")
        log.info("scheduler: pdufa_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: pdufa_refresh failed: %s", e)


def job_pdufa_news_extraction():
    """S3 — daily Haiku extraction of PDUFA dates from recent news_events.
    Source-swap alternative to BioPharmCatalyst (which is Cloudflare-blocked
    from Fly IPs). No-op unless PDUFA_NEWS_EXTRACTION_ENABLED. Costs ~$0.02
    per 50 articles via Haiku."""
    log.info("scheduler: pdufa_news_extraction starting")
    try:
        from app.engines.pdufa_engine import run_pdufa_news_extraction
        result = run_pdufa_news_extraction(region="us")
        log.info("scheduler: pdufa_news_extraction done: %s", result)
    except Exception as e:
        log.exception("scheduler: pdufa_news_extraction failed: %s", e)


def job_article_extract_refresh():
    """B3.c Phase 1 — daily trafilatura sweep over news_articles_raw rows
    whose body_excerpt is too short for the LA briefing. Reads URLs,
    extracts article bodies, writes `full_text`. Capped by
    ARTICLE_EXTRACT_MAX_PER_RUN. No-op unless ARTICLE_EXTRACT_ENABLED."""
    log.info("scheduler: article_extract_refresh starting")
    try:
        from app.engines.article_extractor_engine import (
            run_article_extract_refresh,
        )
        result = run_article_extract_refresh()
        log.info("scheduler: article_extract_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: article_extract_refresh failed: %s", e)


def job_guidance_consistency_refresh():
    """B3.a — weekly refresh of guidance_consistency for every symbol with
    transcript history. Reads forward_guidance + Q+1 actuals; no external
    calls, no LLM cost. No-op unless GUIDANCE_CONSISTENCY_ENABLED."""
    log.info("scheduler: guidance_consistency_refresh starting")
    try:
        from app.engines.guidance_consistency_engine import (
            run_guidance_consistency_refresh,
        )
        result = run_guidance_consistency_refresh(symbols=None, region="us")
        log.info("scheduler: guidance_consistency_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: guidance_consistency_refresh failed: %s", e)


def job_supply_chain_refresh():
    """Monthly refresh of supply-chain / customer-concentration extraction.
    Haiku-powered, runs against latest 10-K filings."""
    log.info("scheduler: supply_chain_refresh starting")
    try:
        from app.engines.supply_chain_engine import run_supply_chain_refresh
        result = run_supply_chain_refresh(region="us")
        log.info("scheduler: supply_chain_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: supply_chain_refresh failed: %s", e)


def job_superinvestor_refresh():
    """Weekly refresh of superinvestor 13F holdings. Loops over curated filers,
    diffs current vs prior 13F, upserts into superinvestor_holdings."""
    log.info("scheduler: superinvestor_refresh starting")
    try:
        from app.engines.superinvestor_engine import run_superinvestor_refresh
        result = run_superinvestor_refresh(region="us")
        log.info("scheduler: superinvestor_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: superinvestor_refresh failed: %s", e)


def job_fund_flow_refresh():
    """Daily refresh of sector fund-flow signals from ETF dollar volume."""
    log.info("scheduler: fund_flow_refresh starting")
    try:
        from app.engines.fund_flow_engine import run_fund_flow_refresh
        result = run_fund_flow_refresh(region="us")
        log.info("scheduler: fund_flow_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: fund_flow_refresh failed: %s", e)


def job_energy_macro_refresh():
    """B3.b — weekly refresh of independent energy macro panel (Baker Hughes
    NA rig count + EIA weekly petroleum status + OPEC press releases) into
    energy_macro_signals. No-op unless ENERGY_MACRO_ENGINE_ENABLED. Single
    global row per region; sector gating happens at the briefing layer so the
    job runs irrespective of which symbols are in the universe."""
    log.info("scheduler: energy_macro_refresh starting")
    try:
        from app.engines.energy_macro_engine import run_energy_macro_refresh
        result = run_energy_macro_refresh(region="us")
        log.info("scheduler: energy_macro_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: energy_macro_refresh failed: %s", e)


def job_clinical_trials_refresh():
    """B2 — weekly refresh of independent clinical-trial pipeline signals
    (ClinicalTrials.gov v2) into clinical_trial_signals. No-op unless
    CLINICAL_TRIALS_ENGINE_ENABLED. Sector-gated inside the engine so passing
    the full coverage universe is fine — non-pharma names are skipped without
    API calls."""
    log.info("scheduler: clinical_trials_refresh starting")
    try:
        from app.engines.clinical_trials_engine import run_clinical_trials_refresh
        from app.engines.entity_resolution import iter_override_profiles
        result = run_clinical_trials_refresh(iter_override_profiles(), region="us")
        log.info("scheduler: clinical_trials_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: clinical_trials_refresh failed: %s", e)


def job_alt_demand_refresh():
    """Phase 3 — weekly refresh of independent alt-demand signals (Wikipedia
    pageviews / GitHub activity) into alt_demand_signals. No-op unless
    ALT_DEMAND_ENABLED. v1 covers the curated entity-override set."""
    log.info("scheduler: alt_demand_refresh starting")
    try:
        from app.engines.alt_demand_engine import run_alt_demand_engine
        from app.engines.entity_resolution import iter_override_profiles
        result = run_alt_demand_engine(iter_override_profiles(), region="us")
        log.info("scheduler: alt_demand_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: alt_demand_refresh failed: %s", e)


def job_candidate_channels_snapshot():
    """Daily — snapshot which funnel channel(s) surface each symbol into
    candidate_channels, so per-channel realized returns can be measured
    (shadow mode) even with the funnel gate OFF. Deterministic channels are
    free; the haiku_upside channel only runs if SMART_FUNNEL_HAIKU_ENABLED."""
    log.info("scheduler: candidate_channels_snapshot starting")
    try:
        from app.engines.candidate_generator import record_candidate_channels
        result = record_candidate_channels(region="us")
        log.info("scheduler: candidate_channels_snapshot done: %s", result)
    except Exception as e:
        log.exception("scheduler: candidate_channels_snapshot failed: %s", e)


def job_sonnet_prescreen():
    """Daily — mid-tier: run the full LA on Sonnet over the broad funnel
    candidate pool (~100), persisting verdicts under lead_analyst:sonnet:v1 so
    Opus then runs on the Sonnet-best top-N. ~$0.44/symbol; bounded per run by
    SONNET_PRESCREEN_MAX_PER_RUN (accumulates across nights). No-op unless
    SONNET_PRESCREEN_ENABLED."""
    log.info("scheduler: sonnet_prescreen starting")
    try:
        from app.engines.sonnet_prescreen import (
            SONNET_PRESCREEN_ENABLED, run_sonnet_prescreen)
        if not SONNET_PRESCREEN_ENABLED:
            log.info("scheduler: sonnet_prescreen disabled, skipping")
            return
        from app.db import get_engine
        from app.engines.candidate_generator import get_smart_candidates
        import os as _os
        pool_n = int(_os.getenv("SONNET_PRESCREEN_POOL_N", "100"))
        with get_engine().connect() as conn:
            sc = get_smart_candidates(conn, region="us", target_n=pool_n)
        symbols = sc.get("symbols") or []
        # Sonnet is real spend (~$0.44/symbol). When the manual gate is on, do
        # NOT auto-run — enqueue the pool to reanalysis_queue for the operator
        # to approve on the dashboard (approve with model='sonnet' runs the
        # isolated pre-screen path). Mirrors job_analyst / event_driven gating.
        if settings.REANALYSIS_MANUAL_GATE:
            from app.engines.reanalysis_queue import enqueue_candidates
            q = enqueue_candidates(
                symbols, {"sonnet_prescreen": symbols},
                source="sonnet_prescreen", region="us",
            )
            log.info("scheduler: sonnet_prescreen MANUAL-GATED — enqueued %s of %d "
                     "(awaiting operator approval on dashboard)", q, len(symbols))
            return
        result = run_sonnet_prescreen(symbols, region="us")
        log.info("scheduler: sonnet_prescreen done: processed=%s of %d pool",
                 result.get("processed"), len(symbols))
    except Exception as e:
        log.exception("scheduler: sonnet_prescreen failed: %s", e)


def job_verdict_outcomes_backfill():
    """Weekly — compute/refresh realized forward-return outcomes for every
    Lead Analyst verdict (verdict_outcomes), marking rows matured as their
    horizon elapses. The realized-return yardstick for validating verdicts /
    triage / funnel channels. No-op unless VERDICT_OUTCOMES_ENABLED."""
    log.info("scheduler: verdict_outcomes_backfill starting")
    try:
        from app.engines.verdict_outcomes import run_verdict_outcomes_backfill
        result = run_verdict_outcomes_backfill(region="us")
        log.info("scheduler: verdict_outcomes_backfill done: %s", result)
    except Exception as e:
        log.exception("scheduler: verdict_outcomes_backfill failed: %s", e)


def job_forecast_resolution():
    """Nightly — Expectations Engine Phase 0 ledger cycle: publish frozen
    baseline forecasts for the coverage universe, sweep new Lead Analyst
    verdicts into forecast_ledger, then score matured rows (pinball / CRPS /
    RPS / Brier / coverage) into forecast_scores + source_scoreboard.
    Every stage is flag-gated (XE_*, default off) — no-op until enabled."""
    log.info("scheduler: forecast_resolution starting")
    try:
        from app.engines.expectations.forecast_resolver import run_nightly_ledger_cycle
        result = run_nightly_ledger_cycle(region="us")
        log.info("scheduler: forecast_resolution done: %s", result)
    except Exception as e:
        log.exception("scheduler: forecast_resolution failed: %s", e)


def job_base_rate_rebuild():
    """Weekly — Expectations Engine Phase 1: recompute the base-rate cohort
    library from the deep company_facts (+ market_price_daily). Heavy but pure
    Python, zero LLM cost, read-only over existing tables + writes
    base_rate_cohorts. Flag-gated (XE_BASE_RATES_ENABLED, default off) —
    no-op until enabled."""
    log.info("scheduler: base_rate_rebuild starting")
    try:
        import os
        from app.engines.expectations.base_rate_engine import rebuild_base_rate_cohorts
        # This job runs IN-PROCESS on the 512MB scheduler VM, and the harvest
        # holds every observation in memory at once. Cap the universe so a
        # growing company_facts table can't OOM-kill the scheduler (which would
        # take down all other cron jobs with it). The manual populate script is
        # uncapped and runs on the 2048MB worker. Raise XE_BASE_RATE_MAX_SYMBOLS
        # only after confirming the scheduler VM has the headroom.
        _cap_raw = os.getenv("XE_BASE_RATE_MAX_SYMBOLS", "800")
        try:
            cap = int(_cap_raw)
        except (TypeError, ValueError):
            cap = 800
        cap = cap if cap > 0 else 800
        result = rebuild_base_rate_cohorts(region="us", max_symbols=cap)
        log.info("scheduler: base_rate_rebuild done (cap=%d): %s", cap, result)
    except Exception as e:
        log.exception("scheduler: base_rate_rebuild failed: %s", e)


def job_expectations_burnin_nightly():
    """Nightly BURN-IN soak — Expectations Engine Phase 3. Runs the full engine
    (price-blind seats → aggregate → distributions → forecast_ledger) over the
    SMALL FIXED XE_ENGINE_BURNIN_TIER (default active_coverage ~20 names ≈
    $2/night) to prove the UNATTENDED scheduled path during the ~1-week
    repetition leg of the soak (cron fires, writes land, cost in budget, graceful
    daily-input drift). The breadth leg — shaking out symbol/sector degeneracy —
    is the separate MANUAL phased sweep (scripts/run_expectations_batch.py --all
    --phase-size=N), not this cron.

    DOUBLE-GATED, off by default: fires only when XE_ENGINE_BURNIN_NIGHTLY_ENABLED
    =1, and the batch persists only when XE_ENGINE_ENABLED=1 (persist master
    switch). Compat rows stay OFF unless XE_ENGINE_WRITE_COMPAT=1, so burn-in
    writes only the ship-dark ledger + distributions. Turn the nightly flag OFF
    after the burn-in week. Logs a DEGENERATE warning if any name misbehaves."""
    from app.core.config import settings
    if not getattr(settings, "XE_ENGINE_BURNIN_NIGHTLY_ENABLED", False):
        return
    log.info("scheduler: expectations_burnin_nightly starting")
    try:
        from sqlalchemy import text as _text
        from app.db import get_engine as _ge
        from app.engines.expectations.expectations_pipeline import run_symbol_batch
        tier = getattr(settings, "XE_ENGINE_BURNIN_TIER", "active_coverage")
        with _ge().connect() as conn:
            rows = conn.execute(_text(
                "SELECT DISTINCT symbol FROM coverage_universe "
                "WHERE tier = :t AND removed_at IS NULL ORDER BY symbol"
            ), {"t": tier}).fetchall()
        symbols = [r[0] for r in rows if r[0]]
        if not symbols:
            log.warning("scheduler: expectations_burnin_nightly — no symbols for "
                        "tier=%s", tier)
            return
        result = run_symbol_batch(symbols, region="us")
        summary = {k: v for k, v in result.items() if k != "health"}
        log.info("scheduler: expectations_burnin_nightly done (tier=%s, n=%d): %s",
                 tier, len(symbols), summary)
        degen = [h["symbol"] for h in (result.get("health") or [])
                 if h.get("degenerate")]
        if degen:
            log.warning("scheduler: expectations_burnin_nightly DEGENERATE %s", degen)
    except Exception as e:
        log.exception("scheduler: expectations_burnin_nightly failed: %s", e)


def job_expectations_monitors():
    """Nightly INTEGRITY MONITORS — Expectations Engine Phase 5 (PR-5.3). Runs
    the three guards over the ship-dark engine ledger (anchor alarm, entropy
    floor, coverage-autopilot READ pass) and persists a snapshot per monitor,
    LOGGING a WARNING for any alert so a mean-reversion drift / distribution
    collapse / coverage drift surfaces automatically instead of by eyeballing.

    Gated by XE_MONITORS_ENABLED (the snapshot writes + the coverage-autopilot
    WRITE, which is separately gated by XE_COVERAGE_AUTOPILOT_ENABLED). Read-only
    over the ledger otherwise. 05:10 UTC: after the burn-in (04:10) has written
    the night's distributions, before forecast_resolution (05:40)."""
    from app.core.config import settings
    if not getattr(settings, "XE_MONITORS_ENABLED", False):
        return
    log.info("scheduler: expectations_monitors starting")
    try:
        from app.engines.expectations.expectations_monitors import run_all_monitors
        result = run_all_monitors(region="us")
        summary = {"snapshots": result.get("snapshots_written"),
                   "n_alerts": result.get("n_alerts")}
        log.info("scheduler: expectations_monitors done: %s", summary)
        for a in (result.get("alerts") or []):
            log.warning("scheduler: expectations_monitors ALERT [%s]: %s",
                        a.get("monitor"), a.get("reasons"))
    except Exception as e:
        log.exception("scheduler: expectations_monitors failed: %s", e)


def _analysis_quality_symbols() -> list[str]:
    raw = getattr(settings, "ANALYSIS_QUALITY_BASELINE_SYMBOLS", "") or ""
    return [s.strip().upper() for s in raw.split(",") if s.strip()]


def job_analysis_forecast_resolution():
    """Daily resolver for the analysis forecast ledger.

    New driver observations can arrive without a user opening the read. This
    sweep resolves matured trend and price-requirement rows and logs the
    calibration summary that tells us which drivers/sources are drifting.
    """
    if not getattr(settings, "ANALYSIS_FORECAST_RESOLUTION_ENABLED", True):
        return {"ok": True, "skipped": True, "reason": "analysis_forecast_resolution_disabled"}
    log.info("scheduler: analysis_forecast_resolution starting")
    try:
        from app.db import get_engine
        from app.engines.drivers import forecast_ledger as FL
        with get_engine().connect() as conn:
            result = FL.score_pending_forecasts(
                conn,
                region="us",
                limit_symbols=getattr(settings, "ANALYSIS_FORECAST_RESOLUTION_MAX_SYMBOLS", 250),
            )
            report = FL.accuracy_report(
                conn,
                region="us",
                min_sample=getattr(settings, "ANALYSIS_FORECAST_ACCURACY_MIN_SAMPLE", 5),
            )
        summary = {
            "resolved": result.get("resolved"),
            "symbols_checked": result.get("symbols_checked"),
            "ledger": result.get("ledger"),
            "accuracy": {
                "resolved": report.get("resolved"),
                "by_forecast": report.get("by_forecast"),
                "largest_driver_errors": report.get("largest_driver_errors"),
            } if report.get("ok") else report,
        }
        log.info("scheduler: analysis_forecast_resolution done: %s", summary)
        return {**result, "accuracy": report}
    except Exception as e:
        log.exception("scheduler: analysis_forecast_resolution failed: %s", e)
        return {"ok": False, "error": str(e)}


def job_analysis_replay_backfill():
    """Daily historical replay for driver-trend calibration.

    The live read ledger is forward-only. This companion job expands the
    calibration sample by replaying prior driver KPI histories and writing
    resolved, explicitly replay-marked rows into the same analysis ledger.
    """
    if not getattr(settings, "ANALYSIS_REPLAY_BACKFILL_ENABLED", True):
        return {"ok": True, "skipped": True, "reason": "analysis_replay_backfill_disabled"}
    log.info("scheduler: analysis_replay_backfill starting")
    try:
        from app.db import get_engine
        from app.engines.drivers import forecast_ledger as FL
        with get_engine().connect() as conn:
            result = FL.run_historical_replay(
                conn,
                region="us",
                symbols=_analysis_quality_symbols(),
                min_prior=getattr(settings, "ANALYSIS_REPLAY_BACKFILL_MIN_PRIOR", 4),
                max_rows=getattr(settings, "ANALYSIS_REPLAY_BACKFILL_MAX_ROWS", 5000),
                persist=True,
                accuracy_min_sample=getattr(settings, "ANALYSIS_FORECAST_ACCURACY_MIN_SAMPLE", 5),
            )
        summary = {
            "generated": result.get("generated"),
            "inserted": result.get("inserted"),
            "by_symbol": result.get("by_symbol"),
            "ledger": result.get("ledger"),
        }
        log.info("scheduler: analysis_replay_backfill done: %s", summary)
        return result
    except Exception as e:
        log.exception("scheduler: analysis_replay_backfill failed: %s", e)
        return {"ok": False, "error": str(e)}


def job_analysis_quality_baseline():
    """Daily product-read integrity baseline for the demo portfolio.

    This runs the same driver-consultation path users see, persists the quality
    snapshot, and lets the existing owner-only integrity message path fan out
    Slack/email tasks for any repair the gate cannot complete itself.
    """
    if not getattr(settings, "ANALYSIS_QUALITY_BASELINE_ENABLED", True):
        return {"ok": True, "skipped": True, "reason": "analysis_quality_baseline_disabled"}
    log.info("scheduler: analysis_quality_baseline starting")
    try:
        from app.engines.drivers import forecast_ledger as FL
        result = FL.run_quality_baseline(
            _analysis_quality_symbols(),
            region="us",
            scope=getattr(settings, "ANALYSIS_QUALITY_BASELINE_SCOPE", "demo_portfolio"),
            include_tsm=getattr(settings, "ANALYSIS_QUALITY_BASELINE_INCLUDE_TSM", True),
            persist=True,
        )
        metrics = result.get("metrics") or {}
        summary = {
            "run_id": result.get("run_id"),
            "symbols": metrics.get("symbols"),
            "gate": metrics.get("gate"),
            "polish": metrics.get("polish"),
            "warnings": metrics.get("warnings"),
            "blockers": metrics.get("blockers"),
            "operator_attention": metrics.get("operator_attention"),
        }
        if result.get("ok"):
            log.info("scheduler: analysis_quality_baseline done: %s", summary)
        else:
            log.warning("scheduler: analysis_quality_baseline needs attention: %s", summary)
        return result
    except Exception as e:
        log.exception("scheduler: analysis_quality_baseline failed: %s", e)
        return {"ok": False, "error": str(e)}


def job_options_archive():
    """Top up the OPRA options put/call panel (options_day_signals) with the last few weeks of Polygon flat-file
    day-aggs, so the options-flow pod's forward track keeps accumulating at ZERO cost (Databento deep history is
    ~$600/GB -> not worth it; the free flat-file window slides forward, so we archive new days before they age
    out). Idempotent + resumable. Runs on the worker (holds the POLYGON_S3 creds)."""
    log.info("scheduler: starting options_archive")
    try:
        from app.evals.options_flatfile import archive_recent
        result = archive_recent(days_back=20)
        log.info("scheduler: options_archive done: %s", result)
    except Exception as e:
        log.exception("scheduler: options_archive failed: %s", e)


def job_amfi_nav_refresh():
    """Ingest AMFI's daily NAV dump for the Indian mutual fund universe.

    Feeds the PFIC calculator. AMFI publishes end-of-day, so this runs after the
    Indian market close with margin (14:00 UTC ~= 19:30 IST). History backfill
    stays a manual script — it walks years of windows and should not be on a
    timer."""
    log.info("scheduler: starting amfi_nav_refresh")
    try:
        from app.engines.amfi_nav import refresh_scheme_list
        result = refresh_scheme_list()
        log.info("scheduler: amfi_nav_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: amfi_nav_refresh failed: %s", e)


def job_consulted_decisions_snapshot():
    """Nightly: build occasions, snapshot positions, roll up the north star.

    Ordered deliberately. Positions are snapshotted BEFORE occasions are built,
    so an occasion carries the exposure that was true when it was surfaced —
    a position sold afterwards must not retroactively shrink the moment that
    caused the sale.
    """
    log.info("scheduler: starting consulted_decisions snapshot")
    try:
        from sqlalchemy import text as _t
        from app.db import get_engine
        from app.engines.position_history import snapshot as _snap
        from app.engines.occasions import build_for_user
        from app.engines.consulted_decisions import snapshot as _score

        with get_engine().connect() as conn:
            users = [r[0] for r in conn.execute(_t(
                "SELECT DISTINCT user_id FROM portfolio_positions "
                "WHERE user_id IS NOT NULL")).fetchall()]
            for uid in users:
                rows = conn.execute(_t(
                    "SELECT symbol, qty, mkt_value FROM portfolio_positions "
                    "WHERE user_id = :u"), {"u": uid}).fetchall()
                positions = [{"symbol": r[0], "qty": r[1], "mkt_value": r[2]}
                             for r in rows]
                _snap(conn, uid, positions)
                build_for_user(conn, uid, positions)
                _score(conn, uid)
            conn.commit()
        log.info("scheduler: consulted_decisions done for %d users", len(users))
    except Exception as e:
        log.exception("scheduler: consulted_decisions failed: %s", e)


def start_scheduler():
    global _scheduler
    if _scheduler is not None:
        return _scheduler

    # Instrument every Anthropic call on the worker so the autonomous pipeline
    # jobs (extraction, ETF verdicts, narratives, planner) are cost-attributed
    # in llm_usage — this is where the previously-untracked spend originates.
    try:
        from ..integrations.llm_usage import install_llm_usage_tracking
        install_llm_usage_tracking()
    except Exception:
        pass

    sched = BackgroundScheduler(timezone=settings.SCHEDULE_TZ)

    # Screener: DAILY 02:00 UTC. Upstream of universe_scorer (02:30),
    # analyst (03:00), forensic_signals (Sat 04:00), price_history_refresh,
    # and comps_engine. Previously weekly Sat 02:00, but the analyst
    # eligibility pipeline is daily and was reading stale screen_results
    # Mon–Fri. Keep misfire_grace_time generous so a briefly-slow machine
    # doesn't skip a run.
    sched.add_job(
        job_screener,
        CronTrigger(hour=2, minute=0),
        id="screener",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    # Nightly, after the close. Deliberately NOT intraday: an occasion that
    # appears while the user is watching is a ticker, and the cap exists to
    # stop this surface becoming one.
    sched.add_job(job_consulted_decisions_snapshot, CronTrigger(hour=23, minute=10),
                  id="consulted_decisions", replace_existing=True,
                  max_instances=1, coalesce=True)

    sched.add_job(
        job_doc_loader,
        CronTrigger(day_of_week="sun", hour=2, minute=0),
        id="doc_loader",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Forensic signals: weekly Saturday 04:00 UTC (after screener Saturday 02:00)
    sched.add_job(
        job_forensic_signals,
        CronTrigger(day_of_week="sat", hour=4, minute=0),
        id="forensic_signals",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Insider refresh (SEC Form 4): weekly Sunday 01:00 UTC
    sched.add_job(
        job_insider_refresh,
        CronTrigger(day_of_week="sun", hour=1, minute=0),
        id="insider_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # 13F institutional ownership (SEC EDGAR 13F-HR): weekly Sunday 02:10 UTC
    sched.add_job(
        job_institutional_refresh,
        CronTrigger(day_of_week="sun", hour=2, minute=10),
        id="institutional_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    sched.add_job(
        job_analyst,
        CronTrigger(hour=3, minute=0),  # daily at 03:00 UTC (was weekly Sunday only)
        id="analyst",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    # job_reallocator was a no-op stub (always returned skipped=True);
    # registration removed 2026-04-17. Function deleted below.

    # Keep external Phase-1 source caches warm for recommendation gating.
    sched.add_job(
        job_phase1_sources,
        CronTrigger(hour=1, minute=15),
        id="phase1_sources_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Run strict production validation after ingestion has landed.
    sched.add_job(
        job_production_validation,
        CronTrigger(hour=1, minute=45),
        id="production_validation",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Weekly: top up the OPRA options put/call panel so the options-flow pod's forward track keeps accruing
    # (zero-cost — Polygon flat-file window slides forward; Databento deep history is ~$600/GB, not worth it).
    sched.add_job(
        job_options_archive,
        CronTrigger(day_of_week="sun", hour=5, minute=30),
        id="options_archive",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    # --- Eval backfill pipeline (Option 1) ---
    # 0:30 AM: build backdated recommendations for the eval cohort.
    # Runs before outcomes materialisation at 2:05 so fresh recs have PIT
    # outcomes ready for that night's offline eval.
    sched.add_job(
        job_eval_recs_backfill,
        CronTrigger(hour=0, minute=30),
        id="eval_recs_backfill",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Shadow evals and outcomes materialisation run on live data.
    sched.add_job(
        job_eval_outcomes_materialize,
        CronTrigger(hour=2, minute=5),
        id="eval_outcomes_materialize",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    sched.add_job(
        job_eval_shadow_recommendation,
        CronTrigger(hour=2, minute=15),
        id="shadow_eval_recommendation",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    sched.add_job(
        job_eval_shadow_calibration,
        CronTrigger(hour=2, minute=25),
        id="shadow_eval_calibration",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Strict offline evals — use matured PIT outcomes only.
    # Run after outcomes materialisation has completed (scheduled 2:05 AM).
    sched.add_job(
        job_eval_offline_recommendation,
        CronTrigger(hour=3, minute=0),
        id="offline_eval_recommendation",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    sched.add_job(
        job_eval_offline_calibration,
        CronTrigger(hour=3, minute=15),
        id="offline_eval_calibration",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Predictive accuracy snapshot (daily 4:30 AM UTC — after all eval runs complete)
    sched.add_job(
        job_predictive_accuracy_snapshot,
        CronTrigger(hour=4, minute=30),
        id="predictive_accuracy_snapshot",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Strategy eval snapshot (daily 5:30 AM UTC — after analyst pipeline)
    sched.add_job(
        job_strategy_eval_snapshot,
        CronTrigger(hour=5, minute=30),
        id="strategy_eval_snapshot",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # ACC snapshot (daily 6 AM UTC) — per-user Authored-Conviction Coverage rollup
    # into acc_daily. Reads existing valuation_edits too (capture-before-surface).
    if settings.ACC_SNAPSHOT_ENABLED:
        sched.add_job(
            job_acc_snapshot,
            CronTrigger(hour=6, minute=0),
            id="acc_snapshot",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

    # Portfolio Review Agent (daily 6:50 AM UTC — offset from the crowded 6:00
    # slot). Holistic KEEP/REBALANCE/PIVOT verdict per active user, throttled +
    # capped. Ship-dark: gated by PORTFOLIO_REVIEW_JOB_ENABLED (default off).
    if settings.PORTFOLIO_REVIEW_JOB_ENABLED:
        sched.add_job(
            job_portfolio_review,
            CronTrigger(hour=6, minute=50),
            id="portfolio_review",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )

    # Top-Down market read (weekly Monday 10:30 UTC — free slot after the macro
    # jobs at 8:30/9:00/9:30/10:00). Ship-dark: MARKET_READ_JOB_ENABLED (off).
    if settings.MARKET_READ_JOB_ENABLED:
        sched.add_job(
            job_market_read,
            CronTrigger(day_of_week="mon", hour=10, minute=30),
            id="market_read",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )

    # Phase 1A: consensus estimates refresh (daily 6 AM UTC)
    sched.add_job(
        job_consensus_refresh,
        CronTrigger(hour=6, minute=0),
        id="consensus_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Level 1: per-symbol DCF assumption calibration — weekly Sunday 04:00 UTC.
    # Must run before comps_engine (05:00) and forward_model (06:00) so the
    # calibrated row is visible to the weekly DCF refresh.
    sched.add_job(
        job_assumption_refresh,
        CronTrigger(day_of_week="sun", hour=4, minute=0),
        id="assumption_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Level 4: calibration feedback loop — first day of each quarter at
    # 05:00 UTC, right before the first weekly assumption_refresh of the
    # quarter so the new bias table is visible when the calibrator runs.
    sched.add_job(
        job_calibration_feedback,
        CronTrigger(month="1,4,7,10", day=1, hour=5, minute=0),
        id="calibration_feedback",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Top-down Phase 1 — monthly macro outlook refresh.
    # First of each month at 04:00 UTC. FRED + GDPNow + derived YC. No-op
    # when MACRO_OUTLOOK_ENABLED is off.
    sched.add_job(
        job_macro_outlook_monthly,
        CronTrigger(day=1, hour=4, minute=0),
        id="macro_outlook_monthly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Macro overlay — daily spot-panel refresh.
    # Daily at 06:00 UTC (after FRED's typical 09:00 ET release). Pulls
    # ~25 indicators into the `macro_panel` table for live WACC + scenario
    # tilt overlays. No-op when MACRO_PANEL_REFRESH_ENABLED is off.
    sched.add_job(
        job_macro_panel_refresh,
        CronTrigger(hour=6, minute=0),
        id="macro_panel_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Macro Research Desk Phase 0a — long-term cycle/regime substrate.
    # History barely moves, so recompute episodes + transition matrix +
    # conditional base rates MONTHLY (1st of month, 07:00 UTC — after the
    # daily macro_panel refresh). No-op when MACRO_HISTORY_ENABLED is off.
    sched.add_job(
        job_macro_history,
        CronTrigger(day=1, hour=7, minute=0),
        id="macro_history",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Macro Research Desk Phase 0c — regime-conditional outcome table.
    # Forward return/vol by regime × sector/region/factor barely moves
    # month-to-month → recompute MONTHLY (1st of month, 07:30 UTC — after
    # macro_history, which builds the regime series this reuses). No-op when
    # MACRO_REGIME_OUTCOMES_ENABLED is off.
    sched.add_job(
        job_regime_outcomes,
        CronTrigger(day=1, hour=7, minute=30),
        id="regime_outcomes",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Macro Research Desk Phase 0b — long-run valuation mean-reversion anchors.
    # CAPE / earnings yield / ERP-by-regime vs their own long-run history barely
    # move month-to-month → recompute MONTHLY (1st of month, 08:00 UTC — after
    # macro_history + regime_outcomes, since ERP-by-regime reuses the regime
    # series). No-op when MACRO_VALUATION_ANCHORS_ENABLED is off.
    sched.add_job(
        job_valuation_anchors,
        CronTrigger(day=1, hour=8, minute=0),
        id="valuation_anchors",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Macro Research Desk Phase 0d — the Dawo Macro View (house thesis).
    # Sonnet-authored house macro view + variant-vs-consensus, grounded in the
    # 0a/0b/0c substrate. The substrate barely moves week-to-week, so author
    # WEEKLY (Monday 08:30 UTC — after the monthly substrate jobs, and on a
    # cadence that catches the live regime / forward consensus / geopolitics
    # drift). LLM-calling: no-ops the paid call (persists the deterministic
    # substrate view) when MACRO_VIEW_ENABLED is off.
    sched.add_job(
        job_macro_view,
        CronTrigger(day_of_week="mon", hour=8, minute=30),
        id="macro_view",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Macro Research Desk A2 — per-stock macro sensitivities (rate/fx/credit
    # betas). Sensitivities move slowly, so author WEEKLY (Monday 09:00 UTC —
    # after the substrate + house-view jobs). Feeds the A1 tilt magnitude and
    # the A3 macro-fit sensitivity clause.
    sched.add_job(
        job_macro_sensitivities,
        CronTrigger(day_of_week="mon", hour=9, minute=0),
        id="macro_sensitivities",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Macro Research Desk — composite froth/bubble score. Valuation + complacency
    # + breadth + (best-effort) leverage percentiles → one regime-aware 0–100
    # mania gauge feeding the house view's risk/variant. Long-history percentiles
    # barely move week-to-week → WEEKLY (Monday 09:30 UTC — after the substrate,
    # house-view, and sensitivities jobs). No-op when MACRO_FROTH_ENABLED is off.
    sched.add_job(
        job_macro_froth,
        CronTrigger(day_of_week="mon", hour=9, minute=30),
        id="macro_froth",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Macro Research Desk — regime-conditional tail / crash-risk model. Per-regime
    # left tail of forward returns (p05/p01/ES + in-regime max drawdown) PLUS the
    # all-history depression-scale worst case (full 1926+ Ken French series — the
    # 1929–32 crash). Long-history return distributions barely move week-to-week →
    # WEEKLY (Monday 10:00 UTC — after the substrate, house-view, sensitivities, and
    # froth jobs). Feeds the Dawo Macro View's risk read. No-op when
    # MACRO_TAIL_RISK_ENABLED is off.
    sched.add_job(
        job_macro_tail_risk,
        CronTrigger(day_of_week="mon", hour=10, minute=0),
        id="macro_tail_risk",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Dalio-engine — multi-country spine ingest + cycle state (Phases 0-1).
    # MONTHLY (2nd, 11:00 UTC — after the 1st's macro substrate jobs). The BIS
    # quarterly series only move ~4x/yr but CBPOL/CPI/fiscal/COFER are monthly-
    # or-faster, and the cycle-state seals demand ingest freshness <=7 days, so
    # ingest + state must run in the same job (they do).
    sched.add_job(
        job_macro_country_cycle_state,
        CronTrigger(day=2, hour=11, minute=0),
        id="macro_country_cycle_state",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # News/macro Phase 2 — regional ETF flow proxy.
    # Daily at 22:30 UTC (after US close + processing buffer). Pulls
    # SPY + 4 regional ETFs from Polygon, computes RS metrics, upserts
    # one row per region into `regional_flow_proxy`.
    sched.add_job(
        job_regional_flow_refresh,
        CronTrigger(hour=22, minute=30),
        id="regional_flow_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # News/macro Phase 4 — policy statements (central-bank speeches).
    # Every 6 hours (00:15, 06:15, 12:15, 18:15 UTC). Cheap to poll —
    # BIS RSS is small and Haiku classification only fires on new
    # entries. Throttled by dedupe via url_hash.
    sched.add_job(
        job_policy_refresh,
        CronTrigger(hour="0,6,12,18", minute=15),
        id="policy_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Top-down Phase 1 — quarterly forecast-source refresh.
    # 20th of Mar/Jun/Sep/Dec at 05:00 UTC, close enough to the FOMC SEP
    # release that the PDF is usually live. FOMC SEP + SPF + CBO. No-op
    # when MACRO_OUTLOOK_ENABLED is off.
    sched.add_job(
        job_macro_outlook_quarterly_sep,
        CronTrigger(month="3,6,9,12", day=20, hour=5, minute=0),
        id="macro_outlook_quarterly_sep",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Top-down Phase 2 — quarterly industry outlook synthesis.
    # 25th of Mar/Jun/Sep/Dec at 06:00 UTC — fires ~5 days after the SEP
    # cron so the macro_outlook table holds fresh central tendencies for
    # cycle-position context. ~25 Haiku 4.5 calls per run with prompt
    # caching, ~$50-75/run, hard-capped at the $100 quarterly budget via
    # circuit breaker. No-op when INDUSTRY_OUTLOOK_ENABLED is off.
    sched.add_job(
        job_industry_outlook_quarterly,
        CronTrigger(day=1, hour=6, minute=0),
        id="industry_outlook_monthly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Top-down Phase 4 — quarterly sector strategy synthesis.
    # 26th of Mar/Jun/Sep/Dec at 07:00 UTC, 24h after the industry cron so
    # the rollup has the freshest industry_outlook rows. ~11 sectors × ~$1-2
    # Haiku calls. No-op when SECTOR_STRATEGY_ENABLED is off.
    sched.add_job(
        job_sector_strategy_quarterly,
        CronTrigger(day=2, hour=7, minute=0),
        id="sector_strategy_monthly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Top-down Phase 5 — quarterly theme cascade synthesis.
    # 27th of Mar/Jun/Sep/Dec at 08:00 UTC, 24h after sector_strategy.
    # ~15 themes × Sonnet 4.6 trace, hard-capped at $60/quarter.
    # No-op when THEME_CASCADE_ENABLED is off.
    sched.add_job(
        job_theme_cascade_quarterly,
        CronTrigger(month="3,6,9,12", day=27, hour=8, minute=0),
        id="theme_cascade_quarterly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # News pipeline Phase A — 15-min market-hours raw news pull.
    # Runs every 15 minutes during US market hours (13:00-21:00 UTC ~=
    # 9:00am-4:30pm ET). Yahoo + GDELT + PR wires + Polygon news.
    # No-op when NEWS_INGESTION_ENABLED is off.
    sched.add_job(
        job_news_ingest_market_hours,
        CronTrigger(minute="*/15", hour="13-21"),
        id="news_ingest_market_hours",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # News pipeline Phase A — hourly off-hours raw news pull. Covers
    # the 22:00-12:59 UTC window (after-hours + overnight + pre-market)
    # at the slower 60-min cadence. No-op when NEWS_INGESTION_ENABLED
    # is off.
    sched.add_job(
        job_news_ingest_offhours,
        CronTrigger(minute="0", hour="0-12,22-23"),
        id="news_ingest_offhours",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # News pipeline Phase B — Haiku classification of pending news rows.
    # Fires 5 min after each ingestion cron (Phase A is at :00/:15/:30/:45)
    # so freshly-ingested rows get classified on the very next sweep.
    # No-op when NEWS_CLASSIFIER_ENABLED is off.
    sched.add_job(
        job_news_classify,
        CronTrigger(minute="5,20,35,50"),
        id="news_classify",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Item 1A risk factors — weekly Sunday 03:30 UTC. Scheduled before
    # assumption_refresh (04:00) so freshly-extracted risks are visible
    # to the calibrator on the same weekly sweep. No-op when the flag
    # is off.
    sched.add_job(
        job_risk_factors_refresh,
        CronTrigger(day_of_week="sun", hour=3, minute=30),
        id="risk_factors_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Item 7 MD&A + Item 1 Business opportunities — weekly Sunday
    # 03:40 UTC, between risk_factors_refresh (03:30) and
    # assumption_refresh (04:00). Symmetric counterpart that closes
    # the data asymmetry identified in the 2026-04-18 bull/bear
    # audit. No-op when OPPORTUNITIES_ENABLED is unset.
    sched.add_job(
        job_opportunities_refresh,
        CronTrigger(day_of_week="sun", hour=3, minute=40),
        id="opportunities_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # D6 V2 (2026-05-21) — risk-validity overlay refresh, three tiers:
    #   active_coverage → every 6h (4×/day)
    #   watching        → Mon 02:00 UTC weekly
    #   cold            → 1st of month 03:00 UTC
    # Each tier checks `next_due` per row before recomputing, so re-running
    # the job is idempotent and only burns Haiku calls on truly due rows.
    sched.add_job(
        job_risk_validity_active,
        CronTrigger(hour="*/6"),
        id="risk_validity_active",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    sched.add_job(
        job_risk_validity_watching,
        CronTrigger(day_of_week="mon", hour=2, minute=0),
        id="risk_validity_watching",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    sched.add_job(
        job_risk_validity_cold,
        CronTrigger(day=1, hour=3, minute=0),
        id="risk_validity_cold",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase 7.26/F1 — citation URL health check. Sun 04:10 UTC, runs
    # right after risk_factors (03:30) + opportunities (03:40) have
    # refreshed the source_url pool so we're validating the freshest
    # citations. HEAD-checks a 50-URL sample; alerts on >5% failure.
    sched.add_job(
        job_citation_health,
        CronTrigger(day_of_week="sun", hour=4, minute=10),
        id="citation_health",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase Q8d (2026-05-13) — daily forward-PE accuracy backtest at
    # 04:30 UTC. Scores LA rows that hit a 30d/90d/180d checkpoint
    # today (idempotent: each (symbol, la_run_ts, scenario, window)
    # is scored once). Aggregates surface on the founder dashboard.
    sched.add_job(
        job_forward_pe_backtest_daily,
        CronTrigger(hour=4, minute=30),
        id="forward_pe_backtest_daily",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase 6.1a — segment data refresh: pull product + geographic
    # segmentation from FMP for the universe; populate company_segments.
    # Sunday 03:50 UTC, slotted between opportunities_refresh (03:40)
    # and assumption_refresh (04:00) so the new segment historicals
    # are visible to the assumption_calibrator on the same nightly run.
    # No-op when SEGMENTS_ENGINE_ENABLED is unset.
    sched.add_job(
        job_segments_refresh,
        CronTrigger(day_of_week="sun", hour=3, minute=50),
        id="segments_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase 1 — weekly event-study reaction priors over active coverage.
    # Deterministic / ~$0; no-op when EVENT_STUDY_ENABLED is unset.
    sched.add_job(
        job_reaction_priors_refresh,
        CronTrigger(day_of_week="sun", hour=5, minute=10),
        id="reaction_priors_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase H4 follow-up — informational alternate-axis segment extraction.
    # Runs 30 min after job_segments_refresh so the skip-heuristic sees
    # fresh FMP reportable counts.
    sched.add_job(
        job_informational_segments_refresh,
        CronTrigger(day_of_week="sun", hour=4, minute=20),
        id="informational_segments_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase 3 — weekly independent-data refreshes (no-op unless the engines
    # are enabled). Free public APIs, deterministic, cached.
    sched.add_job(
        job_regulatory_refresh,
        CronTrigger(day_of_week="sun", hour=4, minute=40),
        id="regulatory_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    sched.add_job(
        job_alt_demand_refresh,
        CronTrigger(day_of_week="sun", hour=4, minute=50),
        id="alt_demand_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # B2.b — weekly DEF 14A proxy governance Haiku extraction (Sun 06:50).
    # Proxies file annually so weekly cadence catches new filings within
    # one week; idempotent via UNIQUE(symbol, accession_no).
    sched.add_job(
        job_proxy_governance_refresh,
        CronTrigger(day_of_week="sun", hour=6, minute=50),
        id="proxy_governance_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # B2.a — daily 13D / 13D-A activist filings search via EDGAR.
    sched.add_job(
        job_activist_refresh,
        CronTrigger(hour=6, minute=35),
        id="activist_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # B1.c — daily PDUFA calendar scrape. Pending FDA decisions are
    # binary catalysts for pharma; the agent needs them fresh.
    sched.add_job(
        job_pdufa_refresh,
        CronTrigger(hour=6, minute=20),
        id="pdufa_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # S3 — daily Haiku extraction of PDUFA dates from classified news
    # events. Runs 30 min after news ingestion completes so the day's
    # PDUFA-mention articles are already classified.
    sched.add_job(
        job_pdufa_news_extraction,
        CronTrigger(hour=7, minute=15),
        id="pdufa_news_extraction",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # B1.a — daily short-seller report scrape. Short reports drop any day
    # and frequently move stocks 20%+ in a single session, so we want them
    # in the LA's evidence-trail as soon as they're published.
    sched.add_job(
        job_short_seller_refresh,
        CronTrigger(hour=6, minute=5),
        id="short_seller_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # B2 — weekly ClinicalTrials.gov refresh for the pharma/biotech cohort.
    # Sector-gated inside the engine; non-pharma symbols are skipped without
    # API calls. Runs late Sunday so it's done by the Monday-morning batch.
    sched.add_job(
        job_clinical_trials_refresh,
        CronTrigger(day_of_week="sun", hour=5, minute=10),
        id="clinical_trials_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # B3.b — weekly energy macro panel refresh (Baker Hughes / EIA / OPEC).
    # Single global row per region; sector-gated at the briefing layer. Runs
    # Saturday 03:30 UTC so all three feeds have settled after Friday's
    # Baker Hughes release.
    sched.add_job(
        job_energy_macro_refresh,
        CronTrigger(day_of_week="sat", hour=3, minute=30),
        id="energy_macro_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Supply-chain extraction — monthly (1st of month, 03:00 UTC). Haiku-powered.
    sched.add_job(
        job_supply_chain_refresh,
        CronTrigger(day=1, hour=3, minute=0),
        id="supply_chain_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Superinvestor 13F refresh — weekly Sunday 02:10 UTC. Loops over curated
    # filers, diffs current vs prior 13F, upserts into superinvestor_holdings.
    sched.add_job(
        job_superinvestor_refresh,
        CronTrigger(day_of_week="sun", hour=2, minute=10),
        id="superinvestor_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Fund flow — daily after market close (22:30 UTC = 6:30pm ET).
    sched.add_job(
        job_fund_flow_refresh,
        CronTrigger(hour=22, minute=30),
        id="fund_flow_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # B3.a — weekly guidance consistency refresh. No external calls / LLM
    # cost; just reads earnings_transcript_signals + earnings_actuals.
    # Runs Sunday 04:15 UTC so transcripts + actuals updated earlier in
    # the week are picked up before the Monday-morning batch.
    sched.add_job(
        job_guidance_consistency_refresh,
        CronTrigger(day_of_week="sun", hour=4, minute=15),
        id="guidance_consistency_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # B3.c Phase 1 — daily article-text extractor (trafilatura). Sweeps
    # rows with short body_excerpt, fetches URLs, persists full_text.
    # Runs 04:30 UTC after morning news ingestion settles. No-op when
    # ARTICLE_EXTRACT_ENABLED=False.
    sched.add_job(
        job_article_extract_refresh,
        CronTrigger(hour=4, minute=30),
        id="article_extract_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Weekly realized-return backfill — fills verdict_outcomes as horizons
    # elapse. Read-only over price history; no external calls / cost.
    sched.add_job(
        job_verdict_outcomes_backfill,
        CronTrigger(day_of_week="sun", hour=5, minute=10),
        id="verdict_outcomes_backfill",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Expectations Engine Phase 0 — nightly forecast-ledger cycle (baseline
    # publication + incumbent sweep + proper-scoring resolution). Read-only
    # over existing tables, zero LLM cost, flag-gated off (XE_*) by default.
    # 05:40 UTC: after the previous market day's prices have settled.
    sched.add_job(
        job_forecast_resolution,
        CronTrigger(hour=5, minute=40),
        id="forecast_resolution",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Expectations Engine Phase 1 — weekly base-rate cohort recompute. Heavy
    # (walks the full company_facts history) so it runs weekly, Sundays 06:20
    # UTC, off the nightly path. Pure Python, zero LLM, flag-gated off
    # (XE_BASE_RATES_ENABLED). max_instances=1 so a long run never overlaps.
    sched.add_job(
        job_base_rate_rebuild,
        CronTrigger(day_of_week="sun", hour=6, minute=20),
        id="base_rate_rebuild",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Expectations Engine Phase 3 — nightly BURN-IN soak (the ~1-week repetition
    # leg, proving the unattended scheduled path over a small fixed tier).
    # DOUBLE-gated off by default (XE_ENGINE_BURNIN_NIGHTLY_ENABLED fires it,
    # XE_ENGINE_ENABLED persists). 04:10 UTC: after prices settle, before
    # forecast_resolution (05:40). max_instances=1 so a slow night never overlaps.
    sched.add_job(
        job_expectations_burnin_nightly,
        CronTrigger(hour=4, minute=10),
        id="expectations_burnin_nightly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Expectations Engine Phase 5 — nightly INTEGRITY MONITORS (anchor alarm +
    # entropy floor + coverage-autopilot read pass). Read-only over the ledger;
    # flag-gated off (XE_MONITORS_ENABLED). 05:10 UTC: after the burn-in (04:10)
    # writes the night's distributions, before forecast_resolution (05:40).
    sched.add_job(
        job_expectations_monitors,
        CronTrigger(hour=5, minute=10),
        id="expectations_monitors",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Analysis forecast ledger — resolve matured read-level trend and
    # price-requirement claims so calibration keeps moving even when a symbol
    # was not opened that day.
    sched.add_job(
        job_analysis_forecast_resolution,
        CronTrigger(hour=7, minute=0),
        id="analysis_forecast_resolution",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    # Historical replay — backfills resolved driver-trend examples from KPI
    # history so the calibration gate has sample size before live forecasts
    # naturally mature.
    sched.add_job(
        job_analysis_replay_backfill,
        CronTrigger(hour=7, minute=2),
        id="analysis_replay_backfill",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    # Product-read integrity baseline — daily pass over the public demo
    # portfolio using the exact consultation path the UI renders. If a read
    # degrades and self-repair cannot finish, owner-only Slack/email messages
    # carry the root cause and operator task.
    sched.add_job(
        job_analysis_quality_baseline,
        CronTrigger(hour=7, minute=5),
        id="analysis_quality_baseline",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    # Daily funnel-channel snapshot (shadow mode) — records which channel(s)
    # surface each symbol so per-channel realized returns are measurable even
    # with the funnel gate off. Deterministic channels free; Haiku gated.
    sched.add_job(
        job_candidate_channels_snapshot,
        CronTrigger(hour=6, minute=0),
        id="candidate_channels_snapshot",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Mid-tier Sonnet pre-screen — full LA on the candidate pool, ranked by
    # conviction so Opus runs on the Sonnet-best. No-op unless enabled; bounded
    # per run + accumulates. Long max runtime (full-LA × ~20).
    sched.add_job(
        job_sonnet_prescreen,
        CronTrigger(hour=1, minute=30),
        id="sonnet_prescreen",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # 2026-05-17 — daily subscription cleanup. Prunes orphan
    # user_subscriptions rows whose user_id no longer exists in
    # Supabase auth.users. Runs 04:50 UTC daily — late enough that
    # most user activity is overnight quiet, early enough to not
    # collide with morning data jobs.
    sched.add_job(
        job_subscription_cleanup,
        CronTrigger(hour=4, minute=50),
        id="subscription_cleanup",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase 7.33 — nightly split-history refresh. Daily cadence
    # ensures we pick up new splits within 24h of the ex-date.
    # Lands at 03:15 UTC — before segments (03:50) and well after
    # the scheduled screener (02:00), so FMP rate budgets don't
    # contend. Cost is trivial (~200 calls/night).
    sched.add_job(
        job_splits_refresh,
        CronTrigger(hour=3, minute=15),
        id="splits_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Earnings-call transcripts — daily 14:45 UTC (post most US market
    # open, after transcript providers typically index prior-day calls).
    # Engine internally skips symbols with an already-extracted latest
    # quarter, so a daily cadence mostly no-ops except right after
    # each symbol's earnings release. No-op when TRANSCRIPTS_ENABLED
    # is unset or no transcript provider key is configured.
    sched.add_job(
        job_transcripts_refresh,
        CronTrigger(hour=14, minute=45),
        id="transcripts_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase 3A: forward model (3-scenario DCF for active_coverage) — weekly Sunday 06:00 UTC
    sched.add_job(
        job_forward_model,
        CronTrigger(day_of_week="sun", hour=6, minute=0),
        id="forward_model",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase 2B: comps engine — weekly Sunday 05:00 UTC (after analyst, before forward model)
    sched.add_job(
        job_comps_engine,
        CronTrigger(day_of_week="sun", hour=5, minute=0),
        id="comps_engine",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase 7C: short book — weekly Sunday 07:00 UTC (after forward model)
    sched.add_job(
        job_short_book,
        CronTrigger(day_of_week="sun", hour=7, minute=0),
        id="short_book",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase 4A: earnings calendar refresh — daily 07:00 UTC
    sched.add_job(
        job_earnings_calendar_refresh,
        CronTrigger(hour=7, minute=0),
        id="earnings_calendar_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase 4A: earnings preview generation — daily 08:00 UTC
    sched.add_job(
        job_earnings_preview_generation,
        CronTrigger(hour=8, minute=0),
        id="earnings_preview_generation",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase 5B: event monitor — every 15 minutes (disabled by default; set EVENT_MONITOR_ENABLED=1)
    sched.add_job(
        job_event_monitor,
        "interval",
        minutes=15,
        id="event_monitor",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase 5A: catalyst extraction — weekly Sunday 07:30 UTC (after doc_loader at Sunday 02:00)
    sched.add_job(
        job_catalyst_extraction,
        CronTrigger(day_of_week="sun", hour=7, minute=30),
        id="catalyst_extraction",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase 6C: performance attribution — weekly Sunday 08:00 UTC (after factor exposure at 06:00)
    sched.add_job(
        job_attribution,
        CronTrigger(day_of_week="sun", hour=8, minute=0),
        id="attribution",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # User screener rankings — daily 02:00 UTC (after screener runs at ~01:00)
    sched.add_job(
        job_user_rankings_refresh,
        CronTrigger(hour=2, minute=0),
        id="user_rankings.refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Proactive advisor insights — daily 06:30 UTC
    if settings.ADVISOR_PROACTIVE_INSIGHTS_ENABLED:
        sched.add_job(
            job_advisor_insights,
            CronTrigger(hour="*/6", minute=30),
            id="advisor.insights",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

        # 2026-05-18 — intraday refresh during US market hours, Mon-Fri.
        # Three runs per session: 14:30, 17:30, 20:30 UTC (≈ 9:30am ET,
        # 12:30pm ET, 3:30pm ET). Same job body as the daily generator;
        # backend dedupe + per-(user, date, type, symbol) persistence
        # semantics mean dismissed / reacted rows survive intact.
        sched.add_job(
            job_advisor_insights_intraday,
            CronTrigger(day_of_week="mon-fri", hour="14,17,20", minute=30),
            id="advisor.insights.intraday",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

        # 2026-05-18 — daily email digest at 12:00 UTC. Gated behind
        # DIGEST_EMAIL_ENABLED env var (default off). Job runs every
        # day; the runtime no-op when DIGEST_EMAIL_ENABLED=0 so we can
        # ship the wiring before flipping the flag.
        sched.add_job(
            job_send_daily_digest,
            CronTrigger(day_of_week="mon", hour=12, minute=0),  # weekly Monday pulse
            id="advisor.insights.daily_digest",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        # Daily cadence — only reaches users who picked 'daily' in Settings →
        # Notifications (default 'weekly'). Same DIGEST_EMAIL_ENABLED gate.
        sched.add_job(
            job_send_brief_email_daily,
            CronTrigger(hour=12, minute=10),  # daily, just after the weekly slot
            id="advisor.insights.brief_email_daily",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

        sched.add_job(
            job_decision_review_reminders,
            CronTrigger(hour=6, minute=20),
            id="decisions.review_reminders",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

    # Morning Brief prebuild — 06:45 UTC daily (after advisor insights at 06:30)
    sched.add_job(
        job_morning_brief_prebuild,
        CronTrigger(hour=6, minute=45),
        id="morning_brief.prebuild",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Broker auto-sync — every 4 hours (10, 14, 18, 22 UTC)
    sched.add_job(
        job_broker_auto_sync,
        CronTrigger(hour="10,14,18,22", minute=0),
        id="broker.auto_sync",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Filing sentiment NLP — weekly Sunday 04:30 UTC (after doc_loader at 02:00)
    sched.add_job(
        job_filing_sentiment,
        CronTrigger(day_of_week="sun", hour=4, minute=30),
        id="filing_sentiment",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Price history refresh — daily 22:00 UTC (6pm ET, after US market close)
    sched.add_job(
        job_price_history_refresh,
        CronTrigger(hour=22, minute=0),
        id="price_history_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Expire stale actions — daily at 03:00 UTC
    sched.add_job(
        job_expire_stale_actions,
        CronTrigger(hour=3, minute=0),
        id="action.expire_stale",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # ── Demand-driven pipeline orchestrator ──────────────────────────────────
    # Runs every 15 min: checks which user-held symbols have stale data,
    # refreshes only what's needed. Replaces blind cron for data freshness.
    sched.add_job(
        job_orchestrated_refresh,
        "interval",
        minutes=15,
        id="orchestrated_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # --- Universe scoring: daily at 02:30 UTC (30 min after screener 02:00,
    # 30 min before analyst 03:00). Reads screen_results, writes universe_scores.
    sched.add_job(
        job_universe_scoring,
        CronTrigger(hour=2, minute=30),
        id="universe_scoring",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    # Phase 6A: factor exposure — weekly Sunday 06:00 UTC (after comps, before attribution)
    sched.add_job(
        job_factor_exposure,
        CronTrigger(day_of_week="sun", hour=6, minute=15),
        id="factor_exposure",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Signal degradation monitor — weekly Sunday 03:00 UTC
    sched.add_job(
        job_signal_monitor,
        CronTrigger(day_of_week="sun", hour=3, minute=0),
        id="signal_monitor",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Phase 7.15a — data_freshness reconciliation: weekly Sunday 02:00 UTC.
    # Deletes ghost rows for dropped-coverage symbols so the dashboard
    # staleness pill reports honest fresh_pct on the active universe.
    sched.add_job(
        job_reconcile_data_freshness_weekly,
        CronTrigger(day_of_week="sun", hour=2, minute=0),
        id="reconcile_data_freshness_weekly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    # Phase 7.14c — PIT backtest refresh: weekly Monday 05:00 UTC.
    # Re-runs the anchor grid (auto-extends with new monthly anchors),
    # re-matures realized forward returns. Idempotent upsert.
    sched.add_job(
        job_pit_backtest_weekly,
        CronTrigger(day_of_week="mon", hour=5, minute=0),
        id="pit_backtest_weekly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    # FX rate refresh — every 4 hours (for international holdings)
    sched.add_job(
        job_fx_rates_refresh,
        CronTrigger(hour="*/4", minute=10),
        id="fx_rates_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Trial expiry email check — daily at 9 AM UTC
    sched.add_job(
        job_trial_expiry_emails,
        CronTrigger(hour=9, minute=0),
        id="trial_expiry_emails",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Onboarding-incomplete reminder — hourly; idempotent (one email per user).
    sched.add_job(
        job_onboarding_reminder_emails,
        CronTrigger(minute=15),
        id="onboarding_reminder_emails",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Daily-computed implied ERP — feeds forward_model._compute_wacc.
    # 06:00 UTC = before NA market open; FRED has same-day yields by then.
    sched.add_job(
        job_compute_implied_erp,
        CronTrigger(hour=6, minute=0),
        id="compute_implied_erp",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Monthly per-symbol levered beta refresh (audit fix #3).
    # 1st of month, 04:30 UTC; ~30 seconds total for ~500 symbols.
    sched.add_job(
        job_refresh_symbol_betas,
        CronTrigger(day=1, hour=4, minute=30),
        id="refresh_symbol_betas",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    sched.add_job(
        job_refresh_mkt_values,
        CronTrigger(hour="*/4", minute=15),
        id="refresh_mkt_values",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Event-driven re-analysis — runs Lead Analyst on symbols with material
    # events queued by event_monitor / reanalysis_triggers (earnings, price
    # moves, filings, estimate revisions, rating changes). Capped at 50
    # symbols per run (~$3.50 max).
    #
    # Cadence split 2026-04-17: hourly during US market hours (~1h reaction
    # time for intraday events) + every 6h off-hours (overnight/weekend).
    # Combined fires per day ≈ 12 (up from 4 before intraday polling).
    sched.add_job(
        job_event_driven_reanalysis,
        CronTrigger(hour="13-21", minute=45, day_of_week="mon-fri"),
        id="event_driven_reanalysis_mh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    sched.add_job(
        job_event_driven_reanalysis,
        CronTrigger(hour="4,10,22", minute=45),
        id="event_driven_reanalysis_oh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    # Seal every freshly published verdict. Runs an hour after each
    # reanalysis window so it catches whatever those runs published, and
    # again nightly as a backstop. Idempotent and free — the cost of a
    # missed run is permanent, the cost of a redundant one is nothing.
    sched.add_job(
        job_seal_published_verdicts,
        CronTrigger(hour="5,11,14,23", minute=20),
        id="seal_published_verdicts",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Resolve forecasts whose fiscal years have closed and been filed.
    sched.add_job(
        job_resolve_forecast_assumptions,
        CronTrigger(day_of_week="sun", hour=6, minute=10),
        id="resolve_forecast_assumptions",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Net-new eligible symbols: every 6 hours. Offset +4h from event_driven so
    # the two never contend for analyst_research writes (was 30-min offset, which
    # caused 04:45–05:15 peak-hour contention). Detects symbols that became
    # eligible (new Pro holding, entered top 50) but have never been analyzed.
    # Capped at 20 per run.
    sched.add_job(
        job_lead_analyst_new_eligible,
        CronTrigger(hour="2,8,14,20", minute=15),
        id="lead_analyst_new_eligible",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    # ETF verdicts: weekly Saturday 09:00 UTC. ETF characteristics (holdings,
    # AUM, expense ratios) don't move day-to-day; daily was wasting ~180
    # Lead Analyst calls/week. Saturday 09:00 lands after the daily screener
    # (02:00) and universe_scorer (02:30) have settled.
    sched.add_job(
        job_etf_verdicts,
        CronTrigger(day_of_week="sat", hour=9, minute=0),
        id="etf_verdicts",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    # Lead Analyst calibration: weekly Sunday 09:00 UTC
    sched.add_job(
        job_lead_analyst_calibration,
        CronTrigger(day_of_week="sun", hour=9, minute=0),
        id="lead_analyst_calibration",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # analyst_research retention: daily 23:30 UTC, after all end-of-day writes.
    # Keeps last 30 days (ANALYST_RESEARCH_RETENTION_DAYS override). Four jobs
    # append to this table; without cleanup it grows unbounded.
    sched.add_job(
        job_analyst_research_cleanup,
        CronTrigger(hour=23, minute=30),
        id="analyst_research_cleanup",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    # Intraday price polling: every 15 min during US market hours (Mon–Fri,
    # 13:30–21:00 UTC). Job self-guards for off-hours so a misfire is a
    # no-op. Writes market_price_intraday → event_monitor compares to
    # yesterday's EOD close → events land within ~15 min of a big move.
    sched.add_job(
        job_intraday_price_poll,
        CronTrigger(hour="13-21", minute="*/15", day_of_week="mon-fri"),
        id="intraday_price_poll",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )

    # market_price_intraday retention: 7 days. Daily 23:35 UTC, 5 min after
    # analyst_research cleanup. Polling writes ~2500 rows/day; retention
    # keeps the table at ~17k rows steady-state.
    sched.add_job(
        job_market_price_intraday_cleanup,
        CronTrigger(hour=23, minute=35),
        id="market_price_intraday_cleanup",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    # IPO pipeline: calendar refresh (daily 06:00 UTC), S-1 extraction
    # (daily 07:00 UTC), IPO analyst batch (every 6h at :30).
    sched.add_job(
        job_ipo_calendar_refresh,
        CronTrigger(hour=6, minute=0),
        id="ipo_calendar_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    sched.add_job(
        job_s1_extraction,
        CronTrigger(hour=7, minute=0),
        id="s1_extraction",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    sched.add_job(
        job_ipo_analyst_batch,
        CronTrigger(hour="*/6", minute=30),
        id="ipo_analyst_batch",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    sched.add_job(
        job_s1_scanner,
        CronTrigger(hour=5, minute=30),
        id="s1_scanner",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    sched.add_job(
        job_amfi_nav_refresh,
        CronTrigger(hour=14, minute=15),
        id="amfi_nav_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    # Auto-provision eval cohort (idempotent)
    if os.getenv("EVAL_COHORT_AUTO_PROVISION", "1").lower() in ("1", "true", "yes"):
        try:
            from app.engines.eval_cohort_provision import ensure_eval_cohort_ready
            prov = ensure_eval_cohort_ready(region="us")
            log.info("scheduler: eval cohort ready: %s", prov)
        except Exception as e:
            log.warning("scheduler: eval cohort provision failed (non-fatal): %s", e)

    # A2-rev — quarterly-job catch-up. When the worker is down or
    # restarted across a quarterly fire window, APScheduler doesn't
    # backfill the missed fire (coalesce only collapses runs within a
    # single running session). The audit found sector_strategy +
    # theme_cascade tables empty for this exact reason — the March 26
    # 2026 quarterly fire was missed and the next isn't until June 26.
    # Check whether the most-recent row in each table is older than the
    # current quarter; if so, fire the job once on startup. Each engine
    # is idempotent (UPSERT on quarter key); double-firing is safe.
    if os.getenv("QUARTERLY_CATCHUP_ENABLED", "1").lower() in ("1", "true", "yes"):
        try:
            _quarterly_catchup_on_startup()
        except Exception as e:
            log.warning("scheduler: quarterly catchup failed (non-fatal): %s", e)

    sched.start()
    _scheduler = sched

    log.info(
        "Scheduler started (weekly core jobs + daily phase1 ingestion/validation"
        " + eval backfill pipeline + shadow/offline evals + broker auto-sync"
        " + demand-driven orchestrated refresh every 15 min"
        " + weekly signal degradation monitor)."
    )
    return sched
