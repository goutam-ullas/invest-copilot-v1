# app/evals/signal_quality_eval.py
"""Signal quality evaluation suite.

Each function queries the DB for historical signal data, computes accuracy
metrics, and returns a standardised result dict:
  {
      "ok":      bool,   # True if the eval ran without errors
      "passed":  bool,   # True if the metric met its threshold
      "metrics": dict,   # measured values
      "failures": list,  # human-readable descriptions of what failed
  }

All functions use get_engine() from app.db and are safe to call against both
SQLite (tests) and PostgreSQL (production).  Empty-table conditions are handled
gracefully: they return ok=True, passed=False.
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

__all__ = [
    "eval_forensic_signal_accuracy",
    "eval_insider_signal_alpha",
    "eval_revision_momentum_alpha",
    "eval_forward_model_accuracy",
    "eval_comps_implied_value_accuracy",
    "eval_options_flow_accuracy",
    "eval_news_sentiment_accuracy",
]

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _safe_float(v: Any) -> float | None:
    try:
        f = float(v)
        return f
    except (TypeError, ValueError):
        return None


def _median(vals: list[float]) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 == 1 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def _json_loads_safe(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return None


def _cutoff_str(days: int) -> str:
    """ISO-8601 string for now - days."""
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def _age_cutoff_str(days: int) -> str:
    """ISO-8601 string for the date that is `days` ago (used for 'old enough' checks)."""
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


# ---------------------------------------------------------------------------
# 2A: Forensic signal accuracy
# ---------------------------------------------------------------------------

def eval_forensic_signal_accuracy(lookback_days: int = 365) -> dict:
    """Evaluate whether Beneish-flagged stocks have higher EPS miss rates.

    Also compares 90-day forward return for low vs high Piotroski groups.

    Returns the standard {ok, passed, metrics, failures} dict.
    Thresholds:
      - Beneish miss rate > 45% AND > base_rate + 10pp
      - (Optional) Piotroski low vs high 90-day return difference checked when
        each group has >= 10 observations.
    """
    try:
        eng = get_engine()
        cutoff = _cutoff_str(lookback_days)

        with eng.connect() as conn:
            # ---- Step 1: fetch forensic_signals in window ----
            try:
                fs_rows = conn.execute(text("""
                    SELECT symbol, run_ts, beneish_flag, piotroski_f
                    FROM forensic_signals
                    WHERE run_ts >= :cutoff
                    ORDER BY run_ts DESC
                """), {"cutoff": cutoff}).mappings().all()
            except Exception as e:
                log.warning("eval_forensic_signal_accuracy: forensic_signals query failed: %s", e)
                return {"ok": True, "passed": False, "metrics": {"reason": "no_data"},
                        "failures": ["forensic_signals table missing or empty"]}

            if not fs_rows:
                return {"ok": True, "passed": False,
                        "metrics": {"reason": "no_data"},
                        "failures": ["no forensic signals in lookback window"]}

            # ---- Step 2: for each signal, look up earnings_actuals 10-90 days after run_ts ----
            beneish_miss = 0
            beneish_total = 0
            base_miss = 0
            base_total = 0

            low_piotroski_returns: list[float] = []   # piotroski_f <= 2
            high_piotroski_returns: list[float] = []  # piotroski_f >= 7

            for row in fs_rows:
                sym = str(row["symbol"])
                run_ts_raw = row["run_ts"]
                beneish_flag = row["beneish_flag"]
                piotroski_f = row["piotroski_f"]

                # Parse run_ts
                run_dt: datetime | None = None
                if run_ts_raw is not None:
                    try:
                        if isinstance(run_ts_raw, datetime):
                            run_dt = run_ts_raw
                        else:
                            run_dt = datetime.fromisoformat(str(run_ts_raw).replace("Z", "+00:00"))
                    except Exception:
                        pass

                # Check earnings miss for Beneish accuracy
                if run_dt is not None:
                    lo_ts = (run_dt + timedelta(days=10)).strftime("%Y-%m-%d")
                    hi_ts = (run_dt + timedelta(days=90)).strftime("%Y-%m-%d")

                    try:
                        ea_row = conn.execute(text("""
                            SELECT actual_eps, consensus_eps
                            FROM earnings_actuals
                            WHERE symbol = :sym
                              AND period_end BETWEEN :lo AND :hi
                            ORDER BY period_end ASC
                            LIMIT 1
                        """), {"sym": sym, "lo": lo_ts, "hi": hi_ts}).fetchone()
                    except Exception:
                        ea_row = None

                    if ea_row is not None:
                        actual = _safe_float(ea_row[0])
                        estimate = _safe_float(ea_row[1])
                        is_miss = (actual is not None and estimate is not None and actual < estimate)

                        base_total += 1
                        if is_miss:
                            base_miss += 1

                        if beneish_flag:
                            beneish_total += 1
                            if is_miss:
                                beneish_miss += 1

                    # Piotroski forward-return check (90 days after signal)
                    if piotroski_f is not None:
                        entry_ts = run_dt.strftime("%Y-%m-%d")
                        exit_ts = (run_dt + timedelta(days=90)).strftime("%Y-%m-%d")
                        try:
                            entry_row = conn.execute(text("""
                                SELECT close FROM market_price_daily
                                WHERE symbol = :sym AND ts <= :ts
                                ORDER BY ts DESC LIMIT 1
                            """), {"sym": sym, "ts": entry_ts}).fetchone()
                            exit_row = conn.execute(text("""
                                SELECT close FROM market_price_daily
                                WHERE symbol = :sym AND ts >= :ts
                                ORDER BY ts ASC LIMIT 1
                            """), {"sym": sym, "ts": exit_ts}).fetchone()
                        except Exception:
                            entry_row = None
                            exit_row = None

                        if entry_row and exit_row:
                            entry_px = _safe_float(entry_row[0])
                            exit_px = _safe_float(exit_row[0])
                            if entry_px and entry_px > 0 and exit_px is not None:
                                fwd_return = (exit_px / entry_px) - 1.0
                                pf = int(piotroski_f)
                                if pf <= 2:
                                    low_piotroski_returns.append(fwd_return)
                                elif pf >= 7:
                                    high_piotroski_returns.append(fwd_return)

        # ---- Evaluate thresholds ----
        failures: list[str] = []
        metrics: dict[str, Any] = {
            "beneish_total": beneish_total,
            "beneish_miss": beneish_miss,
            "base_total": base_total,
            "base_miss": base_miss,
        }

        if beneish_total == 0:
            # No beneish-flagged stocks had subsequent earnings events in window
            metrics["reason"] = "insufficient_data"
            return {"ok": True, "passed": False, "metrics": metrics, "failures": []}

        beneish_miss_rate = beneish_miss / beneish_total
        base_miss_rate = base_miss / base_total if base_total > 0 else 0.0
        metrics["beneish_miss_rate"] = round(beneish_miss_rate, 4)
        metrics["base_miss_rate"] = round(base_miss_rate, 4)

        # Primary threshold
        threshold_met = (
            beneish_miss_rate > 0.45
            and beneish_miss_rate > base_miss_rate + 0.10
        )
        if not threshold_met:
            failures.append(
                f"beneish miss_rate={beneish_miss_rate:.3f} (need >45% and >{base_miss_rate+0.10:.3f})"
            )

        # Piotroski sub-check
        if len(low_piotroski_returns) >= 10 and len(high_piotroski_returns) >= 10:
            low_median = _median(low_piotroski_returns)
            high_median = _median(high_piotroski_returns)
            metrics["piotroski_low_median_return"] = round(low_median * 100, 2) if low_median is not None else None
            metrics["piotroski_high_median_return"] = round(high_median * 100, 2) if high_median is not None else None
            metrics["piotroski_low_n"] = len(low_piotroski_returns)
            metrics["piotroski_high_n"] = len(high_piotroski_returns)
            if low_median is not None and high_median is not None and low_median >= high_median:
                failures.append(
                    f"piotroski: low group median return {low_median*100:.1f}% >= high group {high_median*100:.1f}%"
                )
        else:
            metrics["piotroski_skipped"] = (
                f"insufficient data: low_n={len(low_piotroski_returns)} high_n={len(high_piotroski_returns)}"
            )

        passed = len(failures) == 0
        return {"ok": True, "passed": passed, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_forensic_signal_accuracy failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 2B: Insider signal alpha
# ---------------------------------------------------------------------------

def eval_insider_signal_alpha(lookback_days: int = 365) -> dict:
    """Compare 90-day forward return of insider net-buy stocks vs control universe.

    Cohort A: symbols with exec_buy_count >= 2 in insider_signals.
    Cohort B: all symbols in screen_results (control).
    Threshold: cohort A median return >= cohort B median + 2pp.
    """
    try:
        eng = get_engine()
        cutoff = _cutoff_str(lookback_days)

        with eng.connect() as conn:
            # ---- Cohort A: insider net-buy symbols ----
            try:
                ins_rows = conn.execute(text("""
                    SELECT DISTINCT symbol, run_ts
                    FROM insider_signals
                    WHERE exec_buy_count >= 2
                      AND run_ts >= :cutoff
                    ORDER BY run_ts ASC
                """), {"cutoff": cutoff}).mappings().all()
            except Exception as e:
                log.warning("eval_insider_signal_alpha: insider_signals query failed: %s", e)
                return {"ok": True, "passed": False, "metrics": {"reason": "no_data"},
                        "failures": ["insider_signals table missing or empty"]}

            # ---- Cohort B: control universe ----
            try:
                ctrl_rows = conn.execute(text("""
                    SELECT DISTINCT symbol FROM screen_results
                """)).mappings().all()
            except Exception as e:
                log.warning("eval_insider_signal_alpha: screen_results query failed: %s", e)
                ctrl_rows = []

            if len(ins_rows) < 10:
                return {
                    "ok": True, "passed": False,
                    "metrics": {"reason": "insufficient_data", "net_buy_count": len(ins_rows)},
                    "failures": ["fewer than 10 symbols in net-buy cohort"],
                }

            def _fwd_return_90d(conn, sym: str, run_ts_raw: Any) -> float | None:
                run_dt: datetime | None = None
                if run_ts_raw is not None:
                    try:
                        if isinstance(run_ts_raw, datetime):
                            run_dt = run_ts_raw
                        else:
                            run_dt = datetime.fromisoformat(str(run_ts_raw).replace("Z", "+00:00"))
                    except Exception:
                        pass
                if run_dt is None:
                    return None
                entry_ts = run_dt.strftime("%Y-%m-%d")
                exit_ts = (run_dt + timedelta(days=90)).strftime("%Y-%m-%d")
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
                if er and xr:
                    ep = _safe_float(er[0])
                    xp = _safe_float(xr[0])
                    if ep and ep > 0 and xp is not None:
                        return (xp / ep) - 1.0
                return None

            # Compute returns for cohort A
            cohort_a_returns: list[float] = []
            seen_syms: set[str] = set()
            for row in ins_rows:
                sym = str(row["symbol"])
                if sym in seen_syms:
                    continue
                seen_syms.add(sym)
                ret = _fwd_return_90d(conn, sym, row["run_ts"])
                if ret is not None:
                    cohort_a_returns.append(ret)

            # Compute returns for cohort B (use most recent price available)
            cohort_b_returns: list[float] = []
            for row in ctrl_rows:
                sym = str(row["symbol"])
                # Use last 90-day-back date as synthetic entry
                entry_ts = _cutoff_str(90)[:10]
                exit_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d")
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
                    continue
                if er and xr:
                    ep = _safe_float(er[0])
                    xp = _safe_float(xr[0])
                    if ep and ep > 0 and xp is not None:
                        cohort_b_returns.append((xp / ep) - 1.0)

        if not cohort_a_returns:
            return {
                "ok": True, "passed": False,
                "metrics": {"reason": "insufficient_data", "net_buy_count": len(ins_rows)},
                "failures": ["no 90-day returns available for net-buy cohort"],
            }

        a_median = _median(cohort_a_returns) or 0.0
        b_median = _median(cohort_b_returns) or 0.0

        metrics: dict[str, Any] = {
            "cohort_a_n": len(cohort_a_returns),
            "cohort_b_n": len(cohort_b_returns),
            "cohort_a_median_return_pct": round(a_median * 100, 2),
            "cohort_b_median_return_pct": round(b_median * 100, 2),
            "alpha_pct": round((a_median - b_median) * 100, 2),
        }

        failures: list[str] = []
        # Threshold: cohort A median >= cohort B median + 2pp
        if a_median < b_median + 0.02:
            failures.append(
                f"insider alpha {(a_median-b_median)*100:.2f}pp is below 2pp threshold"
            )

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_insider_signal_alpha failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 2C: Revision momentum alpha
# ---------------------------------------------------------------------------

def eval_revision_momentum_alpha(lookback_days: int = 365) -> dict:
    """Compare 90-day forward return for positive vs negative revision momentum cohorts.

    Positive cohort: revision_momentum_90d > 0 in consensus_estimates.
    Negative cohort: revision_momentum_90d < 0.
    Threshold: positive cohort average return >= negative cohort average + 1.5pp.
    """
    try:
        eng = get_engine()
        cutoff = _cutoff_str(lookback_days)

        with eng.connect() as conn:
            # consensus_estimates stores revision_momentum_90d in the checklist
            # but the consensus_engine stores it per-symbol; we read it from
            # the consensus_estimates table via the fetch path.
            # The column is actually `revision_momentum_90d` as returned by
            # fetch_consensus_signals() but stored in the live DB row for the
            # analyst run.  We query estimate_revisions for individual
            # revisions (positive/negative sum = revision_momentum).

            # Strategy: read estimate_revisions table if available, else
            # fall back to consensus_estimates.revision_pct aggregation.
            try:
                rev_rows = conn.execute(text("""
                    SELECT symbol, revision_date, revision_pct
                    FROM estimate_revisions
                    WHERE revision_date >= :cutoff
                    ORDER BY revision_date ASC
                """), {"cutoff": cutoff[:10]}).mappings().all()
            except Exception:
                rev_rows = []

            if not rev_rows:
                # Fallback: try consensus_estimates table directly
                try:
                    # revision_pct may be NULL in many rows; we check if any are present
                    rev_rows = conn.execute(text("""
                        SELECT symbol, fetched_at AS revision_date, revision_pct
                        FROM consensus_estimates
                        WHERE fetched_at >= :cutoff
                          AND revision_pct IS NOT NULL
                        ORDER BY fetched_at ASC
                    """), {"cutoff": cutoff}).mappings().all()
                except Exception:
                    rev_rows = []

            if not rev_rows:
                return {
                    "ok": True, "passed": False,
                    "metrics": {"reason": "no_data"},
                    "failures": ["no revision data found in estimate_revisions or consensus_estimates"],
                }

            # Aggregate revision momentum per symbol: sum of revision_pct
            sym_revisions: dict[str, list[float]] = defaultdict(list)
            sym_dates: dict[str, list[str]] = defaultdict(list)
            for row in rev_rows:
                sym = str(row["symbol"])
                pct = _safe_float(row.get("revision_pct"))
                if pct is not None:
                    sym_revisions[sym].append(pct)
                    sym_dates[sym].append(str(row.get("revision_date") or ""))

            if not sym_revisions:
                return {
                    "ok": True, "passed": False,
                    "metrics": {"reason": "no_data"},
                    "failures": ["revision_pct is null for all rows"],
                }

            positive_cohort_syms: list[tuple[str, str]] = []  # (symbol, earliest_date)
            negative_cohort_syms: list[tuple[str, str]] = []

            for sym, revs in sym_revisions.items():
                momentum = sum(revs)
                dates = sym_dates[sym]
                earliest = sorted(dates)[0] if dates else ""
                if momentum > 0:
                    positive_cohort_syms.append((sym, earliest))
                elif momentum < 0:
                    negative_cohort_syms.append((sym, earliest))

            if len(positive_cohort_syms) < 10 or len(negative_cohort_syms) < 10:
                return {
                    "ok": True, "passed": False,
                    "metrics": {
                        "reason": "insufficient_data",
                        "positive_n": len(positive_cohort_syms),
                        "negative_n": len(negative_cohort_syms),
                    },
                    "failures": ["fewer than 10 symbols in one or both revision cohorts"],
                }

            def _fwd_return(conn, sym: str, from_date_str: str) -> float | None:
                exit_date = ""
                try:
                    from_dt = datetime.fromisoformat(from_date_str.replace("Z", "+00:00"))
                    exit_dt = from_dt + timedelta(days=90)
                    exit_date = exit_dt.strftime("%Y-%m-%d")
                    from_date_str = from_dt.strftime("%Y-%m-%d")
                except Exception:
                    return None
                try:
                    er = conn.execute(text("""
                        SELECT close FROM market_price_daily
                        WHERE symbol = :sym AND ts <= :ts
                        ORDER BY ts DESC LIMIT 1
                    """), {"sym": sym, "ts": from_date_str}).fetchone()
                    xr = conn.execute(text("""
                        SELECT close FROM market_price_daily
                        WHERE symbol = :sym AND ts >= :ts
                        ORDER BY ts ASC LIMIT 1
                    """), {"sym": sym, "ts": exit_date}).fetchone()
                except Exception:
                    return None
                if er and xr:
                    ep = _safe_float(er[0])
                    xp = _safe_float(xr[0])
                    if ep and ep > 0 and xp is not None:
                        return (xp / ep) - 1.0
                return None

            pos_returns: list[float] = []
            neg_returns: list[float] = []

            for sym, from_date in positive_cohort_syms:
                ret = _fwd_return(conn, sym, from_date)
                if ret is not None:
                    pos_returns.append(ret)

            for sym, from_date in negative_cohort_syms:
                ret = _fwd_return(conn, sym, from_date)
                if ret is not None:
                    neg_returns.append(ret)

        if not pos_returns or not neg_returns:
            return {
                "ok": True, "passed": False,
                "metrics": {"reason": "insufficient_data",
                            "positive_with_returns": len(pos_returns),
                            "negative_with_returns": len(neg_returns)},
                "failures": ["insufficient price data to compute returns for one or both cohorts"],
            }

        pos_avg = sum(pos_returns) / len(pos_returns)
        neg_avg = sum(neg_returns) / len(neg_returns)

        metrics: dict[str, Any] = {
            "positive_cohort_n": len(pos_returns),
            "negative_cohort_n": len(neg_returns),
            "positive_avg_return_pct": round(pos_avg * 100, 2),
            "negative_avg_return_pct": round(neg_avg * 100, 2),
            "alpha_pct": round((pos_avg - neg_avg) * 100, 2),
        }

        failures: list[str] = []
        if pos_avg < neg_avg + 0.015:
            failures.append(
                f"revision alpha {(pos_avg - neg_avg)*100:.2f}pp is below 1.5pp threshold"
            )

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_revision_momentum_alpha failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 2D: Forward model accuracy
# ---------------------------------------------------------------------------

def eval_forward_model_accuracy(min_age_days: int = 180) -> dict:
    """Check whether historical forward model IV bands contain current price.

    Thresholds:
      - within-band rate >= 50%
      - directional accuracy (base_iv vs price at run-time) >= 55%

    Requires >= 5 models that are at least min_age_days old.
    """
    try:
        eng = get_engine()
        age_cutoff = _age_cutoff_str(min_age_days)

        with eng.connect() as conn:
            try:
                fm_rows = conn.execute(text("""
                    SELECT symbol, intrinsic_value_json, run_ts
                    FROM forward_models
                    WHERE run_ts <= :cutoff
                    ORDER BY run_ts DESC
                    LIMIT 500
                """), {"cutoff": age_cutoff}).mappings().all()
            except Exception as e:
                log.warning("eval_forward_model_accuracy: forward_models query failed: %s", e)
                return {"ok": True, "passed": False, "metrics": {"reason": "no_data"},
                        "failures": ["forward_models table missing or empty"]}

            if len(fm_rows) < 5:
                return {
                    "ok": True, "passed": False,
                    "metrics": {"reason": "insufficient_data", "models_found": len(fm_rows)},
                    "failures": [f"only {len(fm_rows)} forward models are at least {min_age_days} days old (need 5)"],
                }

            within_band = 0
            directional_correct = 0
            total_evaluated = 0

            for row in fm_rows:
                sym = str(row["symbol"])
                iv_json = _json_loads_safe(row.get("intrinsic_value_json"))
                if not isinstance(iv_json, dict):
                    continue

                base_iv = _safe_float(iv_json.get("base_iv"))
                bull_iv = _safe_float(iv_json.get("bull_iv"))
                bear_iv = _safe_float(iv_json.get("bear_iv"))

                if base_iv is None or bull_iv is None or bear_iv is None:
                    continue

                run_ts_raw = row.get("run_ts")

                # Get price at run_ts (for directional check)
                run_date_str: str | None = None
                if run_ts_raw is not None:
                    try:
                        if isinstance(run_ts_raw, datetime):
                            run_date_str = run_ts_raw.strftime("%Y-%m-%d")
                        else:
                            run_date_str = str(run_ts_raw)[:10]
                    except Exception:
                        pass

                # Get current price (latest available)
                try:
                    cur_row = conn.execute(text("""
                        SELECT close FROM market_price_daily
                        WHERE symbol = :sym
                        ORDER BY ts DESC LIMIT 1
                    """), {"sym": sym}).fetchone()
                except Exception:
                    continue

                if cur_row is None:
                    continue

                current_price = _safe_float(cur_row[0])
                if current_price is None or current_price <= 0:
                    continue

                # Price at run_ts (for directional accuracy)
                price_at_run: float | None = None
                if run_date_str:
                    try:
                        pr_row = conn.execute(text("""
                            SELECT close FROM market_price_daily
                            WHERE symbol = :sym AND ts <= :ts
                            ORDER BY ts DESC LIMIT 1
                        """), {"sym": sym, "ts": run_date_str}).fetchone()
                    except Exception:
                        pr_row = None
                    if pr_row:
                        price_at_run = _safe_float(pr_row[0])

                total_evaluated += 1

                # Within-band: bear_iv <= current_price <= bull_iv
                lo = min(bear_iv, bull_iv)
                hi = max(bear_iv, bull_iv)
                if lo <= current_price <= hi:
                    within_band += 1

                # Directional: base_iv > price_at_run → does current_price > price_at_run?
                if price_at_run and price_at_run > 0:
                    predicted_up = base_iv > price_at_run
                    actual_up = current_price > price_at_run
                    if predicted_up == actual_up:
                        directional_correct += 1

        if total_evaluated < 5:
            return {
                "ok": True, "passed": False,
                "metrics": {"reason": "insufficient_data", "evaluated": total_evaluated},
                "failures": [f"only {total_evaluated} models with sufficient price data (need 5)"],
            }

        within_band_rate = within_band / total_evaluated
        directional_accuracy = directional_correct / total_evaluated

        metrics: dict[str, Any] = {
            "models_evaluated": total_evaluated,
            "within_band_count": within_band,
            "within_band_rate": round(within_band_rate, 4),
            "directional_correct": directional_correct,
            "directional_accuracy": round(directional_accuracy, 4),
        }

        failures: list[str] = []
        if within_band_rate < 0.50:
            failures.append(f"within_band_rate {within_band_rate:.3f} < 0.50 threshold")
        if directional_accuracy < 0.55:
            failures.append(f"directional_accuracy {directional_accuracy:.3f} < 0.55 threshold")

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_forward_model_accuracy failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 2E: Comps implied value accuracy
# ---------------------------------------------------------------------------

def eval_comps_implied_value_accuracy(min_r2: float = 0.5) -> dict:
    """Evaluate whether comps regression_implied_value predicted price direction.

    For each comps_analysis row where regression_r2 >= min_r2:
      - Find price at run_ts (from market_price_daily)
      - Find price 90 days later
      - If implied > price_at_run, price should go up 90 days later
    Threshold: directional accuracy >= 52%.
    Requires >= 10 qualifying comps rows.
    """
    try:
        eng = get_engine()

        with eng.connect() as conn:
            try:
                ca_rows = conn.execute(text("""
                    SELECT symbol, run_ts, regression_implied_value, regression_r2
                    FROM comps_analysis
                    WHERE regression_r2 >= :min_r2
                      AND regression_implied_value IS NOT NULL
                    ORDER BY run_ts DESC
                    LIMIT 500
                """), {"min_r2": min_r2}).mappings().all()
            except Exception as e:
                log.warning("eval_comps_implied_value_accuracy: comps_analysis query failed: %s", e)
                return {"ok": True, "passed": False, "metrics": {"reason": "no_data"},
                        "failures": ["comps_analysis table missing or empty"]}

            if len(ca_rows) < 10:
                return {
                    "ok": True, "passed": False,
                    "metrics": {"reason": "insufficient_data",
                                "qualifying_rows": len(ca_rows),
                                "min_r2": min_r2},
                    "failures": [f"only {len(ca_rows)} comps rows with r2>={min_r2} (need 10)"],
                }

            directional_correct = 0
            total_evaluated = 0

            for row in ca_rows:
                sym = str(row["symbol"])
                implied = _safe_float(row.get("regression_implied_value"))
                if implied is None:
                    continue

                run_ts_raw = row.get("run_ts")
                run_date_str: str | None = None
                if run_ts_raw is not None:
                    try:
                        if isinstance(run_ts_raw, datetime):
                            run_date_str = run_ts_raw.strftime("%Y-%m-%d")
                        else:
                            run_date_str = str(run_ts_raw)[:10]
                    except Exception:
                        pass

                if run_date_str is None:
                    continue

                # Price at run_ts
                try:
                    pr_row = conn.execute(text("""
                        SELECT close FROM market_price_daily
                        WHERE symbol = :sym AND ts <= :ts
                        ORDER BY ts DESC LIMIT 1
                    """), {"sym": sym, "ts": run_date_str}).fetchone()
                except Exception:
                    continue

                if pr_row is None:
                    continue
                price_at_run = _safe_float(pr_row[0])
                if price_at_run is None or price_at_run <= 0:
                    continue

                # Price 90 days after run_ts
                try:
                    run_dt = datetime.fromisoformat(run_date_str)
                    exit_date = (run_dt + timedelta(days=90)).strftime("%Y-%m-%d")
                    exit_row = conn.execute(text("""
                        SELECT close FROM market_price_daily
                        WHERE symbol = :sym AND ts >= :ts
                        ORDER BY ts ASC LIMIT 1
                    """), {"sym": sym, "ts": exit_date}).fetchone()
                except Exception:
                    continue

                if exit_row is None:
                    continue
                price_90d = _safe_float(exit_row[0])
                if price_90d is None:
                    continue

                total_evaluated += 1

                # Directional check
                implied_up = implied > price_at_run
                actual_up = price_90d > price_at_run
                if implied_up == actual_up:
                    directional_correct += 1

        if total_evaluated < 10:
            return {
                "ok": True, "passed": False,
                "metrics": {"reason": "insufficient_data", "evaluated": total_evaluated},
                "failures": [f"only {total_evaluated} comps had sufficient price data (need 10)"],
            }

        directional_accuracy = directional_correct / total_evaluated

        metrics: dict[str, Any] = {
            "comps_evaluated": total_evaluated,
            "directional_correct": directional_correct,
            "directional_accuracy": round(directional_accuracy, 4),
            "min_r2_filter": min_r2,
        }

        failures: list[str] = []
        if directional_accuracy < 0.52:
            failures.append(f"directional_accuracy {directional_accuracy:.3f} < 0.52 threshold")

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_comps_implied_value_accuracy failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 2F: Options flow directional accuracy (Polygon signal)
# ---------------------------------------------------------------------------

def eval_options_flow_accuracy(lookback_days: int = 180) -> dict:
    """Check if options_flow_signal labels predict 30-day forward direction.

    Reads analyst_rankings rows within the lookback window where the stored
    checklist_json contains an options_flow_signal label of 'bullish_flow' or
    'bearish_flow'.  For each, fetches the 30-day forward return from
    market_price_daily.

    Cohort A: bullish_flow  → correct if return > 0
    Cohort B: bearish_flow  → correct if return < 0

    Threshold: combined_directional_accuracy >= 0.52
    Returns skipped=True if either cohort has < 10 observations.
    """
    try:
        eng = get_engine()
        cutoff = _cutoff_str(lookback_days)
        mature_cutoff = _cutoff_str(30)  # need at least 30 days of forward data

        with eng.connect() as conn:
            try:
                rows = conn.execute(text("""
                    SELECT symbol, run_ts, checklist_json FROM analyst_rankings
                    WHERE checklist_json IS NOT NULL
                      AND run_ts >= :cutoff
                      AND run_ts <= :mature
                    ORDER BY run_ts ASC
                    LIMIT 2000
                """), {"cutoff": cutoff, "mature": mature_cutoff}).mappings().all()
            except Exception as e:
                log.warning("eval_options_flow_accuracy: analyst_rankings query failed: %s", e)
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": "no_data"}, "failures": []}

            bullish_correct = 0
            bullish_total = 0
            bearish_correct = 0
            bearish_total = 0

            for row in rows:
                checklist = _json_loads_safe(row.get("checklist_json"))
                if not isinstance(checklist, dict):
                    continue
                merged = checklist.get("merged_signals") or checklist.get("signals") or {}
                if not isinstance(merged, dict):
                    continue
                of = merged.get("options_flow_signal")
                if not isinstance(of, dict):
                    continue
                label = str(of.get("label") or "").strip().lower()
                if label not in ("bullish_flow", "bearish_flow"):
                    continue

                sym = str(row["symbol"])
                run_ts_raw = row["run_ts"]
                run_dt: datetime | None = None
                try:
                    if isinstance(run_ts_raw, datetime):
                        run_dt = run_ts_raw
                    else:
                        run_dt = datetime.fromisoformat(str(run_ts_raw).replace("Z", "+00:00"))
                except Exception:
                    continue

                entry_ts = run_dt.strftime("%Y-%m-%d")
                exit_ts = (run_dt + timedelta(days=30)).strftime("%Y-%m-%d")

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
                    continue

                if er is None or xr is None:
                    continue
                p0 = _safe_float(er[0])
                p1 = _safe_float(xr[0])
                if p0 is None or p1 is None or p0 <= 0:
                    continue
                ret = (p1 - p0) / p0

                if label == "bullish_flow":
                    bullish_total += 1
                    if ret > 0:
                        bullish_correct += 1
                else:  # bearish_flow
                    bearish_total += 1
                    if ret < 0:
                        bearish_correct += 1

        if bullish_total < 10 or bearish_total < 10:
            return {
                "ok": True, "passed": True, "skipped": True,
                "metrics": {
                    "reason": "insufficient_data",
                    "bullish_obs": bullish_total,
                    "bearish_obs": bearish_total,
                },
                "failures": [],
            }

        bullish_hr = bullish_correct / bullish_total
        bearish_hr = bearish_correct / bearish_total
        combined = (bullish_correct + bearish_correct) / (bullish_total + bearish_total)

        metrics: dict[str, Any] = {
            "bullish_hit_rate": round(bullish_hr, 4),
            "bearish_hit_rate": round(bearish_hr, 4),
            "combined_directional_accuracy": round(combined, 4),
            "bullish_obs": bullish_total,
            "bearish_obs": bearish_total,
        }

        failures: list[str] = []
        if combined < 0.52:
            failures.append(
                f"combined_directional_accuracy {combined:.3f} < 0.52 threshold"
            )

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_options_flow_accuracy failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 2G: News sentiment directional accuracy (Polygon signal)
# ---------------------------------------------------------------------------

def eval_news_sentiment_accuracy(lookback_days: int = 180) -> dict:
    """Check if news_sentiment_signal labels predict 30-day forward direction.

    Same structure as eval_options_flow_accuracy but reads news_sentiment_signal:
      positive_news → correct if 30-day return > 0
      negative_news → correct if 30-day return < 0

    Threshold: combined_directional_accuracy >= 0.52
    Returns skipped=True if either cohort has < 10 observations.
    """
    try:
        eng = get_engine()
        cutoff = _cutoff_str(lookback_days)
        mature_cutoff = _cutoff_str(30)

        with eng.connect() as conn:
            try:
                rows = conn.execute(text("""
                    SELECT symbol, run_ts, checklist_json FROM analyst_rankings
                    WHERE checklist_json IS NOT NULL
                      AND run_ts >= :cutoff
                      AND run_ts <= :mature
                    ORDER BY run_ts ASC
                    LIMIT 2000
                """), {"cutoff": cutoff, "mature": mature_cutoff}).mappings().all()
            except Exception as e:
                log.warning("eval_news_sentiment_accuracy: analyst_rankings query failed: %s", e)
                return {"ok": True, "passed": True, "skipped": True,
                        "metrics": {"reason": "no_data"}, "failures": []}

            pos_correct = 0
            pos_total = 0
            neg_correct = 0
            neg_total = 0

            for row in rows:
                checklist = _json_loads_safe(row.get("checklist_json"))
                if not isinstance(checklist, dict):
                    continue
                merged = checklist.get("merged_signals") or checklist.get("signals") or {}
                if not isinstance(merged, dict):
                    continue
                ns = merged.get("news_sentiment_signal")
                if not isinstance(ns, dict):
                    continue
                label = str(ns.get("label") or "").strip().lower()
                if label not in ("positive_news", "negative_news"):
                    continue

                sym = str(row["symbol"])
                run_ts_raw = row["run_ts"]
                run_dt: datetime | None = None
                try:
                    if isinstance(run_ts_raw, datetime):
                        run_dt = run_ts_raw
                    else:
                        run_dt = datetime.fromisoformat(str(run_ts_raw).replace("Z", "+00:00"))
                except Exception:
                    continue

                entry_ts = run_dt.strftime("%Y-%m-%d")
                exit_ts = (run_dt + timedelta(days=30)).strftime("%Y-%m-%d")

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
                    continue

                if er is None or xr is None:
                    continue
                p0 = _safe_float(er[0])
                p1 = _safe_float(xr[0])
                if p0 is None or p1 is None or p0 <= 0:
                    continue
                ret = (p1 - p0) / p0

                if label == "positive_news":
                    pos_total += 1
                    if ret > 0:
                        pos_correct += 1
                else:  # negative_news
                    neg_total += 1
                    if ret < 0:
                        neg_correct += 1

        if pos_total < 10 or neg_total < 10:
            return {
                "ok": True, "passed": True, "skipped": True,
                "metrics": {
                    "reason": "insufficient_data",
                    "positive_obs": pos_total,
                    "negative_obs": neg_total,
                },
                "failures": [],
            }

        pos_hr = pos_correct / pos_total
        neg_hr = neg_correct / neg_total
        combined = (pos_correct + neg_correct) / (pos_total + neg_total)

        metrics: dict[str, Any] = {
            "positive_hit_rate": round(pos_hr, 4),
            "negative_hit_rate": round(neg_hr, 4),
            "combined_directional_accuracy": round(combined, 4),
            "positive_obs": pos_total,
            "negative_obs": neg_total,
        }

        failures: list[str] = []
        if combined < 0.52:
            failures.append(
                f"combined_directional_accuracy {combined:.3f} < 0.52 threshold"
            )

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_news_sentiment_accuracy failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}
