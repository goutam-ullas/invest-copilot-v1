# app/evals/backtest_conviction.py
"""Conviction calibration harness.

Queries analyst_rankings for historical runs, fetches current prices for
the symbols, and computes calibration metrics showing how well conviction
predicts actual 3-month returns.

Usage (via API endpoint GET /engines/conviction/calibration):
  - Pulls ideas older than `lookback_days` (default 90)
  - Fetches current price for each symbol to compute return since analysis
  - Bins ideas by conviction bracket (0-30, 30-50, 50-70, 70-100)
  - Returns hit_rate, median_return, accuracy_pct per bracket
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

_CONVICTION_BINS = [(0, 30), (30, 50), (50, 70), (70, 100)]


def run_conviction_calibration(
    *,
    region: str | None = None,
    lookback_days: int = 90,
    min_ideas: int = 5,
) -> dict[str, Any]:
    """Compute conviction calibration from historical analyst_rankings rows.

    For each symbol in historical runs, computes the return from run_ts to
    the most recently stored price in market_price_daily. Ideas without
    a resolvable return are excluded.

    Returns a calibration dict:
    {
        "bins": {
            "0-30":  {"count": N, "hit_rate": 0.xx, "median_return_pct": x.x, "accuracy_pct": x.x},
            "30-50": {...},
            "50-70": {...},
            "70-100": {...},
        },
        "overall": {"count": N, "hit_rate": 0.xx, "accuracy_pct": 0.xx},
        "signal_correlations": {signal_key: spearman_corr},   # if scipy available
        "notes": [str, ...],
        "lookback_days": int,
        "ideas_evaluated": int,
    }
    """
    engine = get_engine()
    notes: list[str] = []

    # Pull historical analyst_rankings rows
    reg_filter = "AND region = :region" if region else ""
    query = text(f"""
        SELECT
            ar.symbol,
            ar.region,
            ar.analyst_view AS view,
            ar.conviction,
            ar.upside_pct,
            ar.run_ts,
            ar.checklist_json
        FROM analyst_rankings ar
        WHERE ar.run_ts < NOW() - INTERVAL '{lookback_days} days'
          {reg_filter}
          AND ar.analyst_view IN ('POSITIVE', 'NEGATIVE', 'NEUTRAL')
          AND ar.conviction IS NOT NULL
        ORDER BY ar.run_ts DESC
        LIMIT 2000
    """)
    params: dict[str, Any] = {}
    if region:
        params["region"] = region

    try:
        with engine.connect() as conn:
            rows = conn.execute(query, params).mappings().all()
    except Exception as exc:
        log.warning("conviction_calibration: DB query failed: %s", exc)
        return {"error": str(exc), "bins": {}, "ideas_evaluated": 0}

    if not rows:
        return {"bins": {}, "ideas_evaluated": 0, "notes": ["No historical ideas found"]}

    # For each historical idea, fetch the latest price stored after run_ts
    # and compute return = (latest_price / price_at_run_ts) - 1
    price_query = text("""
        SELECT DISTINCT ON (symbol)
            symbol,
            close AS latest_price,
            ts AS price_ts
        FROM market_price_daily
        WHERE symbol = :symbol
        ORDER BY symbol, ts DESC
        LIMIT 1
    """)

    ideas_with_return: list[dict[str, Any]] = []

    for row in rows:
        sym = str(row["symbol"])
        view = str(row["view"])
        conviction = int(row["conviction"])
        upside_pct = row.get("upside_pct")

        # Get price at run_ts (stored in price_snapshot inside checklist_json)
        checklist = row.get("checklist_json") or {}
        if isinstance(checklist, str):
            try:
                import json
                checklist = json.loads(checklist)
            except Exception:
                checklist = {}

        price_at_analysis = None
        price_snap = checklist.get("price_snapshot") or {}
        if isinstance(price_snap, dict):
            price_at_analysis = price_snap.get("price")
        if price_at_analysis is None and upside_pct is not None:
            # Can't compute return without baseline price; skip
            continue

        try:
            price_at_analysis = float(price_at_analysis)
        except (TypeError, ValueError):
            continue

        # Fetch latest available price
        try:
            with engine.connect() as conn:
                pr = conn.execute(price_query, {"symbol": sym}).mappings().first()
        except Exception:
            continue

        if not pr or pr.get("latest_price") is None:
            continue

        latest_price = float(pr["latest_price"])
        if price_at_analysis <= 0:
            continue

        ret = (latest_price / price_at_analysis) - 1.0

        # Accuracy: POSITIVE + positive return OR NEGATIVE + negative return
        accurate = (view == "POSITIVE" and ret > 0) or (view == "NEGATIVE" and ret < 0)

        ideas_with_return.append({
            "symbol": sym,
            "view": view,
            "conviction": conviction,
            "return": ret,
            "accurate": accurate,
        })

    if not ideas_with_return:
        return {
            "bins": {},
            "ideas_evaluated": 0,
            "notes": ["No ideas with resolvable price returns found"],
        }

    # Bin by conviction
    bins: dict[str, dict[str, Any]] = {}
    for lo, hi in _CONVICTION_BINS:
        bracket = f"{lo}-{hi}"
        bucket = [i for i in ideas_with_return if lo <= i["conviction"] < hi]
        if len(bucket) < min_ideas:
            bins[bracket] = {"count": len(bucket), "skipped": True,
                             "note": f"Fewer than {min_ideas} ideas in bracket"}
            continue
        returns = [i["return"] for i in bucket]
        returns_sorted = sorted(returns)
        n = len(returns_sorted)
        median_ret = returns_sorted[n // 2] if n % 2 == 1 else (returns_sorted[n // 2 - 1] + returns_sorted[n // 2]) / 2
        hit_rate = sum(1 for r in returns if r > 0) / len(returns)
        accuracy = sum(1 for i in bucket if i["accurate"]) / len(bucket)
        bins[bracket] = {
            "count": n,
            "hit_rate": round(hit_rate, 3),
            "median_return_pct": round(median_ret * 100, 2),
            "accuracy_pct": round(accuracy * 100, 1),
        }

    # Overall stats
    all_returns = [i["return"] for i in ideas_with_return]
    all_accurate = [i["accurate"] for i in ideas_with_return]
    n_all = len(all_returns)
    all_sorted = sorted(all_returns)
    overall_median = (all_sorted[n_all // 2] if n_all % 2 == 1
                      else (all_sorted[n_all // 2 - 1] + all_sorted[n_all // 2]) / 2)

    # Spearman rank correlation: conviction vs return
    signal_correlations: dict[str, float] = {}
    spearman_corr: float | None = None
    try:
        from scipy.stats import spearmanr  # type: ignore
        convictions = [i["conviction"] for i in ideas_with_return]
        returns_list = [i["return"] for i in ideas_with_return]
        corr, pval = spearmanr(convictions, returns_list)
        spearman_corr = round(float(corr), 3)
        signal_correlations["conviction_vs_return"] = spearman_corr
        notes.append(f"Spearman(conviction, return) = {corr:.3f} (p={pval:.3f})")
    except ImportError:
        notes.append("scipy not available — skipping Spearman correlation")
    except Exception as exc:
        notes.append(f"Spearman correlation failed: {exc}")

    overall_hit_rate = round(sum(1 for r in all_returns if r > 0) / n_all, 3)

    # Calibration health: flag when conviction is not predictive
    health_issues: list[str] = []
    if spearman_corr is not None and spearman_corr < 0.15:
        health_issues.append(f"low_spearman_corr:{spearman_corr:.3f}")
    if overall_hit_rate < 0.50:
        health_issues.append(f"overall_hit_rate_below_50pct:{overall_hit_rate:.3f}")
    # Check high-conviction bracket (70-100): should outperform low-conviction
    high_conv_bin = bins.get("70-100", {})
    if not high_conv_bin.get("skipped") and high_conv_bin.get("hit_rate") is not None:
        if high_conv_bin["hit_rate"] < 0.55:
            health_issues.append(f"high_conviction_hit_rate_low:{high_conv_bin['hit_rate']:.3f}")
    if not health_issues:
        calibration_health = "ok"
    elif len(health_issues) == 1:
        calibration_health = "warning"
        notes.append(f"CALIBRATION WARNING: {health_issues[0]}")
    else:
        calibration_health = "critical"
        notes.append(f"CALIBRATION CRITICAL: {', '.join(health_issues)}")

    if calibration_health in ("warning", "critical"):
        log.warning("conviction_calibration health=%s issues=%s", calibration_health, health_issues)

    return {
        "bins": bins,
        "overall": {
            "count": n_all,
            "hit_rate": overall_hit_rate,
            "median_return_pct": round(overall_median * 100, 2),
            "accuracy_pct": round(sum(all_accurate) / n_all * 100, 1),
        },
        "signal_correlations": signal_correlations,
        "calibration_health": calibration_health,
        "calibration_issues": health_issues,
        "notes": notes,
        "lookback_days": lookback_days,
        "ideas_evaluated": n_all,
    }
