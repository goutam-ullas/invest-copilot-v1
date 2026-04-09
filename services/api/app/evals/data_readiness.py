# app/evals/data_readiness.py
"""Data readiness analysis for the internal eval dashboard.

Computes the current state of all data needed for predictive accuracy evals,
including matured sample counts, empty table detection, and time-to-readiness
estimates for each eval.

Entry point:
    compute_data_readiness(region="us") → dict
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# Minimum matured samples needed for each eval
_EVAL_REQUIREMENTS: dict[str, dict[str, Any]] = {
    "eval_recommendation_pnl": {
        "display": "Recommendation P&L",
        "requires": "POSITIVE rankings matured 60d+",
        "min_samples": 10,
        "view": "POSITIVE",
        "maturity_days": 60,
    },
    "eval_profit_factor": {
        "display": "Profit Factor",
        "requires": "POSITIVE rankings matured 60d+",
        "min_samples": 15,
        "view": "POSITIVE",
        "maturity_days": 60,
    },
    "eval_win_loss_ratio": {
        "display": "Win/Loss Ratio",
        "requires": "POSITIVE rankings matured 60d+",
        "min_samples": 15,
        "view": "POSITIVE",
        "maturity_days": 60,
    },
    "eval_brier_score": {
        "display": "Brier Score",
        "requires": "All rankings matured 90d+",
        "min_samples": 20,
        "view": None,  # any view
        "maturity_days": 90,
    },
    "eval_short_book_alpha": {
        "display": "Short Book Alpha",
        "requires": "NEGATIVE rankings matured 60d+",
        "min_samples": 10,
        "view": "NEGATIVE",
        "maturity_days": 60,
    },
    "eval_max_drawdown": {
        "display": "Max Drawdown",
        "requires": "POSITIVE rankings over 360d history",
        "min_samples": 30,
        "view": "POSITIVE",
        "maturity_days": 60,
    },
    "eval_valuation_backtest": {
        "display": "Valuation Backtest (IC, Quintile)",
        "requires": "Rankings with upside_pct matured 90d+",
        "min_samples": 30,
        "view": None,
        "maturity_days": 90,
    },
    "eval_conviction_calibration": {
        "display": "Conviction Calibration",
        "requires": "Rankings with conviction matured 90d+",
        "min_samples": 20,
        "view": None,
        "maturity_days": 90,
    },
    "eval_revision_momentum_alpha": {
        "display": "Revision Momentum Alpha",
        "requires": "sell_side_ratings with historical data",
        "min_samples": 30,
        "view": None,
        "maturity_days": 60,
        "requires_table": "sell_side_ratings",
    },
    "eval_earnings_pipeline_completeness": {
        "display": "Earnings Pipeline",
        "requires": "earnings_events with outcomes",
        "min_samples": 10,
        "view": None,
        "maturity_days": 0,
        "requires_table": "earnings_events",
    },
    "eval_strategy_outcomes": {
        "display": "Strategy Outcomes",
        "requires": "strategy_eval_snapshots with outcomes",
        "min_samples": 10,
        "view": None,
        "maturity_days": 30,
        "requires_table": "strategy_eval_snapshots",
    },
}


def compute_data_readiness(region: str = "us") -> dict:
    """Compute current data state and time-to-readiness for each eval.

    Returns {"ok": bool, ...} — never raises.
    """
    try:
        eng = get_engine()
        now = datetime.now(timezone.utc)

        with eng.connect() as conn:
            # ── Analyst rankings overview ──
            rankings_overview = _get_rankings_overview(conn, now)

            # ── Key table row counts ──
            table_counts = _get_table_counts(conn)

            # ── Matured sample counts by view and horizon ──
            matured = _get_matured_counts(conn, now)

            # ── Per-eval readiness ──
            eval_readiness = _compute_eval_readiness(
                matured, table_counts, rankings_overview, now
            )

            # ── Scheduled job status ──
            scheduled_jobs = _get_scheduled_job_status(conn)

            # ── Latest eval runs ──
            latest_runs = _get_latest_eval_runs(conn)

        return {
            "ok": True,
            "generated_at": now.isoformat(),
            "region": region,
            "rankings_overview": rankings_overview,
            "table_counts": table_counts,
            "matured_samples": matured,
            "eval_readiness": eval_readiness,
            "scheduled_jobs": scheduled_jobs,
            "latest_eval_runs": latest_runs,
            "summary": {
                "total_evals": len(eval_readiness),
                "ready_evals": sum(1 for e in eval_readiness.values() if e["ready"]),
                "blocked_evals": sum(1 for e in eval_readiness.values() if not e["ready"]),
            },
        }

    except Exception as e:
        log.exception("compute_data_readiness failed: %s", e)
        return {"ok": False, "error": str(e)}


def _get_rankings_overview(conn, now: datetime) -> dict:
    """Overview of analyst_rankings table."""
    try:
        r = conn.execute(text(
            "SELECT count(*), min(run_ts), max(run_ts) FROM analyst_rankings"
        )).fetchone()
        total = r[0] or 0
        earliest = r[1]
        latest = r[2]

        # By view
        views = {}
        rows = conn.execute(text(
            "SELECT analyst_view, count(*) FROM analyst_rankings "
            "WHERE analyst_view IS NOT NULL GROUP BY 1"
        )).fetchall()
        for row in rows:
            views[row[0]] = row[1]

        # Unique symbols
        r = conn.execute(text(
            "SELECT count(DISTINCT symbol) FROM analyst_rankings"
        )).fetchone()
        unique_symbols = r[0] or 0

        return {
            "total": total,
            "earliest": earliest,
            "latest": latest,
            "by_view": views,
            "unique_symbols": unique_symbols,
        }
    except Exception:
        return {"total": 0, "by_view": {}, "unique_symbols": 0}


def _get_table_counts(conn) -> dict:
    """Row counts for key evaluation-related tables."""
    tables = [
        "analyst_rankings", "market_price_daily", "evaluation_runs",
        "evaluation_metrics", "sell_side_ratings", "rating_snapshots",
        "earnings_events", "strategy_eval_snapshots", "forensic_signals",
        "insider_signals", "consensus_estimates", "thesis_versions",
        "forward_models", "comps_analysis", "filing_sentiment",
    ]
    counts = {}
    for tbl in tables:
        try:
            r = conn.execute(text(f"SELECT count(*) FROM {tbl}")).fetchone()
            counts[tbl] = r[0] if r else 0
        except Exception:
            counts[tbl] = -1  # table missing
    return counts


def _get_matured_counts(conn, now: datetime) -> dict:
    """Count matured samples by view and horizon."""
    horizons = [30, 60, 90, 180, 365]
    result = {}

    for days in horizons:
        cutoff = (now - timedelta(days=days)).isoformat()
        key = f"{days}d"
        result[key] = {}

        # All views combined
        try:
            r = conn.execute(text(
                "SELECT count(*) FROM analyst_rankings WHERE run_ts <= :c"
            ), {"c": cutoff}).fetchone()
            result[key]["all"] = r[0] or 0
        except Exception:
            result[key]["all"] = 0

        # By view
        for view in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
            try:
                r = conn.execute(text(
                    "SELECT count(*) FROM analyst_rankings "
                    "WHERE analyst_view = :v AND run_ts <= :c"
                ), {"v": view, "c": cutoff}).fetchone()
                result[key][view] = r[0] or 0
            except Exception:
                result[key][view] = 0

    # Also get counts with upside_pct and conviction
    try:
        for days in [60, 90]:
            cutoff = (now - timedelta(days=days)).isoformat()
            key = f"{days}d"
            r = conn.execute(text(
                "SELECT count(*) FROM analyst_rankings "
                "WHERE upside_pct IS NOT NULL AND run_ts <= :c"
            ), {"c": cutoff}).fetchone()
            result[key]["with_upside"] = r[0] or 0
            r = conn.execute(text(
                "SELECT count(*) FROM analyst_rankings "
                "WHERE conviction IS NOT NULL AND run_ts <= :c"
            ), {"c": cutoff}).fetchone()
            result[key]["with_conviction"] = r[0] or 0
    except Exception:
        pass

    return result


def _compute_eval_readiness(
    matured: dict,
    table_counts: dict,
    rankings_overview: dict,
    now: datetime,
) -> dict:
    """Per-eval readiness with ETA estimates."""
    readiness = {}

    for eval_name, req in _EVAL_REQUIREMENTS.items():
        entry: dict[str, Any] = {
            "display": req["display"],
            "requires": req["requires"],
            "min_samples": req["min_samples"],
            "ready": False,
            "current_samples": 0,
            "eta": None,
            "blocker": None,
        }

        # Check if this eval requires a specific table
        if req.get("requires_table"):
            tbl = req["requires_table"]
            count = table_counts.get(tbl, -1)
            if count <= 0:
                entry["blocker"] = f"{tbl} has {count} rows"
                entry["eta"] = "blocked — needs pipeline fix"
                readiness[eval_name] = entry
                continue

        # Check matured sample count
        maturity_key = f"{req['maturity_days']}d"
        matured_bucket = matured.get(maturity_key, {})

        if req["view"]:
            current = matured_bucket.get(req["view"], 0)
        else:
            current = matured_bucket.get("all", 0)

        entry["current_samples"] = current

        if current >= req["min_samples"]:
            entry["ready"] = True
        else:
            deficit = req["min_samples"] - current
            entry["blocker"] = f"need {deficit} more matured samples"

            # Estimate ETA based on current data flow rate
            entry["eta"] = _estimate_eta(
                rankings_overview, req, current, now
            )

        readiness[eval_name] = entry

    return readiness


def _estimate_eta(
    rankings_overview: dict,
    req: dict,
    current_samples: int,
    now: datetime,
) -> str | None:
    """Rough ETA for when an eval will have enough data."""
    view = req.get("view")
    maturity_days = req.get("maturity_days", 60)
    min_samples = req.get("min_samples", 10)

    # Get earliest ranking date to estimate flow rate
    by_view = rankings_overview.get("by_view", {})
    total = rankings_overview.get("total", 0)

    if total == 0:
        return "no data — cannot estimate"

    # Rough: assume linear ranking generation since earliest
    earliest_str = rankings_overview.get("earliest")
    if not earliest_str:
        return "unknown"

    try:
        earliest = datetime.fromisoformat(earliest_str.replace("Z", "+00:00"))
        if earliest.tzinfo is None:
            earliest = earliest.replace(tzinfo=timezone.utc)
    except Exception:
        return "unknown"

    days_active = max((now - earliest).days, 1)

    if view:
        view_count = by_view.get(view, 0)
    else:
        view_count = total

    daily_rate = view_count / days_active

    if daily_rate < 0.1:
        return "very slow data accumulation — consider tuning analyst thresholds"

    # How many more do we need that haven't matured yet?
    deficit = max(min_samples - current_samples, 0)
    if deficit == 0:
        return "ready now"

    # Days until enough new rankings mature
    # We need `deficit` more rankings to have been created `maturity_days` ago
    # At current rate, that means they were created deficit/daily_rate days from now - maturity_days
    days_to_create = deficit / daily_rate
    days_until_ready = days_to_create + maturity_days

    eta_date = now + timedelta(days=days_until_ready)
    return f"~{eta_date.strftime('%b %d, %Y')} ({int(days_until_ready)} days)"


def _get_scheduled_job_status(conn) -> list[dict]:
    """Get recent eval job run status from evaluation_runs."""
    try:
        rows = conn.execute(text("""
            SELECT eval_type, status, count(*) as runs,
                   max(created_at) as last_run
            FROM evaluation_runs
            WHERE created_at >= NOW() - INTERVAL '7 days'
            GROUP BY eval_type, status
            ORDER BY last_run DESC
            LIMIT 30
        """)).fetchall()
        return [
            {"eval_type": r[0], "status": r[1], "runs_7d": r[2], "last_run": r[3]}
            for r in rows
        ]
    except Exception:
        return []


def _get_latest_eval_runs(conn) -> list[dict]:
    """Get the 10 most recent eval runs with summary."""
    try:
        rows = conn.execute(text("""
            SELECT eval_type, status, created_at,
                   substring(summary_json, 1, 300) as summary_preview
            FROM evaluation_runs
            ORDER BY created_at DESC
            LIMIT 10
        """)).fetchall()
        return [
            {
                "eval_type": r[0],
                "status": r[1],
                "created_at": r[2],
                "summary_preview": r[3],
            }
            for r in rows
        ]
    except Exception:
        return []
