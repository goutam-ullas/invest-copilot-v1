# app/evals/predictive_accuracy.py
"""Orchestrator for publishable predictive accuracy metrics.

Runs all predictive accuracy evals, aggregates results, and persists
to evaluation_runs for caching. The external /benchmarks page fetches
the latest cached result.

Entry points:
    run_predictive_accuracy_snapshot(region="us") → dict
    get_latest_predictive_accuracy(region="us") → dict
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

PREDICTIVE_ACCURACY_ENABLED = os.getenv("PREDICTIVE_ACCURACY_ENABLED", "1").lower() in ("1", "true", "yes")

# Minimum sample sizes before a metric is considered publishable
MIN_SAMPLES_IC = 30
MIN_SAMPLES_HIT_RATE = 20
MIN_SAMPLES_PROFIT_FACTOR = 15
MIN_SAMPLES_BRIER = 20


def run_predictive_accuracy_snapshot(region: str = "us") -> dict:
    """Run all predictive accuracy evals and persist combined result.

    Returns {"ok": bool, ...} — never raises.
    """
    if not PREDICTIVE_ACCURACY_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        now = datetime.now(timezone.utc)
        metrics: dict[str, Any] = {}
        ready_count = 0
        total_count = 0
        skipped_evals: list[str] = []

        # ── Valuation backtest (IC, quintile spread, hit rate, signal decay) ──
        total_count += 1
        vbt_ready = False
        try:
            from .valuation_backtest import eval_valuation_backtest
            vbt = eval_valuation_backtest()
            if vbt.get("ok") and not vbt.get("skipped"):
                m = vbt.get("metrics", {})
                metrics["information_coefficient"] = {
                    "value": m.get("ic"),
                    "sample_size": m.get("sample_size"),
                    "horizon_days": 90,
                    "publishable": (m.get("sample_size") or 0) >= MIN_SAMPLES_IC,
                }
                metrics["icir"] = {"value": m.get("icir")}
                metrics["quintile_spread"] = {
                    "value": m.get("quintile_spread_pct"),
                    "q1_median": m.get("q1_median_return"),
                    "q5_median": m.get("q5_median_return"),
                    "horizon_days": 90,
                    "publishable": (m.get("sample_size") or 0) >= MIN_SAMPLES_IC,
                }
                metrics["hit_rate_30d"] = {
                    "value": m.get("hit_rate_30d"),
                    "sample_size": m.get("sample_size_30d"),
                    "horizon_days": 30,
                    "publishable": (m.get("sample_size_30d") or 0) >= MIN_SAMPLES_HIT_RATE,
                }
                metrics["hit_rate_90d"] = {
                    "value": m.get("hit_rate_90d"),
                    "sample_size": m.get("sample_size_90d"),
                    "horizon_days": 90,
                    "publishable": (m.get("sample_size_90d") or 0) >= MIN_SAMPLES_HIT_RATE,
                }
                if m.get("signal_decay"):
                    metrics["signal_decay"] = {
                        "horizons": m["signal_decay"].get("horizons", {}),
                        "half_life_days": m["signal_decay"].get("half_life_days"),
                        "publishable": True,
                    }
                metrics["mae"] = {"value": m.get("mae")}
                metrics["calibration_error"] = {"value": m.get("calibration_error")}
                ready_count += 1
                vbt_ready = True
            else:
                skipped_evals.append("valuation_backtest")
        except Exception as e:
            log.warning("predictive_accuracy: valuation_backtest failed: %s", e)
            skipped_evals.append("valuation_backtest")

        # Phase 7.14a — if 90d backtest is unavailable (system hasn't accrued
        # enough matured-90d verdicts yet), fall back to 60d PIT harvest so
        # the dashboard shows something meaningful. Dashboard tile reads
        # `horizon_days` field to auto-label.
        if not vbt_ready:
            try:
                from .pit_harvest import harvest_matured_verdicts
                harvest = harvest_matured_verdicts(horizon_days=60)
                if harvest.get("ok") and not harvest.get("skipped"):
                    hm = harvest.get("metrics", {})
                    metrics["information_coefficient"] = {
                        "value": hm.get("information_coefficient"),
                        "sample_size": hm.get("sample_size"),
                        "horizon_days": 60,
                        "publishable": (hm.get("sample_size") or 0) >= MIN_SAMPLES_IC,
                    }
                    metrics["hit_rate_90d"] = {  # key kept as _90d for UI compat
                        "value": hm.get("hit_rate_60d"),
                        "sample_size": hm.get("sample_size_60d"),
                        "horizon_days": 60,
                        "publishable": (hm.get("sample_size_60d") or 0) >= MIN_SAMPLES_HIT_RATE,
                    }
                    metrics["quintile_spread"] = {
                        "value": hm.get("quintile_spread_pct"),
                        "q1_median": hm.get("q1_median_return"),
                        "q5_median": hm.get("q5_median_return"),
                        "horizon_days": 60,
                        "publishable": (hm.get("sample_size") or 0) >= MIN_SAMPLES_IC,
                    }
                    ready_count += 1
                    if "valuation_backtest" in skipped_evals:
                        skipped_evals.remove("valuation_backtest")
                    skipped_evals.append("valuation_backtest_90d_pending_pit_60d_shown")
            except Exception as e:
                log.warning("predictive_accuracy: pit_harvest fallback failed: %s", e)

        # ── Profit factor ──
        total_count += 1
        try:
            from .product_eval import eval_profit_factor
            pf = eval_profit_factor()
            if pf.get("ok") and not pf.get("skipped"):
                m = pf.get("metrics", {})
                metrics["profit_factor"] = {
                    "value": m.get("profit_factor"),
                    "total_gains": m.get("total_gains"),
                    "total_losses": m.get("total_losses"),
                    "sample_size": m.get("evaluated"),
                    "publishable": (m.get("evaluated") or 0) >= MIN_SAMPLES_PROFIT_FACTOR,
                }
                ready_count += 1
            else:
                skipped_evals.append("profit_factor")
        except Exception as e:
            log.warning("predictive_accuracy: profit_factor failed: %s", e)
            skipped_evals.append("profit_factor")

        # ── Win/loss ratio ──
        total_count += 1
        try:
            from .product_eval import eval_win_loss_ratio
            wl = eval_win_loss_ratio()
            if wl.get("ok") and not wl.get("skipped"):
                m = wl.get("metrics", {})
                metrics["win_loss_ratio"] = {
                    "value": m.get("win_loss_ratio"),
                    "win_rate": m.get("win_rate"),
                    "expectancy": m.get("expectancy"),
                    "sample_size": m.get("evaluated"),
                    "publishable": (m.get("evaluated") or 0) >= MIN_SAMPLES_HIT_RATE,
                }
                ready_count += 1
            else:
                skipped_evals.append("win_loss_ratio")
        except Exception as e:
            log.warning("predictive_accuracy: win_loss_ratio failed: %s", e)
            skipped_evals.append("win_loss_ratio")

        # ── Max drawdown ──
        total_count += 1
        try:
            from .product_eval import eval_max_drawdown
            md = eval_max_drawdown()
            if md.get("ok") and not md.get("skipped"):
                m = md.get("metrics", {})
                metrics["max_drawdown"] = {
                    "value": m.get("max_drawdown"),
                    "peak_date": m.get("peak_date"),
                    "trough_date": m.get("trough_date"),
                    "publishable": True,
                }
                ready_count += 1
            else:
                skipped_evals.append("max_drawdown")
        except Exception as e:
            log.warning("predictive_accuracy: max_drawdown failed: %s", e)
            skipped_evals.append("max_drawdown")

        # ── Brier score (conviction calibration) ──
        total_count += 1
        try:
            from .product_eval import eval_brier_score
            bs = eval_brier_score()
            if bs.get("ok") and not bs.get("skipped"):
                m = bs.get("metrics", {})
                metrics["brier_score"] = {
                    "value": m.get("brier_score"),
                    "skill_score": m.get("skill_score"),
                    "sample_size": m.get("evaluated"),
                    "publishable": (m.get("evaluated") or 0) >= MIN_SAMPLES_BRIER,
                }
                ready_count += 1
            else:
                skipped_evals.append("brier_score")
        except Exception as e:
            log.warning("predictive_accuracy: brier_score failed: %s", e)
            skipped_evals.append("brier_score")

        # ── Short book alpha ──
        total_count += 1
        try:
            from .product_eval import eval_short_book_alpha
            sb = eval_short_book_alpha()
            if sb.get("ok") and not sb.get("skipped"):
                m = sb.get("metrics", {})
                metrics["short_book_alpha"] = {
                    "value": m.get("correct_direction_rate"),
                    "sample_size": m.get("evaluated"),
                    "avg_decline": m.get("avg_negative_return"),
                    "publishable": (m.get("evaluated") or 0) >= MIN_SAMPLES_HIT_RATE,
                }
                ready_count += 1
            else:
                skipped_evals.append("short_book_alpha")
        except Exception as e:
            log.warning("predictive_accuracy: short_book_alpha failed: %s", e)
            skipped_evals.append("short_book_alpha")

        # ── Conviction calibration ──
        total_count += 1
        try:
            from .backtest_conviction import run_conviction_calibration
            cc = run_conviction_calibration()
            if cc.get("ok") and not cc.get("skipped"):
                m = cc.get("metrics", {})
                metrics["conviction_calibration"] = {
                    "directional_accuracy": m.get("directional_accuracy"),
                    "conviction_return_correlation": m.get("conviction_return_corr"),
                    "sample_size": m.get("sample_size"),
                    "publishable": (m.get("sample_size") or 0) >= MIN_SAMPLES_HIT_RATE,
                }
                ready_count += 1
            else:
                skipped_evals.append("conviction_calibration")
        except Exception as e:
            log.warning("predictive_accuracy: conviction_calibration failed: %s", e)
            skipped_evals.append("conviction_calibration")

        # ── External validation ──
        total_count += 1
        try:
            from .eval_external_validation import eval_external_validation
            ev = eval_external_validation()
            if ev.get("ok") and not ev.get("skipped"):
                m = ev.get("metrics", {})
                metrics["external_validation"] = {
                    "consensus_agreement": m.get("consensus_agreement_rate"),
                    "price_target_alignment": m.get("price_target_alignment"),
                    "signal_consistency": m.get("signal_consistency_rate"),
                    "publishable": True,
                }
                ready_count += 1
            else:
                skipped_evals.append("external_validation")
        except Exception as e:
            log.warning("predictive_accuracy: external_validation failed: %s", e)
            skipped_evals.append("external_validation")

        # ── Recommendation P&L ──
        total_count += 1
        try:
            from .product_eval import eval_recommendation_pnl
            rpnl = eval_recommendation_pnl()
            if rpnl.get("ok") and not rpnl.get("skipped"):
                m = rpnl.get("metrics", {})
                metrics["recommendation_pnl"] = {
                    "hit_rate": m.get("hit_rate"),
                    "avg_return": m.get("avg_return"),
                    "sample_size": m.get("evaluated"),
                    "publishable": (m.get("evaluated") or 0) >= MIN_SAMPLES_HIT_RATE,
                }
                ready_count += 1
            else:
                skipped_evals.append("recommendation_pnl")
        except Exception as e:
            log.warning("predictive_accuracy: recommendation_pnl failed: %s", e)
            skipped_evals.append("recommendation_pnl")

        # ── Assemble result ──
        result = {
            "ok": True,
            "generated_at": now.isoformat(),
            "region": region,
            "metrics_ready": ready_count,
            "metrics_total": total_count,
            "skipped_evals": skipped_evals,
            "metrics": metrics,
            "publishable_count": sum(
                1 for m in metrics.values()
                if isinstance(m, dict) and m.get("publishable")
            ),
        }

        # Persist to evaluation_runs for caching
        _persist_snapshot(result)

        return result

    except Exception as e:
        log.exception("predictive_accuracy snapshot failed: %s", e)
        return {"ok": False, "error": str(e)}


def _persist_snapshot(result: dict) -> None:
    """Save snapshot to evaluation_runs table.

    Tier 4: `evaluation_runs.eval_id` is a TEXT PRIMARY KEY (NOT NULL
    implicit). The original INSERT here omitted it and every nightly
    snapshot triggered a psycopg2 NotNullViolation. Supply a UUID.
    Also make the NOW() portable: SQLite doesn't have NOW(), use
    CURRENT_TIMESTAMP which works in both dialects.
    """
    import uuid as _uuid
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("""
                INSERT INTO evaluation_runs
                  (eval_id, eval_type, status, region, summary_json, created_at)
                VALUES
                  (:eval_id, 'predictive_accuracy', 'complete', :region,
                   :summary, CURRENT_TIMESTAMP)
            """), {
                "eval_id": _uuid.uuid4().hex,
                "region": result.get("region", "us"),
                "summary": json.dumps(result),
            })
            conn.commit()
    except Exception as e:
        log.warning("predictive_accuracy: failed to persist snapshot: %s", e)


def get_publishable_metrics(region: str = "us") -> dict:
    """Return only metrics with sufficient sample sizes for public display.

    This is the PUBLIC endpoint — no auth required. It filters raw metrics
    to only include those with statistically meaningful sample sizes.
    """
    result: dict = {
        "ok": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "track_record": None,
        "calibration": None,
        "methodology": None,
        "limitations": {
            "live_since": "2026-03-01",
            "disclaimer": (
                "Past performance does not predict future results. "
                "Statistics reflect a limited operating history."
            ),
        },
    }

    # ── North Star: conviction accuracy (hit rate vs SPY) ──
    try:
        from .conviction_accuracy import compute_conviction_accuracy

        ca = compute_conviction_accuracy(region=region, days=90)
        if ca.get("evaluated", 0) >= 30:
            result["track_record"] = {
                "hit_rate_90d": ca.get("hit_rate"),
                "evaluated": ca["evaluated"],
                "avg_alpha": ca.get("avg_alpha"),
                "period_days": 90,
            }
        if ca.get("by_conviction_bucket"):
            buckets: dict = {}
            for bucket, data in ca["by_conviction_bucket"].items():
                if isinstance(data, dict) and data.get("calls", 0) >= 5:
                    buckets[bucket] = data
            if len(buckets) >= 2:
                result["calibration"] = buckets
    except Exception as e:
        log.warning("get_publishable_metrics conviction failed: %s", e)

    # ── Methodology accuracy (per-method hit rates) ──
    try:
        from ..engines.analyst_calibration import fetch_calibration_context

        # fetch_calibration_context returns a list of dicts with methodology accuracy
        # Use a broad sector to get aggregate stats
        for sector in ("Technology", "Healthcare", "Financials", "Consumer Cyclical"):
            ctx = fetch_calibration_context(sector)
            if ctx:
                methods: dict = {}
                for row in ctx:
                    method = row.get("methodology", "")
                    if row.get("sample_size", 0) >= 10 and method:
                        methods[method] = {
                            "hit_rate": row.get("hit_rate"),
                            "sample_size": row.get("sample_size"),
                            "time_horizon_days": row.get("time_horizon_days"),
                        }
                if methods and result["methodology"] is None:
                    result["methodology"] = {}
                if methods:
                    result["methodology"].update(methods)
    except Exception as e:
        log.warning("get_publishable_metrics methodology failed: %s", e)

    # ── Cached predictive accuracy snapshot (IC, profit factor, etc.) ──
    try:
        snapshot = get_latest_predictive_accuracy(region=region)
        if snapshot.get("ok") and not snapshot.get("skipped"):
            metrics = snapshot.get("metrics", {})
            publishable_summary: dict = {}
            for key, m in metrics.items():
                if isinstance(m, dict) and m.get("publishable"):
                    publishable_summary[key] = {
                        k: v for k, v in m.items() if k != "publishable"
                    }
            if publishable_summary:
                result["predictive_metrics"] = publishable_summary
    except Exception as e:
        log.warning("get_publishable_metrics snapshot failed: %s", e)

    return result


def get_latest_predictive_accuracy(region: str = "us") -> dict:
    """Fetch the most recent predictive_accuracy snapshot from evaluation_runs.

    Returns the cached result dict, or a skeleton with skipped=True if none exists.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT summary_json, created_at
                FROM evaluation_runs
                WHERE eval_type = 'predictive_accuracy'
                  AND status = 'complete'
                  AND region = :region
                ORDER BY created_at DESC
                LIMIT 1
            """), {"region": region}).fetchone()

        if not row:
            return {
                "ok": True,
                "skipped": True,
                "reason": "no_snapshot_yet",
                "metrics": {},
            }

        summary = row[0]
        if isinstance(summary, str):
            summary = json.loads(summary)

        # Add cache metadata
        summary["cached"] = True
        summary["cached_at"] = str(row[1])
        return summary

    except Exception as e:
        log.warning("get_latest_predictive_accuracy failed: %s", e)
        return {"ok": False, "error": str(e)}
