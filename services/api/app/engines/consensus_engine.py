# app/engines/consensus_engine.py
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..data.exchange_registry import get_region_for_symbol
from ..db import get_engine
from ..integrations import finnhub
from ..integrations import fmp as fmp_client

log = logging.getLogger(__name__)

CONSENSUS_ENABLED = os.getenv("CONSENSUS_ENABLED", "1").lower() in ("1", "true", "yes")
# 2026-05-20 — Raised default from 100 to 1000 to match the
# scheduler's hot + warm + 30-day analyst_research universe. The
# previous value (100) silently truncated the scheduler's input
# and starved Street consensus for the broader opportunity feed.
CONSENSUS_TOP_N = int(os.getenv("CONSENSUS_TOP_N", "1000"))
CONSENSUS_SOURCE = os.getenv("CONSENSUS_SOURCE", "fmp").lower()  # "fmp" or "finnhub"
CONSENSUS_DEPTH_ENABLED = os.getenv("CONSENSUS_DEPTH_ENABLED", "1").lower() in ("1", "true", "yes")

# A consensus price-target snapshot is unreliable when its mean, high, and low
# are all present and identical while several analysts cover the name — a real
# aggregate over many analysts always carries dispersion. FMP's
# price-target-consensus endpoint intermittently returns such degenerate rows
# (observed NVDA 2026-06: targetConsensus=targetHigh=targetLow=$139 across 62
# analysts on a $200 BUY-rated stock), which otherwise surface as a wrong
# headline target that flatly contradicts the BUY rating. We null the target
# fields (keeping the rating mix) on write and skip such rows on read.
CONSENSUS_MIN_ANALYSTS_FOR_TARGET_DISPERSION = int(
    os.getenv("CONSENSUS_MIN_ANALYSTS_FOR_TARGET_DISPERSION", "3")
)


def _consensus_target_degenerate(
    mean: Any, high: Any, low: Any, n_analysts: int | None
) -> bool:
    """True when a sell-side price-target snapshot is a corrupt zero-dispersion
    aggregate (mean==high==low) across enough analysts that real dispersion is
    expected. Returns False whenever any field is missing — partial targets
    (e.g. mean-only from a Finnhub fallback) are not degenerate."""
    try:
        if mean is None or high is None or low is None:
            return False
        m, h, lo = float(mean), float(high), float(low)
    except (TypeError, ValueError):
        return False
    if not (m == h == lo):
        return False
    if n_analysts is None:
        # No count available — three identical aggregates is itself a strong
        # corruption signal; treat as degenerate.
        return True
    return n_analysts >= CONSENSUS_MIN_ANALYSTS_FOR_TARGET_DISPERSION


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

def _fetch_and_store_fmp(symbol: str, conn, lookback_quarters: int = 8) -> bool:
    """Fetch FMP analyst estimates + price targets and upsert into DB tables.

    `lookback_quarters` controls how many quarters of earnings surprises we
    pull from Finnhub. Default of 8 matches the nightly scheduler path. The
    Level-4 feedback loop needs ≥8 rows per symbol, so one-off backfills
    should pass 16+ via `run_earnings_backfill`.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return False
    try:
        _region = get_region_for_symbol(sym) or "us"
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
                    WHERE symbol = :sym AND region = :reg AND period_end = :pe
                    ORDER BY fetched_at DESC LIMIT 1
                """), {"sym": sym, "pe": period_end, "reg": _region}).fetchone()
                prev_mean = prev_row[0] if prev_row else None

                fa = _now_str() if is_sqlite else None
                conn.execute(text("""
                    INSERT INTO consensus_estimates
                      (symbol, region, period_type, period_end, eps_est_mean,
                       eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at)
                    VALUES (:sym, :reg, 'annual', :pe, :em, :eh, :el, :rm, :na,
                            """ + (":fa" if is_sqlite else "now()") + """)
                """), {
                    "sym": sym, "reg": _region, "pe": period_end,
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

        # --- Earnings surprises ---
        # Prefer FMP's /stable/earnings (up to ~32 quarters of history) over
        # Finnhub (free tier caps at 4 quarters). Finnhub remains the fallback
        # when FMP returns nothing or is unkeyed.
        surprise_rows: list[dict[str, Any]] = []
        fmp_hist = fmp_client.get_earnings_history(sym, limit=lookback_quarters)
        if fmp_hist:
            for row in fmp_hist:
                actual = row.get("epsActual")
                if actual is None:
                    # Future announcement — skip (no actual yet).
                    continue
                # FMP's `date` IS the announcement/report date (FMP's stable
                # tier does not expose a separate fiscal period-end). Carry it
                # into reported_at so symbol_events places the earnings marker
                # on the real report date instead of falling back to the
                # (date-estimated) quarter-end.
                _rd = str(row.get("date") or "").strip()
                surprise_rows.append({
                    "period": _rd,
                    "actual": actual,
                    "estimate": row.get("epsEstimated"),
                    "reported_at": _rd or None,
                    # Revenue pair — the estimate is FROZEN AT THE REPORT DATE: a
                    # true point-in-time consensus vintage (mig 0222). The engine's
                    # PIT path reconstructs anchor-time NTM revenue growth from it.
                    "revenue_actual": row.get("revenueActual"),
                    "revenue_estimated": row.get("revenueEstimated"),
                })
            _source_tag = "fmp"
        else:
            # Fall back to Finnhub surprise endpoint (no report date available).
            finnhub_rows = finnhub.get_earnings_surprises(sym, limit=lookback_quarters)
            for row in (finnhub_rows or []):
                surprise_rows.append({
                    "period": str(row.get("period") or "").strip(),
                    "actual": row.get("actual"),
                    "estimate": row.get("estimate"),
                    "reported_at": None,
                    "revenue_actual": None,
                    "revenue_estimated": None,
                })
            _source_tag = "finnhub"

        for row in surprise_rows:
            period_end = row["period"]
            if not period_end:
                continue
            actual = row["actual"]
            estimate = row["estimate"]
            surprise_pct_val = None
            if actual is not None and estimate is not None:
                denom = abs(estimate) if estimate != 0 else 1.0
                surprise_pct_val = (actual - estimate) / denom * 100
            s_dir = _surprise_dir(actual, estimate)
            try:
                conn.execute(text("""
                    INSERT OR IGNORE INTO earnings_actuals
                      (symbol, period_end, actual_eps, estimated_eps,
                       surprise_pct, surprise_dir, reported_at, source,
                       revenue_actual, revenue_estimated)
                    VALUES (:sym, :pe, :ae, :ee, :sp, :sd, :ra, :src, :rva, :rve)
                """ if is_sqlite else """
                    INSERT INTO earnings_actuals
                      (symbol, period_end, actual_eps, estimated_eps,
                       surprise_pct, surprise_dir, reported_at, source,
                       revenue_actual, revenue_estimated)
                    VALUES (:sym, :pe, :ae, :ee, :sp, :sd, :ra, :src, :rva, :rve)
                    ON CONFLICT (symbol, period_end) DO UPDATE SET
                      actual_eps = EXCLUDED.actual_eps,
                      estimated_eps = EXCLUDED.estimated_eps,
                      surprise_pct = EXCLUDED.surprise_pct,
                      surprise_dir = EXCLUDED.surprise_dir,
                      -- backfill reported_at when missing; never clobber an
                      -- existing (e.g. backfilled) value with a re-derived one.
                      reported_at = COALESCE(earnings_actuals.reported_at, EXCLUDED.reported_at),
                      -- the revenue VINTAGE pair (mig 0222): fill when missing;
                      -- never overwrite an existing frozen vintage with NULL.
                      revenue_actual = COALESCE(EXCLUDED.revenue_actual, earnings_actuals.revenue_actual),
                      revenue_estimated = COALESCE(EXCLUDED.revenue_estimated, earnings_actuals.revenue_estimated)
                """), {
                    "sym": sym, "pe": period_end,
                    "ae": actual, "ee": estimate,
                    "sp": surprise_pct_val, "sd": s_dir,
                    "ra": row.get("reported_at"),
                    "src": _source_tag,
                    "rva": row.get("revenue_actual"),
                    "rve": row.get("revenue_estimated"),
                })
            except Exception as e:
                log.debug("earnings_actuals insert skip %s %s: %s", sym, period_end, e)

        return bool(estimates)
    except Exception as e:
        log.warning("_fetch_and_store_fmp(%s) failed: %s", sym, e)
        return False


def _fetch_and_store(symbol: str, conn, lookback_quarters: int = 8) -> bool:
    """Fetch consensus data for symbol. Uses FMP by default, Finnhub as fallback.

    `lookback_quarters` controls the depth of the earnings-surprise pull.
    Default 8 keeps the nightly scheduler behaviour unchanged; use 16+ for
    one-off backfills (see `run_earnings_backfill`).
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return False

    # Try FMP first (free tier, richer data with revenue estimates)
    if CONSENSUS_SOURCE != "finnhub":
        ok = _fetch_and_store_fmp(sym, conn, lookback_quarters=lookback_quarters)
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
                    WHERE symbol = :sym AND region = :reg AND period_end = :pe
                    ORDER BY fetched_at DESC LIMIT 1
                """), {"sym": sym, "pe": period_end, "reg": _region}).fetchone()
                prev_mean = prev_row[0] if prev_row else None

                conn.execute(text("""
                    INSERT INTO consensus_estimates
                      (symbol, region, period_type, period_end, eps_est_mean,
                       eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at)
                    VALUES (:sym, :reg, 'annual', :pe, :em, :eh, :el, NULL, :na, :fa)
                """), {
                    "sym": sym, "reg": _region, "pe": period_end,
                    "em": eps_mean, "eh": eps_high, "el": eps_low,
                    "na": num_analysts, "fa": _now_str(),
                })
            else:
                prev_row = conn.execute(text("""
                    SELECT eps_est_mean FROM consensus_estimates
                    WHERE symbol = :sym AND region = :reg AND period_end = :pe
                    ORDER BY fetched_at DESC LIMIT 1
                """), {"sym": sym, "pe": period_end, "reg": _region}).fetchone()
                prev_mean = prev_row[0] if prev_row else None

                conn.execute(text("""
                    INSERT INTO consensus_estimates
                      (symbol, region, period_type, period_end, eps_est_mean,
                       eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at)
                    VALUES (:sym, :reg, 'annual', :pe, :em, :eh, :el, NULL, :na, now())
                """), {
                    "sym": sym, "reg": _region, "pe": period_end,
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
        surprise_rows = finnhub.get_earnings_surprises(sym, limit=lookback_quarters)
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
# Depth signals (Phase 2)
# ---------------------------------------------------------------------------

def compute_revision_breadth(symbol: str, conn, lookback_days: int = 90) -> float | None:
    """
    Fraction of estimate revisions in the dominant direction (up vs down).
    Range: 0.5 (split) to 1.0 (unanimous). Returns None if < 3 revisions.
    """
    if not CONSENSUS_DEPTH_ENABLED:
        return None
    sym = (symbol or "").strip().upper()
    cutoff = (datetime.now(tz=timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    try:
        rows = conn.execute(text("""
            SELECT direction FROM estimate_revisions
            WHERE symbol = :sym AND revision_date >= :cutoff
              AND direction IN ('up', 'down')
        """), {"sym": sym, "cutoff": cutoff}).fetchall()
        if len(rows) < 3:
            return None
        directions = [str(r[0]) for r in rows]
        up_count = sum(1 for d in directions if d == "up")
        down_count = sum(1 for d in directions if d == "down")
        total = up_count + down_count
        if total == 0:
            return None
        return round(max(up_count, down_count) / total, 3)
    except Exception as e:
        log.warning("compute_revision_breadth(%s) failed: %s", sym, e)
        return None


def compute_estimate_drift_90d(symbol: str, conn, lookback_days: int = 90) -> float | None:
    """
    OLS slope of EPS estimates over last 90 days, annualized.
    Positive = estimates trending upward. Returns None if < 3 data points.
    """
    if not CONSENSUS_DEPTH_ENABLED:
        return None
    sym = (symbol or "").strip().upper()
    cutoff = (datetime.now(tz=timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    try:
        rows = conn.execute(text("""
            SELECT revision_date, eps_est_after FROM estimate_revisions
            WHERE symbol = :sym AND revision_date >= :cutoff
              AND eps_est_after IS NOT NULL
            ORDER BY revision_date ASC
        """), {"sym": sym, "cutoff": cutoff}).fetchall()
        if len(rows) < 3:
            return None

        # Convert dates to day offsets from first date
        base_date = rows[0][0]
        points = []
        for r in rows:
            try:
                day_str = str(r[0])
                days_offset = (datetime.strptime(day_str[:10], "%Y-%m-%d")
                               - datetime.strptime(str(base_date)[:10], "%Y-%m-%d")).days
                points.append((float(days_offset), float(r[1])))
            except (ValueError, TypeError):
                continue

        if len(points) < 3:
            return None

        # Simple OLS: slope = Σ(x-x̄)(y-ȳ) / Σ(x-x̄)²
        n = len(points)
        x_mean = sum(p[0] for p in points) / n
        y_mean = sum(p[1] for p in points) / n
        num = sum((p[0] - x_mean) * (p[1] - y_mean) for p in points)
        den = sum((p[0] - x_mean) ** 2 for p in points)
        if abs(den) < 1e-12:
            return 0.0
        daily_slope = num / den
        # Annualize: slope per day × 365
        return round(daily_slope * 365, 4)
    except Exception as e:
        log.warning("compute_estimate_drift_90d(%s) failed: %s", sym, e)
        return None


def compute_rating_momentum(symbol: str, conn) -> dict[str, int | None]:
    """
    Net rating changes (buy+strong_buy - sell-strong_sell) over 30/60/90 day windows
    from rating_snapshots table. Returns dict with rating_momentum_30d/60d/90d.
    """
    result = {"rating_momentum_30d": None, "rating_momentum_60d": None, "rating_momentum_90d": None}
    if not CONSENSUS_DEPTH_ENABLED:
        return result
    sym = (symbol or "").strip().upper()
    try:
        # Get most recent snapshot
        latest = conn.execute(text("""
            SELECT buy_count, hold_count, sell_count, strong_buy, strong_sell, snapshot_date
            FROM rating_snapshots
            WHERE symbol = :sym
            ORDER BY snapshot_date DESC
            LIMIT 1
        """), {"sym": sym}).fetchone()
        if latest is None:
            return result

        latest_net = (latest[0] or 0) + (latest[3] or 0) - (latest[2] or 0) - (latest[4] or 0)

        for days, key in [(30, "rating_momentum_30d"), (60, "rating_momentum_60d"), (90, "rating_momentum_90d")]:
            cutoff = (datetime.now(tz=timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
            prior = conn.execute(text("""
                SELECT buy_count, hold_count, sell_count, strong_buy, strong_sell
                FROM rating_snapshots
                WHERE symbol = :sym AND snapshot_date <= :cutoff
                ORDER BY snapshot_date DESC
                LIMIT 1
            """), {"sym": sym, "cutoff": cutoff}).fetchone()
            if prior:
                prior_net = (prior[0] or 0) + (prior[3] or 0) - (prior[2] or 0) - (prior[4] or 0)
                result[key] = latest_net - prior_net
    except Exception as e:
        log.warning("compute_rating_momentum(%s) failed: %s", sym, e)
    return result


def compute_guidance_vs_consensus_gap(symbol: str, conn) -> float | None:
    """
    Cross-engine signal: compares filing_sentiment guidance_direction vs
    estimate revision momentum. Returns [-1, 1] directional score.
    Positive = consensus lagging upward guidance (bullish divergence).
    Negative = consensus lagging downward guidance (bearish divergence).
    """
    if not CONSENSUS_DEPTH_ENABLED:
        return None
    sym = (symbol or "").strip().upper()
    try:
        from .filing_sentiment import fetch_filing_sentiment
        fs = fetch_filing_sentiment(sym)
        if not fs:
            return None
        guidance = fs.get("guidance_direction")
        if guidance in (None, "not_given", "maintained"):
            return None

        rev_mom = compute_revision_momentum(sym, conn)
        if rev_mom is None:
            return None

        # Guidance raised but consensus cutting → strong bullish divergence
        if guidance == "raised" and rev_mom < -1.0:
            return 1.0
        elif guidance == "raised" and rev_mom < 0:
            return 0.5
        # Guidance lowered but consensus raising → strong bearish divergence
        elif guidance == "lowered" and rev_mom > 1.0:
            return -1.0
        elif guidance == "lowered" and rev_mom > 0:
            return -0.5
        # Aligned
        return 0.0
    except Exception as e:
        log.warning("compute_guidance_vs_consensus_gap(%s) failed: %s", sym, e)
        return None


SELL_SIDE_RATINGS_ENABLED = os.getenv("SELL_SIDE_RATINGS_ENABLED", "1").lower() in ("1", "true", "yes")


def _persist_sell_side_ratings_fmp(symbol: str, conn) -> bool:
    """Fetch FMP price targets and derive sell-side ratings. Returns True on success."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return False
    try:
        _region = get_region_for_symbol(sym) or "us"
        is_sqlite = conn.engine.dialect.name == "sqlite"

        # --- Get consensus price target aggregates ---
        pt_consensus = fmp_client.get_price_target_consensus(sym)
        target_high = None
        target_low = None
        target_mean = None
        target_median = None
        if isinstance(pt_consensus, dict):
            target_high = pt_consensus.get("targetHigh")
            target_low = pt_consensus.get("targetLow")
            target_mean = pt_consensus.get("targetConsensus")
            target_median = pt_consensus.get("targetMedian")

        # --- Get individual analyst targets (last 20) ---
        # NOTE: get_price_targets returns 404 on FMP Starter tier, so
        # individual_targets will be None. That's OK — we still have
        # consensus targets from above.
        individual_targets = fmp_client.get_price_targets(sym, limit=20)

        # --- Derive buy/hold/sell counts from individual targets if available ---
        strong_buy = 0
        buy = 0
        hold = 0
        sell = 0
        strong_sell = 0
        derived_counts = False

        if individual_targets:
            # Get current price for classification
            price_row = conn.execute(text("""
                SELECT close FROM market_price_daily
                WHERE symbol = :sym AND close IS NOT NULL
                ORDER BY ts DESC LIMIT 1
            """), {"sym": sym}).fetchone()
            current_price = float(price_row[0]) if price_row and price_row[0] else 0

            if current_price > 0:
                cutoff = datetime.now(tz=timezone.utc) - timedelta(days=90)
                for tgt in individual_targets:
                    pub_date_str = tgt.get("publishedDate") or tgt.get("date") or ""
                    try:
                        pub_date = datetime.strptime(pub_date_str[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
                    except (ValueError, TypeError):
                        continue
                    if pub_date < cutoff:
                        continue

                    analyst_target = tgt.get("priceTarget") or tgt.get("adjPriceTarget")
                    if analyst_target is None:
                        continue
                    analyst_target = float(analyst_target)

                    if analyst_target > current_price * 1.25:
                        strong_buy += 1
                    elif analyst_target > current_price * 1.10:
                        buy += 1
                    elif analyst_target < current_price * 0.75:
                        strong_sell += 1
                    elif analyst_target < current_price * 0.90:
                        sell += 1
                    else:
                        hold += 1
                derived_counts = (strong_buy + buy + hold + sell + strong_sell) > 0

        # If we couldn't derive counts from individual targets, try Finnhub
        # for buy/hold/sell counts (free tier has these)
        if not derived_counts:
            try:
                rec = finnhub.get_recommendation(sym)
                if rec and isinstance(rec, dict):
                    buy = rec.get("buy") or 0
                    hold = rec.get("hold") or 0
                    sell = rec.get("sell") or 0
                    strong_buy = rec.get("strongBuy") or 0
                    strong_sell = rec.get("strongSell") or 0
                    derived_counts = (buy + hold + sell + strong_buy + strong_sell) > 0
            except Exception:
                pass

        total = strong_buy + buy + hold + sell + strong_sell
        consensus_rating = (
            (strong_buy * 5 + buy * 4 + hold * 3 + sell * 2 + strong_sell * 1) / total
        ) if total > 0 else None

        # Drop a degenerate (zero-dispersion) consensus target rather than
        # persist it — keeping the rating mix. A later refresh with a healthy
        # FMP response will write a real target; we never store the corrupt one.
        if _consensus_target_degenerate(
            target_mean, target_high, target_low, total or None
        ):
            log.warning(
                "consensus: dropping degenerate price target for %s "
                "(mean=high=low=%s across %d analysts)",
                sym, target_mean, total,
            )
            target_mean = target_high = target_low = target_median = None
            # Supersede any stale degenerate rows already persisted for this
            # symbol+region (written before this guard existed, or by an
            # earlier corrupt FMP response) by nulling their target fields. The
            # rating mix on those rows stays intact. Without this, a read that
            # filters `target_mean IS NOT NULL` would skip the freshly-nulled
            # row and resurrect an older corrupt triad. SAVEPOINT-guarded so a
            # failure can't poison the caller's transaction; scoped to the
            # analyst-count threshold so a legitimately thin (1-2 analyst)
            # single-target name is never touched.
            try:
                with conn.begin_nested():
                    conn.execute(text("""
                        UPDATE sell_side_ratings
                           SET target_mean = NULL, target_low = NULL, target_high = NULL
                         WHERE UPPER(symbol) = UPPER(:sym)
                           AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
                           AND target_mean IS NOT NULL
                           AND target_mean = target_low
                           AND target_low = target_high
                           AND (COALESCE(strong_buy_count, 0) + COALESCE(buy_count, 0)
                                + COALESCE(hold_count, 0) + COALESCE(sell_count, 0)
                                + COALESCE(strong_sell_count, 0)) >= :min_n
                    """), {
                        "sym": sym, "reg": _region,
                        "min_n": CONSENSUS_MIN_ANALYSTS_FOR_TARGET_DISPERSION,
                    })
            except Exception as _e:
                log.debug("consensus: degenerate supersede failed for %s: %s", sym, _e)

        # We need EITHER price targets or counts to be useful
        if not target_mean and not derived_counts:
            return False

        now_str = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if is_sqlite else None
        source = "fmp+finnhub" if not individual_targets and derived_counts else "fmp"

        # Phase Q (2026-05) — wrap the INSERT in a SAVEPOINT so a single
        # row's failure doesn't poison the caller's transaction. Pre-Q
        # behavior: when this insert raised (e.g. due to an upstream
        # data-type mismatch on a sibling engine's earlier write in the
        # same conn), the surrounding transaction entered "aborted"
        # state and every subsequent SQL on that conn failed with
        # InFailedSqlTransaction until the outer block rolled back.
        with conn.begin_nested():
            conn.execute(text("""
                INSERT INTO sell_side_ratings
                  (symbol, region, buy_count, hold_count, sell_count,
                   strong_buy_count, strong_sell_count, consensus_rating,
                   target_mean, target_low, target_high, source, run_ts)
                VALUES (:sym, :reg, :buy, :hold, :sell, :sb, :ss, :cr,
                        :tm, :tl, :th, :src, :ts)
            """), {
                "sym": sym, "reg": _region,
                "buy": buy, "hold": hold, "sell": sell,
                "sb": strong_buy, "ss": strong_sell, "cr": consensus_rating,
                "tm": target_mean, "tl": target_low, "th": target_high,
                "src": source,
                "ts": now_str or datetime.now(tz=timezone.utc),
            })
        return True
    except Exception as e:
        log.warning("_persist_sell_side_ratings_fmp(%s) failed: %s", sym, e)
        return False


def _persist_sell_side_ratings(symbol: str, conn) -> bool:
    """Fetch sell-side ratings and persist. Tries FMP first, Finnhub fallback."""
    if not SELL_SIDE_RATINGS_ENABLED:
        return False
    sym = (symbol or "").strip().upper()
    if not sym:
        return False
    # Try FMP first (more reliable, no separate rate limit)
    if _persist_sell_side_ratings_fmp(sym, conn):
        return True
    # Fallback to Finnhub
    try:
        _region = get_region_for_symbol(sym) or "us"
        rec = finnhub.get_recommendation(sym)
        if not rec or not isinstance(rec, dict):
            return False
        buy = rec.get("buy") or 0
        hold = rec.get("hold") or 0
        sell = rec.get("sell") or 0
        strong_buy = rec.get("strongBuy") or 0
        strong_sell = rec.get("strongSell") or 0
        total = buy + hold + sell + strong_buy + strong_sell
        consensus_rating = (
            (strong_buy * 5 + buy * 4 + hold * 3 + sell * 2 + strong_sell * 1) / total
        ) if total > 0 else None

        # Also fetch price target
        try:
            target = finnhub.get_price_target(sym) or {}
        except Exception:
            target = {}

        is_sqlite = conn.engine.dialect.name == "sqlite"
        now_str = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if is_sqlite else None

        # Phase Q (2026-05) — savepoint wrapper, mirrors the FMP path
        # above. Same poisoning bug applied to this Finnhub-fallback
        # branch since both share the caller's conn.
        with conn.begin_nested():
            conn.execute(text("""
                INSERT INTO sell_side_ratings
                  (symbol, region, buy_count, hold_count, sell_count,
                   strong_buy_count, strong_sell_count, consensus_rating,
                   target_mean, target_low, target_high, source, run_ts)
                VALUES (:sym, :reg, :buy, :hold, :sell, :sb, :ss, :cr,
                        :tm, :tl, :th, 'finnhub', :ts)
            """), {
                "sym": sym, "reg": _region,
                "buy": buy, "hold": hold, "sell": sell,
                "sb": strong_buy, "ss": strong_sell, "cr": consensus_rating,
                "tm": target.get("targetMean") if isinstance(target, dict) else None,
                "tl": target.get("targetLow") if isinstance(target, dict) else None,
                "th": target.get("targetHigh") if isinstance(target, dict) else None,
                "ts": now_str or datetime.now(tz=timezone.utc),
            })
        return True
    except Exception as e:
        log.warning("_persist_sell_side_ratings(%s) failed: %s", sym, e)
        return False


RATING_HISTORY_BACKFILL_MONTHS = int(os.getenv("RATING_HISTORY_BACKFILL_MONTHS", "13"))
# A symbol with at least this many distinct months of rating snapshots in the
# trailing window already renders the 12-month trend sparkline, so we skip the
# (FMP) fetch entirely for it — the backfill is self-limiting to thin names.
RATING_HISTORY_MIN_MONTHS = int(os.getenv("RATING_HISTORY_MIN_MONTHS", "3"))


def _backfill_rating_history_one(symbol: str, conn, region: str | None = None) -> int:
    """
    Top up monthly ``sell_side_ratings`` rating-mix history for one symbol from
    FMP's ``grades-historical`` endpoint (monthly 5-bucket snapshots, ~80+
    months deep), using the caller's connection. Returns rows inserted. Never
    raises (per-insert savepoints).

    Self-limiting: first counts distinct months already present in the trailing
    window; if ≥ ``RATING_HISTORY_MIN_MONTHS`` it returns immediately WITHOUT an
    API call (the trend already renders). Only thin-history names trigger the
    fetch — so after the one-off seed the per-refresh cost is one cheap COUNT.

    Dedup is at calendar-month granularity across ALL sources, so this never
    double-counts against the live FMP snapshot or the one-off
    ``backfill_sell_side_ratings.py`` seed. Historical price targets are left
    NULL here (the one-off seed carries targets via ``price-target-news``; the
    current target comes from the live FMP refresh) — this path powers the
    rating-mix + buy-share trends.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return 0
    reg = region or get_region_for_symbol(sym) or "us"
    is_sqlite = conn.engine.dialect.name == "sqlite"
    cutoff = datetime.now(tz=timezone.utc) - timedelta(
        days=RATING_HISTORY_BACKFILL_MONTHS * 31
    )
    cutoff_param = cutoff.strftime("%Y-%m-%d %H:%M:%S") if is_sqlite else cutoff
    month_expr = (
        "strftime('%Y-%m', run_ts)" if is_sqlite else "to_char(run_ts, 'YYYY-MM')"
    )

    # Distinct months already present (any source) in the trailing window.
    try:
        rows = conn.execute(text(f"""
            SELECT DISTINCT {month_expr} AS ym
            FROM sell_side_ratings
            WHERE symbol = :sym
              AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
              AND run_ts IS NOT NULL AND run_ts >= :cut
        """), {"sym": sym, "reg": reg, "cut": cutoff_param}).fetchall()
        existing_months = {str(r[0]) for r in rows if r[0]}
    except Exception:
        existing_months = set()
    if len(existing_months) >= RATING_HISTORY_MIN_MONTHS:
        return 0  # trend already renders — no API call

    try:
        grades = fmp_client._get("grades-historical", {"symbol": sym})
    except Exception:
        grades = None
    if not isinstance(grades, list) or not grades:
        return 0

    inserted = 0
    for g in grades:
        if not isinstance(g, dict):
            continue
        date_str = str(g.get("date") or "")[:10]
        try:
            snap_dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            continue
        if snap_dt < cutoff:
            continue
        ym = snap_dt.strftime("%Y-%m")
        if ym in existing_months:
            continue

        sb = int(g.get("analystRatingsStrongBuy") or 0)
        b = int(g.get("analystRatingsBuy") or 0)
        h = int(g.get("analystRatingsHold") or 0)
        s = int(g.get("analystRatingsSell") or 0)
        ss = int(g.get("analystRatingsStrongSell") or 0)
        total = sb + b + h + s + ss
        if total <= 0:
            continue
        consensus_rating = (sb * 5 + b * 4 + h * 3 + s * 2 + ss * 1) / total
        run_ts_val = f"{date_str} 00:00:00" if is_sqlite else snap_dt

        try:
            with conn.begin_nested():
                conn.execute(text("""
                    INSERT INTO sell_side_ratings
                      (symbol, region, buy_count, hold_count, sell_count,
                       strong_buy_count, strong_sell_count, consensus_rating,
                       target_mean, target_low, target_high, source, run_ts)
                    VALUES (:sym, :reg, :buy, :hold, :sell, :sb, :ss, :cr,
                            NULL, NULL, NULL, 'fmp-grades-hist', :ts)
                """), {
                    "sym": sym, "reg": reg,
                    "buy": b, "hold": h, "sell": s,
                    "sb": sb, "ss": ss,
                    "cr": consensus_rating, "ts": run_ts_val,
                })
            inserted += 1
            existing_months.add(ym)  # guard against dup months within this loop
        except Exception as e:
            log.warning(
                "backfill rating-history insert failed %s %s: %s", sym, date_str, e
            )
    return inserted


def backfill_rating_history(symbols: list[str], region: str | None = None) -> dict:
    """
    Backfill monthly ``sell_side_ratings`` rating-mix history from FMP
    ``grades-historical`` for a batch of symbols.

    Why this exists: ``sell_side_ratings`` is a snapshot table that only accrues
    a row when a demand-driven consensus refresh touches a symbol, so most names
    carry 1–2 rows ever and the Street-consensus tile's 12-month trend sparkline
    (which needs ≥2–3 points) never renders. ``grades-historical`` returns ~80+
    months of real buy/hold/sell counts, so one pass seeds a full trend. Each
    symbol self-limits (skips the API call if it already has enough months) and
    dedups at month granularity, so re-runs are cheap + idempotent.

    Returns ``{"ok": bool, "inserted": int, "symbols": int, "covered": int}``.
    Never raises. Also runs per-symbol inside ``run_consensus_refresh`` so
    history keeps accruing for whatever set the orchestrator refreshes.
    """
    if not SELL_SIDE_RATINGS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    syms = []
    for s in symbols or []:
        u = (s or "").strip().upper()
        if u and u not in syms:
            syms.append(u)
    if not syms:
        return {"ok": True, "inserted": 0, "symbols": 0, "covered": 0}

    inserted = 0
    covered = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for sym in syms:
                n = _backfill_rating_history_one(sym, conn, region)
                inserted += n
                if n > 0:
                    covered += 1
            conn.commit()
        return {
            "ok": True, "inserted": inserted,
            "symbols": len(syms), "covered": covered,
        }
    except Exception as e:
        log.exception("backfill_rating_history failed: %s", e)
        return {"ok": False, "error": str(e)}


def _snapshot_ratings(symbol: str, conn) -> bool:
    """
    Persist current sell_side_ratings as a snapshot for momentum tracking.
    Called during consensus refresh. Returns True on success.
    """
    sym = (symbol or "").strip().upper()
    today = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
    try:
        row = conn.execute(text("""
            SELECT buy_count, hold_count, sell_count, strong_buy_count, strong_sell_count
            FROM sell_side_ratings
            WHERE symbol = :sym
            ORDER BY run_ts DESC
            LIMIT 1
        """), {"sym": sym}).fetchone()
        if row is None:
            return False
        conn.execute(text("""
            INSERT OR IGNORE INTO rating_snapshots
                (symbol, region, snapshot_date, buy_count, hold_count, sell_count,
                 strong_buy, strong_sell, source)
            VALUES (:sym, :reg, :today, :buy, :hold, :sell, :strong_buy, :strong_sell, 'sell_side_ratings')
        """), {
            "sym": sym, "reg": get_region_for_symbol(sym), "today": today,
            "buy": row[0], "hold": row[1], "sell": row[2],
            "strong_buy": row[3] if len(row) > 3 else None,
            "strong_sell": row[4] if len(row) > 4 else None,
        })
        return True
    except Exception as e:
        log.debug("_snapshot_ratings(%s) failed: %s", sym, e)
        return False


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
                # Phase Q8d-bis (2026-05-14) — wrap each symbol's work
                # in a SAVEPOINT (begin_nested) so a SQL failure for one
                # symbol doesn't poison the connection for every
                # subsequent symbol (psycopg2 InFailedSqlTransaction
                # cascade). Previously a single bad FMP payload corrupted
                # consensus refresh for the rest of the batch AND for
                # any later read calls reusing this connection — root
                # cause of the empty `consensus_eps_at_la_run` column.
                #
                # 2026-05-20 — Split into THREE savepoints (one per
                # write step) instead of a single outer savepoint
                # wrapping all three. The single-savepoint version had
                # a silent-rollback bug: a failure in `_snapshot_ratings`
                # (the last step) rolled back the entire savepoint,
                # which undid the already-successful sell_side_ratings
                # INSERT from `_persist_sell_side_ratings`. The
                # orchestrator's `count += 1` had already fired (before
                # the exception), so the symbol counted as success
                # while its sell_side row vanished. Net effect: many
                # opportunity cards rendered with "No analyst coverage"
                # even though FMP+Finnhub returned valid data and the
                # write had executed cleanly. Per-step savepoints
                # isolate each writer.
                ok = False
                try:
                    with conn.begin_nested():
                        ok = _fetch_and_store(sym, conn)
                except Exception as _e1:
                    log.warning(
                        "run_consensus_refresh: _fetch_and_store savepoint rollback for %s: %s",
                        sym, _e1,
                    )
                if not ok:
                    errors += 1
                    continue
                count += 1
                try:
                    with conn.begin_nested():
                        _persist_sell_side_ratings(sym, conn)
                except Exception as _e2:
                    log.warning(
                        "run_consensus_refresh: _persist_sell_side_ratings savepoint rollback for %s: %s",
                        sym, _e2,
                    )
                # Top up the 12-month rating-mix history from FMP's monthly
                # grades-historical snapshots (self-limiting + deduped) so the
                # Street-consensus trend sparkline accrues real points for the
                # refreshed set instead of the table's sporadic single snapshot.
                try:
                    with conn.begin_nested():
                        # region=None → the helper resolves per-symbol via
                        # get_region_for_symbol (the loop's `region` arg
                        # defaults to "us"; non-US names in the universe must be
                        # stored + queried under their own region, like every
                        # other writer here).
                        _backfill_rating_history_one(sym, conn, None)
                except Exception as _e2b:
                    log.warning(
                        "run_consensus_refresh: rating-history backfill savepoint rollback for %s: %s",
                        sym, _e2b,
                    )
                try:
                    with conn.begin_nested():
                        _snapshot_ratings(sym, conn)
                except Exception as _e3:
                    log.warning(
                        "run_consensus_refresh: _snapshot_ratings savepoint rollback for %s: %s",
                        sym, _e3,
                    )
            conn.commit()
        return {"ok": True, "count": count, "errors": errors}
    except Exception as e:
        log.exception("run_consensus_refresh failed: %s", e)
        return {"ok": False, "error": str(e)}


def run_earnings_backfill(
    symbols: list[str], lookback_quarters: int = 16
) -> dict[str, Any]:
    """One-shot catch-up backfill of `earnings_actuals`.

    The nightly scheduler path (`run_consensus_refresh`) keeps the Finnhub
    limit at 8, which is insufficient for the Level-4 calibration feedback
    loop (it needs 8 rows per symbol minimum, i.e. the prior ~2 years). Use
    this helper for targeted backfills — e.g. to prepare the Level-4 smoke
    test on a handful of tickers without changing the per-cycle cost of the
    nightly job.

    Contract mirrors the other batch engines: never raises, returns
    `{ok, count, errors}`. Commits once at the end.
    """
    if not symbols:
        return {"ok": True, "count": 0, "errors": 0}

    count = 0
    errors = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for sym in symbols:
                # Phase Q8d-bis (2026-05-14) — SAVEPOINT per symbol to
                # contain SQL failures, identical pattern to
                # run_consensus_refresh. The per-symbol try/except below
                # catches PYTHON exceptions but does NOT clean up the
                # connection's failed-transaction state, so subsequent
                # symbols would silently fail too.
                try:
                    with conn.begin_nested():
                        ok = _fetch_and_store(
                            sym, conn, lookback_quarters=lookback_quarters
                        )
                        if ok:
                            count += 1
                        else:
                            errors += 1
                except Exception as e:
                    log.warning(
                        "run_earnings_backfill: %s failed (savepoint rolled back): %s",
                        sym, e,
                    )
                    errors += 1
            conn.commit()
        return {"ok": True, "count": count, "errors": errors}
    except Exception as e:
        log.exception("run_earnings_backfill failed: %s", e)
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
    _region = get_region_for_symbol(sym) or "us"
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Nearest annual EPS/rev estimate (most recent fetched_at per period_end)
            est_row = conn.execute(text("""
                SELECT eps_est_mean, eps_est_high, eps_est_low, rev_est_mean, num_analysts, period_end
                FROM consensus_estimates
                WHERE symbol = :sym AND region = :reg
                  AND period_end >= :today
                ORDER BY period_end ASC, fetched_at DESC
                LIMIT 1
            """), {"sym": sym, "reg": _region, "today": datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")}).fetchone()

            if est_row is None:
                # Phase Q8h (2026-05-15) — bounded staleness fallback. When
                # no future-period row exists, fall back to the most-recent
                # past-period row ONLY when it's not too old. Anything
                # beyond _STALE_FALLBACK_DAYS (180d) is genuinely stale and
                # we should return None rather than feed downstream
                # consumers numbers that may not reflect today's consensus.
                #
                # Audit at 2026-05-15 showed 3 symbols (SLV, PSLV, ETH) hit
                # this fallback path because they're commodity/crypto ETFs
                # with no analyst EPS consensus. Previously we served them
                # 1-2 year-old estimates; now we honestly return None.
                _STALE_FALLBACK_DAYS = 180
                est_row = conn.execute(text("""
                    SELECT eps_est_mean, eps_est_high, eps_est_low, rev_est_mean, num_analysts, period_end
                    FROM consensus_estimates
                    WHERE symbol = :sym AND region = :reg
                      AND period_end >= :cutoff
                    ORDER BY fetched_at DESC
                    LIMIT 1
                """), {
                    "sym": sym,
                    "reg": _region,
                    "cutoff": (datetime.now(tz=timezone.utc) - timedelta(days=_STALE_FALLBACK_DAYS)).strftime("%Y-%m-%d"),
                }).fetchone()
                if est_row is None:
                    log.debug(
                        "fetch_consensus_signals(%s): no future-period row "
                        "and no past-period row within %dd; returning None",
                        sym, _STALE_FALLBACK_DAYS,
                    )

            if est_row is None:
                return None

            ntm_eps_est = est_row[0]
            eps_est_high = est_row[1]
            eps_est_low = est_row[2]
            ntm_rev_est = est_row[3]
            num_analysts = est_row[4]

            # EPS estimate dispersion — how wide the analyst range is
            eps_dispersion: float | None = None
            dispersion_signal: str | None = None
            consensus_conviction: str | None = None
            if eps_est_high and eps_est_low and ntm_eps_est and abs(ntm_eps_est) > 0.01:
                eps_dispersion = round((eps_est_high - eps_est_low) / abs(ntm_eps_est), 3)
                if eps_dispersion > 0.30:
                    dispersion_signal = "high"
                elif eps_dispersion > 0.15:
                    dispersion_signal = "moderate"
                else:
                    dispersion_signal = "low"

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

            # Guard the live target the same way the persist + read paths do.
            # FMP's price-target endpoint intermittently returns a corrupt
            # zero-dispersion triad (mean==high==low across enough analysts to
            # expect real dispersion, e.g. META $735/$735/$735); nulling it here
            # means every downstream consumer of fetch_consensus_signals
            # (analyst.py, get_guarded_consensus_target, the Brief) inherits a
            # clean value instead of the bad triad. Partial Finnhub targets
            # (mean-only) are never flagged degenerate.
            if _consensus_target_degenerate(
                sell_side_pt_mean, sell_side_pt_high, sell_side_pt_low, num_analysts
            ):
                log.warning(
                    "fetch_consensus_signals: dropping degenerate live target for "
                    "%s (mean=high=low=%s across %s analysts)",
                    sym, sell_side_pt_mean, num_analysts,
                )
                sell_side_pt_mean = sell_side_pt_high = sell_side_pt_low = None

            revision_momentum = compute_revision_momentum(sym, conn)
            beat_info = compute_beat_streak(sym, conn)

            # Phase 2 depth signals
            revision_breadth = compute_revision_breadth(sym, conn)
            estimate_drift = compute_estimate_drift_90d(sym, conn)
            rating_mom = compute_rating_momentum(sym, conn)
            guidance_gap = compute_guidance_vs_consensus_gap(sym, conn)

            # Consensus conviction composite — combines coverage depth, dispersion, revision breadth
            _cconv_score = 0
            if num_analysts and num_analysts >= 10:
                _cconv_score += 1
            if dispersion_signal == "low":
                _cconv_score += 1
            elif dispersion_signal == "high":
                _cconv_score -= 1
            if revision_breadth is not None and abs(revision_breadth) > 0.6:
                _cconv_score += 1
            if beat_info.get("beat_rate_8q") is not None and beat_info["beat_rate_8q"] >= 0.75:
                _cconv_score += 1
            if _cconv_score >= 3:
                consensus_conviction = "high"
            elif _cconv_score >= 1:
                consensus_conviction = "medium"
            else:
                consensus_conviction = "low"

            # Phase 7.27/I3 — bucket distribution from sell_side_ratings.
            # Aggregates the strong_buy + buy / hold / sell + strong_sell
            # counts from the most recent rating row. The data is already
            # persisted by _persist_sell_side_ratings_fmp; previously only
            # consumed internally (for consensus_rating). Surfacing it here
            # lets the TargetStrip consensus tooltip say "17 analysts:
            # 12 Buy · 3 Hold · 2 Sell".
            buy_count = hold_count = sell_count = 0
            ratings_fetched_at: str | None = None
            try:
                rating_row = conn.execute(text(
                    "SELECT buy_count, hold_count, sell_count, "
                    "       strong_buy_count, strong_sell_count, fetched_at "
                    "FROM sell_side_ratings "
                    "WHERE UPPER(symbol) = UPPER(:sym) "
                    "  AND COALESCE(region, 'us') = COALESCE(:reg, 'us') "
                    "ORDER BY fetched_at DESC NULLS LAST LIMIT 1"
                ), {"sym": sym, "reg": _region}).mappings().first()
                if rating_row:
                    buy_count = int(rating_row.get("buy_count") or 0) + int(rating_row.get("strong_buy_count") or 0)
                    hold_count = int(rating_row.get("hold_count") or 0)
                    sell_count = int(rating_row.get("sell_count") or 0) + int(rating_row.get("strong_sell_count") or 0)
                    fa = rating_row.get("fetched_at")
                    if fa:
                        ratings_fetched_at = fa.isoformat() if hasattr(fa, "isoformat") else str(fa)
            except Exception as _e:
                log.debug("fetch_consensus_signals(%s): bucket count read failed: %s", sym, _e)

        return {
            "symbol": sym,
            "ntm_eps_est": ntm_eps_est,
            "eps_est_high": eps_est_high,
            "eps_est_low": eps_est_low,
            "eps_dispersion": eps_dispersion,
            "dispersion_signal": dispersion_signal,
            "consensus_conviction": consensus_conviction,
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
            # Depth signals
            "revision_breadth_90d": revision_breadth,
            "estimate_drift_90d": estimate_drift,
            "rating_momentum_30d": rating_mom.get("rating_momentum_30d"),
            "rating_momentum_60d": rating_mom.get("rating_momentum_60d"),
            "rating_momentum_90d": rating_mom.get("rating_momentum_90d"),
            "guidance_vs_consensus_gap": guidance_gap,
            # Phase 7.27/I3 — bucket distribution for TargetStrip tooltip.
            "buy_count": buy_count,
            "hold_count": hold_count,
            "sell_count": sell_count,
            "ratings_fetched_at": ratings_fetched_at,
        }
    except Exception as e:
        log.warning("fetch_consensus_signals(%s) failed: %s", sym, e)
        return None


def get_guarded_consensus_target(
    symbol: str, conn: Any = None, *, prefer_live: bool = True
) -> dict[str, Any] | None:
    """Single source of truth for a degenerate-guarded sell-side consensus
    PRICE TARGET. Every read site that wants "the Street's price target" should
    route through here rather than reading ``sell_side_ratings.target_mean`` raw.

    FMP's price-target endpoint intermittently writes a zero-dispersion triad
    (mean==high==low, e.g. META $735/$735/$735) into ``sell_side_ratings``.
    Read raw, that corrupt value surfaces as a "Street consensus" that flatly
    contradicts the authoritative ranged value (META: real $827.50) and has been
    observed making the Lead Analyst cite a bogus consensus in ``variant_perception``.

    Resolution order:
      1. ``fetch_consensus_signals`` live ranged value — the authoritative
         source the Brief/valuation already persist against (it now self-guards
         its live FMP value). Skipped when ``prefer_live=False``.
      2. The most-recent NON-degenerate ``sell_side_ratings`` row (walks the
         last few snapshots, skipping degenerate ones). Uses ``conn`` when
         supplied (cheap, transaction-reusable), else opens its own.

    Returns ``{"mean", "high", "low", "source"}`` with ``mean > 0``, or ``None``
    when no healthy target is available. Never raises.

    Note: ``prefer_live`` does a live FMP call via ``fetch_consensus_signals`` —
    fine for single-symbol paths, but bulk/loop callers should either pass
    ``prefer_live=False`` or apply ``_consensus_target_degenerate`` inline over a
    batch query instead of calling this per symbol.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return None

    if prefer_live:
        try:
            sig = fetch_consensus_signals(sym) or {}
            m = sig.get("sell_side_pt_mean")
            hi = sig.get("sell_side_pt_high")
            lo = sig.get("sell_side_pt_low")
            # fetch_consensus_signals already nulls a degenerate live triad;
            # re-checking here keeps this reader correct even if that changes.
            if (
                m is not None
                and float(m) > 0
                and not _consensus_target_degenerate(m, hi, lo, sig.get("num_analysts"))
            ):
                return {
                    "mean": float(m),
                    "high": float(hi) if hi is not None else None,
                    "low": float(lo) if lo is not None else None,
                    "source": "fmp_consensus",
                }
        except Exception as e:
            log.debug("get_guarded_consensus_target(%s): live source failed: %s", sym, e)

    def _from_table(c: Any) -> dict[str, Any] | None:
        rows = c.execute(text("""
            SELECT target_mean, target_high, target_low,
                   strong_buy_count, buy_count, hold_count, sell_count, strong_sell_count
            FROM sell_side_ratings
            WHERE UPPER(symbol) = UPPER(:sym)
              AND target_mean IS NOT NULL
            ORDER BY run_ts DESC NULLS LAST
            LIMIT 8
        """), {"sym": sym}).mappings().all()
        for cand in rows:
            n = (
                int(cand.get("strong_buy_count") or 0)
                + int(cand.get("buy_count") or 0)
                + int(cand.get("hold_count") or 0)
                + int(cand.get("sell_count") or 0)
                + int(cand.get("strong_sell_count") or 0)
            )
            if _consensus_target_degenerate(
                cand.get("target_mean"), cand.get("target_high"),
                cand.get("target_low"), n or None,
            ):
                continue
            m = cand.get("target_mean")
            if m is None or float(m) <= 0:
                continue
            return {
                "mean": float(m),
                "high": float(cand["target_high"]) if cand.get("target_high") is not None else None,
                "low": float(cand["target_low"]) if cand.get("target_low") is not None else None,
                "source": "sell_side_ratings",
            }
        return None

    try:
        if conn is not None:
            return _from_table(conn)
        eng = get_engine()
        with eng.connect() as c:
            return _from_table(c)
    except Exception as e:
        log.warning("get_guarded_consensus_target(%s) table read failed: %s", sym, e)
        return None


# ---------------------------------------------------------------------------
# Phase: ConsensusTrend — WSJ-style time-series panel data assembly
# ---------------------------------------------------------------------------

# Per-process cache (5 min TTL). Tab mounts hammer this for a hot symbol;
# the underlying tables refresh daily, so 5 min is conservative.
_CT_CACHE: dict[str, tuple[float, dict]] = {}
_CT_CACHE_TTL_SEC = 300

# How far off-target a snapshot can be before we mark the slot "partial".
_CT_SLOT_TOLERANCE_DAYS = 14


def _ct_quarter_label(period_end: str) -> str:
    """'2026-06-30' → 'Q2 2026'. Tolerates malformed input."""
    try:
        y, m, _ = period_end.split("-")
        q = (int(m) - 1) // 3 + 1
        return f"Q{q} {y}"
    except Exception:
        return str(period_end)


def _ct_nearest_rating_row(conn, sym: str, region: str, target: datetime) -> dict | None:
    """Pull the `sell_side_ratings` row whose run_ts is closest to `target`.

    Returns None when no rows exist for the symbol. Includes the absolute
    day-offset so the caller can decide whether to flag `partial: true`.
    """
    is_sqlite = conn.engine.dialect.name == "sqlite"
    if is_sqlite:
        # SQLite: julianday() returns a float day-count; ABS-of-diff works.
        sql = """
            SELECT buy_count, hold_count, sell_count, strong_buy_count,
                   strong_sell_count, consensus_rating, run_ts,
                   ABS(julianday(run_ts) - julianday(:target)) AS day_offset
            FROM sell_side_ratings
            WHERE UPPER(symbol) = UPPER(:sym)
              AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
              AND run_ts IS NOT NULL
            ORDER BY day_offset ASC
            LIMIT 1
        """
        target_param = target.strftime("%Y-%m-%d %H:%M:%S")
    else:
        sql = """
            SELECT buy_count, hold_count, sell_count, strong_buy_count,
                   strong_sell_count, consensus_rating, run_ts,
                   ABS(EXTRACT(EPOCH FROM (run_ts - :target)) / 86400.0) AS day_offset
            FROM sell_side_ratings
            WHERE UPPER(symbol) = UPPER(:sym)
              AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
              AND run_ts IS NOT NULL
            ORDER BY day_offset ASC
            LIMIT 1
        """
        target_param = target
    row = conn.execute(text(sql), {"sym": sym, "reg": region, "target": target_param}).mappings().first()
    if not row:
        return None
    return dict(row)


def _ct_consensus_row_at(conn, sym: str, region: str, period_end: str, target: datetime) -> dict | None:
    """Latest `consensus_estimates` row for (sym, period_end) whose
    fetched_at is closest to `target`. Time-travel friendly: future
    targets pick up the most recent fetch; past targets pick up the
    snapshot active at the time."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    if is_sqlite:
        sql = """
            SELECT eps_est_mean, eps_est_high, eps_est_low, num_analysts, fetched_at,
                   ABS(julianday(fetched_at) - julianday(:target)) AS day_offset
            FROM consensus_estimates
            WHERE UPPER(symbol) = UPPER(:sym)
              AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
              AND period_end = :pe
              AND fetched_at IS NOT NULL
            ORDER BY day_offset ASC
            LIMIT 1
        """
        target_param = target.strftime("%Y-%m-%d %H:%M:%S")
    else:
        sql = """
            SELECT eps_est_mean, eps_est_high, eps_est_low, num_analysts, fetched_at,
                   ABS(EXTRACT(EPOCH FROM (fetched_at - :target)) / 86400.0) AS day_offset
            FROM consensus_estimates
            WHERE UPPER(symbol) = UPPER(:sym)
              AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
              AND period_end = :pe
              AND fetched_at IS NOT NULL
            ORDER BY day_offset ASC
            LIMIT 1
        """
        target_param = target
    row = conn.execute(text(sql), {"sym": sym, "reg": region, "pe": period_end, "target": target_param}).mappings().first()
    return dict(row) if row else None


def _ct_rating_history(conn, sym: str, region: str, now: datetime) -> list[dict]:
    """Three time slices: 3mo / 1mo / today. Each entry exposes the raw
    5-bucket counts plus the consensus_rating scalar."""
    targets = [
        ("3mo", now - timedelta(days=90)),
        ("1mo", now - timedelta(days=30)),
        ("now", now),
    ]

    def empty_slot(t: datetime, reason: str = "no snapshot near target") -> dict:
        return {
            "as_of": t.strftime("%Y-%m-%d"),
            "strong_buy": 0, "buy": 0, "hold": 0, "sell": 0, "strong_sell": 0,
            "consensus_rating": None,
            "partial": True,
            "reason": reason,
        }

    out: list[dict] = []
    offsets: list[float | None] = []
    for _, t in targets:
        row = _ct_nearest_rating_row(conn, sym, region, t)
        if not row:
            out.append(empty_slot(t))
            offsets.append(None)
            continue
        run_ts = row.get("run_ts")
        as_of = (run_ts.strftime("%Y-%m-%d") if hasattr(run_ts, "strftime")
                 else str(run_ts).split(" ")[0] if run_ts else t.strftime("%Y-%m-%d"))
        partial = (row.get("day_offset") or 0) > _CT_SLOT_TOLERANCE_DAYS
        out.append({
            "as_of": as_of,
            "strong_buy": int(row.get("strong_buy_count") or 0),
            "buy": int(row.get("buy_count") or 0),
            "hold": int(row.get("hold_count") or 0),
            "sell": int(row.get("sell_count") or 0),
            "strong_sell": int(row.get("strong_sell_count") or 0),
            "consensus_rating": float(row["consensus_rating"]) if row.get("consensus_rating") is not None else None,
            "partial": partial,
        })
        offsets.append(float(row.get("day_offset") or 0))
    # Do not let one stale/current snapshot masquerade as three historical
    # comparison points. Keep the latest duplicate; blank the older slots.
    by_asof: dict[str, list[int]] = {}
    for i, slot in enumerate(out):
        has_counts = any(int(slot.get(k) or 0) > 0 for k in ("strong_buy", "buy", "hold", "sell", "strong_sell"))
        if has_counts and slot.get("as_of"):
            by_asof.setdefault(str(slot["as_of"]), []).append(i)
    for idxs in by_asof.values():
        if len(idxs) <= 1:
            continue
        keep = max(idxs)
        for i in idxs:
            if i != keep:
                out[i] = empty_slot(targets[i][1], "not enough distinct rating snapshots")
                offsets[i] = None
    if offsets:
        for i, offset in enumerate(offsets):
            if offset is not None:
                out[i]["day_offset"] = round(offset, 2)
    return out


def _ct_estimate_trends(conn, sym: str, region: str, now: datetime) -> list[dict]:
    """Next 2 upcoming quarters. For each: current / 1mo / 3mo consensus
    EPS + raising/cutting/stable classifier."""
    today_str = now.strftime("%Y-%m-%d")
    period_rows = conn.execute(text("""
        SELECT DISTINCT period_end
        FROM consensus_estimates
        WHERE UPPER(symbol) = UPPER(:sym)
          AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
          AND period_end > :today
        ORDER BY period_end ASC
        LIMIT 2
    """), {"sym": sym, "reg": region, "today": today_str}).fetchall()
    out: list[dict] = []
    for r in period_rows:
        pe = r[0]
        current = _ct_consensus_row_at(conn, sym, region, pe, now)
        one_mo = _ct_consensus_row_at(conn, sym, region, pe, now - timedelta(days=30))
        three_mo = _ct_consensus_row_at(conn, sym, region, pe, now - timedelta(days=90))
        cur_eps = (current or {}).get("eps_est_mean")
        one_eps = (one_mo or {}).get("eps_est_mean")
        three_eps = (three_mo or {}).get("eps_est_mean")
        # Classify trend via 3mo→current drift (±2% threshold; same as
        # _surprise_dir's beat/miss bucket so the visual language matches).
        trend = "stable"
        drift_pct = _revision_pct(three_eps, cur_eps)
        if drift_pct is not None:
            if drift_pct > 2.0:
                trend = "raising"
            elif drift_pct < -2.0:
                trend = "cutting"
        out.append({
            "period_end": pe,
            "label": _ct_quarter_label(pe),
            "current": cur_eps,
            "one_month_ago": one_eps,
            "three_months_ago": three_eps,
            "trend": trend,
        })
    return out


def _ct_quarterly_history(conn, sym: str, region: str) -> list[dict]:
    """Last 6 quarters of actuals + the consensus snapshot that existed
    at the time of reporting (not today's revised numbers)."""
    rows = conn.execute(text("""
        SELECT period_end, actual_eps, estimated_eps, surprise_pct, reported_at
        FROM earnings_actuals
        WHERE UPPER(symbol) = UPPER(:sym)
          AND actual_eps IS NOT NULL
        ORDER BY period_end DESC
        LIMIT 6
    """), {"sym": sym}).fetchall()
    out: list[dict] = []
    for r in rows:
        pe = r[0]
        actual = r[1]
        reported_at = r[4]
        # Consensus range as of report date.
        is_sqlite = conn.engine.dialect.name == "sqlite"
        # Coerce reported_at to a datetime when present so we can pass it
        # to the same nearest-row helper; if unavailable, fall back to the
        # estimated_eps field on the actuals row (still meaningful, just
        # without a range).
        target_dt = None
        if reported_at:
            if hasattr(reported_at, "isoformat"):
                target_dt = reported_at
            else:
                try:
                    target_dt = datetime.fromisoformat(str(reported_at).replace("Z", "+00:00"))
                except Exception:
                    target_dt = None
        consensus = None
        range_low = None
        range_high = None
        if target_dt is not None:
            try:
                # We want the consensus that existed AT report time, so
                # we constrain fetched_at <= reported_at and take the most
                # recent qualifying snapshot.
                if is_sqlite:
                    crow = conn.execute(text("""
                        SELECT eps_est_mean, eps_est_high, eps_est_low
                        FROM consensus_estimates
                        WHERE UPPER(symbol) = UPPER(:sym)
                          AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
                          AND period_end = :pe
                          AND fetched_at <= :rep
                        ORDER BY fetched_at DESC
                        LIMIT 1
                    """), {"sym": sym, "reg": region, "pe": pe,
                            "rep": target_dt.strftime("%Y-%m-%d %H:%M:%S")}).mappings().first()
                else:
                    crow = conn.execute(text("""
                        SELECT eps_est_mean, eps_est_high, eps_est_low
                        FROM consensus_estimates
                        WHERE UPPER(symbol) = UPPER(:sym)
                          AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
                          AND period_end = :pe
                          AND fetched_at <= :rep
                        ORDER BY fetched_at DESC
                        LIMIT 1
                    """), {"sym": sym, "reg": region, "pe": pe, "rep": target_dt}).mappings().first()
                if crow:
                    consensus = crow.get("eps_est_mean")
                    range_low = crow.get("eps_est_low")
                    range_high = crow.get("eps_est_high")
            except Exception:
                pass
        # Final fallback: estimated_eps from the actuals row itself.
        if consensus is None:
            consensus = r[2]
        out.append({
            "period_end": pe,
            "label": _ct_quarter_label(pe),
            "actual": actual,
            "consensus": consensus,
            "range_low": range_low,
            "range_high": range_high,
            "surprise_pct": r[3],
        })
    # Chronological for the chart (oldest → newest).
    out.reverse()
    return out


def _ct_future_quarters(conn, sym: str, region: str, now: datetime) -> list[dict]:
    """Next 2 upcoming `period_end` with latest consensus_estimates row.
    Drives the right-hand side of the EPS range chart (range bar + midline,
    no actual dot)."""
    today_str = now.strftime("%Y-%m-%d")
    rows = conn.execute(text("""
        SELECT period_end,
               (SELECT eps_est_mean FROM consensus_estimates ce2
                WHERE UPPER(ce2.symbol) = UPPER(:sym)
                  AND COALESCE(ce2.region, 'us') = COALESCE(:reg, 'us')
                  AND ce2.period_end = ce.period_end
                ORDER BY ce2.fetched_at DESC LIMIT 1) AS eps_est_mean,
               (SELECT eps_est_low FROM consensus_estimates ce2
                WHERE UPPER(ce2.symbol) = UPPER(:sym)
                  AND COALESCE(ce2.region, 'us') = COALESCE(:reg, 'us')
                  AND ce2.period_end = ce.period_end
                ORDER BY ce2.fetched_at DESC LIMIT 1) AS eps_est_low,
               (SELECT eps_est_high FROM consensus_estimates ce2
                WHERE UPPER(ce2.symbol) = UPPER(:sym)
                  AND COALESCE(ce2.region, 'us') = COALESCE(:reg, 'us')
                  AND ce2.period_end = ce.period_end
                ORDER BY ce2.fetched_at DESC LIMIT 1) AS eps_est_high
        FROM (
            SELECT DISTINCT period_end
            FROM consensus_estimates
            WHERE UPPER(symbol) = UPPER(:sym)
              AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
              AND period_end > :today
            ORDER BY period_end ASC
            LIMIT 2
        ) ce
    """), {"sym": sym, "reg": region, "today": today_str}).fetchall()
    return [
        {
            "period_end": r[0],
            "label": _ct_quarter_label(r[0]),
            "consensus": r[1],
            "range_low": r[2],
            "range_high": r[3],
        }
        for r in rows
    ]


def _ct_price_target(conn, sym: str, region: str) -> dict | None:
    """Latest sell-side price target + current price anchor. Skips degenerate
    (zero-dispersion) snapshots so a corrupt FMP row never anchors the panel."""
    candidates = conn.execute(text("""
        SELECT target_mean, target_high, target_low, run_ts,
               strong_buy_count, buy_count, hold_count, sell_count, strong_sell_count
        FROM sell_side_ratings
        WHERE UPPER(symbol) = UPPER(:sym)
          AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
          AND target_mean IS NOT NULL
        ORDER BY run_ts DESC NULLS LAST
        LIMIT 8
    """), {"sym": sym, "reg": region}).mappings().all()
    row = None
    for cand in candidates:
        n_analysts = (
            int(cand.get("strong_buy_count") or 0)
            + int(cand.get("buy_count") or 0)
            + int(cand.get("hold_count") or 0)
            + int(cand.get("sell_count") or 0)
            + int(cand.get("strong_sell_count") or 0)
        )
        if _consensus_target_degenerate(
            cand.get("target_mean"), cand.get("target_high"),
            cand.get("target_low"), n_analysts or None,
        ):
            continue
        row = cand
        break
    if not row:
        return None
    # Anchor price — try a live-ish snapshot first, fall back to the
    # most recent daily close.
    current_price = None
    as_of = None
    try:
        from ..data import market_data as _md
        snap = _md.fetch_price_snapshot(sym, region=region, max_stored_age_hours=2)
        if snap and getattr(snap, "price", None):
            current_price = float(snap.price)
            as_of = getattr(snap, "asof_ts", None)
    except Exception:
        pass
    if current_price is None:
        try:
            mpd = conn.execute(text("""
                SELECT close, ts FROM market_price_daily
                WHERE UPPER(symbol) = UPPER(:sym)
                  AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
                  AND close IS NOT NULL
                ORDER BY ts DESC
                LIMIT 1
            """), {"sym": sym, "reg": region}).first()
            if mpd:
                current_price = float(mpd[0])
                ts = mpd[1]
                as_of = ts.isoformat() if hasattr(ts, "isoformat") else str(ts)
        except Exception:
            pass
    mean = float(row["target_mean"]) if row.get("target_mean") is not None else None
    return {
        "high": float(row["target_high"]) if row.get("target_high") is not None else None,
        # `median` is approximated by `mean` until per-analyst raw targets
        # land. Documented in the API contract; frontend treats them as
        # interchangeable for v1.
        "median": mean,
        "low": float(row["target_low"]) if row.get("target_low") is not None else None,
        "average": mean,
        "current_price": current_price,
        "as_of": as_of,
    }


def _ct_rating_history_full(
    conn, sym: str, region: str, now: datetime, months: int = 12
) -> list[dict]:
    """All sell_side_ratings rows in the last `months` months for the symbol,
    ordered chronologically. Drives the Hero ConsensusSparklines (target $,
    consensus rating, and buy-share time-series). Distinct from
    `_ct_rating_history` which returns only the 3 time slices the ratings
    grid needs."""
    cutoff = now - timedelta(days=months * 31)
    is_sqlite = conn.engine.dialect.name == "sqlite"
    cutoff_param = cutoff.strftime("%Y-%m-%d %H:%M:%S") if is_sqlite else cutoff
    rows = conn.execute(
        text(
            """
            SELECT run_ts, buy_count, hold_count, sell_count,
                   strong_buy_count, strong_sell_count, consensus_rating,
                   target_mean, target_high, target_low
            FROM sell_side_ratings
            WHERE UPPER(symbol) = UPPER(:sym)
              AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
              AND run_ts IS NOT NULL
              AND run_ts >= :cutoff
            ORDER BY run_ts ASC
            """
        ),
        {"sym": sym, "reg": region, "cutoff": cutoff_param},
    ).fetchall()
    out: list[dict] = []
    for r in rows:
        run_ts = r[0]
        as_of = (
            run_ts.strftime("%Y-%m-%d") if hasattr(run_ts, "strftime")
            else str(run_ts).split(" ")[0] if run_ts else None
        )
        n_analysts = int(r[4] or 0) + int(r[1] or 0) + int(r[2] or 0) + int(r[3] or 0) + int(r[5] or 0)
        t_mean = float(r[7]) if r[7] is not None else None
        t_high = float(r[8]) if r[8] is not None else None
        t_low = float(r[9]) if r[9] is not None else None
        # Suppress a corrupt zero-dispersion target so a stale degenerate row
        # never drives the hero / valuation-tab consensus target. The rating
        # mix + buy-share series on the same row remain valid and are kept.
        if _consensus_target_degenerate(t_mean, t_high, t_low, n_analysts or None):
            t_mean = t_high = t_low = None
        out.append(
            {
                "as_of": as_of,
                "strong_buy": int(r[4] or 0),
                "buy": int(r[1] or 0),
                "hold": int(r[2] or 0),
                "sell": int(r[3] or 0),
                "strong_sell": int(r[5] or 0),
                "consensus_rating": float(r[6]) if r[6] is not None else None,
                "target_mean": t_mean,
                "target_high": t_high,
                "target_low": t_low,
            }
        )
    return out


def _ct_next_report_date(conn, sym: str, region: str, now: datetime) -> str | None:
    today_str = now.strftime("%Y-%m-%d")
    row = conn.execute(text("""
        SELECT report_date FROM earnings_calendar
        WHERE UPPER(symbol) = UPPER(:sym)
          AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
          AND report_date > :today
        ORDER BY report_date ASC
        LIMIT 1
    """), {"sym": sym, "reg": region, "today": today_str}).first()
    return row[0] if row else None


def get_consensus_trend(symbol: str, region: str | None = None) -> dict:
    """WSJ-style consensus trend payload. Returns `{"ok": bool, ...}` —
    never raises. Empty sections return as empty lists / null fields;
    the frontend hides subsections that have no data."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"ok": False, "error": "missing symbol"}
    reg = (region or get_region_for_symbol(sym) or "us").lower()
    cache_key = f"{sym}:{reg}"
    cached = _CT_CACHE.get(cache_key)
    now_unix = datetime.now(tz=timezone.utc).timestamp()
    if cached and (now_unix - cached[0]) < _CT_CACHE_TTL_SEC:
        return cached[1]
    try:
        now = datetime.now(tz=timezone.utc)
        eng = get_engine()
        with eng.connect() as conn:
            payload = {
                "ok": True,
                "symbol": sym,
                "rating_history": _ct_rating_history(conn, sym, reg, now),
                "rating_history_full": _ct_rating_history_full(conn, sym, reg, now, months=12),
                "estimate_trends": _ct_estimate_trends(conn, sym, reg, now),
                "quarterly_history": _ct_quarterly_history(conn, sym, reg),
                "future_quarters": _ct_future_quarters(conn, sym, reg, now),
                "price_target": _ct_price_target(conn, sym, reg),
                "next_report_date": _ct_next_report_date(conn, sym, reg, now),
            }
        _CT_CACHE[cache_key] = (now_unix, payload)
        return payload
    except Exception as e:
        log.warning("get_consensus_trend(%s) failed: %s", sym, e)
        return {"ok": False, "error": str(e), "symbol": sym}
