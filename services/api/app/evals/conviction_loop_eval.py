"""
conviction_loop_eval.py — Phase 2 eval dimension for the ACC north star.

The rest of the eval suite grades the *Answer* (Lead Analyst output quality).
This module grades the **conviction loop** — Answer → Capture → Revisit →
Compound — i.e. the quality of the user-authored artifacts that make up
Authored-Conviction Coverage (ACC), plus Dawo's contribution to them.

Four service-level evals (read `examined_conviction` + `acc_daily`, no LLM):

  1. eval_revisit_falsifiability  — are the USER's revisit conditions testable?
       Reuses the falsifier_quality 0-3 scorer on
       `examined_conviction.revisit_condition`. One falsifiability bar across
       the loop (Dawo's caveats AND the user's revisit conditions).
  2. eval_capture_grounding       — Guardrail B (anti-hollow): every capture has
       a non-empty `reason`, and the median `grounded_signals` clears a floor.
  3. eval_price_trigger_discipline — Guardrail A (anti-reactivity): the share of
       counted artifacts whose provenance is a price move stays under the
       ceiling. The load-bearing ACC mechanic — a price-trim never counts.
  4. eval_acc_snapshot_health     — is the nightly `acc_daily` rollup alive
       (producing recent rows), and what is the cohort-median ACC.

Pre-launch these run on thin data. Rather than fail on low n (which would read
as a defect), each eval SKIPS below a minimum-sample floor — the same
"warming / log-only until matured" treatment the predictive dimension gets.
A skipped eval scores neutral in the holistic runner and is not a blocker.

All evals return the standard shape: {ok, passed, metrics, failures, skipped?}.
Never raise.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from .falsifier_quality import score_caveat

log = logging.getLogger(__name__)

__all__ = [
    "eval_revisit_falsifiability",
    "eval_capture_grounding",
    "eval_price_trigger_discipline",
    "eval_acc_snapshot_health",
    "run_conviction_loop_evals",
]

# Trailing window for capture-based evals — mirror the ACC engine so the eval
# reads the same population the north-star metric counts.
_ACC_WINDOW_DAYS = int(os.getenv("ACC_WINDOW_DAYS", "90"))

# Minimum-sample floors: below these the eval is "warming" (skips, not fails).
_MIN_REVISIT_CONDITIONS = int(os.getenv("EVAL_CONVICTION_MIN_CONDITIONS", "8"))
_MIN_CAPTURES = int(os.getenv("EVAL_CONVICTION_MIN_CAPTURES", "8"))
_MIN_COUNTED_ARTIFACTS = int(os.getenv("EVAL_CONVICTION_MIN_COUNTED", "8"))

# Thresholds (match the ACC spec's guardrails).
_FALSIFIABILITY_MEDIAN = 2.0     # median caveat score (0-3); >=2 has a real threshold
_GROUNDING_FLOOR = 1             # median grounded_signals per capture (brake B)
_PRICE_TRIGGER_CEILING = 0.35    # max share of counted artifacts that are price-provenance (brake A)
_ACC_SNAPSHOT_MAX_AGE_DAYS = 2   # acc_daily must have a row this recent (job alive)

# The counted-artifact gate — identical to the ACC numerator's price-trigger
# gate. A price-triggered examination counts only as a reasoned hold/add.
_COUNTED_GATE = "(trigger_provenance <> 'price' OR stance_action IN ('hold','add'))"


def _window_cutoff_iso() -> str:
    return (datetime.now(timezone.utc) - timedelta(days=_ACC_WINDOW_DAYS)).isoformat()


def _median(nums: list[float]) -> float:
    if not nums:
        return 0.0
    s = sorted(nums)
    n = len(s)
    mid = n // 2
    return float(s[mid]) if n % 2 else (s[mid - 1] + s[mid]) / 2.0


def _skip(reason: str, **extra: Any) -> dict:
    """Warming/no-data skip — neutral, not a failure."""
    return {
        "ok": True, "passed": True, "skipped": True,
        "metrics": {"reason": reason, **extra}, "failures": [],
    }


# ── 1. Revisit-condition falsifiability ─────────────────────────────────────

def eval_revisit_falsifiability(min_conditions: int = _MIN_REVISIT_CONDITIONS) -> dict:
    """Score the testability of the USER's revisit conditions (0-3 each) and
    require the sample median to clear the falsifiability bar. Reuses the
    deterministic falsifier_quality scorer so the same bar applies to Dawo's
    caveats and the user's revisit conditions.

    Also reports revisit_coverage — the share of captures that carry ANY
    revisit condition — as an informational quality signal (not gated).
    """
    try:
        cutoff = _window_cutoff_iso()
        eng = get_engine()
        with eng.connect() as conn:
            total_rows = conn.execute(text(
                "SELECT COUNT(*) FROM examined_conviction WHERE created_at >= :cut"
            ), {"cut": cutoff}).scalar() or 0
            rows = conn.execute(text(
                "SELECT revisit_condition FROM examined_conviction "
                "WHERE created_at >= :cut AND revisit_condition IS NOT NULL "
                "AND TRIM(revisit_condition) <> ''"
            ), {"cut": cutoff}).fetchall()

        conditions = [str(r._mapping["revisit_condition"]).strip() for r in rows]
        if len(conditions) < min_conditions:
            return _skip("warming_insufficient_conditions",
                         conditions_found=len(conditions),
                         min_required=min_conditions,
                         total_captures=int(total_rows))

        scores = [score_caveat(c) for c in conditions]
        median = _median([float(s) for s in scores])
        dist = {str(k): scores.count(k) for k in (0, 1, 2, 3)}
        revisit_coverage = round(len(conditions) / total_rows, 3) if total_rows else 0.0

        metrics = {
            "conditions_scored": len(conditions),
            "total_captures": int(total_rows),
            "revisit_coverage": revisit_coverage,   # informational — share with any condition
            "sample_median_score": median,
            "median_threshold": _FALSIFIABILITY_MEDIAN,
            "score_distribution": dist,
            "share_score_at_least_2": round((dist["2"] + dist["3"]) / len(scores), 3),
        }
        failures: list[str] = []
        if median < _FALSIFIABILITY_MEDIAN:
            failures.append(
                f"revisit-condition median falsifiability {median:.1f} < {_FALSIFIABILITY_MEDIAN} "
                f"(n={len(conditions)}); user revisit conditions are too vague — the capture UX "
                f"should nudge a numeric threshold + time horizon."
            )
        return {"ok": True, "passed": not failures, "metrics": metrics, "failures": failures}
    except Exception as e:
        log.exception("eval_revisit_falsifiability failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ── 2. Capture grounding (anti-hollow, brake B) ─────────────────────────────

def eval_capture_grounding(min_captures: int = _MIN_CAPTURES) -> dict:
    """Every capture must carry a non-empty 'because ->' reason (data-integrity
    check on the engine's anti-hollow guard) and the median grounded_signals
    per capture must clear the floor — captures authored while looking at real
    Dawo evidence, not one-tap "reviewed" inflation.
    """
    try:
        cutoff = _window_cutoff_iso()
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT reason, grounded_signals FROM examined_conviction "
                "WHERE created_at >= :cut"
            ), {"cut": cutoff}).fetchall()

        if len(rows) < min_captures:
            return _skip("warming_insufficient_captures",
                         captures_found=len(rows), min_required=min_captures)

        reasons = [str(r._mapping["reason"] or "") for r in rows]
        nonempty = [x for x in reasons if x.strip()]
        nonempty_rate = round(len(nonempty) / len(rows), 4)
        median_chars = _median([float(len(x.strip())) for x in reasons])
        depths = [int(r._mapping["grounded_signals"] or 0) for r in rows]
        median_grounding = _median([float(d) for d in depths])

        metrics = {
            "captures": len(rows),
            "reason_nonempty_rate": nonempty_rate,       # engine guard says this must be 1.0
            "reason_median_chars": median_chars,
            "median_grounding_depth": median_grounding,
            "grounding_floor": _GROUNDING_FLOOR,
        }
        failures: list[str] = []
        if nonempty_rate < 1.0:
            failures.append(
                f"{len(rows) - len(nonempty)} capture(s) have an empty reason — the anti-hollow "
                f"guard (reason_required) is being bypassed somewhere in the write-path."
            )
        if median_grounding < _GROUNDING_FLOOR:
            failures.append(
                f"median grounding depth {median_grounding:.1f} < {_GROUNDING_FLOOR} — captures are "
                f"being authored without Dawo evidence in view (brake B); risk of hollow 'reviewed' taps."
            )
        return {"ok": True, "passed": not failures, "metrics": metrics, "failures": failures}
    except Exception as e:
        log.exception("eval_capture_grounding failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ── 3. Price-trigger discipline (anti-reactivity, brake A) ───────────────────

def eval_price_trigger_discipline(
    ceiling: float = _PRICE_TRIGGER_CEILING,
    min_counted: int = _MIN_COUNTED_ARTIFACTS,
) -> dict:
    """Of the artifacts that COUNT toward ACC (the price-trigger gate applied),
    the share whose provenance is a price move must stay under the ceiling.
    High price-triggered share = the loop is being driven by reactivity to
    noise rather than considered examination — the exact failure ACC exists
    to prevent.
    """
    try:
        cutoff = _window_cutoff_iso()
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT trigger_provenance FROM examined_conviction "
                f"WHERE created_at >= :cut AND {_COUNTED_GATE}"
            ), {"cut": cutoff}).fetchall()

        counted = len(rows)
        if counted < min_counted:
            return _skip("warming_insufficient_counted", counted=counted, min_required=min_counted)

        price_n = sum(1 for r in rows if r._mapping["trigger_provenance"] == "price")
        price_share = round(price_n / counted, 3)
        prov_dist: dict[str, int] = {}
        for r in rows:
            p = str(r._mapping["trigger_provenance"] or "pull")
            prov_dist[p] = prov_dist.get(p, 0) + 1

        metrics = {
            "counted_artifacts": counted,
            "price_triggered": price_n,
            "price_triggered_share": price_share,
            "ceiling": ceiling,
            "provenance_distribution": prov_dist,
        }
        failures: list[str] = []
        if price_share > ceiling:
            failures.append(
                f"price-triggered share {price_share:.0%} > {ceiling:.0%} ceiling — too much of the "
                f"conviction loop is reactivity to price moves rather than considered examination."
            )
        return {"ok": True, "passed": not failures, "metrics": metrics, "failures": failures}
    except Exception as e:
        log.exception("eval_price_trigger_discipline failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ── 4. ACC snapshot health (is the north-star rollup alive) ──────────────────

def eval_acc_snapshot_health(max_age_days: int = _ACC_SNAPSHOT_MAX_AGE_DAYS) -> dict:
    """The nightly job_acc_snapshot must be producing acc_daily rows. Reads the
    most recent snapshot_date and the latest cohort ACC. If the feature/job is
    disabled or has never run, SKIP (not a launch blocker pre-enable).
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            latest = conn.execute(
                text("SELECT MAX(snapshot_date) FROM acc_daily")
            ).scalar()
            if not latest:
                return _skip("no_acc_daily_rows_job_not_yet_running")
            latest_date = str(latest)[:10]
            # 2026-07-30 — the cohort is REAL users only. On prod 2,141 of
            # 2,205 acc_daily rows belonged to demo sessions, so an unfiltered
            # mean reported the demo portfolio's ACC as the north star.
            # Historical demo rows are left in place (nothing is deleted); they
            # are now identifiable via app_users.is_demo and filtered here.
            from ..core.demo_users import not_demo_subquery
            cohort = conn.execute(text(
                "SELECT COUNT(*) AS n, "
                "AVG(acc_weight_pct) AS mean_acc, "
                "AVG(price_triggered_share) AS mean_price_share "
                "FROM acc_daily WHERE snapshot_date = :d "
                f"AND {not_demo_subquery('user_id')}"
            ), {"d": latest_date}).mappings().first()
            demo_n = conn.execute(text(
                "SELECT COUNT(*) FROM acc_daily WHERE snapshot_date = :d "
                f"AND NOT ({not_demo_subquery('user_id')})"
            ), {"d": latest_date}).scalar() or 0

        try:
            age_days = (datetime.now(timezone.utc).date()
                        - datetime.fromisoformat(latest_date).date()).days
        except Exception:
            age_days = None

        metrics = {
            "latest_snapshot_date": latest_date,
            "age_days": age_days,
            "max_age_days": max_age_days,
            "users_in_latest": int(cohort["n"]) if cohort else 0,
            "demo_sessions_excluded": int(demo_n),
            "cohort_mean_acc_weight_pct": round(float(cohort["mean_acc"]), 1)
            if cohort and cohort["mean_acc"] is not None else None,
            "cohort_mean_price_share": round(float(cohort["mean_price_share"]), 3)
            if cohort and cohort["mean_price_share"] is not None else None,
        }
        failures: list[str] = []
        if age_days is not None and age_days > max_age_days:
            failures.append(
                f"acc_daily latest snapshot is {age_days}d old (> {max_age_days}d) — the nightly "
                f"job_acc_snapshot may be stalled; the north-star metric is going stale."
            )
        return {"ok": True, "passed": not failures, "metrics": metrics, "failures": failures}
    except Exception as e:
        log.exception("eval_acc_snapshot_health failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ── Aggregate runner ─────────────────────────────────────────────────────────

def run_conviction_loop_evals() -> dict:
    """Run all conviction-loop evals plus falsifier_quality (Dawo's caveats).
    Returns {ok, evals: {name: result}, summary}. Never raises.

    Standalone entry so the dimension can be measured now without rebalancing
    the holistic runner's weighted dimensions (deferred until captures mature).
    """
    from .falsifier_quality import eval_falsifier_quality

    evals = {
        "eval_falsifier_quality": eval_falsifier_quality(),
        "eval_revisit_falsifiability": eval_revisit_falsifiability(),
        "eval_capture_grounding": eval_capture_grounding(),
        "eval_price_trigger_discipline": eval_price_trigger_discipline(),
        "eval_acc_snapshot_health": eval_acc_snapshot_health(),
    }
    ran = {k: v for k, v in evals.items() if not v.get("skipped")}
    passed = sum(1 for v in ran.values() if v.get("passed"))
    return {
        "ok": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "evals": evals,
        "summary": {
            "total": len(evals),
            "ran": len(ran),
            "skipped_warming": len(evals) - len(ran),
            "passed": passed,
            "failed": len(ran) - passed,
        },
    }
