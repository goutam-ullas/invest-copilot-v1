# app/engines/signal_monitor.py
"""Signal degradation monitor — detects when engine outputs drift from baseline.

For each registered engine, queries latest signal outputs, computes coverage rate,
mean, std, and percentiles, then compares to stored baselines. Flags anomalies
(>2 std deviation) as alerts.

Runs weekly via scheduler. Designed to catch:
- Data pipeline failures (sudden drop in coverage)
- Source API changes (shifted distributions)
- Engine regressions (NaN/None spikes)
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

SIGNAL_MONITOR_ENABLED = os.getenv("SIGNAL_MONITOR_ENABLED", "1").lower() in ("1", "true", "yes")
ALERT_THRESHOLD_STD = float(os.getenv("SIGNAL_MONITOR_ALERT_STD", "2.0"))

# ──────────────────────────────────────────────────────────────────────────
# Engine metric definitions: each entry defines what to measure for an engine.
# ──────────────────────────────────────────────────────────────────────────

MONITORED_ENGINES: dict[str, dict[str, Any]] = {
    "forensic_signals": {
        "table": "forensic_signals",
        "value_columns": ["beneish_m", "piotroski_f", "accruals_ratio"],
        "freshness_window_days": 14,
    },
    "filing_sentiment": {
        "table": "filing_sentiment",
        "value_columns": ["sentiment_score", "forward_language_score", "risk_language_score"],
        "freshness_window_days": 14,
    },
    "consensus_estimates": {
        "table": "consensus_estimates",
        "value_columns": ["eps_est_mean", "rev_est_mean"],
        "freshness_window_days": 7,
    },
    "market_price_daily": {
        "table": "market_price_daily",
        "value_columns": ["close", "volume"],
        "freshness_window_days": 3,
    },
    "insider_signals": {
        "table": "insider_signals",
        "value_columns": ["net_buy_90d_usd"],
        "freshness_window_days": 14,
    },
}


# ──────────────────────────────────────────────────────────────────────────
# Core metric computation
# ──────────────────────────────────────────────────────────────────────────

def _compute_engine_metrics(conn, engine_name: str, config: dict) -> dict[str, float]:
    """Compute coverage_rate, mean, and std for each value column."""
    table = config["table"]
    window = config["freshness_window_days"]
    metrics: dict[str, float] = {}

    for col in config["value_columns"]:
        try:
            # Total rows in window
            total_row = conn.execute(text(f"""
                SELECT COUNT(*) as cnt FROM {table}
                WHERE run_ts >= datetime('now', '-{window} days')
                   OR ts >= datetime('now', '-{window} days')
            """)).fetchone()
        except Exception:
            # Table might use different timestamp column name
            try:
                total_row = conn.execute(text(f"""
                    SELECT COUNT(*) as cnt FROM {table}
                """)).fetchone()
            except Exception:
                continue

        total = total_row[0] if total_row else 0
        if total == 0:
            metrics[f"{col}_coverage_rate"] = 0.0
            metrics[f"{col}_mean"] = 0.0
            metrics[f"{col}_std"] = 0.0
            continue

        try:
            stats_row = conn.execute(text(f"""
                SELECT
                    COUNT({col}) as non_null,
                    AVG(CAST({col} AS REAL)) as mean_val,
                    COUNT(*) as total
                FROM {table}
            """)).fetchone()

            non_null = stats_row[0] if stats_row else 0
            mean_val = stats_row[1] if stats_row and stats_row[1] is not None else 0.0
            total_count = stats_row[2] if stats_row else 1

            coverage = non_null / total_count if total_count > 0 else 0.0
            metrics[f"{col}_coverage_rate"] = round(coverage, 4)
            metrics[f"{col}_mean"] = round(mean_val, 6)

            # Compute std
            std_row = conn.execute(text(f"""
                SELECT AVG(({col} - :mean) * ({col} - :mean)) as var
                FROM {table}
                WHERE {col} IS NOT NULL
            """), {"mean": mean_val}).fetchone()

            variance = std_row[0] if std_row and std_row[0] is not None else 0.0
            metrics[f"{col}_std"] = round(variance ** 0.5, 6)

        except Exception as e:
            log.warning("signal_monitor: failed to compute stats for %s.%s: %s",
                        engine_name, col, e)
            continue

    return metrics


# ──────────────────────────────────────────────────────────────────────────
# Baseline management
# ──────────────────────────────────────────────────────────────────────────

def _load_baselines(conn, engine_name: str) -> dict[str, float]:
    """Load stored baselines for an engine."""
    rows = conn.execute(text("""
        SELECT metric_name, baseline_value
        FROM signal_monitor_baselines
        WHERE engine_name = :eng
    """), {"eng": engine_name}).fetchall()
    return {r[0]: r[1] for r in rows}


def _save_baselines(conn, engine_name: str, metrics: dict[str, float]) -> None:
    """Upsert baselines for an engine."""
    for metric_name, value in metrics.items():
        conn.execute(text("""
            INSERT INTO signal_monitor_baselines (engine_name, metric_name, baseline_value, sample_size, computed_at)
            VALUES (:eng, :metric, :val, 1, datetime('now'))
            ON CONFLICT (engine_name, metric_name) DO UPDATE SET
                baseline_value = :val,
                computed_at = datetime('now')
        """), {"eng": engine_name, "metric": metric_name, "val": value})


def _record_alert(conn, engine_name: str, metric_name: str,
                  expected: float, actual: float, deviation_std: float) -> None:
    """Record an anomaly alert."""
    conn.execute(text("""
        INSERT INTO signal_monitor_alerts (engine_name, metric_name, expected, actual, deviation_std)
        VALUES (:eng, :metric, :expected, :actual, :dev)
    """), {"eng": engine_name, "metric": metric_name,
           "expected": expected, "actual": actual, "dev": deviation_std})


# ──────────────────────────────────────────────────────────────────────────
# Main entry point
# ──────────────────────────────────────────────────────────────────────────

def run_signal_monitor() -> dict:
    """
    Run signal degradation monitoring for all registered engines.
    Returns {"ok": bool, "alerts": list[dict], "engines_checked": int}.
    """
    if not SIGNAL_MONITOR_ENABLED:
        return {"ok": True, "skipped": True, "reason": "signal_monitor_disabled"}

    try:
        eng = get_engine()
        alerts: list[dict] = []
        engines_checked = 0

        with eng.connect() as conn:
            for engine_name, config in MONITORED_ENGINES.items():
                try:
                    metrics = _compute_engine_metrics(conn, engine_name, config)
                    if not metrics:
                        continue

                    baselines = _load_baselines(conn, engine_name)
                    engines_checked += 1

                    if not baselines:
                        # First run — store baselines, no alerts
                        _save_baselines(conn, engine_name, metrics)
                        log.info("signal_monitor: initialized baselines for %s (%d metrics)",
                                 engine_name, len(metrics))
                        continue

                    # Compare current metrics to baselines
                    for metric_name, current_value in metrics.items():
                        baseline = baselines.get(metric_name)
                        if baseline is None:
                            continue

                        std_key = metric_name.replace("_mean", "_std").replace("_coverage_rate", "_std")
                        baseline_std = baselines.get(std_key, 0.0)

                        if baseline_std > 0:
                            deviation = abs(current_value - baseline) / baseline_std
                            if deviation > ALERT_THRESHOLD_STD:
                                alert = {
                                    "engine": engine_name,
                                    "metric": metric_name,
                                    "expected": baseline,
                                    "actual": current_value,
                                    "deviation_std": round(deviation, 2),
                                }
                                alerts.append(alert)
                                _record_alert(conn, engine_name, metric_name,
                                              baseline, current_value, deviation)
                                log.warning("signal_monitor: ALERT %s.%s deviated %.1f std "
                                            "(expected=%.4f, actual=%.4f)",
                                            engine_name, metric_name, deviation,
                                            baseline, current_value)

                    # Update baselines (rolling update)
                    _save_baselines(conn, engine_name, metrics)

                except Exception as e:
                    log.warning("signal_monitor: failed for engine %s: %s", engine_name, e)

            conn.commit()

        if alerts:
            log.warning("signal_monitor: %d alerts raised across %d engines",
                        len(alerts), engines_checked)
        else:
            log.info("signal_monitor: all %d engines within normal range", engines_checked)

        return {"ok": True, "alerts": alerts, "engines_checked": engines_checked}

    except Exception as e:
        log.exception("signal_monitor failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_recent_alerts(limit: int = 50) -> list[dict]:
    """Fetch recent signal monitor alerts."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT engine_name, metric_name, expected, actual, deviation_std, alert_at
                FROM signal_monitor_alerts
                ORDER BY alert_at DESC
                LIMIT :lim
            """), {"lim": limit}).fetchall()
            return [dict(r._mapping) for r in rows]
    except Exception as e:
        log.warning("fetch_recent_alerts failed: %s", e)
        return []
