# app/engines/expectations/common.py
"""Shared DB helpers for the forecast ledger engines.

UNITS CONVENTION — horizon_days is CALENDAR days, everywhere in the ledger.
`resolve_at = run_ts + timedelta(days=horizon_days)`, so a 12-month forecast
publishes at horizon_days=365 (quarter=91, half=182). Builders that need
trading-day vol scaling convert explicitly (× 252/365 — see
baselines.build_naive_quantiles); drift/sigma interpolation of 12-month
inputs uses horizon_days/365. Never treat horizon_days as trading days.

All timestamp bindings use ISO strings (T-separated) and day-boundary
padding so string comparison is correct across Postgres TIMESTAMPTZ and
SQLite TEXT storage regardless of how the stored ts was formatted
('YYYY-MM-DD', 'YYYY-MM-DD HH:MM:SS+00:00' or ISO-T). See the same
normalization note in forward_pe_backtest._fetch_realized_multiple.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ...db import get_engine  # noqa: F401 — re-exported for monkeypatching in tests

log = logging.getLogger(__name__)


# Map a quantile KEY to its cumulative probability. Mirrors the same table in
# app/evals/backtest_scoring._PROB_BY_KEY so converge_quantiles here and there
# behave identically.
_PROB_BY_KEY: dict[str, float] = {
    "p05": 0.05,
    "p10": 0.10,
    "p25": 0.25,
    "p50": 0.50,
    "p75": 0.75,
    "p90": 0.90,
    "p95": 0.95,
}


# ---------------------------------------------------------------------------
# Published-target degeneracy (the spot-relative clamp artifact)
# ---------------------------------------------------------------------------
#
# The published fair-value quantiles are bounded to a spot-relative band
# [XE_FV_FINAL_CLAMP_LO x spot, XE_FV_FINAL_CLAMP_HI x spot] (see
# expectations_pipeline._winsor_final_quantiles). That clamp is monotone, so the
# quantile ORDER survives — but it is not strictly increasing: every quantile
# below the floor is mapped ONTO the floor. When a name's whole fair-value
# distribution sits under the floor, p10/p50 (and sometimes p90) all pile up at
# 0.35 x spot, and the row publishes a "price target" of exactly -65% that is a
# clamp constant, not a valuation. The helpers below name that shape so the
# pipeline can abstain on it instead of shipping it.

# Relative tolerance for "these two quantiles are the same number". Mirrors the
# 1.001 factor the abstention gate already used for its collapsed-band check.
_DEGENERATE_EPS_DEFAULT = 0.001


def _degenerate_eps() -> float:
    try:
        return max(0.0, float(os.getenv("XE_DEGENERATE_TARGET_EPS",
                                        str(_DEGENERATE_EPS_DEFAULT))))
    except (TypeError, ValueError):
        return _DEGENERATE_EPS_DEFAULT


def published_clamp_bounds(spot: float | None) -> tuple[float, float] | None:
    """The spot-relative band the published fair-value quantiles are clamped to,
    as absolute prices — the SINGLE source of truth for the clamp constants
    (expectations_pipeline._winsor_final_quantiles reads it, and the degeneracy
    detector below recognises a quantile that landed exactly ON a bound).

    None when spot is unknown / non-positive (the clamp is a no-op there)."""
    try:
        sp = float(spot) if spot is not None else None
    except (TypeError, ValueError):
        return None
    if sp is None or sp != sp or sp <= 0:
        return None
    try:
        lo_frac = max(0.01, min(1.0, float(os.getenv("XE_FV_FINAL_CLAMP_LO", "0.35"))))
    except (TypeError, ValueError):
        lo_frac = 0.35
    try:
        hi_frac = max(1.0, float(os.getenv("XE_FV_FINAL_CLAMP_HI", "3.0")))
    except (TypeError, ValueError):
        hi_frac = 3.0
    return lo_frac * sp, hi_frac * sp


def degenerate_target_reason(quantiles: dict | None, spot: float | None = None,
                             eps: float | None = None) -> str | None:
    """Name the way a published {p10, p50, p90} target is DEGENERATE, or None
    when the shape is publishable. Pure + never raises.

    Reasons (first match wins, most severe first):
      collapsed_band        p90 <= p10 -> the whole range is one point
      base_pinned_to_low    p50 <= p10 -> the base target IS the low target
      base_pinned_to_high   p90 <= p50 -> the base target IS the high target
      median_at_clamp_floor    p50 sits exactly on 0.35 x spot
      median_at_clamp_ceiling  p50 sits exactly on 3.00 x spot
      no_fair_value         no usable median at all

    The first three are shape checks and need no spot; the clamp-bound checks
    catch the case where the floor binds on the median but the band above it is
    still wide enough to look plausible (upside_pct lands on exactly -0.65).

    A genuinely deep-discount read is NOT degenerate: p10 clamped to the floor
    while p50 sits meaningfully above it leaves base > low, so it publishes."""
    try:
        e = _degenerate_eps() if eps is None else max(0.0, float(eps))
    except (TypeError, ValueError):
        e = _DEGENERATE_EPS_DEFAULT
    if not isinstance(quantiles, dict):
        return "no_fair_value"

    def _num(key: str) -> float | None:
        v = quantiles.get(key)
        if v is None:
            return None
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        return None if f != f else f  # NaN -> None

    p10, p50, p90 = _num("p10"), _num("p50"), _num("p90")
    if p50 is None or p50 <= 0:
        return "no_fair_value"
    if p10 is not None and p90 is not None and p90 <= p10 * (1.0 + e):
        return "collapsed_band"
    if p10 is not None and p50 <= p10 * (1.0 + e):
        return "base_pinned_to_low"
    if p90 is not None and p90 <= p50 * (1.0 + e):
        return "base_pinned_to_high"

    bounds = published_clamp_bounds(spot)
    if bounds is not None:
        lo, hi = bounds
        if lo > 0 and abs(p50 - lo) <= e * lo:
            return "median_at_clamp_floor"
        if hi > 0 and abs(p50 - hi) <= e * hi:
            return "median_at_clamp_ceiling"
    return None


def converge_quantiles(quantiles: dict | None, spot: float | None,
                       kappa: float | None) -> dict | None:
    """RE-CENTER a fair-value quantile set toward spot via a convergence rate
    `kappa`, PRESERVING the width. Shared engine copy of the transform that lives
    in app/evals/backtest_scoring.converge_quantiles — SAME math, byte-identical
    behavior — so the engine can call it without importing the evals harness.

    Transform (a pure TRANSLATION — every quantile shifted by the same amount)
    -------------------------------------------------------------------------
        gap   = p50/spot - 1                         # the fair-value gap vs spot
        shift = (kappa - 1.0) * (p50 - spot)         # = spot*(1+kappa*gap) - p50
        q_new = q + shift    for EVERY quantile key

    So the new median = spot*(1 + kappa*gap) and, because every quantile is
    shifted by the SAME `shift`, the spread (e.g. p90 - p10) is UNCHANGED.

    Special cases
    -------------
    * kappa == 1.0                      -> shift == 0 -> IDENTITY (input returned).
    * No p50 (nor nearest-median key), spot <= 0, or non-finite inputs
                                        -> return the input UNCHANGED (never raises).

    Positivity clamp
    ----------------
    A large downshift could push a low-tail quantile <= 0; each transformed
    quantile is floored at 0.01*spot and the recognized quantile keys are
    RE-SORTED by cumulative probability so monotonicity is preserved.
    """
    if not quantiles or not isinstance(quantiles, dict):
        return quantiles
    try:
        sp = float(spot) if spot is not None else None
    except (TypeError, ValueError):
        return quantiles
    if sp is None or sp <= 0 or sp != sp:
        return quantiles
    if kappa is None:
        return quantiles
    try:
        k = float(kappa)
    except (TypeError, ValueError):
        return quantiles
    if k != k:  # NaN
        return quantiles

    # Identity fast-path: kappa == 1.0 -> no shift -> return input unchanged.
    if k == 1.0:
        return quantiles

    # Find the median (p50) or, if absent, the median-most available quantile.
    p50 = quantiles.get("p50")
    if p50 is None:
        best_key = None
        best_dist = None
        for key in _PROB_BY_KEY:
            if quantiles.get(key) is None:
                continue
            d = abs(_PROB_BY_KEY[key] - 0.50)
            if best_dist is None or d < best_dist:
                best_dist = d
                best_key = key
        if best_key is None:
            return quantiles
        p50 = quantiles.get(best_key)
    try:
        median = float(p50)
    except (TypeError, ValueError):
        return quantiles
    if median != median:  # NaN
        return quantiles

    shift = (k - 1.0) * (median - sp)
    if shift != shift:  # NaN guard
        return quantiles

    floor = 0.01 * sp
    out: dict = {}
    for key, val in quantiles.items():
        if key not in _PROB_BY_KEY or val is None:
            # pass through non-quantile / missing keys untouched
            out[key] = val
            continue
        try:
            fv = float(val)
        except (TypeError, ValueError):
            out[key] = val
            continue
        if fv != fv:  # NaN
            out[key] = val
            continue
        q_new = fv + shift
        if q_new < floor:  # positivity clamp on the (low) tail
            q_new = floor
        out[key] = q_new

    # Re-sort the recognized quantile keys by cumulative probability so that,
    # after clamping the low tail, the values remain monotone non-decreasing.
    q_keys = [key for key in _PROB_BY_KEY if key in out and out[key] is not None]
    numeric: list | None = []
    for key in q_keys:
        try:
            numeric.append((key, float(out[key])))
        except (TypeError, ValueError):
            numeric = None
            break
    if numeric:
        keys_by_prob = sorted((k2 for k2, _ in numeric),
                              key=lambda kk: _PROB_BY_KEY[kk])
        vals_sorted = sorted(v for _, v in numeric)
        for key, v in zip(keys_by_prob, vals_sorted):
            out[key] = v

    return out


def scale_quantile_width(quantiles: dict | None, scale: float | None,
                         spot: float | None = None) -> dict | None:
    """SCALE the SPREAD of a fair-value quantile set around its median, HOLDING
    the median FIXED. Companion to converge_quantiles (which TRANSLATES the
    center, preserving width) — this scales the width, preserving the center.
    They compose: apply κ first (re-center), then width (scale the spread around
    the κ-recentered median).

    Transform (a pure DILATION about the median)
    --------------------------------------------
        median = p50 (or the nearest-median available quantile)
        q_new  = median + scale*(q - median)    for EVERY quantile key

    So the median is UNCHANGED (q==median → q_new==median) and every spread
    (e.g. p90 - p10) is multiplied by `scale`.

    Special cases
    -------------
    * scale == 1.0                      -> IDENTITY (input returned unchanged).
    * No p50 (nor nearest-median key), or non-finite scale
                                        -> return the input UNCHANGED (never raises).

    Positivity clamp
    ----------------
    A narrowing (scale<1) never pushes a quantile below the median, so it stays
    positive if the median is; a widening (scale>1) can push a low-tail quantile
    <= 0. When `spot` is passed each transformed quantile is floored at 0.01*spot;
    otherwise there is no floor (the caller keeps it monotone). Recognized
    quantile keys are RE-SORTED by cumulative probability so monotonicity holds.
    """
    if not quantiles or not isinstance(quantiles, dict):
        return quantiles
    if scale is None:
        return quantiles
    try:
        s = float(scale)
    except (TypeError, ValueError):
        return quantiles
    if s != s:  # NaN
        return quantiles

    # Identity fast-path: scale == 1.0 -> no dilation -> return input unchanged.
    if s == 1.0:
        return quantiles

    # Find the median (p50) or, if absent, the median-most available quantile
    # (same rule as converge_quantiles).
    p50 = quantiles.get("p50")
    if p50 is None:
        best_key = None
        best_dist = None
        for key in _PROB_BY_KEY:
            if quantiles.get(key) is None:
                continue
            d = abs(_PROB_BY_KEY[key] - 0.50)
            if best_dist is None or d < best_dist:
                best_dist = d
                best_key = key
        if best_key is None:
            return quantiles
        p50 = quantiles.get(best_key)
    try:
        median = float(p50)
    except (TypeError, ValueError):
        return quantiles
    if median != median:  # NaN
        return quantiles

    try:
        sp = float(spot) if spot is not None else None
    except (TypeError, ValueError):
        sp = None
    floor = 0.01 * sp if (sp is not None and sp == sp and sp > 0) else None

    out: dict = {}
    for key, val in quantiles.items():
        if key not in _PROB_BY_KEY or val is None:
            out[key] = val
            continue
        try:
            fv = float(val)
        except (TypeError, ValueError):
            out[key] = val
            continue
        if fv != fv:  # NaN
            out[key] = val
            continue
        q_new = median + s * (fv - median)
        if floor is not None and q_new < floor:
            q_new = floor
        out[key] = q_new

    # Re-sort the recognized quantile keys by cumulative probability so that,
    # after any positivity clamp, the values remain monotone non-decreasing.
    q_keys = [key for key in _PROB_BY_KEY if key in out and out[key] is not None]
    numeric: list | None = []
    for key in q_keys:
        try:
            numeric.append((key, float(out[key])))
        except (TypeError, ValueError):
            numeric = None
            break
    if numeric:
        keys_by_prob = sorted((k2 for k2, _ in numeric),
                              key=lambda kk: _PROB_BY_KEY[kk])
        vals_sorted = sorted(v for _, v in numeric)
        for key, v in zip(keys_by_prob, vals_sorted):
            out[key] = v

    return out


def _to_dt(ts: Any) -> datetime | None:
    if ts is None:
        return None
    if isinstance(ts, datetime):
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00").replace(" ", "T"))
    except Exception:
        return None


def _day_end(ts: Any) -> str:
    """Upper-bound key that sorts >= every representation of the same day."""
    dt = _to_dt(ts)
    day = dt.strftime("%Y-%m-%d") if dt else str(ts)[:10]
    return day + "T23:59:59+00:00"


def _day_start(ts: Any) -> str:
    """Lower-bound key that sorts <= every representation of the same day."""
    dt = _to_dt(ts)
    return dt.strftime("%Y-%m-%d") if dt else str(ts)[:10]


def px_on_or_before(conn, symbol: str, region: str, ts: Any,
                    max_stale_days: int | None = None) -> float | None:
    """Latest close on or before `ts` (end-of-day inclusive).

    With `max_stale_days`, returns None when the latest available price is
    older than the allowance — the delisted/dropped-coverage guard so a
    frozen price series can't masquerade as a realized outcome.
    """
    try:
        row = conn.execute(text(
            "SELECT ts, close FROM market_price_daily "
            "WHERE symbol = :s AND region = :r AND ts <= :t "
            "ORDER BY ts DESC LIMIT 1"
        ), {"s": symbol.upper(), "r": region, "t": _day_end(ts)}).fetchone()
        if not row or row[1] is None:
            return None
        px = float(row[1])
        if px <= 0:
            return None
        if max_stale_days is not None:
            px_dt = _to_dt(row[0])
            want_dt = _to_dt(ts)
            if px_dt and want_dt and (want_dt - px_dt).days > max_stale_days:
                return None
        return px
    except Exception as e:
        log.debug("px_on_or_before(%s) failed: %s", symbol, e)
        return None


def window_return(conn, symbol: str, region: str, t0: Any, t1: Any,
                  max_stale_days: int | None = None) -> float | None:
    p0 = px_on_or_before(conn, symbol, region, t0)
    p1 = px_on_or_before(conn, symbol, region, t1, max_stale_days=max_stale_days)
    if p0 and p1 and p0 > 0:
        return p1 / p0 - 1.0
    return None


def daily_closes(conn, symbol: str, region: str, start: Any, end: Any) -> list[tuple[str, float]]:
    """[(date_str, close)] ascending, one per day (last close wins)."""
    try:
        rows = conn.execute(text(
            "SELECT ts, close FROM market_price_daily "
            "WHERE symbol = :s AND region = :r AND ts >= :t0 AND ts <= :t1 "
            "ORDER BY ts ASC"
        ), {"s": symbol.upper(), "r": region,
            "t0": _day_start(start), "t1": _day_end(end)}).fetchall()
    except Exception as e:
        log.debug("daily_closes(%s) failed: %s", symbol, e)
        return []
    by_day: dict[str, float] = {}
    for ts, close in rows:
        try:
            c = float(close)
        except (TypeError, ValueError):
            continue
        if c > 0:
            by_day[str(ts)[:10]] = c
    return sorted(by_day.items())


def idio_vol_daily(conn, symbol: str, region: str, as_of: Any,
                   lookback_days: int = 365, benchmark: str = "SPY",
                   min_obs: int = 60) -> float | None:
    """Daily idiosyncratic vol: stdev of (symbol return − benchmark return)
    over the trailing window ending at `as_of`. Falls back to raw vol when
    the benchmark series is missing. None below `min_obs` observations."""
    end = _to_dt(as_of) or datetime.now(timezone.utc)
    start = end - timedelta(days=lookback_days)
    sym_px = dict(daily_closes(conn, symbol, region, start, end))
    if len(sym_px) < min_obs + 1:
        return None
    bench_px = dict(daily_closes(conn, benchmark, region, start, end))

    days = sorted(sym_px.keys())
    rets: list[float] = []
    for prev, cur in zip(days, days[1:]):
        p0, p1 = sym_px[prev], sym_px[cur]
        if p0 <= 0:
            continue
        r = p1 / p0 - 1.0
        b0, b1 = bench_px.get(prev), bench_px.get(cur)
        if b0 and b1 and b0 > 0:
            r -= (b1 / b0 - 1.0)
        rets.append(r)
    if len(rets) < min_obs:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / max(len(rets) - 1, 1)
    return var ** 0.5


_MAX_FORWARD_PERIODS = 8


def consensus_snapshot(conn, symbol: str, region: str, as_of: Any) -> dict[str, Any]:
    """PIT-safe consensus snapshot at `as_of`: latest sell-side PT row plus
    the forward EPS/revenue estimates fetched at/before the timestamp —
    `eps_forward_periods` carries up to 8 forward fiscal periods
    [{period_end, eps_est_mean, rev_est_mean}, ...] so multi-quarter
    fundamental paths can each be scored against their OWN period's
    consensus (never a neighboring quarter's). The nearest-forward period
    also populates the flat eps_* keys. Returns {} when nothing is
    available — never raises."""
    snap: dict[str, Any] = {}
    cutoff = _day_end(as_of)
    try:
        row = conn.execute(text(
            "SELECT target_mean, target_low, target_high, consensus_rating, "
            "       buy_count, hold_count, sell_count, run_ts "
            "FROM sell_side_ratings "
            "WHERE symbol = :s AND region = :r "
            "  AND COALESCE(run_ts, fetched_at) <= :t "
            "ORDER BY COALESCE(run_ts, fetched_at) DESC LIMIT 1"
        ), {"s": symbol.upper(), "r": region, "t": cutoff}).fetchone()
        if row:
            snap.update({
                "target_mean": float(row[0]) if row[0] is not None else None,
                "target_low": float(row[1]) if row[1] is not None else None,
                "target_high": float(row[2]) if row[2] is not None else None,
                "consensus_rating": float(row[3]) if row[3] is not None else None,
                "buy_count": row[4], "hold_count": row[5], "sell_count": row[6],
                "ratings_as_of": str(row[7]) if row[7] is not None else None,
            })
    except Exception as e:
        log.debug("consensus_snapshot ratings(%s) failed: %s", symbol, e)
    try:
        rows = conn.execute(text(
            "SELECT period_end, eps_est_mean, rev_est_mean, num_analysts, fetched_at "
            "FROM consensus_estimates "
            "WHERE symbol = :s AND region = :r "
            "  AND fetched_at <= :t AND period_end > :d "
            "  AND eps_est_mean IS NOT NULL "
            "ORDER BY period_end ASC, fetched_at DESC"
        ), {"s": symbol.upper(), "r": region, "t": cutoff,
            "d": _day_start(as_of)}).fetchall()
        periods: list[dict[str, Any]] = []
        seen_periods: set[str] = set()
        for row in rows:
            pe = str(row[0])[:10] if row[0] is not None else None
            if not pe or pe in seen_periods:
                continue  # latest fetched_at per period wins (fetched_at DESC)
            seen_periods.add(pe)
            periods.append({
                "period_end": pe,
                "eps_est_mean": float(row[1]) if row[1] is not None else None,
                "rev_est_mean": float(row[2]) if row[2] is not None else None,
            })
            if len(periods) >= _MAX_FORWARD_PERIODS:
                break
        if periods:
            first = rows[0]
            snap.update({
                "eps_forward_periods": periods,
                # nearest-forward flat keys (legacy shape, kept for readers
                # that only need the front period)
                "eps_period_end": str(first[0]) if first[0] is not None else None,
                "eps_est_mean": float(first[1]) if first[1] is not None else None,
                "rev_est_mean": float(first[2]) if first[2] is not None else None,
                "num_analysts": first[3],
                "estimates_as_of": str(first[4]) if first[4] is not None else None,
            })
    except Exception as e:
        log.debug("consensus_snapshot estimates(%s) failed: %s", symbol, e)
    return snap


def consensus_vintage_ntm_growth(conn, symbol: str, as_of: Any) -> dict | None:
    """NTM revenue growth reconstructed from earnings_actuals VINTAGES (T1 —
    the 2026-07-05 leakage fix). consensus_estimates has no history before its
    snapshot era (fetched_at all 2026-03+), so a historical anchor cannot read
    a true forward consensus from it. earnings_actuals (mig 0222, FMP
    /stable/earnings) carries per-quarter revenue_actual + revenue_estimated
    where the ESTIMATED value was FROZEN AT THE REPORT DATE (reported_at) — a
    genuine point-in-time consensus vintage ~32 quarters deep.

    Reconstruction at `as_of`:
      trailing base = sum of the last k quarters' revenue_actual whose
                      reported_at <= as_of (knowable at the anchor);
      NTM revenue   = sum of the next k quarters' revenue_estimated — each
                      frozen at ITS OWN reported_at, which postdates the
                      anchor by up to ~a quarter per step;
      ntm_growth    = NTM / trailing - 1.

    k = min(4, #trailing, #forward) so the two sums always cover a MATCHED
    number of quarters (a 3v4 mismatch would corrupt the rate). Returns None
    cleanly when <3 trailing or <3 forward points, or the base is <= 0.

    mean_drift_days = mean(reported_at(q) - as_of) over the forward quarters
    used — the honest measure of how far past the anchor the frozen estimates
    reach (post-anchor revision drift the caller must disclose in its
    leakage accounting).

    Returns {ntm_growth, n_vintage_points, mean_drift_days,
    method: "earnings_vintage"} or None. Savepoint-wrapped; never raises."""
    def _as_utc(ts: Any) -> datetime | None:
        dt = _to_dt(ts)
        if dt is not None and dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    try:
        anchor_dt = _as_utc(as_of)
        if anchor_dt is None:
            return None
        cutoff_dt = _as_utc(_day_end(as_of))
        with conn.begin_nested():
            rows = conn.execute(text(
                "SELECT period_end, revenue_actual, revenue_estimated, reported_at "
                "FROM earnings_actuals "
                "WHERE symbol = :s AND reported_at IS NOT NULL "
                "ORDER BY period_end ASC"
            ), {"s": symbol.upper()}).fetchall()
        trailing: list[float] = []
        forward: list[tuple[float, datetime]] = []
        for _period_end, rev_a, rev_e, reported_at in rows:
            rep_dt = _as_utc(reported_at)
            if rep_dt is None:
                continue
            if rep_dt <= cutoff_dt:
                if rev_a is not None and float(rev_a) > 0:
                    trailing.append(float(rev_a))
            else:
                if rev_e is not None and float(rev_e) > 0:
                    forward.append((float(rev_e), rep_dt))
        if len(trailing) < 3 or len(forward) < 3:
            return None
        k = min(4, len(trailing), len(forward))
        trail_k = trailing[-k:]   # most recent k reported quarters
        fwd_k = forward[:k]       # next k quarters after the anchor
        base = sum(trail_k)
        ntm = sum(v for v, _ in fwd_k)
        if base <= 0:
            return None
        drifts = [(rep_dt - anchor_dt).total_seconds() / 86400.0
                  for _, rep_dt in fwd_k]
        return {
            "ntm_growth": ntm / base - 1.0,
            "n_vintage_points": k,
            "mean_drift_days": round(sum(drifts) / len(drifts), 1),
            "method": "earnings_vintage",
        }
    except Exception as e:
        log.debug("consensus_vintage_ntm_growth(%s) failed: %s", symbol, e)
        return None


def revision_momentum_90d(conn, symbol: str, region: str, as_of: Any) -> float | None:
    """Relative change in the nearest-forward EPS estimate over the trailing
    90 days ending at `as_of`. None when history is too thin to compare."""
    end = _to_dt(as_of) or datetime.now(timezone.utc)
    start = end - timedelta(days=90)
    try:
        rows = conn.execute(text(
            "SELECT period_end, eps_est_mean, fetched_at FROM consensus_estimates "
            "WHERE symbol = :s AND region = :r "
            "  AND fetched_at >= :t0 AND fetched_at <= :t1 "
            "  AND period_end > :d AND eps_est_mean IS NOT NULL "
            "ORDER BY fetched_at ASC"
        ), {"s": symbol.upper(), "r": region, "t0": _day_start(start),
            "t1": _day_end(end), "d": _day_start(as_of)}).fetchall()
    except Exception as e:
        log.debug("revision_momentum_90d(%s) failed: %s", symbol, e)
        return None
    # Track the same fiscal period across fetches: use the most common period_end
    by_period: dict[str, list[float]] = {}
    for period_end, eps, _fetched in rows:
        try:
            by_period.setdefault(str(period_end), []).append(float(eps))
        except (TypeError, ValueError):
            continue
    best = None
    for _period, series in by_period.items():
        if len(series) >= 2 and (best is None or len(series) > len(best)):
            best = series
    if not best:
        return None
    first, last = best[0], best[-1]
    if abs(first) < 1e-9:
        return None
    return (last - first) / abs(first)


def ledger_row_exists(conn, *, symbol: str, region: str, model_version: str,
                      object_type: str, horizon_days: int,
                      since: Any = None) -> bool:
    """True when a ledger row with this logical key already exists (optionally
    restricted to run_ts >= since, for once-per-day idempotency)."""
    clause = " AND run_ts >= :since" if since is not None else ""
    params: dict[str, Any] = {
        "s": symbol.upper(), "r": region, "mv": model_version,
        "ot": object_type, "hz": int(horizon_days),
    }
    if since is not None:
        params["since"] = _day_start(since)
    try:
        row = conn.execute(text(
            "SELECT 1 FROM forecast_ledger "
            "WHERE symbol = :s AND region = :r AND model_version = :mv "
            f"  AND object_type = :ot AND horizon_days = :hz{clause} "
            "LIMIT 1"
        ), params).fetchone()
        return bool(row)
    except Exception as e:
        log.debug("ledger_row_exists(%s) failed: %s", symbol, e)
        return False


def insert_ledger_row(conn, *, symbol: str, region: str, run_ts: Any,
                      model_version: str, object_type: str, payload: dict,
                      horizon_days: int, resolve_at: Any,
                      consensus_snapshot_json: dict | None = None,
                      spot_at_publish: float | None = None,
                      idio_vol_at_publish: float | None = None) -> bool:
    """Insert one immutable forecast row. ON CONFLICT (the unique logical
    key) DO NOTHING — safe to re-run. Returns True when a row was written."""
    run_dt = _to_dt(run_ts) or datetime.now(timezone.utc)
    resolve_dt = _to_dt(resolve_at) or (run_dt + timedelta(days=int(horizon_days)))
    try:
        res = conn.execute(text("""
            INSERT INTO forecast_ledger
              (symbol, region, run_ts, model_version, object_type, payload_json,
               horizon_days, resolve_at, consensus_snapshot_json,
               spot_at_publish, idio_vol_at_publish)
            VALUES
              (:sym, :reg, :rts, :mv, :ot, :pj, :hz, :ra, :cs, :spot, :iv)
            ON CONFLICT DO NOTHING
        """), {
            "sym": symbol.upper(), "reg": region, "rts": run_dt.isoformat(),
            "mv": model_version, "ot": object_type,
            "pj": json.dumps(payload, default=str),
            "hz": int(horizon_days), "ra": resolve_dt.isoformat(),
            "cs": json.dumps(consensus_snapshot_json, default=str) if consensus_snapshot_json else None,
            "spot": spot_at_publish, "iv": idio_vol_at_publish,
        })
        return int(getattr(res, "rowcount", 0) or 0) > 0
    except Exception as e:
        log.warning("insert_ledger_row(%s, %s) failed: %s", symbol, model_version, e)
        return False
