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
        "earnings_events", "earnings_calendar", "strategy_eval_snapshots",
        "forensic_signals", "insider_signals", "consensus_estimates",
        "thesis_versions", "forward_models", "comps_analysis", "filing_sentiment",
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


# ---------------------------------------------------------------------------
# Fill-gap helpers: trigger existing pipelines to populate empty tables
# ---------------------------------------------------------------------------

def _get_fill_symbols(limit: int = 50) -> list[str]:
    """Get symbols from eval cohort portfolios + screener for gap-filling."""
    syms: list[str] = []
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT DISTINCT symbol FROM portfolio_positions
                WHERE CAST(user_id AS TEXT) LIKE 'eval_%%' AND qty > 0
            """)).fetchall()
            syms = [r[0] for r in rows]
    except Exception as e:
        log.warning("_get_fill_symbols portfolio query failed: %s", e)
    if len(syms) < limit:
        try:
            eng = get_engine()
            with eng.connect() as conn:
                extra = conn.execute(text("""
                    SELECT DISTINCT symbol FROM user_screener_rankings
                    LIMIT :lim
                """), {"lim": limit - len(syms)}).fetchall()
                for r in extra:
                    if r[0] not in syms:
                        syms.append(r[0])
        except Exception as e:
            log.warning("_get_fill_symbols screener fallback failed: %s", e)
    return syms[:limit]


def fill_sell_side_ratings(limit: int = 50) -> dict:
    """Populate sell_side_ratings using FMP consensus price targets."""
    try:
        from ..integrations import fmp as fmp_client

        symbols = _get_fill_symbols(limit)
        if not symbols:
            return {"ok": False, "error": "no symbols to process"}

        eng = get_engine()
        filled = 0
        errors = 0
        with eng.connect() as conn:
            for sym in symbols:
                try:
                    # Try the full individual-targets path first
                    from ..engines.consensus_engine import _persist_sell_side_ratings_fmp
                    if _persist_sell_side_ratings_fmp(sym, conn):
                        filled += 1
                        continue
                    # Fallback: use consensus targets to derive a basic rating
                    consensus = fmp_client.get_price_target_consensus(sym)
                    if not consensus or not consensus.get("targetConsensus"):
                        continue
                    price_row = conn.execute(text("""
                        SELECT close FROM market_price_daily
                        WHERE symbol = :sym AND close IS NOT NULL
                        ORDER BY ts DESC LIMIT 1
                    """), {"sym": sym}).fetchone()
                    if not price_row or not price_row[0] or float(price_row[0]) <= 0:
                        continue
                    price = float(price_row[0])
                    target = float(consensus["targetConsensus"])
                    upside = (target - price) / price
                    # Derive simple rating from consensus upside
                    if upside > 0.20:
                        buy, hold, sell, sb, ss = 3, 1, 0, 1, 0
                    elif upside > 0.05:
                        buy, hold, sell, sb, ss = 2, 2, 0, 0, 0
                    elif upside > -0.05:
                        buy, hold, sell, sb, ss = 1, 3, 1, 0, 0
                    elif upside > -0.20:
                        buy, hold, sell, sb, ss = 0, 2, 2, 0, 1
                    else:
                        buy, hold, sell, sb, ss = 0, 1, 2, 0, 1
                    total = buy + hold + sell + sb + ss
                    cr = (sb * 5 + buy * 4 + hold * 3 + sell * 2 + ss * 1) / total
                    region = "us"
                    conn.execute(text("""
                        INSERT INTO sell_side_ratings
                          (symbol, region, buy_count, hold_count, sell_count,
                           strong_buy_count, strong_sell_count, consensus_rating,
                           target_mean, target_low, target_high, source, run_ts)
                        VALUES (:sym, :reg, :buy, :hold, :sell, :sb, :ss, :cr,
                                :tm, :tl, :th, 'fmp_consensus', now())
                    """), {
                        "sym": sym, "reg": region,
                        "buy": buy, "hold": hold, "sell": sell,
                        "sb": sb, "ss": ss, "cr": cr,
                        "tm": consensus.get("targetConsensus"),
                        "tl": consensus.get("targetLow"),
                        "th": consensus.get("targetHigh"),
                    })
                    filled += 1
                except Exception:
                    errors += 1
            conn.commit()

        log.info("fill_sell_side_ratings: %d filled, %d errors from %d symbols",
                 filled, errors, len(symbols))
        return {"ok": True, "filled": filled, "errors": errors, "symbols_tried": len(symbols)}
    except Exception as e:
        log.exception("fill_sell_side_ratings failed: %s", e)
        return {"ok": False, "error": str(e)}


def fill_earnings_events() -> dict:
    """Refresh earnings calendar and generate previews for upcoming earnings."""
    try:
        from ..engines.earnings_engine import refresh_earnings_calendar

        # Step 1: refresh calendar with active symbols
        symbols = _get_fill_symbols(100)
        if not symbols:
            log.warning("fill_earnings_events: _get_fill_symbols returned empty, retrying with direct query")
            try:
                eng = get_engine()
                with eng.connect() as conn:
                    rows = conn.execute(text(
                        "SELECT DISTINCT symbol FROM user_screener_rankings "
                        "ORDER BY score_total DESC NULLS LAST LIMIT 50"
                    )).fetchall()
                    symbols = [r[0] for r in rows]
            except Exception as e2:
                log.warning("fill_earnings_events fallback query failed: %s", e2)
        if not symbols:
            return {"ok": False, "error": "no symbols to process"}

        cal_result = refresh_earnings_calendar(symbols, region="us")
        cal_count = cal_result.get("count", 0)

        # Step 2: generate previews for upcoming earnings
        preview_count = 0
        try:
            from ..engines.earnings_engine import generate_preview

            eng = get_engine()
            with eng.connect() as conn:
                upcoming = conn.execute(text("""
                    SELECT DISTINCT symbol, report_date FROM earnings_calendar
                    WHERE report_date >= CURRENT_DATE
                    ORDER BY report_date
                    LIMIT 20
                """)).fetchall()
                # generate_preview(symbol, user_id, report_date, conn)
                # Use a generic eval user_id for preview generation
                eval_uid = "eval_us_mod_medium"
                for row in upcoming:
                    try:
                        result = generate_preview(row[0], eval_uid, str(row[1]), conn)
                        if result and result.get("ok"):
                            preview_count += 1
                    except Exception:
                        pass
                if preview_count > 0:
                    conn.commit()
        except Exception as e:
            log.warning("fill_earnings_events preview step failed: %s", e)

        log.info("fill_earnings_events: calendar=%d, previews=%d", cal_count, preview_count)
        return {"ok": True, "calendar_refreshed": cal_count, "previews_generated": preview_count}
    except Exception as e:
        log.exception("fill_earnings_events failed: %s", e)
        return {"ok": False, "error": str(e)}


def fill_strategy_snapshots() -> dict:
    """Record strategy snapshots for eval cohort users."""
    try:
        from ..engines.eval_cohort_provision import get_eval_cohort_user_ids
        from .eval_strategy_outcomes import record_strategy_snapshot

        user_ids = get_eval_cohort_user_ids()
        if not user_ids:
            return {"ok": False, "error": "no eval cohort users"}

        recorded = 0
        errors_list: list[str] = []
        for uid in user_ids:
            try:
                result = record_strategy_snapshot(uid)
                if result.get("ok"):
                    recorded += result.get("recorded", 0)
                else:
                    errors_list.append(f"{uid}: {result.get('error', 'unknown')}")
            except Exception as e:
                errors_list.append(f"{uid}: {e}")

        log.info("fill_strategy_snapshots: %d trades recorded from %d users (%d errors)",
                 recorded, len(user_ids), len(errors_list))
        return {
            "ok": True,
            "users_processed": len(user_ids),
            "trades_recorded": recorded,
            "errors": errors_list[:5] if errors_list else [],
        }
    except Exception as e:
        log.exception("fill_strategy_snapshots failed: %s", e)
        return {"ok": False, "error": str(e)}
