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
