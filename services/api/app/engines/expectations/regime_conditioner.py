# app/engines/expectations/regime_conditioner.py
"""Macro-regime conditioner — the Expectations Engine's FIRST factor-conditioner.

Produces a deterministic, PIT-valid macro-regime TEMPERATURE in [-1, +1] that
the prior assembler maps to a COUNTERCYCLICAL additive ERP adjustment on the
engine's discount rate.

Motivation (evidenced on the clean PIT grid, 2026-07-05): the deterministic
spine is PROCYCLICALLY bullish — +54-72% implied at the 2021-11/2022-01
pre-crash tops (realized −15..−25%) because every input (boom-era cohorts,
pre-cut consensus, low rates) is peak-cycle. A hot regime must RAISE the risk
premium (damp fair value); a washed-out regime may lower it slightly (the
engine was RIGHT to be bullish at the 2023-01 bottom — do not kill that).

Three components, all from DATED series (macro_fred_series + market_price_daily
SPY), every read bounded at `as_of` so the anchored PIT replay consumes only
pre-anchor prints:

  policy_gap        CPI yoy% (CPIAUCSL vs its ~12m-earlier print) MINUS the
                    FEDFUNDS level, as-of. How far behind the curve the Fed is
                    (2021-11: ~6.8 − 0.08 = +6.7 extreme; 2023-01: ~6.4 − 4.33
                    = +2.1 — tightening largely delivered).
  rate_impulse      DGS2 12m change in pct-pts (tightening underway).
  market_extension  SPY close vs its trailing 756-trading-day (≈3y) mean, as a
                    fraction above/below.

temperature = clamp(0.45·policy_gap_n + 0.25·rate_impulse_n
                    + 0.30·market_extension_n, −1, +1)

A missing component drops out with the remaining weights RENORMALIZED; all
three missing → {"ok": False} and the caller treats the conditioner as
neutral/off.

Engine contract: regime_temperature returns a dict, never raises; every DB
read is savepoint-wrapped (begin_nested) per the repo's Postgres
transaction-poison convention.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ...db import get_engine  # noqa: F401 — re-exported for test monkeypatching
from . import common

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# FROZEN factor spec — MODULE CONSTANTS, deliberately NOT env vars, so the PIT
# A/B (conditioner on vs off over the clean anchor grid) is reproducible
# byte-for-byte. Changing any of these is a NEW factor version and must be
# re-evidenced on the grid, not silently tuned in prod.
#
# SPEC v2 (2026-07-05, after v1 FAILED the pre-registered A/B bar): v1's
# policy-gap component kept the 2023-01 BOTTOM reading hot (CPI still 6.4%)
# and damped the one call the engine got right. v2 adds the EXTENSION GATE:
# positive (damping) temperature applies ONLY when the market itself is
# extended (market_extension > 0) — froth is tightening hitting an EXTENDED
# market; tightening into a washed-out market is not froth. The raw composite
# `temperature` is unchanged (diagnostic); the hook consumes
# `damping_temperature`. v2 must also be judged on the forward ledger before
# any live enable (2 iterations on the same anchors = overfit risk, on record).
#
# SPEC v3 (2026-07-05): NAME-LEVEL scaling of the macro damping. Evidence on
# the clean PIT grid: v2's extension-gated countercyclical ERP fixed the LEVEL
# at the 2021-11/2022-01 tops (+54-72% → +21-28% implied) and protected the
# 2023-01 bottom, but DEGRADED cross-sectional hit rates at tops (53→40%,
# 33→27%) because UNIFORM damping also pushed down the names that RALLIED
# (XOM +40%, defensives). v3 applies expectations investing cross-sectionally:
# in froth, the priced-for-perfection names crack; the priced-for-decline
# names don't. Each name's damping is scaled by its OWN market-implied
# expectations percentile (expectations_inversion growth_durability_pct, a
# 0..1 FRACTION) via `name_damping_scale`:
#   scale(gd_pct) = clamp((gd_pct − 0.30) / 0.50, 0, 1.25)
#     gd_pct <= 0.30  → 0.0   (priced for decline — no damping)
#     gd_pct == 0.80  → 1.0   (rich — full v2 damping)
#     gd_pct >= 0.925 → 1.25  (priced for perfection — extra damping)
#     gd_pct None     → 1.0   (uniform v2 fallback — continuity when the
#                             inversion is unavailable / non-invertible)
# The scale applies ONLY to positive (froth-side) damping temperatures; the
# negative (credit) side stays exactly v2. The temperature composite itself
# is unchanged — v3 lives in the hook's bps mapping.
# ---------------------------------------------------------------------------
_SPEC_VERSION = 3
_W_POLICY_GAP = 0.45
_W_RATE_IMPULSE = 0.25
_W_MARKET_EXTENSION = 0.30
# Normalizers: raw value at which the component saturates to |norm| = 1.
_POLICY_GAP_NORM = 5.0        # pct-pts of (CPI yoy − FEDFUNDS)
_RATE_IMPULSE_NORM = 2.0      # pct-pts of the 12m DGS2 change
_MARKET_EXTENSION_NORM = 0.25  # fraction of SPY above/below its ~3y mean

# SPY trailing-mean window (trading days ≈ 3y) + the calendar span fetched to
# cover it, and the minimum observations to call the component present.
_SPY_TRAIL_TRADING_DAYS = 756
_SPY_FETCH_CALENDAR_DAYS = 1250
_SPY_MIN_OBS = 252

# Staleness guards — a print older than this vs `as_of` is treated as MISSING
# (protects anchors that predate the series' history from a frozen stale row).
_MONTHLY_MAX_STALE_DAYS = 90   # CPIAUCSL / FEDFUNDS (monthly prints)
_DAILY_MAX_STALE_DAYS = 45     # DGS2 (daily prints)
_SPY_MAX_STALE_DAYS = 30       # last SPY close vs as_of

# "~12 months earlier" print resolution: the comparison print is the most
# recent row dated <= (now-print − _YOY_MIN_DAYS), and the pair is discarded
# when the actual gap exceeds _YOY_MAX_DAYS (≈14 months) — so a monthly series
# with holes can't fake a yoy off a much older base.
_YOY_MIN_DAYS = 350
_YOY_MAX_DAYS = 430

# SPEC v3 name-scale mapping — FROZEN constants (see the spec-history block).
# gd_pct is the market-implied growth-durability percentile from
# expectations_inversion.invert_expectations, emitted as a 0..1 FRACTION
# (base_rate_engine.percentile_of → score_driver['percentile']; every other
# consumer — _interpret's >=0.90/<=0.10 thresholds, quant_briefing's p{gd*100}
# render — treats it as a fraction). Keep this unit; do NOT rescale at the
# extraction site, so prior['regime']['gd_pct'] stays in the same unit as the
# persisted implied_expectations row.
_NAME_SCALE_GD_FLOOR = 0.30   # at/below p30 → scale 0 (priced for decline; no damping)
_NAME_SCALE_GD_SPAN = 0.50    # fraction span from floor to scale 1.0 (p80)
_NAME_SCALE_MAX = 1.25        # cap — reached at gd_pct >= 0.925 (p92.5)


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _as_utc(ts: Any) -> datetime | None:
    dt = common._to_dt(ts)
    if dt is not None and dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


# ---------------------------------------------------------------------------
# Flag reads — env at CALL time (the repo's XE gate pattern: the Settings
# dataclass is frozen at import, so call-time getenv keeps tests + Fly-secret
# flips redeploy-free). The documented fields live in core/config.py.
# ---------------------------------------------------------------------------

def conditioner_enabled() -> bool:
    return os.getenv("XE_REGIME_CONDITIONER_ENABLED", "0").lower() in ("1", "true", "yes")


def erp_bps_max() -> int:
    """ERP adjustment (bps) applied at |temperature| = 1. Default 200."""
    try:
        return int(os.getenv("XE_REGIME_ERP_BPS_MAX", "200"))
    except ValueError:
        return 200


def name_damping_scale(gd_pct: Any) -> float:
    """SPEC v3 — per-name scale on the FROTH-SIDE macro damping.

    `gd_pct` is the name's market-implied expectations percentile
    (expectations_inversion growth_durability_pct, a 0..1 FRACTION: how rich the
    market-implied growth is vs base rates). Mapping (FROZEN):

        scale = clamp((gd_pct − 0.30) / 0.50, 0.0, 1.25)

    Rationale: in froth the priced-for-perfection names crack while the
    priced-for-decline names don't — uniform damping (v2) wrongly pushed down
    the latter (XOM/defensives at the 2021-11/2022-01 tops).
      p<=30 (0.30)  → 0.0  (priced for decline — no damping)
      p80  (0.80)   → 1.0  (full v2 damping)
      p>=92.5(0.925)→ 1.25 (priced for perfection — extra damping)
      None          → 1.0  (uniform v2 fallback — continuity when the inversion
                            is unavailable / non-invertible)
    Never raises; any non-numeric (incl. NaN) input falls back to 1.0."""
    if gd_pct is None:
        return 1.0
    try:
        g = float(gd_pct)
    except (TypeError, ValueError):
        return 1.0
    if g != g:  # NaN — _clamp's min/max would leak it through as _NAME_SCALE_MAX
        return 1.0
    return _clamp((g - _NAME_SCALE_GD_FLOOR) / _NAME_SCALE_GD_SPAN,
                  0.0, _NAME_SCALE_MAX)


# ---------------------------------------------------------------------------
# Dated-series reads (all bounded at as_of; savepoint-wrapped; None on miss)
# ---------------------------------------------------------------------------

def _series_point(conn, series_id: str, cutoff: str,
                  region: str = "us") -> tuple[float | None, datetime | None]:
    """Latest non-null macro_fred_series value with date <= cutoff.
    Returns (value, date) or (None, None). Never raises."""
    try:
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT value, date FROM macro_fred_series "
                "WHERE region = :r AND series_id = :sid "
                "  AND value IS NOT NULL AND date <= :t "
                "ORDER BY date DESC LIMIT 1"
            ), {"r": region, "sid": series_id, "t": cutoff}).fetchone()
        if row and row[0] is not None:
            return float(row[0]), _as_utc(row[1])
    except Exception as e:
        log.debug("_series_point(%s @ %s) failed: %s", series_id, cutoff, e)
    return None, None


def _series_yoy_pair(conn, series_id: str, as_of_dt: datetime,
                     max_stale_days: int, region: str = "us",
                     ) -> tuple[float, float] | None:
    """(value_now, value_~12m_earlier) for a dated series, both <= as_of.
    None when either print is missing, the now-print is stale vs as_of, or the
    pair's actual gap falls outside the ~12-month band."""
    now_val, now_dt = _series_point(conn, series_id, common._day_end(as_of_dt),
                                    region)
    if now_val is None or now_dt is None:
        return None
    if (as_of_dt - now_dt).days > max_stale_days:
        return None
    then_cutoff = common._day_end(now_dt - timedelta(days=_YOY_MIN_DAYS))
    then_val, then_dt = _series_point(conn, series_id, then_cutoff, region)
    if then_val is None or then_dt is None:
        return None
    if (now_dt - then_dt).days > _YOY_MAX_DAYS:
        return None
    return now_val, then_val


# ---------------------------------------------------------------------------
# Components — each returns {"raw": .., "norm": ..} or None (missing)
# ---------------------------------------------------------------------------

def _policy_gap(conn, as_of_dt: datetime, region: str) -> dict | None:
    """CPI yoy% minus the FEDFUNDS level, as-of. Positive = the Fed is behind
    the curve (hot); ~0/negative = tightening delivered / disinflation."""
    pair = _series_yoy_pair(conn, "CPIAUCSL", as_of_dt,
                            _MONTHLY_MAX_STALE_DAYS, region)
    if pair is None or pair[1] <= 0:
        return None
    cpi_yoy_pct = (pair[0] / pair[1] - 1.0) * 100.0
    ff, ff_dt = _series_point(conn, "FEDFUNDS", common._day_end(as_of_dt), region)
    if ff is None or ff_dt is None or (as_of_dt - ff_dt).days > _MONTHLY_MAX_STALE_DAYS:
        return None
    gap = cpi_yoy_pct - ff
    return {"raw": round(gap, 4),
            "norm": round(_clamp(gap / _POLICY_GAP_NORM, -1.0, 1.0), 4),
            "cpi_yoy_pct": round(cpi_yoy_pct, 4), "fedfunds": round(ff, 4)}


def _rate_impulse(conn, as_of_dt: datetime, region: str) -> dict | None:
    """DGS2 12m change in pct-pts (tightening underway)."""
    pair = _series_yoy_pair(conn, "DGS2", as_of_dt, _DAILY_MAX_STALE_DAYS, region)
    if pair is None:
        return None
    delta = pair[0] - pair[1]
    return {"raw": round(delta, 4),
            "norm": round(_clamp(delta / _RATE_IMPULSE_NORM, -1.0, 1.0), 4),
            "dgs2_now": round(pair[0], 4), "dgs2_12m_ago": round(pair[1], 4)}


def _market_extension(conn, as_of_dt: datetime, region: str) -> dict | None:
    """SPY close vs its trailing ~756-trading-day mean, as a fraction
    above/below. Positive = extended above the 3y trend (hot)."""
    try:
        start = as_of_dt - timedelta(days=_SPY_FETCH_CALENDAR_DAYS)
        with conn.begin_nested():
            closes = common.daily_closes(conn, "SPY", region, start, as_of_dt)
    except Exception as e:
        log.debug("_market_extension spy read failed: %s", e)
        return None
    if len(closes) < _SPY_MIN_OBS:
        return None
    last_day, last_px = closes[-1]
    last_dt = _as_utc(last_day)
    if last_dt is None or (as_of_dt - last_dt).days > _SPY_MAX_STALE_DAYS:
        return None
    window = [c for _, c in closes[-_SPY_TRAIL_TRADING_DAYS:]]
    mean = sum(window) / len(window)
    if mean <= 0 or last_px <= 0:
        return None
    ext = last_px / mean - 1.0
    return {"raw": round(ext, 4),
            "norm": round(_clamp(ext / _MARKET_EXTENSION_NORM, -1.0, 1.0), 4),
            "spy_close": round(last_px, 4), "spy_trail_mean": round(mean, 4),
            "n_obs": len(window)}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def regime_temperature(conn, as_of: Any = None, region: str = "us") -> dict:
    """The macro-regime temperature in [-1, +1] as-of `as_of` (None = now).

    Returns {"ok": True, "temperature": float, "components": {...},
    "as_of": iso} — or {"ok": False, ...} when NO component could be computed
    (caller treats as neutral/off). Missing components drop out with weights
    renormalized over the rest. PIT-valid: every read is bounded at as_of.
    Never raises."""
    try:
        as_of_dt = _as_utc(as_of) or datetime.now(timezone.utc)
        components: dict[str, dict | None] = {
            "policy_gap": _policy_gap(conn, as_of_dt, region),
            "rate_impulse": _rate_impulse(conn, as_of_dt, region),
            "market_extension": _market_extension(conn, as_of_dt, region),
        }
        weights = {"policy_gap": _W_POLICY_GAP,
                   "rate_impulse": _W_RATE_IMPULSE,
                   "market_extension": _W_MARKET_EXTENSION}
        present = {k: c for k, c in components.items() if c is not None}
        if not present:
            return {"ok": False, "reason": "no_components",
                    "components": components, "as_of": as_of_dt.isoformat()}
        w_sum = sum(weights[k] for k in present)
        raw_t = sum(weights[k] * present[k]["norm"] for k in present) / w_sum
        temperature = round(_clamp(raw_t, -1.0, 1.0), 4)
        # SPEC v2 — the EXTENSION GATE: a positive (damping) temperature only
        # holds when the market itself is extended. Extension missing or <= 0
        # → no positive damping (negative/credit side passes through).
        ext = components.get("market_extension")
        ext_n = ext.get("norm") if isinstance(ext, dict) else None
        if temperature > 0 and (ext_n is None or ext_n <= 0):
            damping = min(temperature, 0.0)
        else:
            damping = temperature
        return {"ok": True,
                "temperature": temperature,
                "damping_temperature": round(damping, 4),
                "spec_version": _SPEC_VERSION,
                "components": components,
                "as_of": as_of_dt.isoformat()}
    except Exception as e:
        log.warning("regime_temperature(as_of=%s) failed: %s", as_of, e)
        return {"ok": False, "reason": str(e)}
