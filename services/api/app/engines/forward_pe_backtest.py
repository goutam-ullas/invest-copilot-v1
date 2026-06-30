"""Phase Q8d (2026-05-13) — Forward-PE backtest engine.

Scores how accurate each LA run's chosen `forward_pe.multiple` was
relative to the realized market forward-PE N days later. Persists
one row per (symbol, la_run_ts, scenario, window) to
`forward_pe_backtest_runs`. Surfaces aggregates on the founder
dashboard for manual review.

Design mirrors the existing `llm_judge_scores` (Phase 7.12c) and
`pit_backtest_runs` (Phase 7.14b) engines — same shape, idempotent
inserts, graceful absence on missing data.

Scoring formula
---------------
For each LA row with `per_scenario_assumptions.<scen>.forward_pe.multiple`:

  agent_multiple    = persisted value
  realized_multiple = market_price_daily.close@(T+N) / consensus_estimates.eps_est_mean
  relative_error    = |agent − realized| / max(realized, 1)

A Haiku judge then narrates a 1-5 score interpreting whether the
agent's rationale + citations defensibly justify the chosen multiple
given the realized outcome. The narrative score is cheap (~$0.001/run)
and gives ops a one-glance "did the agent make a defensible call?"
indicator alongside the raw numeric error.

Checkpoints: 30d, 90d, 180d. The daily cron picks up LA rows that
hit one of those today (idempotent via the unique constraint).
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# Feature flag — let ops disable the scoring job without redeploy.
FORWARD_PE_BACKTEST_ENABLED = os.getenv(
    "FORWARD_PE_BACKTEST_ENABLED", "1",
).lower() in {"1", "true", "yes"}

# Haiku model used for the narrative score. Same family as
# risk_factors_engine + opportunities_engine for cost consistency.
FORWARD_PE_BACKTEST_MODEL = os.getenv(
    "FORWARD_PE_BACKTEST_MODEL", "claude-haiku-4-5",
)

# Scoring checkpoints (days post-LA-run when we evaluate accuracy).
#
# Q8d-followup (2026-05-13): added 7d as an early-indicator checkpoint
# because the LA pipeline launched in mid-April 2026 — no rows have
# accrued past the 30d checkpoint yet. 7d gives the dashboard
# immediate signal on rationale quality + obvious multiple misses,
# while 30/90/180 carry the main accuracy story as data accrues.
CHECKPOINTS = (7, 30, 90, 180)

# When the relative error exceeds this, the row counts as a "miss"
# in the dashboard's worst-offender ranking.
MISS_THRESHOLD = 0.30

# Hard cap on rows scored per daily job. Prevents runaway cost on
# universe re-sweeps; backfill script uses its own larger cap.
DAILY_JOB_CAP = int(os.getenv("FORWARD_PE_BACKTEST_DAILY_CAP", "200"))


_JUDGE_SYSTEM_PROMPT = """You evaluate the rationale + peer citations supporting a Lead Analyst's choice of forward P/E multiple.

You will see:
- The symbol + sector
- The scenario (bear / base / bull)
- The agent's chosen multiple, rationale, peer citations
- The market consensus forward PE at the time of analysis
- The realized market forward PE N days later (ground truth)

Score the agent's choice on a 1-5 scale considering BOTH:
  1. Quantitative accuracy: how close is `agent_multiple` to `realized_multiple`?
  2. Reasoning quality: does the rationale + citations defensibly justify a multiple far from peers (if it IS far from peers)?

Scoring guide:
  5 = Excellent — multiple within 10% of realized AND rationale cites verifiable peers / structural diff
  4 = Good — multiple within 20% of realized OR rationale defensible despite wider miss
  3 = Acceptable — multiple within 30% OR rationale partially defensible
  2 = Weak — multiple >30% off AND rationale vague / boilerplate
  1 = Poor — multiple >50% off OR rationale references unsupportable peers

Output JSON only."""

_JUDGE_SCHEMA = {
    "score": "integer 1-5",
    "rationale": "1-3 sentences explaining the score",
}


def _has_table(table_name: str, conn) -> bool:
    if conn.engine.dialect.name == "sqlite":
        r = conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=:t"
        ), {"t": table_name}).fetchone()
    else:
        r = conn.execute(text(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema='public' AND table_name=:t LIMIT 1"
        ), {"t": table_name}).fetchone()
    return bool(r)


def _fetch_realized_multiple(
    conn, symbol: str, region: str, target_ts: datetime,
    *,
    eps_at_la_run: Optional[float] = None,
) -> tuple[Optional[float], Optional[float], Optional[float]]:
    """Return (realized_multiple, close_at_T_plus_N, eps_used_for_pe)
    or (None, None, None) if either side is unavailable. Uses the
    market_price_daily close on/near `target_ts`.

    Q8a-followup (2026-05-13) — accepts `eps_at_la_run` as the
    period-matched EPS basis. When present, the realized PE is
    computed as `close@T+N / eps_at_la_run` (apples-to-apples with
    the agent's chosen multiple, which was set against the same EPS
    estimate). When absent (legacy rows pre-Q8a-followup), falls
    back to today's eps_est_mean — the original behavior that
    produced inflated realized PEs for symbols whose forward EPS
    has drifted since the LA ran."""
    # Market price close on or just before target_ts.
    # `target_ts` is bound as ISO string explicitly — SQLite's default
    # datetime-binding uses `str(dt)` (space separator) which compares
    # unequally to ISO-stored values (T separator) in string mode.
    # Postgres TIMESTAMPTZ tolerates both forms; SQLite tests would
    # silently return zero rows without this normalization.
    target_iso = (
        target_ts.isoformat() if hasattr(target_ts, "isoformat") else str(target_ts)
    )
    r = conn.execute(text("""
        SELECT close FROM market_price_daily
        WHERE symbol = :s AND region = :r AND ts <= :t
        ORDER BY ts DESC LIMIT 1
    """), {"s": symbol, "r": region, "t": target_iso}).fetchone()
    if not r or r[0] is None:
        return (None, None, None)
    try:
        close_at_target = float(r[0])
    except (TypeError, ValueError):
        return (None, None, None)
    if close_at_target <= 0:
        return (None, None, None)

    # Forward EPS — prefer the period-matched value persisted at LA-run
    # time (Q8a-followup). Falls back to today's eps_est_mean for legacy
    # rows that predate the field.
    eps_fwd: Optional[float] = None
    if eps_at_la_run is not None:
        try:
            _eps = float(eps_at_la_run)
            if _eps > 0:
                eps_fwd = _eps
        except (TypeError, ValueError):
            pass
    if eps_fwd is None:
        r = conn.execute(text("""
            SELECT eps_est_mean FROM consensus_estimates
            WHERE symbol = :s AND region = :r
              AND eps_est_mean IS NOT NULL AND eps_est_mean > 0
              AND period_end > :t
            ORDER BY period_end ASC LIMIT 1
        """), {"s": symbol, "r": region, "t": target_ts.date().isoformat()}).fetchone()
        if not r or r[0] is None:
            return (None, None, None)
        try:
            eps_fwd = float(r[0])
        except (TypeError, ValueError):
            return (None, None, None)
        if eps_fwd <= 0:
            return (None, None, None)

    realized_multiple = round(close_at_target / eps_fwd, 2)
    return (realized_multiple, close_at_target, eps_fwd)


def _call_haiku_judge(
    symbol: str,
    sector: str | None,
    scenario: str,
    agent_multiple: float,
    rationale: str,
    citations: list[Any],
    market_at_la: Optional[float],
    realized_multiple: float,
    window_days: int,
) -> tuple[Optional[int], Optional[str]]:
    """Return (score, rationale) from the Haiku judge. Returns
    (None, None) on any failure — quantitative error still persists."""
    try:
        from ..integrations.openai_llm import complete_json
    except Exception as e:
        log.debug("forward_pe_backtest: openai_llm unavailable: %s", e)
        return (None, None)

    relative_error = abs(agent_multiple - realized_multiple) / max(realized_multiple, 1)

    user_prompt = (
        f"Symbol: {symbol}\n"
        f"Sector: {sector or 'Unknown'}\n"
        f"Scenario: {scenario}\n"
        f"Agent's chosen multiple: {agent_multiple:.1f}x\n"
        f"Rationale: {rationale or '(none)'}\n"
        f"Peer citations: {json.dumps(citations) if citations else '(none)'}\n"
        f"Market consensus PE at LA-run time: "
        f"{market_at_la:.1f}x" if market_at_la else "(not recorded)\n"
        f"Realized market PE {window_days}d later: {realized_multiple:.1f}x\n"
        f"Quantitative relative error: {relative_error:.1%}\n\n"
        "Score this choice 1-5 per the guide. Output JSON only."
    )

    try:
        raw = complete_json(
            "forward_pe_backtest",
            system=_JUDGE_SYSTEM_PROMPT,
            user=user_prompt,
            schema_hint=_JUDGE_SCHEMA,
            model=FORWARD_PE_BACKTEST_MODEL,
        )
        if not isinstance(raw, dict):
            return (None, None)
        score = raw.get("score")
        rationale_out = raw.get("rationale")
        try:
            score = int(score) if score is not None else None
            if score is not None:
                score = max(1, min(5, score))  # clamp
        except (TypeError, ValueError):
            score = None
        return (score, str(rationale_out) if rationale_out else None)
    except Exception as e:
        log.debug("forward_pe_backtest: judge call failed for %s: %s", symbol, e)
        return (None, None)


def score_la_row(
    symbol: str,
    la_run_ts: datetime,
    *,
    region: str = "us",
    windows: tuple[int, ...] = CHECKPOINTS,
    skip_judge: bool = False,
) -> dict[str, Any]:
    """Score a single LA row at each checkpoint window. Idempotent
    via the unique index on (symbol, la_run_ts, scenario, window).

    Returns a structured result with one entry per (scenario, window)
    actually scored. Skips windows that haven't elapsed yet OR that
    already have a row in forward_pe_backtest_runs.
    """
    if not FORWARD_PE_BACKTEST_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    sym = symbol.strip().upper()
    out: list[dict[str, Any]] = []
    now_utc = datetime.now(timezone.utc)

    eng = get_engine()
    with eng.connect() as conn:
        # Load the LA row's per_scenario_assumptions + sector.
        row = conn.execute(text("""
            SELECT checklist_json, region
            FROM analyst_research
            WHERE symbol = :s AND run_ts = :t
              AND model_version = 'lead_analyst:v1'
            LIMIT 1
        """), {"s": sym, "t": la_run_ts}).fetchone()
        if not row:
            return {"ok": True, "skipped": True, "reason": "la_row_not_found",
                    "symbol": sym, "la_run_ts": la_run_ts.isoformat()}
        checklist_raw = row[0]
        row_region = row[1] or region
        try:
            checklist = (
                checklist_raw if isinstance(checklist_raw, dict)
                else json.loads(checklist_raw or "{}")
            )
        except Exception:
            checklist = {}
        psa = checklist.get("per_scenario_assumptions") or {}
        if not isinstance(psa, dict):
            return {"ok": True, "skipped": True,
                    "reason": "no_per_scenario_assumptions", "symbol": sym}

        # Q8a-followup (2026-05-13) — period-matched EPS basis. When
        # the LA row was persisted with `consensus_eps_at_la_run`,
        # use that for the realized-PE calc so we compare like-for-like
        # against the agent's chosen multiple (which was set against
        # that same EPS estimate at LA-run time). Legacy rows lacking
        # this field fall back to today's eps_est_mean inside
        # `_fetch_realized_multiple`.
        eps_at_la_run = checklist.get("consensus_eps_at_la_run")
        if eps_at_la_run is not None:
            try:
                eps_at_la_run = float(eps_at_la_run)
                if eps_at_la_run <= 0:
                    eps_at_la_run = None
            except (TypeError, ValueError):
                eps_at_la_run = None

        # Sector (for the Haiku judge prompt) — look up from
        # screen_results or symbol_lifecycle. Cheap if not found.
        sector = None
        try:
            sr = conn.execute(text(
                "SELECT sector FROM screen_results WHERE symbol = :s "
                "ORDER BY run_ts DESC NULLS LAST LIMIT 1"
            ), {"s": sym}).fetchone()
            sector = sr[0] if sr else None
        except Exception:
            pass

        for scenario in ("bear", "base", "bull"):
            scen = psa.get(scenario)
            if not isinstance(scen, dict):
                continue
            fpe = scen.get("forward_pe")
            if not isinstance(fpe, dict):
                continue
            agent_mult = fpe.get("multiple")
            if agent_mult is None:
                continue
            try:
                agent_mult = float(agent_mult)
            except (TypeError, ValueError):
                continue
            market_at_la = fpe.get("market_multiple_at_persist")
            if market_at_la is not None:
                try:
                    market_at_la = float(market_at_la)
                except (TypeError, ValueError):
                    market_at_la = None
            rationale = fpe.get("rationale") or ""
            citations = fpe.get("evidence_citations") or []

            for window in windows:
                target_ts = la_run_ts + timedelta(days=window)
                if target_ts > now_utc:
                    continue  # window hasn't elapsed
                # Idempotent skip: row already exists for this tuple
                existing = conn.execute(text("""
                    SELECT 1 FROM forward_pe_backtest_runs
                    WHERE symbol = :s AND la_run_ts = :t
                      AND scenario = :sc AND realized_window_days = :w
                    LIMIT 1
                """), {"s": sym, "t": la_run_ts, "sc": scenario,
                       "w": window}).fetchone()
                if existing:
                    continue

                # Compute realized multiple (period-matched EPS when
                # available — see eps_at_la_run resolution above).
                realized, close_at_target, eps_at_target = _fetch_realized_multiple(
                    conn, sym, row_region, target_ts,
                    eps_at_la_run=eps_at_la_run,
                )
                if realized is None:
                    out.append({
                        "scenario": scenario, "window": window,
                        "skipped": "no_realized_data",
                    })
                    continue
                relative_error = round(
                    abs(agent_mult - realized) / max(realized, 1), 4,
                )

                # Haiku judge — optional
                judge_score = None
                judge_rationale = None
                if not skip_judge:
                    judge_score, judge_rationale = _call_haiku_judge(
                        sym, sector, scenario, agent_mult, rationale,
                        citations, market_at_la, realized, window,
                    )

                metadata = {
                    "close_at_target": close_at_target,
                    "eps_fwd_used": eps_at_target,
                    "rationale": rationale,
                    "citations": citations,
                }
                out.append({
                    "scenario": scenario,
                    "window": window,
                    "agent_multiple": agent_mult,
                    "market_at_la": market_at_la,
                    "realized_multiple": realized,
                    "relative_error": relative_error,
                    "judge_score": judge_score,
                    "judge_rationale": judge_rationale,
                })
                # Persist via begin_nested for safety
                try:
                    with conn.begin_nested():
                        conn.execute(text("""
                            INSERT INTO forward_pe_backtest_runs (
                                symbol, region, la_run_ts, scenario,
                                agent_multiple, market_multiple_at_la,
                                realized_multiple, realized_window_days,
                                relative_error, judge_score, judge_rationale,
                                metadata_json
                            ) VALUES (
                                :sym, :reg, :t, :sc,
                                :agent, :market, :realized, :w,
                                :err, :jscore, :jrat, :meta
                            )
                        """), {
                            "sym": sym, "reg": row_region, "t": la_run_ts,
                            "sc": scenario, "agent": agent_mult,
                            "market": market_at_la, "realized": realized,
                            "w": window, "err": relative_error,
                            "jscore": judge_score, "jrat": judge_rationale,
                            "meta": json.dumps(metadata, default=str),
                        })
                    conn.commit()
                except Exception as e:
                    log.warning(
                        "forward_pe_backtest: insert failed sym=%s "
                        "scen=%s w=%s err=%s",
                        sym, scenario, window, e,
                    )

    return {"ok": True, "symbol": sym, "la_run_ts": la_run_ts.isoformat(),
            "scored": out}


def run_daily_score_job(region: str = "us", limit: int = DAILY_JOB_CAP) -> dict:
    """Daily cron entry point. Scores LA rows whose run_ts hit a
    checkpoint (30d / 90d / 180d) today.

    Returns aggregate counters for observability.
    """
    if not FORWARD_PE_BACKTEST_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    now_utc = datetime.now(timezone.utc)
    rows_scored = 0
    rows_skipped = 0
    rows_failed = 0

    # For each checkpoint window, find LA rows whose la_run_ts is in
    # the window [now - (window+1)d, now - window d] and that we
    # haven't scored at that window yet.
    eng = get_engine()
    with eng.connect() as conn:
        if not _has_table("forward_pe_backtest_runs", conn):
            return {"ok": False, "error": "backtest_table_missing"}

        for window in CHECKPOINTS:
            lower = now_utc - timedelta(days=window + 1)
            upper = now_utc - timedelta(days=window)
            try:
                rows = conn.execute(text("""
                    SELECT DISTINCT symbol, run_ts FROM analyst_research
                    WHERE region = :r
                      AND model_version = 'lead_analyst:v1'
                      AND run_ts >= :lo AND run_ts < :hi
                    ORDER BY run_ts DESC
                    LIMIT :lim
                """), {"r": region, "lo": lower, "hi": upper,
                       "lim": limit}).fetchall()
            except Exception as e:
                log.warning("forward_pe_backtest: window=%dd query failed: %s",
                            window, e)
                continue

            for sym, la_ts in rows:
                try:
                    result = score_la_row(
                        sym, la_ts, region=region, windows=(window,),
                    )
                    if result.get("scored"):
                        rows_scored += len(result["scored"])
                    else:
                        rows_skipped += 1
                except Exception as e:
                    log.warning(
                        "forward_pe_backtest: score_la_row(%s, %s, %dd) failed: %s",
                        sym, la_ts, window, e,
                    )
                    rows_failed += 1

    return {
        "ok": True, "rows_scored": rows_scored,
        "rows_skipped": rows_skipped, "rows_failed": rows_failed,
        "checkpoint_windows": list(CHECKPOINTS),
    }


def run_backfill(
    region: str = "us",
    days_back: int = 180,
    limit: int = 500,
    skip_judge: bool = False,
) -> dict:
    """One-shot backfill: score every LA row in the last `days_back`
    days at any elapsed checkpoint. Use with `skip_judge=True` for a
    cheap quantitative-only backfill before paying for the Haiku
    judge call on every row.

    Idempotent — re-running will skip rows already scored at the
    same (scenario, window) tuple.
    """
    if not FORWARD_PE_BACKTEST_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)
    rows_scored = 0
    rows_skipped = 0
    rows_failed = 0

    eng = get_engine()
    with eng.connect() as conn:
        if not _has_table("forward_pe_backtest_runs", conn):
            return {"ok": False, "error": "backtest_table_missing"}
        rows = conn.execute(text("""
            SELECT DISTINCT symbol, run_ts FROM analyst_research
            WHERE region = :r
              AND model_version = 'lead_analyst:v1'
              AND run_ts >= :cutoff
            ORDER BY run_ts DESC
            LIMIT :lim
        """), {"r": region, "cutoff": cutoff, "lim": limit}).fetchall()

    for sym, la_ts in rows:
        try:
            result = score_la_row(
                sym, la_ts, region=region, skip_judge=skip_judge,
            )
            if result.get("scored"):
                rows_scored += len(result["scored"])
            else:
                rows_skipped += 1
        except Exception as e:
            log.warning(
                "forward_pe_backtest: backfill score_la_row(%s, %s) failed: %s",
                sym, la_ts, e,
            )
            rows_failed += 1

    return {
        "ok": True, "rows_scored": rows_scored,
        "rows_skipped": rows_skipped, "rows_failed": rows_failed,
        "days_back": days_back, "limit": limit,
    }


def aggregate_recent(days: int = 30, region: str = "us") -> dict[str, Any]:
    """Build the dashboard-facing aggregate. Mirrors the response
    shape of `ops_llm_judge_recent` / `ops_pit_backtest_recent` so
    the founder dashboard pattern stays consistent.
    """
    days = max(1, min(int(days or 30), 365))
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    eng = get_engine()
    with eng.connect() as conn:
        if not _has_table("forward_pe_backtest_runs", conn):
            return {"ok": True, "skipped": True,
                    "reason": "forward_pe_backtest_runs missing",
                    "days": days, "n_scored": 0}

        rows = conn.execute(text("""
            SELECT symbol, scenario, agent_multiple, market_multiple_at_la,
                   realized_multiple, realized_window_days, relative_error,
                   judge_score, judge_rationale, la_run_ts, run_ts
            FROM forward_pe_backtest_runs
            WHERE region = :r AND run_ts >= :cutoff
            ORDER BY run_ts DESC
            LIMIT 5000
        """), {"r": region, "cutoff": cutoff}).fetchall()

    if not rows:
        return {"ok": True, "skipped": True, "reason": "no_rows_in_window",
                "days": days, "n_scored": 0}

    n_scored = len(rows)
    errors = [float(r[6]) for r in rows if r[6] is not None]
    judge_scores = [int(r[7]) for r in rows if r[7] is not None]

    mean_abs_error = (
        sum(errors) / len(errors) if errors else None
    )
    mean_judge_score = (
        sum(judge_scores) / len(judge_scores) if judge_scores else None
    )

    # Worst offenders — top 10 by |relative_error| (descending)
    worst = sorted(
        [r for r in rows if r[6] is not None],
        key=lambda r: -float(r[6]),
    )[:10]
    worst_payload = [
        {
            "symbol": r[0], "scenario": r[1],
            "agent_multiple": float(r[2]),
            "market_at_la": float(r[3]) if r[3] is not None else None,
            "realized_multiple": float(r[4]) if r[4] is not None else None,
            "window_days": int(r[5]),
            "relative_error": float(r[6]),
            "judge_score": int(r[7]) if r[7] is not None else None,
            "judge_rationale": r[8],
            "la_run_ts": r[9].isoformat() if hasattr(r[9], "isoformat") else str(r[9]),
        }
        for r in worst
    ]

    # Best rationale — judge_score = 5
    best = [
        {
            "symbol": r[0], "scenario": r[1],
            "agent_multiple": float(r[2]),
            "realized_multiple": float(r[4]) if r[4] is not None else None,
            "relative_error": float(r[6]) if r[6] is not None else None,
            "judge_score": int(r[7]),
            "judge_rationale": r[8],
            "la_run_ts": r[9].isoformat() if hasattr(r[9], "isoformat") else str(r[9]),
        }
        for r in rows if r[7] is not None and int(r[7]) == 5
    ][:10]

    # Distribution buckets for the error histogram
    buckets = {"<10%": 0, "10-20%": 0, "20-30%": 0, "30-50%": 0, ">50%": 0}
    for e in errors:
        if e < 0.10:
            buckets["<10%"] += 1
        elif e < 0.20:
            buckets["10-20%"] += 1
        elif e < 0.30:
            buckets["20-30%"] += 1
        elif e < 0.50:
            buckets["30-50%"] += 1
        else:
            buckets[">50%"] += 1

    # Scoring runs by window (helps surface coverage gaps —
    # e.g. "only 5 rows scored at 180d so far")
    by_window: dict[int, int] = {}
    for r in rows:
        w = int(r[5])
        by_window[w] = by_window.get(w, 0) + 1

    return {
        "ok": True,
        "days": days,
        "n_scored": n_scored,
        "n_judged": len(judge_scores),
        "mean_abs_error": round(mean_abs_error, 4) if mean_abs_error else None,
        "mean_judge_score": round(mean_judge_score, 2) if mean_judge_score else None,
        "miss_rate": round(
            sum(1 for e in errors if e > MISS_THRESHOLD) / len(errors), 4,
        ) if errors else None,
        "error_buckets": buckets,
        "by_window": by_window,
        "worst_offenders": worst_payload,
        "best_rationale": best,
    }
