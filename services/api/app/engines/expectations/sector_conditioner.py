# app/engines/expectations/sector_conditioner.py
"""Sector-cycle conditioner — the Expectations Engine's SECOND factor-conditioner.

Produces a deterministic SECTOR-CYCLICAL TILT in [-1, +1] that the prior
assembler ADDS to the macro-regime damping temperature before mapping it to the
fair-value ERP adjustment (a 3-layer regime stack: market [Factor #1] → sector
[this] → name [the v3 name-scale]).

Motivation (evidenced on the clean PIT grid, 2026-07-05): Factor #1 v3 damps a
CYCLICAL TOP the same as a DEFENSIVE name in a hot market — it has NO sector
read. XOM @2021-11 was OVER-DAMPED (engine implied +2%, realized +71%). The
mechanism check corrected the naive premise: at that top energy (XLE) was NOT
below its own trend — it was +15% above its 3y mean (the mean is dragged down by
the 2020 crash). But it was the LEAST-extended sector — XLK sat +54% above trend.
So the sector signal must be CROSS-SECTIONAL ("energy cheap vs software
extended"), not absolute-vs-own-history: a sector that is cheap RELATIVE TO OTHER
SECTORS (and favored by the regime base rates) tilts the temperature DOWN (LESS
damping); a sector extended relative to its peers tilts it UP (MORE damping).
Cross-sectional demeaning also keeps this layer ORTHOGONAL to the market layer
(Factor #1's SPY read) — no double-counting the market-wide level.

Three components, combined with FROZEN internal weights (renormalized when a
component drops), all PIT-valid where a vintage exists:

  ext_norm          CROSS-SECTIONAL sector extension: the sector ETF's own
                    extension (close vs its trailing ~756-trading-day mean) MINUS
                    the cross-sector MEDIAN extension, clamp(·/0.25, -1, 1).
                    POSITIVE = extended RELATIVE TO OTHER SECTORS (→ tilt up,
                    MORE damping); NEGATIVE = the cheap sector in the rotation.
                    All reads bounded at as_of. PIT-clean.
  regime_fwd_norm   the CURRENT regime's (as-of) sector 12m forward-return mean
                    from macro_regime_outcomes, normalized to [-1, +1] against
                    the cross-sector spread that read returns (rank within the
                    returned buckets). Convention: a HIGH expected forward
                    return → tilt NEGATIVE (favored/cheap sector → LESS
                    damping). The regime→return mapping is a slow 35y base rate
                    (mild leak, disclosed, exactly like the cohort base rates);
                    the regime LABEL is resolved AS-OF the anchor from
                    macro_fred_series so a historical anchor never consumes a
                    current-regime label. Regime-as-of unresolved → SKIP.
  industry_overlay  LIVE-ONLY (industry_outlook has NO historical vintage). On
                    the PIT path (as_of set) → 0.0 and industry_applied False.
                    Live: a small signed value in [-cap, +cap] from the
                    industry's cycle_position / demand-vs-supply, staleness- and
                    confidence-weighted. POSITIVE = hot industry → tilt up.

  tilt = clamp(_W_EXT·ext_norm + _W_REG·(−regime_fwd_norm) + industry_overlay,
               −1, +1), present-weight renormalized when a component is None.
  ALL components missing → {"ok": False}.

Engine contract (mirrors regime_conditioner): sector_cycle_tilt returns a dict,
never raises; every DB read is savepoint-wrapped (begin_nested) per the repo's
Postgres transaction-poison convention. FROZEN internal weights are module
constants (NOT env) so the forward-ledger A/B stays reproducible; the ONLY env
knobs are the enable flag and the outer sector-tilt weight.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ...db import get_engine  # noqa: F401 — re-exported for test monkeypatching
from . import base_rate_engine as bre
from . import common
from . import sector_taxonomy as tax

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# FROZEN factor spec — MODULE CONSTANTS, deliberately NOT env vars, so the
# forward-ledger A/B (sector conditioner on vs off) is reproducible
# byte-for-byte. Changing any of these is a NEW factor version and must be
# re-evidenced on the ledger, not retro-tuned in prod.
#
#   _W_EXT / _W_REG        internal blend of the two PIT-scoped components
#                          (extension + regime-forward). Extension-led (0.6)
#                          because it is fully PIT-clean and directly captures
#                          the XOM divergence; the regime base rate (0.4) is a
#                          slower, mildly-leaked prior.
#   _INDUSTRY_OVERLAY_CAP  max |industry_overlay| — small, ADDITIVE on top of
#                          the blended tilt (live-only), then the whole thing is
#                          clamped to [-1, 1].
#   _SECTOR_ETF_TRAIL_TRADING_DAYS / _MIN_OBS  the ~3y trailing-mean window and
#                          the minimum observations to call ext present.
#   _EXT_NORM             fraction of the ETF above/below its 3y mean at which
#                          ext_norm saturates to |1| (matches the market's 0.25).
#   _INDUSTRY_MAX_STALE_DAYS  an industry_outlook row older than this is treated
#                          as missing (overlay → 0).
# ---------------------------------------------------------------------------
_SPEC_VERSION = 1
_W_EXT = 0.6
_W_REG = 0.4
_INDUSTRY_OVERLAY_CAP = 0.25

_SECTOR_ETF_TRAIL_TRADING_DAYS = 756
_SECTOR_ETF_FETCH_CALENDAR_DAYS = 1250
_SECTOR_ETF_MIN_OBS = 252
_SECTOR_ETF_MAX_STALE_DAYS = 30

_EXT_NORM = 0.25  # fraction of the sector ETF above/below its ~3y mean

_INDUSTRY_MAX_STALE_DAYS = 120

# The macro regime series the as-of classifier reads from macro_fred_series,
# mapped to the panel keys macro_regime.classify_regime expects. Mirrors
# macro_history._PANEL_SERIES (the SAME FRED ids), but read PIT-bounded from the
# dated macro_fred_series table rather than the live FRED API. `yoy` marks a
# series whose panel value is a 12m percent change (LEI activity index).
_REGIME_PANEL_SERIES: dict[str, tuple[str, str]] = {
    "recproba": ("RECPROUSM156N", "latest"),
    "t10y2y": ("T10Y2Y", "latest"),
    "lei_yoy": ("USPHCI", "yoy"),
    "bamlh0a0hym2": ("BAMLH0A0HYM2", "latest"),
    "unrate": ("UNRATE", "latest"),
    "dgs10": ("DGS10", "latest"),
    "dgs2": ("DGS2", "latest"),
}
# a regime label is only trusted when at least one of these primary signals was
# resolvable as-of (mirrors macro_history's "need at least one" guard).
_REGIME_MIN_SIGNALS = ("recproba", "t10y2y", "lei_yoy", "bamlh0a0hym2")
_REGIME_MONTHLY_MAX_STALE_DAYS = 120   # monthly prints (CPI-cadence-ish)
_REGIME_YOY_MIN_DAYS = 350
_REGIME_YOY_MAX_DAYS = 430
_REGIME_FWD_HORIZON_MONTHS = 12        # the ~12m sector forward-return cell


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _as_utc(ts: Any) -> datetime | None:
    dt = common._to_dt(ts)
    if dt is not None and dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


# ---------------------------------------------------------------------------
# Flag reads — env at CALL time (the repo's XE gate pattern). The documented
# fields live in core/config.py. These are the ONLY env knobs; the internal
# weights are frozen module constants.
# ---------------------------------------------------------------------------

def conditioner_enabled() -> bool:
    return os.getenv("XE_SECTOR_CONDITIONER_ENABLED", "0").lower() in ("1", "true", "yes")


def w_sector() -> float:
    """Outer weight on the sector tilt when composed onto the macro damping
    temperature (combined_temp = clamp(_t_eff + w_sector·tilt, -1, 1)).
    Default 0.5. Clamped to [0, 1]; non-numeric → 0.5."""
    try:
        return _clamp(float(os.getenv("XE_SECTOR_TILT_WEIGHT", "0.5")), 0.0, 1.0)
    except (TypeError, ValueError):
        return 0.5


# ---------------------------------------------------------------------------
# Dated macro_fred_series read (bounded at as_of; savepoint-wrapped; None miss)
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
        log.debug("sector_conditioner._series_point(%s @ %s) failed: %s",
                  series_id, cutoff, e)
    return None, None


def _series_yoy_pct(conn, series_id: str, as_of_dt: datetime,
                    region: str = "us") -> float | None:
    """12m percent change of a dated series, both prints <= as_of. None when
    either print is missing, the now-print is stale, or the pair's gap is
    outside the ~12m band."""
    now_val, now_dt = _series_point(conn, series_id,
                                    common._day_end(as_of_dt), region)
    if now_val is None or now_dt is None:
        return None
    if (as_of_dt - now_dt).days > _REGIME_MONTHLY_MAX_STALE_DAYS:
        return None
    then_cutoff = common._day_end(now_dt - timedelta(days=_REGIME_YOY_MIN_DAYS))
    then_val, then_dt = _series_point(conn, series_id, then_cutoff, region)
    if then_val is None or then_dt is None or then_val == 0:
        return None
    if (now_dt - then_dt).days > _REGIME_YOY_MAX_DAYS:
        return None
    return (now_val / then_val - 1.0) * 100.0


# ---------------------------------------------------------------------------
# Regime-as-of resolution — build the classifier panel from macro_fred_series
# bounded at the anchor, then reuse the LIVE classify_regime ruleset so the
# label is identical to what Dawo shows. None when no primary signal resolves
# (→ the regime component is skipped, never a leaked current-regime label).
# ---------------------------------------------------------------------------

def _regime_as_of(conn, as_of_dt: datetime, region: str = "us") -> str | None:
    """Current regime LABEL as-of `as_of_dt`, or None. Reuses
    macro_regime.classify_regime over a PIT panel assembled from
    macro_fred_series (dated, bounded at as_of). Never raises."""
    try:
        from ..macro_regime import classify_regime
    except Exception as e:
        log.debug("sector_conditioner: classify_regime unavailable: %s", e)
        return None
    panel: dict[str, float] = {}
    cutoff = common._day_end(as_of_dt)
    for key, (sid, transform) in _REGIME_PANEL_SERIES.items():
        try:
            if transform == "yoy":
                v = _series_yoy_pct(conn, sid, as_of_dt, region)
            else:
                val, dt = _series_point(conn, sid, cutoff, region)
                v = None
                if val is not None and dt is not None and \
                        (as_of_dt - dt).days <= _REGIME_MONTHLY_MAX_STALE_DAYS:
                    v = val
        except Exception:
            v = None
        if v is not None:
            panel[key] = v
    # derive t10y2y from the legs when the spread series is absent as-of
    if "t10y2y" not in panel and "dgs10" in panel and "dgs2" in panel:
        panel["t10y2y"] = panel["dgs10"] - panel["dgs2"]
    if not any(k in panel for k in _REGIME_MIN_SIGNALS):
        return None
    try:
        res = classify_regime(panel)
        return (res or {}).get("regime")
    except Exception as e:
        log.debug("sector_conditioner: classify_regime failed: %s", e)
        return None


# ---------------------------------------------------------------------------
# Components — each returns a float in [-1,1] (or, for the overlay, [-cap,cap])
# or None (missing).
# ---------------------------------------------------------------------------

def _ext_raw_frac(conn, canonical_sector: str, as_of_dt: datetime,
                  region: str) -> float | None:
    """A sector ETF's close vs its own trailing ~756-trading-day mean, as a raw
    fraction above/below (NOT yet normalized). None on missing ETF / too-few-obs
    / stale last close. This is the ABSOLUTE per-sector extension; the
    cross-sectional demeaning happens in _ext_norm."""
    etf = tax.sector_etf(canonical_sector)
    if not etf:
        return None
    try:
        start = as_of_dt - timedelta(days=_SECTOR_ETF_FETCH_CALENDAR_DAYS)
        with conn.begin_nested():
            closes = common.daily_closes(conn, etf, region, start, as_of_dt)
    except Exception as e:
        log.debug("sector_conditioner._ext_raw_frac(%s) read failed: %s", etf, e)
        return None
    if len(closes) < _SECTOR_ETF_MIN_OBS:
        return None
    last_day, last_px = closes[-1]
    last_dt = _as_utc(last_day)
    if last_dt is None or (as_of_dt - last_dt).days > _SECTOR_ETF_MAX_STALE_DAYS:
        return None
    window = [c for _, c in closes[-_SECTOR_ETF_TRAIL_TRADING_DAYS:]]
    mean = sum(window) / len(window)
    if mean <= 0 or last_px <= 0:
        return None
    return last_px / mean - 1.0


# cross-sector extension median, cached per (as_of iso-day, region) so the
# nightly batch (all symbols share one as_of) computes the 11-ETF panel ONCE.
# Bounded — cleared when it grows past a handful of distinct anchors.
_XSEC_MEDIAN_CACHE: dict[tuple[str, str], float | None] = {}


def _cross_sector_ext_median(conn, as_of_dt: datetime, region: str) -> float | None:
    """Median raw extension across ALL sector ETFs as-of `as_of_dt` — the
    market-wide extension level the per-sector value is measured RELATIVE to.
    None when fewer than 3 sectors resolve. Cached by (as_of day, region)."""
    key = (as_of_dt.strftime("%Y-%m-%d"), region)
    if key in _XSEC_MEDIAN_CACHE:
        return _XSEC_MEDIAN_CACHE[key]
    if len(_XSEC_MEDIAN_CACHE) > 64:
        _XSEC_MEDIAN_CACHE.clear()
    fracs: list[float] = []
    for canon in tax.all_sectors():
        f = _ext_raw_frac(conn, canon, as_of_dt, region)
        if f is not None:
            fracs.append(f)
    med: float | None = None
    if len(fracs) >= 3:
        fracs.sort()
        n = len(fracs)
        med = fracs[n // 2] if n % 2 else 0.5 * (fracs[n // 2 - 1] + fracs[n // 2])
    _XSEC_MEDIAN_CACHE[key] = med
    return med


def _ext_norm(conn, canonical_sector: str, as_of_dt: datetime,
              region: str) -> float | None:
    """CROSS-SECTIONAL sector extension in [-1, 1]: the sector's own extension
    (ETF vs its 3y mean) MINUS the cross-sector median extension, normalized.
    POSITIVE = the sector is extended RELATIVE TO OTHER SECTORS (→ tilt up, MORE
    damping); NEGATIVE = the sector is the cheap one in the rotation (→ un-damp).

    Cross-sectional (not absolute-vs-own-history) for two reasons: (1) at a
    market top EVERY sector is above its own 3y mean, so absolute extension just
    re-adds the market-wide level Factor #1 already reads (SPY) — double-counting;
    (2) sector rotation is inherently RELATIVE (money leaves the extended sector
    for the cheap one). Demeaning makes this layer orthogonal to the market layer
    by construction. Missing own-ETF or no cross-sector median → None."""
    own = _ext_raw_frac(conn, canonical_sector, as_of_dt, region)
    if own is None:
        return None
    med = _cross_sector_ext_median(conn, as_of_dt, region)
    if med is None:
        return None
    return round(_clamp((own - med) / _EXT_NORM, -1.0, 1.0), 4)


def _regime_fwd_norm(conn, canonical_sector: str, as_of_dt: datetime,
                     region: str) -> float | None:
    """The current-regime (as-of) sector 12m forward-return mean, normalized to
    [-1, 1] against the cross-sector spread of the returned buckets (min-max
    rank). Returns the RAW normalized forward-return (HIGH return → HIGH value);
    the caller negates it (favored sector → NEGATIVE tilt). None when the
    regime-as-of or the outcomes read is unavailable, or the sector isn't in the
    returned buckets, or the spread is degenerate."""
    regime = _regime_as_of(conn, as_of_dt, region)
    if not regime:
        return None
    try:
        from ..macro_regime_outcomes import get_regime_outcomes
        rows = get_regime_outcomes(regime, dimension="sector", region=region)
    except Exception as e:
        log.debug("sector_conditioner: get_regime_outcomes failed: %s", e)
        return None
    if not rows:
        return None
    # collect the ~12m horizon forward-return means per canonical bucket
    by_sector: dict[str, float] = {}
    for r in rows:
        try:
            if int(r.get("horizon_months")) != _REGIME_FWD_HORIZON_MONTHS:
                continue
            fr = r.get("fwd_return_mean")
            if fr is None:
                continue
            canon = tax.normalize_sector(r.get("bucket"))
            # keep the first (rows come sorted by fwd_return_mean desc)
            by_sector.setdefault(canon, float(fr))
        except (TypeError, ValueError):
            continue
    if canonical_sector not in by_sector or len(by_sector) < 2:
        return None
    vals = list(by_sector.values())
    lo, hi = min(vals), max(vals)
    if hi <= lo:
        return None
    x = by_sector[canonical_sector]
    # min-max to [-1, 1]: highest expected return → +1, lowest → -1
    norm = 2.0 * (x - lo) / (hi - lo) - 1.0
    return round(_clamp(norm, -1.0, 1.0), 4)


def _industry_overlay(conn, industry: str, region: str) -> float:
    """LIVE-ONLY small signed nudge in [-cap, +cap] from the latest
    industry_outlook row for `industry`. POSITIVE = hot industry (early-cycle /
    demand > supply / low regulatory pressure) → tilt up (more damping).
    Stale / missing → 0.0. Never raises. (The caller already forces this to 0.0
    on the PIT path — industry_outlook has no vintage.)"""
    try:
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT as_of_date, cycle_position, demand_growth_3y, "
                "       supply_growth_3y, regulatory_pressure, confidence_score, "
                "       ingested_at "
                "FROM industry_outlook WHERE industry = :ind "
                "ORDER BY as_of_date DESC LIMIT 1"
            ), {"ind": industry}).fetchone()
    except Exception as e:
        log.debug("sector_conditioner._industry_overlay(%s) failed: %s",
                  industry, e)
        return 0.0
    if not row:
        return 0.0
    m = row._mapping
    # staleness guard on the as_of_date (the outlook's own date)
    aod = _as_utc(m.get("as_of_date"))
    now = datetime.now(timezone.utc)
    if aod is None or (now - aod).days > _INDUSTRY_MAX_STALE_DAYS:
        return 0.0

    score = 0.0
    # cycle_position: early/recovery = hot; late/contraction = cold
    cp = str(m.get("cycle_position") or "").strip().lower()
    if cp in ("early", "early_cycle", "recovery", "expansion", "acceleration"):
        score += 1.0
    elif cp in ("late", "late_cycle", "peak", "contraction", "recession",
                "deceleration", "downturn"):
        score -= 1.0

    # demand vs supply (3y): demand outpacing supply = hot
    dg = m.get("demand_growth_3y")
    sg = m.get("supply_growth_3y")
    try:
        if dg is not None and sg is not None:
            gap = float(dg) - float(sg)
            score += _clamp(gap / 0.05, -1.0, 1.0)  # 5pp gap saturates
    except (TypeError, ValueError):
        pass

    # regulatory pressure: high pressure = cold
    rp = str(m.get("regulatory_pressure") or "").strip().lower()
    if rp in ("high", "elevated", "rising"):
        score -= 0.5
    elif rp in ("low", "easing", "falling"):
        score += 0.5

    # normalize the raw score (~[-2.5, +2.5]) to [-1, 1], confidence-weight,
    # then scale to the cap.
    raw = _clamp(score / 2.5, -1.0, 1.0)
    try:
        conf = float(m.get("confidence_score"))
    except (TypeError, ValueError):
        conf = 1.0
    conf = _clamp(conf, 0.0, 1.0)
    return round(raw * conf * _INDUSTRY_OVERLAY_CAP, 4)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def sector_cycle_tilt(conn, sector: str | None, industry: str | None = None,
                      as_of: Any = None, region: str = "us") -> dict:
    """The sector-cyclical tilt in [-1, +1] as-of `as_of` (None = now).

    Returns {"ok": True, "tilt": float, "level_used": str,
             "components": {ext_norm, regime_fwd_norm, industry_overlay},
             "industry_applied": bool, "as_of": iso} — or {"ok": False, ...}
    when NO component could be computed (caller treats as neutral/off).

    Convention: POSITIVE tilt = hot/extended sector → MORE fair-value damping;
    NEGATIVE = cheap/washed-out/favored sector → LESS damping (the XOM un-damp).

    Missing components drop out with the internal (ext/regime) weights
    renormalized over the rest; the industry overlay is ADDITIVE on top. PIT:
    the industry overlay is LIVE-ONLY (0.0 + industry_applied False when as_of
    is set); the regime label is resolved as-of; every price/series read is
    bounded at as_of. Never raises."""
    try:
        as_of_dt = _as_utc(as_of) or datetime.now(timezone.utc)
        canonical = tax.normalize_sector(sector)

        ext = _ext_norm(conn, canonical, as_of_dt, region)
        reg = _regime_fwd_norm(conn, canonical, as_of_dt, region)

        # industry overlay: LIVE-ONLY. On the PIT path (as_of set) there is no
        # vintage → honest 0.0, industry_applied False.
        industry_applied = False
        overlay = 0.0
        ind = (industry or "").strip()
        if as_of is None and ind:
            overlay = _industry_overlay(conn, ind, region)
            industry_applied = True

        components = {"ext_norm": ext, "regime_fwd_norm": reg,
                      "industry_overlay": overlay}

        # renorm the two PIT-scoped components over whichever are present
        weights = {"ext_norm": _W_EXT, "regime_fwd_norm": _W_REG}
        # regime convention: favored (HIGH fwd return) → NEGATIVE tilt
        signed = {"ext_norm": ext,
                  "regime_fwd_norm": (-reg if reg is not None else None)}
        present = {k: signed[k] for k in weights if signed[k] is not None}

        if not present and overlay == 0.0:
            return {"ok": False, "reason": "no_components",
                    "components": components,
                    "industry_applied": industry_applied,
                    "as_of": as_of_dt.isoformat()}

        if present:
            w_sum = sum(weights[k] for k in present)
            blended = sum(weights[k] * present[k] for k in present) / w_sum
        else:
            blended = 0.0  # only the industry overlay is present (live)

        tilt = round(_clamp(blended + overlay, -1.0, 1.0), 4)

        # level_used: the most-specific level that actually contributed —
        # industry when the live overlay fired, else sector when a PIT-scoped
        # component was present, else market.
        levels = tax.resolve_levels(sector, ind if industry_applied else None)
        if industry_applied and overlay != 0.0:
            level_used = "industry"
        elif present:
            level_used = "sector"
        else:
            level_used = levels[-1]["level"]

        return {"ok": True,
                "tilt": tilt,
                "spec_version": _SPEC_VERSION,
                "level_used": level_used,
                "components": components,
                "industry_applied": industry_applied,
                "as_of": as_of_dt.isoformat()}
    except Exception as e:
        log.warning("sector_cycle_tilt(sector=%s) failed: %s", sector, e)
        return {"ok": False, "reason": str(e)}
