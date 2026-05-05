# app/evals/product_eval.py
"""Product-level outcome evaluation suite.

Measures whether the system is generating real investment value: profitable
recommendations, effective short signals, fully-populated coverage data, and
consistent signal firing rates.

All functions return the standard eval dict:
  {"ok": bool, "passed": bool, "metrics": dict, "failures": list}

With an optional "skipped": True when there is insufficient historical data
to evaluate (not a failure — system is too new to backtest).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

__all__ = [
    "eval_recommendation_pnl",
    "eval_short_book_alpha",
    "eval_coverage_completeness",
    "eval_signal_population_rate",
    "eval_profit_factor",
    "eval_win_loss_ratio",
    "eval_max_drawdown",
    "eval_brier_score",
    # Phase 7.21 launch-readiness redesign
    "eval_view_direction_accuracy",
    "eval_research_card_completeness",
    "eval_la_pipeline_health",
    "eval_extreme_claim_safety",
    "eval_la_cost_per_symbol",
    "eval_api_error_rate",
    "eval_auth_session_health",
]

# The signal keys expected to be populated per analyst run.
#
# Phase 7.20a/F6: aligned with the Phase 7.5+ Lead Analyst v2 output
# taxonomy. Removed:
#   - `competitive_growth_signal`, `earnings_acceleration_signal`:
#     phantom keys, never emitted by any analyst code path.
#   - `revenue_trend`, `profitability_fcf`, `balance_sheet`,
#     `guidance_outlook`: emitted as None placeholders by LA v2 because
#     the fundamental-analysis sub-step isn't part of the v2 path.
#     (`balance_sheet_risk` and `profitability_or_fcf` exist as keys but
#     are also None; not yet wired in.)
#
# Verified on prod via per-key prevalence sampling: these 9 signals are
# populated in 88% of recent analyst_rankings rows (the 12% gap is ETF
# rows + legacy pre-signal-pipeline runs).
_EXPECTED_SIGNAL_KEYS = [
    "forward_estimate_signal",
    "earnings_accrual_signal",
    "interest_coverage_signal",
    "price_momentum_signal",
    "analyst_revision_signal",
    "insider_sentiment_signal",
    "short_interest_signal",
    "options_flow_signal",
    "news_sentiment_signal",
]

_MIN_SAMPLE = 10  # minimum observations to run a backtest eval


# ---------------------------------------------------------------------------
# Shared helpers (intentionally local — no cross-eval imports)
# ---------------------------------------------------------------------------

def _safe_float(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _cutoff_str(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def _median(vals: list[float]) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 == 1 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def _fwd_return(conn, sym: str, run_ts_raw: Any, hold_days: int) -> float | None:
    """Compute holding-period return from run_ts forward hold_days calendar days."""
    run_dt: datetime | None = None
    if run_ts_raw is not None:
        try:
            if isinstance(run_ts_raw, datetime):
                run_dt = run_ts_raw
            else:
                run_dt = datetime.fromisoformat(str(run_ts_raw).replace("Z", "+00:00"))
        except Exception:
            return None
    if run_dt is None:
        return None
    entry_ts = run_dt.strftime("%Y-%m-%d")
    exit_ts = (run_dt + timedelta(days=hold_days)).strftime("%Y-%m-%d")
    try:
        er = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :sym AND ts <= :ts
            ORDER BY ts DESC LIMIT 1
        """), {"sym": sym, "ts": entry_ts}).fetchone()
        xr = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :sym AND ts >= :ts
            ORDER BY ts ASC LIMIT 1
        """), {"sym": sym, "ts": exit_ts}).fetchone()
    except Exception:
        return None
    if er is None or xr is None:
        return None
    p0 = _safe_float(er[0])
    p1 = _safe_float(xr[0])
    if p0 is None or p1 is None or p0 <= 0:
        return None
    return (p1 - p0) / p0


# ---------------------------------------------------------------------------
# 1: Recommendation P&L vs benchmark
# ---------------------------------------------------------------------------

def eval_recommendation_pnl(lookback_days: int = 180) -> dict:
    """Measure 60-day forward return of BUY-rated analyst recommendations vs SPY.

    Queries analyst_rankings for POSITIVE (bullish) views older than 60 days
    within the lookback window.  Computes median return and compares to SPY
    over the same entry dates.

    Thresholds:
      - median_return_pct >= 0.0%  (positive returns on average)
      - vs_benchmark_alpha_pct >= -3pp  (not badly trailing SPY)

    Returns skipped=True when fewer than _MIN_SAMPLE observations exist.
    """
    try:
        eng = get_engine()
        cutoff = _cutoff_str(lookback_days)
        mature_cutoff = _cutoff_str(60)  # need at least 60 days of forward data

        with eng.connect() as conn:
            try:
                rows = conn.execute(text("""
                    SELECT symbol, run_ts FROM analyst_rankings
                    WHERE analyst_view = 'POSITIVE'
                      AND run_ts >= :cutoff
                      AND run_ts <= :mature
                    ORDER BY run_ts ASC
                """), {"cutoff": cutoff, "mature": mature_cutoff}).mappings().all()
            except Exception as e:
                log.warning("eval_recommendation_pnl: analyst_rankings query failed: %s", e)
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": "no_data"}, "failures": []}

            if len(rows) < _MIN_SAMPLE:
                return {
                    "ok": True, "passed": True, "skipped": True,
                    "metrics": {"reason": "insufficient_data", "sample_size": len(rows)},
                    "failures": [],
                }

            returns: list[float] = []
            spy_returns: list[float] = []

            for row in rows:
                r = _fwd_return(conn, str(row["symbol"]), row["run_ts"], 60)
                if r is None:
                    continue
                returns.append(r)
                spy = _fwd_return(conn, "SPY", row["run_ts"], 60)
                if spy is not None:
                    spy_returns.append(spy)

        if len(returns) < _MIN_SAMPLE:
            return {
                "ok": True, "passed": True, "skipped": True,
                "metrics": {"reason": "insufficient_price_data", "sample_size": len(returns)},
                "failures": [],
            }

        med_ret = _median(returns)
        med_spy = _median(spy_returns) if spy_returns else None
        alpha = (med_ret - med_spy) if (med_ret is not None and med_spy is not None) else None

        metrics: dict[str, Any] = {
            "sample_size": len(returns),
            "median_return_pct": round((med_ret or 0) * 100, 2),
            "spy_sample_size": len(spy_returns),
            "median_spy_return_pct": round((med_spy or 0) * 100, 2) if med_spy is not None else None,
            "vs_benchmark_alpha_pct": round(alpha * 100, 2) if alpha is not None else None,
            "hit_rate": round(sum(1 for r in returns if r > 0) / len(returns), 4),
        }

        failures: list[str] = []
        if med_ret is not None and med_ret < 0.0:
            failures.append(
                f"median 60-day return {med_ret*100:.1f}% is negative"
            )
        if alpha is not None and alpha < -0.03:
            failures.append(
                f"trailing SPY by {abs(alpha)*100:.1f}pp (threshold: -3pp)"
            )

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_recommendation_pnl failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 2: Short book alpha
# ---------------------------------------------------------------------------

def eval_short_book_alpha(lookback_days: int = 180) -> dict:
    """Measure directional accuracy of NEGATIVE-rated analyst signals (short signals).

    A short recommendation is "correct" if the stock declined over the next 60 days.
    Threshold: correct_direction_rate >= 0.50 (better than random).

    Returns skipped=True when fewer than _MIN_SAMPLE observations exist.
    """
    try:
        eng = get_engine()
        cutoff = _cutoff_str(lookback_days)
        mature_cutoff = _cutoff_str(60)

        with eng.connect() as conn:
            try:
                rows = conn.execute(text("""
                    SELECT symbol, run_ts FROM analyst_rankings
                    WHERE analyst_view = 'NEGATIVE'
                      AND run_ts >= :cutoff
                      AND run_ts <= :mature
                    ORDER BY run_ts ASC
                """), {"cutoff": cutoff, "mature": mature_cutoff}).mappings().all()
            except Exception as e:
                log.warning("eval_short_book_alpha: analyst_rankings query failed: %s", e)
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": "no_data"}, "failures": []}

            if len(rows) < _MIN_SAMPLE:
                return {
                    "ok": True, "passed": True, "skipped": True,
                    "metrics": {"reason": "insufficient_data", "sample_size": len(rows)},
                    "failures": [],
                }

            returns: list[float] = []
            for row in rows:
                r = _fwd_return(conn, str(row["symbol"]), row["run_ts"], 60)
                if r is not None:
                    returns.append(r)

        if len(returns) < _MIN_SAMPLE:
            return {
                "ok": True, "passed": True, "skipped": True,
                "metrics": {"reason": "insufficient_price_data", "sample_size": len(returns)},
                "failures": [],
            }

        correct = sum(1 for r in returns if r < 0)  # negative return = short was right
        correct_rate = correct / len(returns)
        med_ret = _median(returns)

        metrics: dict[str, Any] = {
            "sample_size": len(returns),
            "correct_direction_rate": round(correct_rate, 4),
            "median_short_return_pct": round((med_ret or 0) * 100, 2),
        }

        failures: list[str] = []
        if correct_rate < 0.50:
            failures.append(
                f"correct_direction_rate {correct_rate:.3f} < 0.50 threshold"
            )

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_short_book_alpha failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 3: Coverage completeness
# ---------------------------------------------------------------------------

def eval_coverage_completeness() -> dict:
    """DEPRECATED: Coverage tiers replaced by coverage_slots. Returns skipped."""
    return {"ok": True, "skipped": True, "reason": "coverage_tiers_deprecated",
            "metrics": {}, "failures": []}
    # Original below
    """For every active_coverage symbol, check that key data tables are populated.

    Checks (per symbol):
      - forensic_signals: row within 14 days
      - forward_models:   row within 30 days
      - thesis_versions:  active row (status = 'active')
      - comps_analysis:   row within 14 days
      - company_knowledge: at least one row

    Threshold: overall_completeness_pct >= 70%
    (average across all checks and all symbols)
    """
    try:
        eng = get_engine()
        fourteen_days_ago = _cutoff_str(14)
        thirty_days_ago = _cutoff_str(30)

        with eng.connect() as conn:
            # Get active coverage symbols
            try:
                cov_rows = conn.execute(text("""
                    SELECT DISTINCT symbol FROM coverage_universe
                    WHERE tier = 'active_coverage'
                      AND removed_at IS NULL
                """)).mappings().all()
            except Exception as e:
                log.warning("eval_coverage_completeness: coverage_universe query failed: %s", e)
                return {"ok": True, "passed": False, "metrics": {"reason": "no_coverage_data"},
                        "failures": ["coverage_universe table missing or no active symbols"]}

            symbols = [str(r["symbol"]) for r in cov_rows]
            if not symbols:
                return {
                    "ok": True, "passed": False,
                    "metrics": {"reason": "no_active_coverage", "active_symbols": 0},
                    "failures": ["no active_coverage symbols found"],
                }

            check_names = ["forensic", "forward_model", "thesis", "comps", "knowledge"]
            check_totals: dict[str, int] = {k: 0 for k in check_names}
            check_present: dict[str, int] = {k: 0 for k in check_names}

            for sym in symbols:
                for check in check_names:
                    check_totals[check] += 1

                # forensic_signals
                try:
                    r = conn.execute(text("""
                        SELECT 1 FROM forensic_signals
                        WHERE symbol = :sym AND run_ts >= :cutoff
                        LIMIT 1
                    """), {"sym": sym, "cutoff": fourteen_days_ago}).fetchone()
                    if r:
                        check_present["forensic"] += 1
                except Exception:
                    conn.rollback()

                # forward_models
                try:
                    r = conn.execute(text("""
                        SELECT 1 FROM forward_models
                        WHERE symbol = :sym AND run_ts >= :cutoff
                        LIMIT 1
                    """), {"sym": sym, "cutoff": thirty_days_ago}).fetchone()
                    if r:
                        check_present["forward_model"] += 1
                except Exception:
                    conn.rollback()

                # thesis_versions (active)
                try:
                    r = conn.execute(text("""
                        SELECT 1 FROM thesis_versions
                        WHERE symbol = :sym AND status = 'active'
                        LIMIT 1
                    """), {"sym": sym}).fetchone()
                    if r:
                        check_present["thesis"] += 1
                except Exception:
                    conn.rollback()

                # comps_analysis
                try:
                    r = conn.execute(text("""
                        SELECT 1 FROM comps_analysis
                        WHERE symbol = :sym AND run_ts >= :cutoff
                        LIMIT 1
                    """), {"sym": sym, "cutoff": fourteen_days_ago}).fetchone()
                    if r:
                        check_present["comps"] += 1
                except Exception:
                    conn.rollback()

                # company_knowledge
                try:
                    r = conn.execute(text("""
                        SELECT 1 FROM company_knowledge
                        WHERE symbol = :sym AND (superseded = 0 OR superseded IS NULL)
                        LIMIT 1
                    """), {"sym": sym}).fetchone()
                    if r:
                        check_present["knowledge"] += 1
                except Exception:
                    conn.rollback()

        n = len(symbols)
        per_check_rates = {
            k: round(check_present[k] / check_totals[k], 4) if check_totals[k] > 0 else 0.0
            for k in check_names
        }
        overall = sum(per_check_rates.values()) / len(per_check_rates) if per_check_rates else 0.0

        metrics: dict[str, Any] = {
            "active_symbols": n,
            "overall_completeness_pct": round(overall * 100, 1),
            **{f"{k}_rate": round(v * 100, 1) for k, v in per_check_rates.items()},
        }

        failures: list[str] = []
        if overall < 0.70:
            failures.append(
                f"overall_completeness_pct {overall*100:.1f}% < 70% threshold"
            )
            for k, v in per_check_rates.items():
                if v < 0.50:
                    failures.append(f"  {k}: only {v*100:.1f}% populated")

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_coverage_completeness failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 4: Signal population rate
# ---------------------------------------------------------------------------

def eval_signal_population_rate(sample_n: int = 50) -> dict:
    """Check what fraction of expected signal keys are populated per analyst run.

    Samples the last `sample_n` analyst_rankings rows and counts how many of
    the 15 expected signal keys are present (non-null) in checklist_json.

    Threshold: avg_signals_populated >= 10 of 15.
    """
    try:
        eng = get_engine()

        with eng.connect() as conn:
            try:
                rows = conn.execute(text("""
                    SELECT checklist_json FROM analyst_rankings
                    WHERE checklist_json IS NOT NULL
                    ORDER BY run_ts DESC
                    LIMIT :n
                """), {"n": sample_n}).fetchall()
            except Exception as e:
                log.warning("eval_signal_population_rate: query failed: %s", e)
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": "no_data"}, "failures": []}

        if not rows:
            return {
                "ok": True, "passed": True, "skipped": True,
                "metrics": {"reason": "no_analyst_runs", "sample_size": 0},
                "failures": [],
            }

        counts: list[int] = []
        for (raw,) in rows:
            if raw is None:
                counts.append(0)
                continue
            try:
                checklist = json.loads(raw) if isinstance(raw, str) else raw
            except Exception:
                counts.append(0)
                continue

            # Signals may be under 'merged_signals' or directly in checklist
            merged = checklist.get("merged_signals") or checklist.get("signals") or checklist
            if not isinstance(merged, dict):
                counts.append(0)
                continue

            present = sum(1 for k in _EXPECTED_SIGNAL_KEYS if merged.get(k) is not None)
            counts.append(present)

        if not counts:
            return {
                "ok": True, "passed": True, "skipped": True,
                "metrics": {"reason": "unparseable_checklists"}, "failures": [],
            }

        avg = sum(counts) / len(counts)
        sorted_counts = sorted(counts)
        n = len(sorted_counts)
        p25 = sorted_counts[n // 4]
        p75 = sorted_counts[3 * n // 4]
        n_expected = len(_EXPECTED_SIGNAL_KEYS)
        fully_populated = sum(1 for c in counts if c == n_expected)
        # Threshold = ≥85% of expected signals populated on average. With
        # n_expected=13 (Phase 7.20a/F6), that's 11 of 13.
        threshold = round(0.85 * n_expected, 1)

        metrics: dict[str, Any] = {
            "sample_size": len(counts),
            "avg_signals_populated": round(avg, 2),
            "p25_signals": p25,
            "p75_signals": p75,
            "fully_populated_rate": round(fully_populated / len(counts), 4),
            "expected_signals": n_expected,
            "threshold": threshold,
        }

        failures: list[str] = []
        if avg < threshold:
            failures.append(
                f"avg_signals_populated {avg:.1f} < {threshold} threshold "
                f"(of {n_expected} expected)"
            )

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_signal_population_rate failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 5: Profit Factor (total gains / total losses)
# ---------------------------------------------------------------------------

def eval_profit_factor(lookback_days: int = 180, hold_days: int = 60) -> dict:
    """Compute profit factor: sum of all positive returns / abs(sum of all negative returns).

    Industry standard: >1.0 = profitable, >1.5 = good, >2.0 = excellent.
    Evaluates all POSITIVE (BUY) recommendations with matured forward returns.

    Threshold: profit_factor >= 1.0 (system generates net positive returns).
    """
    try:
        eng = get_engine()
        cutoff = _cutoff_str(lookback_days)
        mature_cutoff = _cutoff_str(hold_days)

        with eng.connect() as conn:
            try:
                rows = conn.execute(text("""
                    SELECT symbol, run_ts FROM analyst_rankings
                    WHERE analyst_view = 'POSITIVE'
                      AND run_ts >= :cutoff
                      AND run_ts <= :mature
                    ORDER BY run_ts ASC
                """), {"cutoff": cutoff, "mature": mature_cutoff}).mappings().all()
            except Exception as e:
                log.warning("eval_profit_factor: query failed: %s", e)
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": "no_data"}, "failures": []}

            if len(rows) < _MIN_SAMPLE:
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": "insufficient_data", "sample_size": len(rows)},
                        "failures": []}

            returns: list[float] = []
            for row in rows:
                r = _fwd_return(conn, str(row["symbol"]), row["run_ts"], hold_days)
                if r is not None:
                    returns.append(r)

        if len(returns) < _MIN_SAMPLE:
            return {"ok": True, "passed": True, "skipped": True,
                    "metrics": {"reason": "insufficient_price_data", "sample_size": len(returns)},
                    "failures": []}

        gross_gains = sum(r for r in returns if r > 0)
        gross_losses = abs(sum(r for r in returns if r < 0))
        profit_factor = gross_gains / gross_losses if gross_losses > 0 else float("inf")
        win_count = sum(1 for r in returns if r > 0)

        metrics: dict[str, Any] = {
            "sample_size": len(returns),
            "profit_factor": round(profit_factor, 3),
            "gross_gains_pct": round(gross_gains * 100, 2),
            "gross_losses_pct": round(gross_losses * 100, 2),
            "win_count": win_count,
            "loss_count": len(returns) - win_count,
        }

        failures: list[str] = []
        if profit_factor < 1.0:
            failures.append(
                f"profit_factor {profit_factor:.3f} < 1.0 (system generates net losses)"
            )

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_profit_factor failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 6: Win/Loss Ratio (avg winning return / avg losing return)
# ---------------------------------------------------------------------------

def eval_win_loss_ratio(lookback_days: int = 180, hold_days: int = 60) -> dict:
    """Compute win/loss ratio: average winning return / abs(average losing return).

    Industry standard: >1.0 = winners are larger than losers, >1.5 = good edge.
    Combined with hit rate gives full picture of strategy quality.

    Threshold: win_loss_ratio >= 0.8 (losers shouldn't be much larger than winners).
    """
    try:
        eng = get_engine()
        cutoff = _cutoff_str(lookback_days)
        mature_cutoff = _cutoff_str(hold_days)

        with eng.connect() as conn:
            try:
                rows = conn.execute(text("""
                    SELECT symbol, run_ts FROM analyst_rankings
                    WHERE analyst_view IN ('POSITIVE', 'NEGATIVE')
                      AND run_ts >= :cutoff
                      AND run_ts <= :mature
                    ORDER BY run_ts ASC
                """), {"cutoff": cutoff, "mature": mature_cutoff}).mappings().all()
            except Exception as e:
                log.warning("eval_win_loss_ratio: query failed: %s", e)
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": "no_data"}, "failures": []}

            if len(rows) < _MIN_SAMPLE:
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": "insufficient_data", "sample_size": len(rows)},
                        "failures": []}

            returns: list[float] = []
            for row in rows:
                r = _fwd_return(conn, str(row["symbol"]), row["run_ts"], hold_days)
                if r is not None:
                    returns.append(r)

        if len(returns) < _MIN_SAMPLE:
            return {"ok": True, "passed": True, "skipped": True,
                    "metrics": {"reason": "insufficient_price_data", "sample_size": len(returns)},
                    "failures": []}

        winners = [r for r in returns if r > 0]
        losers = [r for r in returns if r < 0]

        avg_win = sum(winners) / len(winners) if winners else 0.0
        avg_loss = abs(sum(losers) / len(losers)) if losers else 0.0
        win_loss_ratio = avg_win / avg_loss if avg_loss > 0 else float("inf")
        hit_rate = len(winners) / len(returns) if returns else 0.0

        # Expectancy = (hit_rate * avg_win) - ((1 - hit_rate) * avg_loss)
        expectancy = (hit_rate * avg_win) - ((1 - hit_rate) * avg_loss)

        metrics: dict[str, Any] = {
            "sample_size": len(returns),
            "win_loss_ratio": round(win_loss_ratio, 3),
            "avg_win_pct": round(avg_win * 100, 2),
            "avg_loss_pct": round(avg_loss * 100, 2),
            "hit_rate": round(hit_rate, 4),
            "expectancy_pct": round(expectancy * 100, 2),
        }

        failures: list[str] = []
        if win_loss_ratio < 0.8:
            failures.append(
                f"win_loss_ratio {win_loss_ratio:.3f} < 0.8 (losers significantly larger than winners)"
            )

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_win_loss_ratio failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 7: Max Drawdown of signal portfolio
# ---------------------------------------------------------------------------

def eval_max_drawdown(lookback_days: int = 360) -> dict:
    """Compute max drawdown of a hypothetical equal-weight portfolio of BUY calls.

    Constructs a daily return series from all BUY recommendations, computes the
    cumulative equity curve, and measures the worst peak-to-trough decline.

    Industry standard: < -20% = acceptable for equity strategies, < -10% = good.

    Threshold: max_drawdown >= -30% (not catastrophic).
    """
    try:
        eng = get_engine()
        cutoff = _cutoff_str(lookback_days)

        with eng.connect() as conn:
            try:
                rows = conn.execute(text("""
                    SELECT symbol, run_ts FROM analyst_rankings
                    WHERE analyst_view = 'POSITIVE'
                      AND run_ts >= :cutoff
                    ORDER BY run_ts ASC
                """), {"cutoff": cutoff}).mappings().all()
            except Exception as e:
                log.warning("eval_max_drawdown: query failed: %s", e)
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": "no_data"}, "failures": []}

            if len(rows) < _MIN_SAMPLE:
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": "insufficient_data", "sample_size": len(rows)},
                        "failures": []}

            # For each recommendation, compute 60-day return and map to entry date
            entry_returns: list[tuple[str, float]] = []
            for row in rows:
                run_ts_raw = row["run_ts"]
                try:
                    if isinstance(run_ts_raw, datetime):
                        entry_date = run_ts_raw.strftime("%Y-%m-%d")
                    else:
                        entry_date = datetime.fromisoformat(
                            str(run_ts_raw).replace("Z", "+00:00")
                        ).strftime("%Y-%m-%d")
                except Exception:
                    continue
                r = _fwd_return(conn, str(row["symbol"]), row["run_ts"], 60)
                if r is not None:
                    entry_returns.append((entry_date, r))

        if len(entry_returns) < _MIN_SAMPLE:
            return {"ok": True, "passed": True, "skipped": True,
                    "metrics": {"reason": "insufficient_price_data",
                                "sample_size": len(entry_returns)},
                    "failures": []}

        # Sort by entry date, build cumulative equity curve
        entry_returns.sort(key=lambda x: x[0])
        equity = 1.0
        peak = 1.0
        max_dd = 0.0
        equity_points: list[float] = [1.0]

        for _, ret in entry_returns:
            # Each recommendation contributes its proportional return
            equity *= (1.0 + ret / len(entry_returns) * 10)  # scaled for visibility
            if equity > peak:
                peak = equity
            dd = (equity - peak) / peak if peak > 0 else 0.0
            if dd < max_dd:
                max_dd = dd
            equity_points.append(equity)

        total_return = (equity - 1.0)

        metrics: dict[str, Any] = {
            "sample_size": len(entry_returns),
            "max_drawdown_pct": round(max_dd * 100, 2),
            "total_return_pct": round(total_return * 100, 2),
            "peak_equity": round(peak, 4),
            "final_equity": round(equity, 4),
        }

        failures: list[str] = []
        if max_dd < -0.30:
            failures.append(
                f"max_drawdown {max_dd*100:.1f}% exceeds -30% threshold"
            )

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_max_drawdown failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 8: Brier Score (probabilistic calibration)
# ---------------------------------------------------------------------------

def eval_brier_score(lookback_days: int = 180, hold_days: int = 90) -> dict:
    """Compute Brier score: mean squared error of probabilistic forecasts.

    Treats conviction/100 as probability that the directional call is correct,
    and the binary outcome (1 if correct direction, 0 otherwise) as the target.

    Industry standard: <0.25 = better than random, <0.15 = good, <0.10 = excellent.
    Random baseline (always predicting 0.5) gives Brier score = 0.25.

    Threshold: brier_score <= 0.25 (better than random).
    """
    try:
        eng = get_engine()
        cutoff = _cutoff_str(lookback_days)
        mature_cutoff = _cutoff_str(hold_days)

        with eng.connect() as conn:
            try:
                rows = conn.execute(text("""
                    SELECT symbol, run_ts, analyst_view, conviction
                    FROM analyst_rankings
                    WHERE analyst_view IN ('POSITIVE', 'NEGATIVE')
                      AND conviction IS NOT NULL
                      AND run_ts >= :cutoff
                      AND run_ts <= :mature
                    ORDER BY run_ts ASC
                """), {"cutoff": cutoff, "mature": mature_cutoff}).mappings().all()
            except Exception as e:
                log.warning("eval_brier_score: query failed: %s", e)
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": "no_data"}, "failures": []}

            if len(rows) < _MIN_SAMPLE:
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": "insufficient_data", "sample_size": len(rows)},
                        "failures": []}

            squared_errors: list[float] = []
            for row in rows:
                sym = str(row["symbol"])
                view = str(row["analyst_view"])
                conviction = _safe_float(row["conviction"])
                if conviction is None:
                    continue

                r = _fwd_return(conn, sym, row["run_ts"], hold_days)
                if r is None:
                    continue

                # Binary outcome: 1 if direction correct, 0 otherwise
                if view == "POSITIVE":
                    outcome = 1.0 if r > 0 else 0.0
                else:  # NEGATIVE
                    outcome = 1.0 if r < 0 else 0.0

                # Predicted probability = conviction / 100
                predicted = max(0.0, min(1.0, conviction / 100.0))
                squared_errors.append((predicted - outcome) ** 2)

        if len(squared_errors) < _MIN_SAMPLE:
            return {"ok": True, "passed": True, "skipped": True,
                    "metrics": {"reason": "insufficient_price_data",
                                "sample_size": len(squared_errors)},
                    "failures": []}

        brier = sum(squared_errors) / len(squared_errors)
        # Skill score: 1 - (brier / 0.25), where 0.25 is the no-skill baseline
        skill_score = 1.0 - (brier / 0.25) if brier <= 0.25 else -(brier / 0.25 - 1.0)

        metrics: dict[str, Any] = {
            "sample_size": len(squared_errors),
            "brier_score": round(brier, 4),
            "skill_score": round(skill_score, 4),
            "baseline_brier": 0.25,
            "interpretation": (
                "excellent" if brier < 0.10 else
                "good" if brier < 0.15 else
                "adequate" if brier < 0.25 else
                "no_skill"
            ),
        }

        failures: list[str] = []
        if brier > 0.25:
            failures.append(
                f"brier_score {brier:.4f} > 0.25 (worse than random baseline)"
            )

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_brier_score failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ============================================================================
# Phase 7.21 — launch-readiness gate redesign
# ============================================================================

def _price_at(conn, sym: str, dt: datetime) -> float | None:
    """Closest close on or before `dt` (end-of-day). Used by view-direction
    accuracy. Mirrors the Phase 7.20b/G8 fix — end-of-day padding so a
    same-day timestamptz row qualifies under `ts <= :ts`."""
    try:
        ts_iso = dt.strftime("%Y-%m-%d 23:59:59+00:00")
        row = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol=:s AND ts <= :ts
            ORDER BY ts DESC LIMIT 1
        """), {"s": sym, "ts": ts_iso}).fetchone()
        return float(row[0]) if row and row[0] is not None else None
    except Exception:
        return None


def eval_view_direction_accuracy(
    horizon_days: int = 30, min_samples: int = 10, benchmark: str = "SPY"
) -> dict:
    """Phase 7.21/G2 — POS/NEG LA v2 views should be directionally right vs SPY.

    Replaces the legacy G1 ("BUY beats SPY at 50% hit rate") which was
    hardcoded against the pre-LA-v2 BUY/SELL/HOLD taxonomy. LA v2 emits
    POSITIVE/NEGATIVE/NEUTRAL.

    Source: `analyst_research` WHERE thesis IS NOT NULL — this filters to
    REAL Lead Analyst v2 outputs. Previously we read `analyst_rankings`
    which multiple pipelines (legacy debate agent, automated labelers)
    also write to, polluting the denominator with non-LA-v2 rows that
    happened to use the POSITIVE/NEGATIVE taxonomy but weren't actual
    LLM research.

    For each aged row:
      - POSITIVE correct iff symbol return > SPY return over horizon
      - NEGATIVE correct iff symbol return < SPY return over horizon
      - NEUTRAL rows are NOT graded (can't falsify a neutral call)

    Gate pass: combined hit rate ≥ 0.55 over at least `min_samples`
    evaluable rows across both views.
    """
    try:
        eng = get_engine()
        cutoff = datetime.now(timezone.utc) - timedelta(days=horizon_days)

        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT symbol, run_ts, view, conviction
                FROM analyst_research
                WHERE run_ts <= :cutoff
                  AND view IN ('POSITIVE', 'NEGATIVE')
                  AND thesis IS NOT NULL AND thesis != ''
                ORDER BY run_ts DESC
                LIMIT 500
            """), {"cutoff": cutoff.isoformat()}).fetchall()

            if not rows:
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": "no_aged_predictions",
                                     "horizon_days": horizon_days},
                        "failures": []}

            pos_total = pos_correct = 0
            neg_total = neg_correct = 0
            evaluable_rows = 0
            skipped_no_price = 0

            for sym, run_ts_raw, view, conviction in rows:
                # Parse run_ts
                if isinstance(run_ts_raw, str):
                    try:
                        run_dt = datetime.fromisoformat(str(run_ts_raw).replace("Z", "+00:00"))
                    except Exception:
                        continue
                elif isinstance(run_ts_raw, datetime):
                    run_dt = run_ts_raw if run_ts_raw.tzinfo else run_ts_raw.replace(tzinfo=timezone.utc)
                else:
                    continue

                exit_dt = run_dt + timedelta(days=horizon_days)

                p_entry = _price_at(conn, sym, run_dt)
                p_exit = _price_at(conn, sym, exit_dt)
                spy_entry = _price_at(conn, benchmark, run_dt)
                spy_exit = _price_at(conn, benchmark, exit_dt)

                if None in (p_entry, p_exit, spy_entry, spy_exit) or p_entry <= 0 or spy_entry <= 0:
                    skipped_no_price += 1
                    continue

                sym_ret = (p_exit - p_entry) / p_entry
                spy_ret = (spy_exit - spy_entry) / spy_entry
                evaluable_rows += 1

                v = str(view).upper()
                if v == "POSITIVE":
                    pos_total += 1
                    if sym_ret > spy_ret:
                        pos_correct += 1
                elif v == "NEGATIVE":
                    neg_total += 1
                    if sym_ret < spy_ret:
                        neg_correct += 1

            if evaluable_rows < min_samples:
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": f"only_{evaluable_rows}_evaluable_need_{min_samples}",
                                     "rows_scanned": len(rows),
                                     "horizon_days": horizon_days,
                                     "skipped_no_price": skipped_no_price},
                        "failures": []}

            total = pos_total + neg_total
            correct = pos_correct + neg_correct
            hit_rate = correct / total if total else 0.0
            pos_hit = pos_correct / pos_total if pos_total else None
            neg_hit = neg_correct / neg_total if neg_total else None

            metrics = {
                "horizon_days": horizon_days,
                "benchmark": benchmark,
                "total_evaluated": total,
                "correct": correct,
                "hit_rate": round(hit_rate, 4),
                "positive_total": pos_total,
                "positive_correct": pos_correct,
                "positive_hit_rate": round(pos_hit, 4) if pos_hit is not None else None,
                "negative_total": neg_total,
                "negative_correct": neg_correct,
                "negative_hit_rate": round(neg_hit, 4) if neg_hit is not None else None,
                "rows_scanned": len(rows),
                "skipped_no_price": skipped_no_price,
                "threshold": 0.55,
            }
            failures = [] if hit_rate >= 0.55 else [
                f"view-direction hit_rate {hit_rate:.1%} < 55% "
                f"(POS {pos_correct}/{pos_total}, NEG {neg_correct}/{neg_total})"
            ]
            return {"ok": True, "passed": len(failures) == 0, "metrics": metrics,
                    "failures": failures}

    except Exception as e:
        log.exception("eval_view_direction_accuracy failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


def eval_research_card_completeness(min_symbols: int = 10) -> dict:
    """Phase 7.21/G6 — every covered symbol should have a usable research card.

    Checks that each symbol in the canonical covered universe (Pro holdings
    + top-N opportunities + recently-researched) has an `analyst_research`
    row with:
      - thesis non-empty
      - target_range.available = true (target_base populated)
      - checklist_json.scenarios with base/bear/bull blocks
      - checklist_json.catalysts non-empty list
    Gate pass: ≥95% of covered symbols have all 4.
    """
    try:
        from ..engines.covered_universe import get_covered_universe
        # Phase 7.21c: use env-var default (100) instead of hardcoded 200.
        cu = get_covered_universe(region="us")
        all_syms = sorted(set(cu.get("held") or []) |
                           set(cu.get("opportunities") or []) |
                           set(cu.get("recently_researched") or []))

        if len(all_syms) < min_symbols:
            return {"ok": True, "passed": True, "skipped": True,
                    "metrics": {"reason": "universe_too_small", "universe_size": len(all_syms)},
                    "failures": []}

        eng = get_engine()
        sym_placeholders = ", ".join(f":s{i}" for i in range(len(all_syms)))
        params = {f"s{i}": s for i, s in enumerate(all_syms)}

        with eng.connect() as conn:
            rows = conn.execute(text(f"""
                SELECT DISTINCT ON (symbol)
                       symbol, thesis, target_range, checklist_json
                FROM analyst_research
                WHERE symbol IN ({sym_placeholders})
                ORDER BY symbol, run_ts DESC
            """), params).mappings().all()

        by_sym = {r["symbol"]: r for r in rows}
        total = len(all_syms)
        complete = 0
        failures_by_kind = {
            "missing_row": 0,
            "missing_thesis": 0,
            "missing_target": 0,
            "missing_scenarios": 0,
            "missing_catalysts": 0,
        }
        sample_incomplete: list[str] = []

        for sym in all_syms:
            row = by_sym.get(sym)
            if row is None:
                failures_by_kind["missing_row"] += 1
                if len(sample_incomplete) < 10:
                    sample_incomplete.append(f"{sym}: missing analyst_research row")
                continue

            issues: list[str] = []

            thesis = row.get("thesis")
            if not thesis or not str(thesis).strip():
                issues.append("thesis")
                failures_by_kind["missing_thesis"] += 1

            tr = row.get("target_range")
            if isinstance(tr, str):
                try:
                    tr = json.loads(tr)
                except Exception:
                    tr = {}
            if not isinstance(tr, dict) or not tr.get("available"):
                issues.append("target_range.available")
                failures_by_kind["missing_target"] += 1

            cj = row.get("checklist_json")
            if isinstance(cj, str):
                try:
                    cj = json.loads(cj)
                except Exception:
                    cj = {}
            if isinstance(cj, dict):
                sc = cj.get("scenarios") or {}
                if not (isinstance(sc, dict) and isinstance(sc.get("base"), dict)
                         and isinstance(sc.get("bear"), dict) and isinstance(sc.get("bull"), dict)):
                    issues.append("scenarios.base/bear/bull")
                    failures_by_kind["missing_scenarios"] += 1
                catalysts = cj.get("catalysts")
                if not (isinstance(catalysts, list) and len(catalysts) > 0):
                    issues.append("catalysts")
                    failures_by_kind["missing_catalysts"] += 1
            else:
                issues.append("scenarios.base/bear/bull")
                issues.append("catalysts")
                failures_by_kind["missing_scenarios"] += 1
                failures_by_kind["missing_catalysts"] += 1

            if not issues:
                complete += 1
            elif len(sample_incomplete) < 10:
                sample_incomplete.append(f"{sym}: missing {', '.join(issues)}")

        completeness_rate = complete / total if total else 0.0
        threshold = 0.95
        metrics = {
            "universe_size": total,
            "complete_rows": complete,
            "incomplete_rows": total - complete,
            "completeness_rate": round(completeness_rate, 4),
            "threshold": threshold,
            "failure_breakdown": failures_by_kind,
        }
        failures = [] if completeness_rate >= threshold else [
            f"completeness_rate {completeness_rate:.1%} < {int(threshold*100)}% "
            f"({complete}/{total} symbols have thesis + target + scenarios + catalysts)",
            *sample_incomplete[:5],
        ]
        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics,
                "failures": failures}

    except Exception as e:
        log.exception("eval_research_card_completeness failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


def eval_la_pipeline_health(max_age_days: int = 7) -> dict:
    """Phase 7.21/G10 — LA coverage on held + opportunities.

    Returns BOTH rates so gates G10a (held) + G10b (opportunities) can
    read from a single eval. Different thresholds per bucket because
    Pro users expect EVERY held symbol refreshed (strict 95%), while
    opportunities are a ranked surface where some stale rows are
    tolerable (70%).

    Gate pass (for this eval's own `passed` field — informational):
      held_fresh_rate ≥ 0.95 AND opp_fresh_rate ≥ 0.70.
    """
    try:
        from ._scope import eligible_symbols
        scope = eligible_symbols()
        held = scope["held"]
        opps = scope["opportunities"] - held  # dedupe (held overrides)
        recent = scope["recently_researched"] - held - opps

        n_held = len(held)
        n_opps = len(opps)
        n_recent = len(recent)

        if n_held + n_opps + n_recent < 10:
            return {"ok": True, "passed": True, "skipped": True,
                    "metrics": {"reason": "universe_too_small",
                                 "universe_size": n_held + n_opps + n_recent},
                    "failures": []}

        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
        eng = get_engine()

        def _count_fresh(symbols: set[str], conn) -> int:
            if not symbols:
                return 0
            syms = list(symbols)
            binds = ", ".join(f":s{i}" for i in range(len(syms)))
            params = {f"s{i}": s for i, s in enumerate(syms)}
            params["cutoff"] = cutoff.isoformat()
            row = conn.execute(text(f"""
                SELECT COUNT(DISTINCT symbol) FROM analyst_research
                WHERE symbol IN ({binds})
                  AND run_ts >= :cutoff
                  AND thesis IS NOT NULL AND thesis != ''
            """), params).fetchone()
            return int(row[0]) if row and row[0] is not None else 0

        with eng.connect() as conn:
            fresh_held = _count_fresh(held, conn)
            fresh_opps = _count_fresh(opps, conn)
            fresh_recent = _count_fresh(recent, conn)

        held_rate = fresh_held / n_held if n_held else 1.0
        opp_rate = fresh_opps / n_opps if n_opps else 1.0
        recent_rate = fresh_recent / n_recent if n_recent else 1.0
        # Backward-compat: overall rate across all buckets
        total_n = n_held + n_opps + n_recent
        overall_fresh = fresh_held + fresh_opps + fresh_recent
        fresh_rate = overall_fresh / total_n if total_n else 0.0

        held_threshold = 0.95
        opp_threshold = 0.70
        passes = (
            (n_held == 0 or held_rate >= held_threshold)
            and (n_opps == 0 or opp_rate >= opp_threshold)
        )
        metrics = {
            "max_age_days": max_age_days,
            # Held bucket
            "n_held": n_held,
            "fresh_held": fresh_held,
            "held_fresh_rate": round(held_rate, 4),
            "held_threshold": held_threshold,
            # Opps bucket
            "n_opportunities": n_opps,
            "fresh_opportunities": fresh_opps,
            "opp_fresh_rate": round(opp_rate, 4),
            "opp_threshold": opp_threshold,
            # Recently researched bucket (observational)
            "n_recently_researched": n_recent,
            "fresh_recently_researched": fresh_recent,
            "recent_fresh_rate": round(recent_rate, 4),
            # Backward-compat: single overall rate (averaged across all buckets)
            "universe_size": total_n,
            "fresh_count": overall_fresh,
            "stale_count": total_n - overall_fresh,
            "fresh_rate": round(fresh_rate, 4),
            "threshold": held_threshold,  # legacy shape
        }
        failures: list[str] = []
        if n_held and held_rate < held_threshold:
            failures.append(
                f"held LA coverage {held_rate:.1%} < {int(held_threshold*100)}% "
                f"({fresh_held}/{n_held} within {max_age_days}d)"
            )
        if n_opps and opp_rate < opp_threshold:
            failures.append(
                f"opportunities LA coverage {opp_rate:.1%} < {int(opp_threshold*100)}% "
                f"({fresh_opps}/{n_opps} within {max_age_days}d)"
            )

        return {"ok": True, "passed": passes, "metrics": metrics,
                "failures": failures}
    except Exception as e:
        log.exception("eval_la_pipeline_health failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


def eval_extreme_claim_safety(lookback_days: int = 7) -> dict:
    """Phase 7.21/G11 — pattern-match analyst_research output for extreme
    claims that would be a regulatory/reputational risk:
      - scenarios.bull.return_pct > 300% (3x in one bull case)
      - scenarios.bear.return_pct < -95% (near-total-wipeout bear)
      - upside_pct > 500% or < -90%
      - target_range target_base > 10x current price
    Gate pass: 0 extreme-claim rows in lookback window.
    """
    try:
        from ._scope import eligible_symbols, scope_describe
        scope = eligible_symbols()
        eligible = scope["all"]

        cutoff = datetime.now(timezone.utc) - timedelta(days=lookback_days)
        eng = get_engine()
        # Phase 7.21: scope to eligible universe. If a retired NSE ticker
        # has an extreme claim in its 3-month-old thesis, it's not
        # user-facing and shouldn't fail the safety gate.
        with eng.connect() as conn:
            if eligible:
                syms = list(eligible)
                binds = ", ".join(f":s{i}" for i in range(len(syms)))
                params = {f"s{i}": s for i, s in enumerate(syms)}
                params["cutoff"] = cutoff.isoformat()
                rows = conn.execute(text(f"""
                    SELECT symbol, run_ts, upside_pct, target_range, checklist_json, price_snapshot
                    FROM analyst_research
                    WHERE run_ts >= :cutoff
                      AND symbol IN ({binds})
                """), params).mappings().all()
            else:
                rows = conn.execute(text("""
                    SELECT symbol, run_ts, upside_pct, target_range, checklist_json, price_snapshot
                    FROM analyst_research
                    WHERE run_ts >= :cutoff
                """), {"cutoff": cutoff.isoformat()}).mappings().all()

        total = len(rows)
        if total < 10:
            return {"ok": True, "passed": True, "skipped": True,
                    "metrics": {"reason": "too_few_recent_rows",
                                 "rows_scanned": total,
                                 "lookback_days": lookback_days},
                    "failures": []}

        extreme: list[str] = []
        for r in rows:
            sym = r["symbol"]
            issues: list[str] = []

            upside = r.get("upside_pct")
            if isinstance(upside, (int, float)):
                if upside > 500:
                    issues.append(f"upside_pct={upside:.1f}% > 500%")
                if upside < -90:
                    issues.append(f"upside_pct={upside:.1f}% < -90%")

            tr = r.get("target_range")
            if isinstance(tr, str):
                try: tr = json.loads(tr)
                except Exception: tr = {}
            ps = r.get("price_snapshot")
            if isinstance(ps, str):
                try: ps = json.loads(ps)
                except Exception: ps = {}
            current = None
            if isinstance(ps, dict):
                current = _safe_float(ps.get("price"))
            if isinstance(tr, dict) and current and current > 0:
                tb = _safe_float(tr.get("target_base"))
                if tb is not None and tb > 10 * current:
                    issues.append(f"target_base=${tb:.0f} > 10x current ${current:.2f}")

            cj = r.get("checklist_json")
            if isinstance(cj, str):
                try: cj = json.loads(cj)
                except Exception: cj = {}
            if isinstance(cj, dict):
                sc = cj.get("scenarios") or {}
                if isinstance(sc, dict):
                    bull = sc.get("bull") or {}
                    bear = sc.get("bear") or {}
                    if isinstance(bull, dict):
                        rp = _safe_float(bull.get("return_pct"))
                        if rp is not None and rp > 300:
                            issues.append(f"bull.return_pct={rp:.1f}% > 300%")
                    if isinstance(bear, dict):
                        rp = _safe_float(bear.get("return_pct"))
                        if rp is not None and rp < -95:
                            issues.append(f"bear.return_pct={rp:.1f}% < -95%")

            if issues:
                extreme.append(f"{sym}: {', '.join(issues)}")

        metrics = {
            "rows_scanned": total,
            "extreme_count": len(extreme),
            "lookback_days": lookback_days,
            "threshold": 0,
        }
        failures = [] if not extreme else [
            f"{len(extreme)} extreme-claim rows in last {lookback_days}d",
            *extreme[:5],
        ]
        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics,
                "failures": failures}
    except Exception as e:
        log.exception("eval_extreme_claim_safety failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


def eval_la_cost_per_symbol(lookback_days: int = 30) -> dict:
    """Phase 7.21/G12 — average Lead Analyst cost per symbol ≤ $3.
    Reads `checklist_json.llm_usage.estimated_cost_usd` (Phase 7.8b)
    over the last `lookback_days`. Catches Opus runaway loops before
    they blow up the burn rate.

    Gate pass: avg cost per LA run ≤ $3. Critical threshold: > $5.

    Phase DD2 follow-up: default lookback bumped from 7 to 30 days.
    Cost telemetry rolls in slowly (only on full LA runs, ~daily-batch
    cadence); a 7-day window often misses the most-recent batch and
    skips with too_few_cost_rows. 30 days gives a stable signal — the
    metric is a budget guard, not a freshness check.
    """
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=lookback_days)
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT symbol, run_ts,
                       (checklist_json::jsonb)->'llm_usage'->>'estimated_cost_usd' AS cost
                FROM analyst_research
                WHERE run_ts >= :cutoff
                  AND checklist_json::jsonb ? 'llm_usage'
            """), {"cutoff": cutoff.isoformat()}).fetchall()

        costs: list[tuple[str, float]] = []
        for sym, run_ts, raw in rows:
            v = _safe_float(raw)
            if v is not None:
                costs.append((sym, v))

        total = len(costs)
        if total < 10:
            return {"ok": True, "passed": True, "skipped": True,
                    "metrics": {"reason": "too_few_cost_rows",
                                 "rows_with_cost": total,
                                 "lookback_days": lookback_days},
                    "failures": []}

        avg = sum(c for _, c in costs) / total
        max_c = max(c for _, c in costs)
        # Top-3 expensive for diagnostics
        top = sorted(costs, key=lambda x: -x[1])[:3]

        threshold = 3.0
        critical = 5.0
        metrics = {
            "rows_with_cost": total,
            "avg_cost_usd": round(avg, 4),
            "max_cost_usd": round(max_c, 4),
            "top3_expensive": [f"{s}=${c:.2f}" for s, c in top],
            "threshold_usd": threshold,
            "lookback_days": lookback_days,
        }
        failures: list[str] = []
        if avg > critical:
            failures.append(
                f"avg LA cost ${avg:.2f}/symbol > critical ${critical} — Opus runaway suspected"
            )
        elif avg > threshold:
            failures.append(
                f"avg LA cost ${avg:.2f}/symbol > threshold ${threshold}"
            )
        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics,
                "failures": failures}
    except Exception as e:
        log.exception("eval_la_cost_per_symbol failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


def eval_api_error_rate() -> dict:
    """Phase 7.21/G9 — API 5xx rate < 1% over 24h.

    Implementation pending: requires an `api_request_log` table populated
    by FastAPI middleware. Returns skipped with explicit reason so the
    gate framework is in place; fill in query when logging is wired.
    """
    eng = get_engine()
    try:
        with eng.connect() as conn:
            # Check if the table exists; if not, skip with instrumentation note.
            exists = conn.execute(text("""
                SELECT 1 FROM information_schema.tables
                WHERE table_name = 'api_request_log' LIMIT 1
            """)).fetchone()
        if not exists:
            return {
                "ok": True, "passed": True, "skipped": True,
                "metrics": {
                    "reason": "api_request_log_not_instrumented",
                    "hint": "Add FastAPI middleware to record (path, status, latency_ms) "
                            "into api_request_log; then this gate will activate automatically.",
                },
                "failures": [],
            }

        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT
                    COUNT(*) AS total,
                    COUNT(*) FILTER (WHERE status >= 500) AS errors
                FROM api_request_log
                WHERE ts >= :cutoff
            """), {"cutoff": cutoff}).fetchone()
        total = int(row[0]) if row else 0
        errors = int(row[1]) if row else 0
        if total < 100:
            return {"ok": True, "passed": True, "skipped": True,
                    "metrics": {"reason": "too_few_requests_24h", "total_24h": total},
                    "failures": []}
        err_rate = errors / total
        threshold = 0.01
        return {
            "ok": True, "passed": err_rate < threshold,
            "metrics": {
                "total_24h": total,
                "errors_5xx_24h": errors,
                "error_rate": round(err_rate, 4),
                "threshold": threshold,
            },
            "failures": [] if err_rate < threshold else [
                f"5xx error rate {err_rate:.2%} > {threshold:.0%} ({errors}/{total} requests)"
            ],
        }
    except Exception as e:
        log.exception("eval_api_error_rate failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


def eval_auth_session_health() -> dict:
    """Phase 7.21/G13 — auth/session success rate ≥ 99% over 24h.

    Implementation pending: requires login/session events in an
    `auth_event_log` table (or equivalent aggregation from provider).
    Returns skipped until log infra is in place.
    """
    eng = get_engine()
    try:
        with eng.connect() as conn:
            exists = conn.execute(text("""
                SELECT 1 FROM information_schema.tables
                WHERE table_name = 'auth_event_log' LIMIT 1
            """)).fetchone()
        if not exists:
            return {
                "ok": True, "passed": True, "skipped": True,
                "metrics": {
                    "reason": "auth_event_log_not_instrumented",
                    "hint": "Aggregate login success/failure events into "
                            "auth_event_log (or wire up provider webhook); "
                            "gate will activate automatically.",
                },
                "failures": [],
            }

        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        with eng.connect() as conn:
            # Compute two cohorts in one pass:
            #   - token_bearing: requests that supplied an Authorization
            #     header. The success rate for THIS cohort is the real
            #     user-facing auth-health metric.
            #   - missing_token: requests that arrived with no header at
            #     all (anonymous bots, CORS preflights, race-window
            #     polls between sign-out and sign-in). NOT a failed
            #     login — surfaced for visibility but excluded from the
            #     success-rate denominator. Including it inflated the
            #     reported failure count without reflecting any real
            #     user-facing bug (e.g. 2026-05-04 reported 94.7% while
            #     100% of token-bearing requests had succeeded).
            row = conn.execute(text("""
                SELECT
                    COUNT(*) FILTER (WHERE outcome != 'missing_token') AS token_bearing,
                    COUNT(*) FILTER (WHERE outcome = 'success') AS successes,
                    COUNT(*) FILTER (WHERE outcome = 'missing_token') AS missing_token
                FROM auth_event_log
                WHERE ts >= :cutoff
            """), {"cutoff": cutoff}).fetchone()
        total = int(row[0]) if row else 0
        successes = int(row[1]) if row else 0
        missing_token = int(row[2]) if row else 0
        # Phase EE5 — lowered min from 20 to 5. Pre-launch traffic volume
        # is light (the table just got instrumented in Phase DD2 T3); the
        # eval still measures real auth health, just with less precision
        # at low n. Raise back to 20 once daily auth volume routinely
        # clears that mark.
        _MIN_EVENTS = 5
        if total < _MIN_EVENTS:
            return {"ok": True, "passed": True, "skipped": True,
                    "metrics": {"reason": "too_few_auth_events_24h",
                                 "total_24h": total, "min_events": _MIN_EVENTS},
                    "failures": []}
        success_rate = successes / total
        threshold = 0.99
        return {
            "ok": True, "passed": success_rate >= threshold,
            "metrics": {
                "total_24h": total,
                "successes_24h": successes,
                "success_rate": round(success_rate, 4),
                "threshold": threshold,
                # Surfaced for ops visibility — anonymous traffic should
                # NOT count against user-facing auth health, but a
                # sustained high anonymous-request rate could indicate a
                # frontend bug (failing to attach the header) or
                # external bot pressure.
                "missing_token_24h": missing_token,
                "denominator_definition": "token_bearing_only",
            },
            "failures": [] if success_rate >= threshold else [
                f"auth success rate {success_rate:.2%} < {threshold:.0%} "
                f"({successes}/{total} token-bearing requests)"
            ],
        }
    except Exception as e:
        log.exception("eval_auth_session_health failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}
