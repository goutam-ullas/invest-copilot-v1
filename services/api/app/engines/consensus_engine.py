# app/engines/consensus_engine.py
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..integrations import finnhub
from ..integrations import fmp as fmp_client

log = logging.getLogger(__name__)

CONSENSUS_ENABLED = os.getenv("CONSENSUS_ENABLED", "1").lower() in ("1", "true", "yes")
CONSENSUS_TOP_N = int(os.getenv("CONSENSUS_TOP_N", "100"))
CONSENSUS_SOURCE = os.getenv("CONSENSUS_SOURCE", "fmp").lower()  # "fmp" or "finnhub"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _surprise_dir(actual: float | None, estimate: float | None) -> str:
    if actual is None or estimate is None:
        return "unknown"
    diff = actual - estimate
    abs_est = abs(estimate) if estimate != 0 else 1.0
    pct = diff / abs_est * 100
    if pct >= 2.0:
        return "beat"
    if pct <= -2.0:
        return "miss"
    return "in_line"


def _revision_direction(before: float | None, after: float | None) -> str:
    if before is None or after is None:
        return "flat"
    if abs(before) < 1e-9:
        return "flat"
    pct = (after - before) / abs(before) * 100
    if pct >= 1.0:
        return "up"
    if pct <= -1.0:
        return "down"
    return "flat"


def _revision_pct(before: float | None, after: float | None) -> float | None:
    if before is None or after is None:
        return None
    if abs(before) < 1e-9:
        return None
    return (after - before) / abs(before) * 100


def _now_str() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Fetch + persist (internal)
# ---------------------------------------------------------------------------

def _fetch_and_store_fmp(symbol: str, conn) -> bool:
    """Fetch FMP analyst estimates + price targets and upsert into DB tables."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return False
    try:
        is_sqlite = conn.engine.dialect.name == "sqlite"
        today_str = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")

        # --- Forward estimates → consensus_estimates ---
        estimates = fmp_client.get_analyst_estimates(sym, period="annual", limit=5)
        if estimates:
            for row in estimates:
                period_end = str(row.get("date") or "").strip()
                if not period_end:
                    continue
                eps_mean = row.get("epsAvg")
                eps_high = row.get("epsHigh")
                eps_low = row.get("epsLow")
                rev_mean = row.get("revenueAvg")
                num_analysts = row.get("numAnalystsEps")

                # Revision tracking: check previous value
                prev_row = conn.execute(text("""
                    SELECT eps_est_mean FROM consensus_estimates
                    WHERE symbol = :sym AND region = 'us' AND period_end = :pe
                    ORDER BY fetched_at DESC LIMIT 1
                """), {"sym": sym, "pe": period_end}).fetchone()
                prev_mean = prev_row[0] if prev_row else None

                fa = _now_str() if is_sqlite else None
                conn.execute(text("""
                    INSERT INTO consensus_estimates
                      (symbol, region, period_type, period_end, eps_est_mean,
                       eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at)
                    VALUES (:sym, 'us', 'annual', :pe, :em, :eh, :el, :rm, :na,
                            """ + (":fa" if is_sqlite else "now()") + """)
                """), {
                    "sym": sym, "pe": period_end,
                    "em": eps_mean, "eh": eps_high, "el": eps_low,
                    "rm": rev_mean, "na": num_analysts,
                    **({"fa": fa} if is_sqlite else {}),
                })

                # Track revision
                if prev_mean is not None and eps_mean is not None:
                    rev_pct = _revision_pct(prev_mean, eps_mean)
                    direction = _revision_direction(prev_mean, eps_mean)
                    if direction != "flat" and rev_pct is not None:
                        try:
                            conn.execute(text("""
                                INSERT OR IGNORE INTO estimate_revisions
                                  (symbol, period_end, revision_date, eps_est_before,
                                   eps_est_after, revision_pct, direction)
                                VALUES (:sym, :pe, :rd, :before, :after, :rpct, :dir)
                            """ if is_sqlite else """
                                INSERT INTO estimate_revisions
                                  (symbol, period_end, revision_date, eps_est_before,
                                   eps_est_after, revision_pct, direction)
                                VALUES (:sym, :pe, :rd, :before, :after, :rpct, :dir)
                                ON CONFLICT (symbol, period_end, revision_date) DO NOTHING
                            """), {
                                "sym": sym, "pe": period_end, "rd": today_str,
                                "before": prev_mean, "after": eps_mean,
                                "rpct": rev_pct, "dir": direction,
                            })
                        except Exception as e:
                            log.debug("estimate_revisions insert skip %s %s: %s", sym, period_end, e)

        # --- Earnings surprises from Finnhub (FMP doesn't have surprise endpoint on free) ---
        surprise_rows = finnhub.get_earnings_surprises(sym, limit=8)
        for row in (surprise_rows or []):
            period_end = str(row.get("period") or "").strip()
            if not period_end:
                continue
            actual = row.get("actual")
            estimate = row.get("estimate")
            surprise_pct_val = None
            if actual is not None and estimate is not None:
                denom = abs(estimate) if estimate != 0 else 1.0
                surprise_pct_val = (actual - estimate) / denom * 100
            s_dir = _surprise_dir(actual, estimate)
            try:
                conn.execute(text("""
                    INSERT OR IGNORE INTO earnings_actuals
                      (symbol, period_end, actual_eps, estimated_eps,
                       surprise_pct, surprise_dir, reported_at, source)
                    VALUES (:sym, :pe, :ae, :ee, :sp, :sd, NULL, 'fmp+finnhub')
                """ if is_sqlite else """
                    INSERT INTO earnings_actuals
                      (symbol, period_end, actual_eps, estimated_eps,
                       surprise_pct, surprise_dir, reported_at, source)
                    VALUES (:sym, :pe, :ae, :ee, :sp, :sd, NULL, 'fmp+finnhub')
                    ON CONFLICT (symbol, period_end) DO UPDATE SET
                      actual_eps = EXCLUDED.actual_eps,
                      estimated_eps = EXCLUDED.estimated_eps,
                      surprise_pct = EXCLUDED.surprise_pct,
                      surprise_dir = EXCLUDED.surprise_dir
                """), {
                    "sym": sym, "pe": period_end,
                    "ae": actual, "ee": estimate,
                    "sp": surprise_pct_val, "sd": s_dir,
                })
            except Exception as e:
                log.debug("earnings_actuals insert skip %s %s: %s", sym, period_end, e)

        return bool(estimates)
    except Exception as e:
        log.warning("_fetch_and_store_fmp(%s) failed: %s", sym, e)
        return False


def _fetch_and_store(symbol: str, conn) -> bool:
    """Fetch consensus data for symbol. Uses FMP by default, Finnhub as fallback."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return False

    # Try FMP first (free tier, richer data with revenue estimates)
    if CONSENSUS_SOURCE != "finnhub":
        ok = _fetch_and_store_fmp(sym, conn)
        if ok:
            return True
        log.info("FMP fetch failed for %s, falling back to Finnhub", sym)

    try:
        # --- Finnhub fallback: EPS estimates → consensus_estimates ---
        eps_rows = finnhub.get_eps_estimates(sym, freq="annual")
        is_sqlite = conn.engine.dialect.name == "sqlite"
        today_str = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")

        for row in (eps_rows or []):
            period_end = str(row.get("period") or "").strip()
            if not period_end:
                continue
            eps_mean = row.get("epsAverage")
            eps_high = row.get("epsHigh")
            eps_low = row.get("epsLow")
            num_analysts = row.get("numberAnalysts")
            # revenue not in eps-estimate endpoint; will be None

            if is_sqlite:
                # Fetch previous value for revision tracking
                prev_row = conn.execute(text("""
                    SELECT eps_est_mean FROM consensus_estimates
                    WHERE symbol = :sym AND region = 'us' AND period_end = :pe
                    ORDER BY fetched_at DESC LIMIT 1
                """), {"sym": sym, "pe": period_end}).fetchone()
                prev_mean = prev_row[0] if prev_row else None

                conn.execute(text("""
                    INSERT INTO consensus_estimates
                      (symbol, region, period_type, period_end, eps_est_mean,
                       eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at)
                    VALUES (:sym, 'us', 'annual', :pe, :em, :eh, :el, NULL, :na, :fa)
                """), {
                    "sym": sym, "pe": period_end,
                    "em": eps_mean, "eh": eps_high, "el": eps_low,
                    "na": num_analysts, "fa": _now_str(),
                })
            else:
                prev_row = conn.execute(text("""
                    SELECT eps_est_mean FROM consensus_estimates
                    WHERE symbol = :sym AND region = 'us' AND period_end = :pe
                    ORDER BY fetched_at DESC LIMIT 1
                """), {"sym": sym, "pe": period_end}).fetchone()
                prev_mean = prev_row[0] if prev_row else None

                conn.execute(text("""
                    INSERT INTO consensus_estimates
                      (symbol, region, period_type, period_end, eps_est_mean,
                       eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at)
                    VALUES (:sym, 'us', 'annual', :pe, :em, :eh, :el, NULL, :na, now())
                """), {
                    "sym": sym, "pe": period_end,
                    "em": eps_mean, "eh": eps_high, "el": eps_low,
                    "na": num_analysts,
                })

            # Track revision if we have both old and new values
            if prev_mean is not None and eps_mean is not None:
                rev_pct = _revision_pct(prev_mean, eps_mean)
                direction = _revision_direction(prev_mean, eps_mean)
                if direction != "flat" and rev_pct is not None:
                    try:
                        conn.execute(text("""
                            INSERT OR IGNORE INTO estimate_revisions
                              (symbol, period_end, revision_date, eps_est_before,
                               eps_est_after, revision_pct, direction)
                            VALUES (:sym, :pe, :rd, :before, :after, :rpct, :dir)
                        """ if is_sqlite else """
                            INSERT INTO estimate_revisions
                              (symbol, period_end, revision_date, eps_est_before,
                               eps_est_after, revision_pct, direction)
                            VALUES (:sym, :pe, :rd, :before, :after, :rpct, :dir)
                            ON CONFLICT (symbol, period_end, revision_date) DO NOTHING
                        """), {
                            "sym": sym, "pe": period_end, "rd": today_str,
                            "before": prev_mean, "after": eps_mean,
                            "rpct": rev_pct, "dir": direction,
                        })
                    except Exception as e:
                        log.debug("estimate_revisions insert skip %s %s: %s", sym, period_end, e)

        # --- Earnings surprises → earnings_actuals ---
        surprise_rows = finnhub.get_earnings_surprises(sym, limit=8)
        for row in (surprise_rows or []):
            period_end = str(row.get("period") or "").strip()
            if not period_end:
                continue
            actual = row.get("actual")
            estimate = row.get("estimate")
            surprise_pct_val = None
            if actual is not None and estimate is not None:
                denom = abs(estimate) if estimate != 0 else 1.0
                surprise_pct_val = (actual - estimate) / denom * 100
            s_dir = _surprise_dir(actual, estimate)
            reported_at = str(row.get("surprisePercent") or "")  # date not in this field
            try:
                conn.execute(text("""
                    INSERT OR IGNORE INTO earnings_actuals
                      (symbol, period_end, actual_eps, estimated_eps,
                       surprise_pct, surprise_dir, reported_at, source)
                    VALUES (:sym, :pe, :ae, :ee, :sp, :sd, :ra, 'finnhub')
                """ if is_sqlite else """
                    INSERT INTO earnings_actuals
                      (symbol, period_end, actual_eps, estimated_eps,
                       surprise_pct, surprise_dir, reported_at, source)
                    VALUES (:sym, :pe, :ae, :ee, :sp, :sd, :ra, 'finnhub')
                    ON CONFLICT (symbol, period_end) DO UPDATE SET
                      actual_eps = EXCLUDED.actual_eps,
                      estimated_eps = EXCLUDED.estimated_eps,
                      surprise_pct = EXCLUDED.surprise_pct,
                      surprise_dir = EXCLUDED.surprise_dir
                """), {
                    "sym": sym, "pe": period_end,
                    "ae": actual, "ee": estimate,
                    "sp": surprise_pct_val, "sd": s_dir,
                    "ra": None,
                })
            except Exception as e:
                log.debug("earnings_actuals insert skip %s %s: %s", sym, period_end, e)

        return True
    except Exception as e:
        log.warning("_fetch_and_store(%s) failed: %s", sym, e)
        return False


# ---------------------------------------------------------------------------
# Public compute functions
# ---------------------------------------------------------------------------

def compute_revision_momentum(symbol: str, conn, lookback_days: int = 90) -> float | None:
    """
    Sum of revision_pct values in the last lookback_days.
    Positive = estimates being raised; negative = being cut.
    Returns None if fewer than 2 revisions found.
    """
    sym = (symbol or "").strip().upper()
    cutoff = (datetime.now(tz=timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    try:
        rows = conn.execute(text("""
            SELECT revision_pct FROM estimate_revisions
            WHERE symbol = :sym AND revision_date >= :cutoff
            ORDER BY revision_date DESC
        """), {"sym": sym, "cutoff": cutoff}).fetchall()
        if len(rows) < 2:
            return None
        return sum(float(r[0]) for r in rows if r[0] is not None)
    except Exception as e:
        log.warning("compute_revision_momentum(%s) failed: %s", sym, e)
        return None


def compute_beat_streak(symbol: str, conn) -> dict[str, Any]:
    """
    Compute beat streak and beat rate from earnings_actuals.
    Returns {"streak": int, "direction": "beat"|"miss"|"mixed", "beat_rate_8q": float | None}
    streak is positive for consecutive beats, negative for consecutive misses.
    """
    sym = (symbol or "").strip().upper()
    try:
        rows = conn.execute(text("""
            SELECT surprise_dir FROM earnings_actuals
            WHERE symbol = :sym AND surprise_dir IS NOT NULL
            ORDER BY period_end DESC
            LIMIT 8
        """), {"sym": sym}).fetchall()
    except Exception as e:
        log.warning("compute_beat_streak(%s) failed: %s", sym, e)
        return {"streak": 0, "direction": "mixed", "beat_rate_8q": None}

    if not rows:
        return {"streak": 0, "direction": "mixed", "beat_rate_8q": None}

    directions = [str(r[0]) for r in rows]

    # Consecutive streak from most recent
    streak = 0
    first_dir = directions[0]
    if first_dir in ("beat", "in_line"):
        for d in directions:
            if d in ("beat", "in_line"):
                streak += 1
            else:
                break
    elif first_dir == "miss":
        for d in directions:
            if d == "miss":
                streak -= 1
            else:
                break

    # Overall direction label
    beat_count = sum(1 for d in directions if d in ("beat", "in_line"))
    miss_count = sum(1 for d in directions if d == "miss")
    if beat_count > miss_count:
        direction = "beat"
    elif miss_count > beat_count:
        direction = "miss"
    else:
        direction = "mixed"

    beat_rate = beat_count / len(directions) if directions else None

    return {"streak": streak, "direction": direction, "beat_rate_8q": beat_rate}


# ---------------------------------------------------------------------------
# Batch entry point
# ---------------------------------------------------------------------------

def run_consensus_refresh(symbols: list[str], region: str = "us") -> dict[str, Any]:
    """
    Batch fetch and persist consensus data for all symbols.
    Returns {"ok": True, "count": N, "errors": M}.
    Never raises.
    """
    if not CONSENSUS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    symbols = (symbols or [])[:CONSENSUS_TOP_N]
    if not symbols:
        return {"ok": True, "count": 0, "errors": 0}
    try:
        eng = get_engine()
        count = 0
        errors = 0
        with eng.connect() as conn:
            for sym in symbols:
                ok = _fetch_and_store(sym, conn)
                if ok:
                    count += 1
                else:
                    errors += 1
            conn.commit()
        return {"ok": True, "count": count, "errors": errors}
    except Exception as e:
        log.exception("run_consensus_refresh failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Per-symbol fetch for analyst integration
# ---------------------------------------------------------------------------

def fetch_consensus_signals(symbol: str) -> dict[str, Any] | None:
    """
    Public function called by analyst.py and market_data.py.
    Returns latest consensus data + computed signals dict.
    Returns None if no data or on error.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Nearest annual EPS/rev estimate (most recent fetched_at per period_end)
            est_row = conn.execute(text("""
                SELECT eps_est_mean, eps_est_high, eps_est_low, rev_est_mean, num_analysts, period_end
                FROM consensus_estimates
                WHERE symbol = :sym AND region = 'us'
                  AND period_end >= :today
                ORDER BY period_end ASC, fetched_at DESC
                LIMIT 1
            """), {"sym": sym, "today": datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")}).fetchone()

            if est_row is None:
                # Fallback: most recent regardless of period
                est_row = conn.execute(text("""
                    SELECT eps_est_mean, eps_est_high, eps_est_low, rev_est_mean, num_analysts, period_end
                    FROM consensus_estimates
                    WHERE symbol = :sym AND region = 'us'
                    ORDER BY fetched_at DESC
                    LIMIT 1
                """), {"sym": sym}).fetchone()

            if est_row is None:
                return None

            ntm_eps_est = est_row[0]
            ntm_rev_est = est_row[3]
            num_analysts = est_row[4]

            # Sell-side price target — try FMP first, Finnhub fallback
            sell_side_pt_mean: float | None = None
            sell_side_pt_high: float | None = None
            sell_side_pt_low: float | None = None
            try:
                pt = fmp_client.get_price_target_consensus(sym)
                if isinstance(pt, dict) and pt.get("targetConsensus"):
                    sell_side_pt_mean = pt.get("targetConsensus")
                    sell_side_pt_high = pt.get("targetHigh")
                    sell_side_pt_low = pt.get("targetLow")
            except Exception:
                pass
            if sell_side_pt_mean is None:
                try:
                    pt = finnhub.get_price_target(sym)
                    if isinstance(pt, dict):
                        sell_side_pt_mean = pt.get("targetMean")
                        sell_side_pt_high = pt.get("targetHigh")
                        sell_side_pt_low = pt.get("targetLow")
                except Exception:
                    pass

            revision_momentum = compute_revision_momentum(sym, conn)
            beat_info = compute_beat_streak(sym, conn)

        return {
            "symbol": sym,
            "ntm_eps_est": ntm_eps_est,
            "ntm_rev_est": ntm_rev_est,
            "num_analysts": num_analysts,
            "sell_side_pt_mean": sell_side_pt_mean,
            "sell_side_pt_high": sell_side_pt_high,
            "sell_side_pt_low": sell_side_pt_low,
            "sell_side_dispersion": (
                round((sell_side_pt_high - sell_side_pt_low) / sell_side_pt_mean, 3)
                if sell_side_pt_mean and sell_side_pt_high and sell_side_pt_low and sell_side_pt_mean > 0
                else None
            ),
            "revision_momentum_90d": revision_momentum,
            "beat_streak": beat_info["streak"],
            "beat_rate_8q": beat_info["beat_rate_8q"],
            "consensus_vs_our_target": None,  # filled in by analyst.py after valuation
        }
    except Exception as e:
        log.warning("fetch_consensus_signals(%s) failed: %s", sym, e)
        return None
