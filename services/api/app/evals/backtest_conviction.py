# app/evals/backtest_conviction.py
"""Conviction calibration harness.

Reads matured verdict_outcomes rows (the single realized-return backbone —
weekly-backfilled, benchmark-adjusted, maturity-gated; model_version is
filtered at READ time here, since the writer also keeps sonnet-prescreen
rows) and computes calibration metrics showing how well conviction
predicts realized returns.

PR-0.4 (Expectations Engine eval hygiene): previously re-derived 90d forward
returns from analyst_rankings + market_price_daily with its own filters —
one of five mutually inconsistent scorers. The requested `lookback_days`
window now snaps to the nearest ledger horizon (90 → 63);
`effective_horizon_days` in the result reports what was measured.

Usage (via API endpoint GET /engines/conviction/calibration):
  - Reads matured verdicts at the nearest ledger horizon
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
from ._verdict_reads import _has_analyst_research, nearest_horizon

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

    For each symbol in historical runs, computes the fixed-horizon return
    from run_ts to run_ts + 90 days using market_price_daily. Ideas that
    haven't matured yet (run_ts + 90d > now) are excluded to avoid
    look-ahead bias.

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

    # PR-0.4: thin read of matured verdict_outcomes rows at the ledger
    # horizon nearest the requested window (maturity stamped at backfill
    # time — no look-ahead; realized returns already computed there).
    horizon = nearest_horizon(lookback_days if lookback_days > 0 else 63)
    reg_filter = "AND vo.region = :region" if region else ""
    params: dict[str, Any] = {"hz": horizon}
    if region:
        params["region"] = region

    try:
        with engine.connect() as conn:
            # checklist_json (Phase 9 score components) rides along from
            # analyst_research when that table exists; degrade gracefully.
            if _has_analyst_research(conn):
                join_cols = "ar.checklist_json AS checklist_json"
                join_sql = ("LEFT JOIN analyst_research ar "
                            "ON ar.symbol = vo.symbol AND ar.run_ts = vo.verdict_run_ts")
            else:
                join_cols = "NULL AS checklist_json"
                join_sql = ""
            query = text(f"""
                SELECT
                    vo.symbol,
                    vo.region,
                    vo.view AS view,
                    vo.conviction,
                    vo.verdict_run_ts,
                    vo.realized_return,
                    vo.alpha,
                    {join_cols}
                FROM verdict_outcomes vo
                {join_sql}
                WHERE vo.horizon_days = :hz
                  AND vo.matured = TRUE
                  AND vo.realized_return IS NOT NULL
                  AND vo.model_version = 'lead_analyst:v1'
                  {reg_filter}
                  AND vo.view IN ('POSITIVE', 'NEGATIVE', 'NEUTRAL')
                  AND vo.conviction IS NOT NULL
                ORDER BY vo.verdict_run_ts DESC
                LIMIT 2000
            """)
            rows = conn.execute(query, params).mappings().all()
    except Exception as exc:
        log.warning("conviction_calibration: DB query failed: %s", exc)
        return {"error": str(exc), "bins": {}, "ideas_evaluated": 0}

    if not rows:
        return {"bins": {}, "ideas_evaluated": 0, "notes": ["No historical ideas found"]}

    import json as _json

    ideas_with_return: list[dict[str, Any]] = []
    _seen_days: set[tuple[str, str]] = set()

    for row in rows:
        sym = str(row["symbol"])
        view = str(row["view"])
        try:
            conviction = int(row["conviction"])
            ret = float(row["realized_return"])
        except (TypeError, ValueError):
            continue

        # Day-dedup (ported from pit_harvest): latest verdict per symbol-day.
        day_key = (sym, str(row.get("verdict_run_ts"))[:10])
        if day_key in _seen_days:
            continue
        _seen_days.add(day_key)

        # Parse checklist_json
        checklist = row.get("checklist_json") or {}
        if isinstance(checklist, str):
            try:
                checklist = _json.loads(checklist)
            except Exception:
                checklist = {}
        if not isinstance(checklist, dict):
            checklist = {}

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
        # accuracy_pct: only for directional views (POSITIVE/NEGATIVE); NEUTRAL always skipped.
        directional = [i for i in bucket if i["view"] in ("POSITIVE", "NEGATIVE")]
        accuracy = sum(1 for i in directional if i["accurate"]) / len(directional) if directional else None
        bins[bracket] = {
            "count": n,
            "hit_rate": round(hit_rate, 3),
            "median_return_pct": round(median_ret * 100, 2),
            "accuracy_pct": round(accuracy * 100, 1) if accuracy is not None else None,
            "directional_count": len(directional),
        }

    # Overall stats
    all_returns = [i["return"] for i in ideas_with_return]
    n_all = len(all_returns)
    all_sorted = sorted(all_returns)
    overall_median = (all_sorted[n_all // 2] if n_all % 2 == 1
                      else (all_sorted[n_all // 2 - 1] + all_sorted[n_all // 2]) / 2)

    # accuracy_pct: directional views only
    all_directional = [i for i in ideas_with_return if i["view"] in ("POSITIVE", "NEGATIVE")]
    overall_accuracy: float | None = (
        round(sum(1 for i in all_directional if i["accurate"]) / len(all_directional) * 100, 1)
        if all_directional else None
    )

    # Pure-Python Spearman (rank correlation) — no scipy dependency.
    def _spearman_simple(xs: list[float], ys: list[float]) -> float | None:
        n = len(xs)
        if n < 3:
            return None
        def _ranks(vals: list[float]) -> list[float]:
            sorted_vals = sorted(enumerate(vals), key=lambda t: t[1])
            ranks = [0.0] * n
            i = 0
            while i < n:
                j = i
                while j < n - 1 and sorted_vals[j + 1][1] == sorted_vals[i][1]:
                    j += 1
                avg_rank = (i + j) / 2.0 + 1
                for k in range(i, j + 1):
                    ranks[sorted_vals[k][0]] = avg_rank
                i = j + 1
            return ranks
        rx, ry = _ranks(xs), _ranks(ys)
        mx = sum(rx) / n
        my = sum(ry) / n
        num = sum((rx[i] - mx) * (ry[i] - my) for i in range(n))
        dx = sum((rx[i] - mx) ** 2 for i in range(n)) ** 0.5
        dy = sum((ry[i] - my) ** 2 for i in range(n)) ** 0.5
        if dx == 0 or dy == 0:
            return None
        return round(num / (dx * dy), 3)

    def _spearman_pair(key_a: str, key_b: str) -> float | None:
        pairs = [(i[key_a], i[key_b]) for i in ideas_with_return
                 if i.get(key_a) is not None and i.get(key_b) is not None]
        if len(pairs) < min_ideas:
            return None
        return _spearman_simple([p[0] for p in pairs], [p[1] for p in pairs])

    # Spearman rank correlation: conviction vs return
    signal_correlations: dict[str, float | None] = {}
    convictions = [i["conviction"] for i in ideas_with_return]
    corr = _spearman_simple(convictions, all_returns)
    if corr is not None:
        signal_correlations["conviction_vs_return"] = corr
        notes.append(f"Spearman(conviction, return) = {corr:.3f} (n={n_all})")

    overall_hit_rate = round(sum(1 for r in all_returns if r > 0) / n_all, 3)

    # ── Phase 9: score component correlations ──────────────────────────────────
    score_component_correlations: dict[str, float | None] = {
        "quality_vs_return": _spearman_pair("quality_score", "return"),
        "valuation_vs_return": _spearman_pair("valuation_score", "return"),
        "risk_vs_return": _spearman_pair("risk_score", "return"),
        "conviction_vs_valuation": _spearman_pair("conviction", "valuation_score"),
    }
    _n_with_scores = sum(1 for i in ideas_with_return if i.get("quality_score") is not None)
    if _n_with_scores == 0:
        notes.append("score_component_correlations: no Phase 9 score data yet — run analyst to generate new rankings")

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
        dir_bucket = [i for i in bucket if i["view"] in ("POSITIVE", "NEGATIVE")]
        acc = sum(1 for i in dir_bucket if i["accurate"]) / len(dir_bucket) if dir_bucket else None
        return {
            "count": len(bucket),
            "hit_rate": round(hr, 3),
            "median_return_pct": round((_median(rets) or 0) * 100, 2),
            "accuracy_pct": round(acc * 100, 1) if acc is not None else None,
            "directional_count": len(dir_bucket),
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
    spearman_corr = signal_correlations.get("conviction_vs_return")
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
            "accuracy_pct": overall_accuracy,
            "directional_count": len(all_directional),
        },
        "signal_correlations": signal_correlations,
        "score_component_correlations": score_component_correlations,
        "beat_acceleration_accuracy": beat_acceleration_accuracy,
        "mos_cap_impact": mos_cap_impact,
        "calibration_health": calibration_health,
        "calibration_issues": health_issues,
        "notes": notes,
        "lookback_days": lookback_days,
        "effective_horizon_days": horizon,
        "ideas_evaluated": n_all,
    }
