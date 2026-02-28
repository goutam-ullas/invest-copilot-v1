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

Phase 9 additions:
  - score_component_correlations: Spearman for quality/valuation/risk vs return
  - beat_acceleration_accuracy: directional hit-rate per beat_acceleration label
  - mos_cap_impact: separate stats for MoS-capped vs uncapped ideas
  - conviction_valuation_alignment: Spearman(conviction, valuation_score)
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

_CONVICTION_BINS = [(0, 30), (30, 50), (50, 70), (70, 100)]

# Beat-acceleration labels mapped to expected direction (+1 = bullish, -1 = bearish)
_BEAT_ACCEL_DIRECTION: dict[str, int] = {
    "accelerating": 1,
    "mild_acceleration": 1,
    "stable": 0,
    "mild_deceleration": -1,
    "decelerating": -1,
}


def _median(vals: list[float]) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 == 1 else (s[n // 2 - 1] + s[n // 2]) / 2.0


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
        "signal_correlations": {signal_key: spearman_corr},
        "score_component_correlations": {"quality": ..., "valuation": ..., "risk": ...},
        "beat_acceleration_accuracy": {"accelerating": {...}, "decelerating": {...}, ...},
        "mos_cap_impact": {"capped": {...}, "uncapped": {...}},
        "conviction_valuation_alignment": float | None,
        "calibration_health": "ok" | "warning" | "critical",
        "calibration_issues": [...],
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

        # ── Phase 9: extract score components and new signal data ──────────────
        scores = checklist.get("scores") or {}
        quality_score: float | None = None
        valuation_score: float | None = None
        risk_score: float | None = None
        try:
            if scores.get("quality") is not None:
                quality_score = float(scores["quality"])
        except (TypeError, ValueError):
            pass
        try:
            if scores.get("valuation") is not None:
                valuation_score = float(scores["valuation"])
        except (TypeError, ValueError):
            pass
        try:
            if scores.get("risk") is not None:
                risk_score = float(scores["risk"])
        except (TypeError, ValueError):
            pass

        # Beat acceleration label
        ba_sig = checklist.get("beat_acceleration_signal") or {}
        beat_accel_label: str | None = str(ba_sig.get("label") or "").strip().lower() or None

        # MoS cap flag: any entry starting with "mos_gradual_cap_" or legacy "mos_lt_"
        caps_applied: list[str] = checklist.get("conviction_caps_applied") or []
        mos_capped = any(
            str(c).startswith("mos_gradual_cap_") or str(c).startswith("mos_lt_")
            for c in caps_applied
        )

        ideas_with_return.append({
            "symbol": sym,
            "view": view,
            "conviction": conviction,
            "return": ret,
            "accurate": accurate,
            "quality_score": quality_score,
            "valuation_score": valuation_score,
            "risk_score": risk_score,
            "beat_accel_label": beat_accel_label,
            "mos_capped": mos_capped,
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

    # ── Phase 9: score component correlations ──────────────────────────────────
    score_component_correlations: dict[str, float | None] = {
        "quality_vs_return": None,
        "valuation_vs_return": None,
        "risk_vs_return": None,
        "conviction_vs_valuation": None,  # alignment check for Fix I
    }
    try:
        from scipy.stats import spearmanr  # type: ignore

        def _spearman_pair(key_a: str, key_b: str) -> float | None:
            pairs = [(i[key_a], i[key_b]) for i in ideas_with_return
                     if i.get(key_a) is not None and i.get(key_b) is not None]
            if len(pairs) < min_ideas:
                return None
            a_vals = [p[0] for p in pairs]
            b_vals = [p[1] for p in pairs]
            try:
                c, pv = spearmanr(a_vals, b_vals)
                notes.append(f"Spearman({key_a}, {key_b}) = {c:.3f} (p={pv:.3f}, n={len(pairs)})")
                return round(float(c), 3)
            except Exception:
                return None

        score_component_correlations["quality_vs_return"] = _spearman_pair("quality_score", "return")
        score_component_correlations["valuation_vs_return"] = _spearman_pair("valuation_score", "return")
        score_component_correlations["risk_vs_return"] = _spearman_pair("risk_score", "return")
        # Alignment: does conviction now co-move with valuation_score? (Fix I check)
        score_component_correlations["conviction_vs_valuation"] = _spearman_pair("conviction", "valuation_score")

    except ImportError:
        notes.append("scipy not available — skipping score-component correlations")
    except Exception as exc:
        notes.append(f"Score-component correlations failed: {exc}")

    # ── Phase 9: beat acceleration signal directional accuracy ─────────────────
    beat_acceleration_accuracy: dict[str, dict[str, Any]] = {}
    for label, expected_dir in _BEAT_ACCEL_DIRECTION.items():
        bucket = [i for i in ideas_with_return if i.get("beat_accel_label") == label]
        if not bucket:
            continue
        returns_b = [i["return"] for i in bucket]
        if expected_dir == 1:
            # Bullish signal: count positive returns
            directional_hit = sum(1 for r in returns_b if r > 0) / len(returns_b)
        elif expected_dir == -1:
            # Bearish signal: count negative returns
            directional_hit = sum(1 for r in returns_b if r < 0) / len(returns_b)
        else:
            directional_hit = None  # stable — no directional expectation
        beat_acceleration_accuracy[label] = {
            "count": len(bucket),
            "directional_hit_rate": round(directional_hit, 3) if directional_hit is not None else None,
            "median_return_pct": round((_median(returns_b) or 0) * 100, 2),
        }

    # ── Phase 9: MoS cap impact analysis (Fix J validation) ───────────────────
    mos_capped_ideas = [i for i in ideas_with_return if i["mos_capped"]]
    mos_uncapped_ideas = [i for i in ideas_with_return if not i["mos_capped"]]

    def _bin_stats(bucket: list[dict[str, Any]]) -> dict[str, Any] | None:
        if len(bucket) < min_ideas:
            return {"count": len(bucket), "skipped": True}
        rets = [i["return"] for i in bucket]
        hr = sum(1 for r in rets if r > 0) / len(rets)
        acc = sum(1 for i in bucket if i["accurate"]) / len(bucket)
        return {
            "count": len(bucket),
            "hit_rate": round(hr, 3),
            "median_return_pct": round((_median(rets) or 0) * 100, 2),
            "accuracy_pct": round(acc * 100, 1),
        }

    mos_cap_impact: dict[str, Any] = {
        "capped": _bin_stats(mos_capped_ideas),
        "uncapped": _bin_stats(mos_uncapped_ideas),
    }
    if mos_capped_ideas and mos_uncapped_ideas:
        capped_hr = (mos_cap_impact["capped"] or {}).get("hit_rate")
        uncapped_hr = (mos_cap_impact["uncapped"] or {}).get("hit_rate")
        if capped_hr is not None and uncapped_hr is not None:
            notes.append(
                f"MoS-cap impact: capped hit_rate={capped_hr:.3f} vs uncapped={uncapped_hr:.3f} "
                f"(n_capped={len(mos_capped_ideas)}, n_uncapped={len(mos_uncapped_ideas)})"
            )

    # ── Calibration health: flag when conviction is not predictive ─────────────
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
    # Phase 9: warn if beat acceleration signal has no directional edge
    ba_accel = beat_acceleration_accuracy.get("accelerating") or {}
    ba_decel = beat_acceleration_accuracy.get("decelerating") or {}
    if (ba_accel.get("count") or 0) >= min_ideas and (ba_accel.get("directional_hit_rate") or 0) < 0.50:
        health_issues.append(
            f"beat_accel_signal_weak:{ba_accel.get('directional_hit_rate'):.3f}"
        )
    if (ba_decel.get("count") or 0) >= min_ideas and (ba_decel.get("directional_hit_rate") or 0) < 0.50:
        health_issues.append(
            f"beat_decel_signal_weak:{ba_decel.get('directional_hit_rate'):.3f}"
        )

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
        "score_component_correlations": score_component_correlations,
        "beat_acceleration_accuracy": beat_acceleration_accuracy,
        "mos_cap_impact": mos_cap_impact,
        "calibration_health": calibration_health,
        "calibration_issues": health_issues,
        "notes": notes,
        "lookback_days": lookback_days,
        "ideas_evaluated": n_all,
    }
