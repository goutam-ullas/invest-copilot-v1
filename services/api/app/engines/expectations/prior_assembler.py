# app/engines/expectations/prior_assembler.py
"""Prior assembler — the deterministic (zero-LLM) valuation spine (Phase 2, PR-2.1).

Assembles a per-parameter PRIOR DISTRIBUTION for one symbol — everything a
Monte-Carlo DCF needs, drawn from base rates + de-biased consensus + the kept
CAPM WACC chain, with NO LLM anywhere. The output object is consumed by
forward_model.run_dcf_distribution (correlated MC → fair-value quantiles) and
forward_model.decompose_expected_return (carry + fundamental + rerating).

Per-parameter priors:

  year-1 growth   = de-biased consensus NTM (kept clamp) blended 70/30 with
                    guidance, where the guidance weight is scaled by the
                    earnings_actuals beat/met/miss credibility band. SD from the
                    cohort 1y forward-CAGR dispersion.
  years 2-5       = cohort conditional distribution (base_rate_engine
                    get_prior('rev_cagr', h)) with a DIRECT-r fade shape — the
                    cohort r_direct at the horizon controls how much of the
                    year-1 innovation persists. NEVER a compounded 1-yr r.
  years 6-10      = deterministic glide toward terminal.
  margin path     = LTM margin under the sector margin-persistence r
                    (get_prior('margin_delta', h)) with an operating-leverage
                    beta coupling terminal margin to growth.
  terminal growth = multiple-fade cohort draw (get_prior('multiple_fade'))
                    mapped to a steady-state growth, Gordon-capped at the
                    risk-free rate. NO LLM access.
  WACC            = the kept _compute_wacc CAPM chain, exposed with its ERP /
                    beta / rf so run_dcf_distribution can perturb ±50 bps ERP /
                    ±0.15 beta stochastically.
  shares/net-debt/tax = point values under the kept share-count + equity-floor
                    guards from forward_model._extract_historical.

Sector routing: banks / REITs / insurance abstain (reuses the inversion's
_sector_not_invertible) — the FCF DCF is invalid there.

Gate 2: assemble_prior + run_dcf_distribution + decompose_expected_return give
a prior-only fair-value + return distribution for ANY symbol, structured to be
written to forecast_ledger as a scoreable baseline seat
(model_version='baseline:prior:v1'). The ledger write is flag-gated
(XE_PRIOR_SPINE_ENABLED, default off).

Engine contract: entry points return {"ok": bool, ...} / dict; per-symbol
reads return dict | None; never raises. Reads are pure + safe-on; only the
batch persistence path is flag-gated.
"""
from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ...db import get_engine  # noqa: F401 — re-exported for test monkeypatching
from . import base_rate_engine as bre
from . import common
from . import expectations_inversion as inv

log = logging.getLogger(__name__)

MODEL_VERSION = "baseline:prior:v1"

# Explicit projection window (years) — must match forward_model._XE_N_EXPLICIT.
_N_EXPLICIT = 10
# Consensus year-1 growth clamp (kept from _project_scenario / the inversion).
_NTM_GROWTH_CLAMP = (-0.10, 0.60)
# 70/30 consensus/guidance blend for year-1 growth (guidance weight is FURTHER
# scaled by the credibility band, so a low-credibility guide barely moves y1).
_CONSENSUS_WEIGHT = 0.70
_GUIDANCE_WEIGHT = 0.30
# Guidance credibility band → weight multiplier on the 30% guidance leg.
_CREDIBILITY_MULT = {"HIGH": 1.0, "MEDIUM": 0.6, "LOW": 0.25, "INSUFFICIENT": 0.0}
# Operating-leverage beta bounds (terminal-margin sensitivity to the growth
# innovation). Positive: faster growth → higher steady-state margin (scale).
_OP_LEVERAGE_BETA = (0.0, 0.6)
# Ledger horizon for the prior-only fair-value seat — 12 months, CALENDAR days
# (matches the incumbent adapter + baselines convention; see common.py).
_LEDGER_HORIZON_DAYS = 365
# Fair-value quantile count for the persisted sample (subsampled for storage).
_STORED_SAMPLE_MAX = 200


def _flag_enabled() -> bool:
    return os.getenv("XE_PRIOR_SPINE_ENABLED", "0").lower() in ("1", "true", "yes")


def _n_draws() -> int:
    try:
        return max(200, int(os.getenv("XE_PRIOR_SPINE_N_DRAWS", "2000")))
    except ValueError:
        return 2000


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _as_utc(ts: Any) -> datetime | None:
    """common._to_dt + tz normalization (a bare 'YYYY-MM-DD' parses naive)."""
    dt = common._to_dt(ts)
    if dt is not None and dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _fv_reversion_weight() -> float:
    """How far the fair-value drivers revert from the market-implied (inversion-
    anchored) center toward the base-rate cohort mean. 0 = trust the market
    entirely (fair value ≈ spot); 1 = the pure base-rate forward-DCF view (the
    mean-reversion-biased, ill-conditioned original). Modest default."""
    try:
        return _clamp(float(os.getenv("XE_FV_REVERSION_WEIGHT", "0.35")), 0.0, 1.0)
    except Exception:
        return 0.35


def _fv_sd_shrink() -> float:
    """Shrink the CROSS-SECTIONAL cohort sd toward single-firm forecast
    uncertainty: a single constant multi-year growth draw compounded over 4-5
    years otherwise over-disperses the fair-value distribution 10-100×."""
    try:
        return _clamp(float(os.getenv("XE_FV_SD_SHRINK", "0.5")), 0.05, 1.0)
    except Exception:
        return 0.5


def _fv_growth_sd_shrink() -> float:
    """An ADDITIONAL growth-specific shrink on top of _fv_sd_shrink, applied only
    to the growth drivers (year-1 + years-2-5). Growth is the one driver where the
    cross-sectional cohort sd most overstates a single firm's FORECAST
    uncertainty: growth persistence r≈0 makes the cohort maximally dispersed, yet
    for a known large-cap our forecast of its multi-year CAGR is far tighter than
    the peer spread (its own history + guidance + competitive position anchor it).
    A single constant CAGR draw applied PERFECTLY-CORRELATED across years 2-5 then
    compounds that overstated sd through the DCF — variance attribution showed
    growth is 80-95% of the fair-value width (KO 8.1×→3.9× / MSFT 6.9×→2.9× when
    zeroed). This knob tightens ONLY growth so the posterior fair-value width lands
    in a usable band (~4-8×) without narrowing the well-grounded margin/terminal
    dispersions. The downstream underconfident-cold-start calibration (1.4× widen)
    still applies. Default 0.6."""
    try:
        return _clamp(float(os.getenv("XE_FV_GROWTH_SD_SHRINK", "0.6")), 0.05, 1.0)
    except Exception:
        return 0.6


def _fv_full_inversion_anchor() -> bool:
    """SHIP-DARK gate (default OFF, call-time getenv) for EXTENDED inversion
    anchoring — root-fix for the systematic bullishness. The base construction
    (always on) anchors only years-2-5 growth + terminal margin to the
    spot-consistent inversion; year-1 growth stays generic consensus, WACC stays
    CAPM (both MORE optimistic than the inversion → fair value floats above spot
    even at reversion 0). When ON, EXTEND the anchoring (same _anch + same
    reversion weight w) to also blend the year-1 growth and the WACC toward the
    (symbol-specific, spot-consistent) inversion. OFF → byte-identical to today
    (only p_25 + p_margin anchored, no _anchored_drivers key)."""
    return os.getenv("XE_FV_FULL_INVERSION_ANCHOR", "0").lower() in ("1", "true", "yes")


def _wacc_erp_override() -> float | None:
    """The equity-risk-premium override for the CAPM WACC, read at call time.
    Returns None when XE_WACC_ERP is unset (→ the WACC chain resolves the ERP
    exactly as today: implied-ERP table / macro overlay / any PIT/regime
    override — DEFAULT BYTE-IDENTICAL). When set (e.g. a more historically
    grounded ~0.05), it is threaded through _compute_wacc's EXISTING
    assumptions["wacc_erp"] override plumbing (the same mechanism the PIT path
    uses), so the harness can test a higher ERP with no new code path.

    NOTE: the default is NOT injected as 0.04. The diagnosis observed the
    effective prod ERP resolving near 0.04 via get_erp_with_fallback; injecting
    a literal 0.04 override would SUPPRESS that live resolution and NOT be
    byte-identical. So unset → no override → today's behavior exactly."""
    raw = os.getenv("XE_WACC_ERP")
    if raw is None or raw.strip() == "":
        return None
    try:
        return _clamp(float(raw), 0.0, 0.15)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Idio-vol estimator vs the SECTOR ETF (PR-2.3) — the min-spread floor input.
# ---------------------------------------------------------------------------

def idio_vol_vs_sector(conn, symbol: str, sector: str | None, region: str = "us",
                       lookback_days: int = 365, min_obs: int = 60,
                       as_of: Any = None) -> float | None:
    """Daily idiosyncratic vol of the symbol vs its SECTOR ETF: stdev of
    (symbol daily return − sector-ETF daily return) over the trailing window.

    This is the sector-relative residual the min-spread floor uses (a symbol
    that co-moves tightly with its sector still has real idiosyncratic
    dispersion; a random-walk fair-value band must be at least this wide). Falls
    back to the market (SPY) idio vol from common when the sector ETF series is
    missing, then to None. Never raises.

    T2 (2026-07-05 PIT leakage fix): `as_of` ends the trailing window AT THE
    ANCHOR (both the sector-ETF leg and the SPY fallback), so an anchored
    backtest consumes only pre-anchor returns. None = now (live, unchanged)."""
    etf = bre._SECTOR_ETF.get(bre.norm_sector(sector)) if sector else None
    end = _as_utc(as_of) or datetime.now(timezone.utc)
    if etf:
        try:
            start = end - timedelta(days=lookback_days)
            sym_px = dict(common.daily_closes(conn, symbol, region, start, end))
            if len(sym_px) >= min_obs + 1:
                etf_px = dict(common.daily_closes(conn, etf, region, start, end))
                days = sorted(sym_px.keys())
                rets: list[float] = []
                for prev, cur in zip(days, days[1:]):
                    p0, p1 = sym_px[prev], sym_px[cur]
                    if p0 <= 0:
                        continue
                    r = p1 / p0 - 1.0
                    b0, b1 = etf_px.get(prev), etf_px.get(cur)
                    if b0 and b1 and b0 > 0:
                        r -= (b1 / b0 - 1.0)
                    rets.append(r)
                if len(rets) >= min_obs:
                    mean = sum(rets) / len(rets)
                    var = sum((x - mean) ** 2 for x in rets) / max(len(rets) - 1, 1)
                    return var ** 0.5
        except Exception as e:
            log.debug("idio_vol_vs_sector(%s) failed: %s", symbol, e)
    # fall back to the market-relative idio vol (SPY) from common
    try:
        return common.idio_vol_daily(conn, symbol, region, end,
                                     lookback_days=lookback_days, min_obs=min_obs)
    except Exception:
        return None


def min_spread_frac(idio_vol_daily_val: float | None, horizon_days: int = _LEDGER_HORIZON_DAYS,
                    floor: float = 0.15) -> float:
    """The minimum p10↔p90 half-spread (as a fraction of p50) the fair-value
    distribution must have: max(0.8 × idio-vol horizon band, `floor`).

    A degenerate prior (all draws collapse) would imply false precision; this
    floor widens it to at least the symbol's own realized idiosyncratic
    dispersion (never below 15%). Trading-day scaling of the daily idio vol
    (×252/365, per the ledger's calendar-day convention)."""
    band = None
    if idio_vol_daily_val and idio_vol_daily_val > 0:
        trading_days = max(1.0, float(horizon_days) * 252.0 / 365.0)
        # p10↔p90 half-band of a normal ≈ z_10_90 × sigma_horizon
        sigma_h = idio_vol_daily_val * (trading_days ** 0.5)
        band = 1.2815515655446004 * sigma_h
    if band is None:
        return floor
    return max(0.8 * band, floor)


# ---------------------------------------------------------------------------
# T2 (2026-07-05 PIT leakage fix) — anchored reads for the price/facts-
# computable categories: WACC beta, WACC rates (rf/ERP), the rerating
# EV/Sales history, and the forensic carry. Every helper here is PIT-path-only
# (never called on the live path), savepoint-wrapped, and returns None/[] on
# insufficient pre-anchor data so the caller can fall back to the current-data
# read while HONESTLY keeping the category leak-marked.
# ---------------------------------------------------------------------------

# Beta regression window vs SPY — mirrors symbol_beta's 2y window + [0.3, 3.0]
# clamp, computed on DAILY returns bounded at the anchor.
_PIT_BETA_LOOKBACK_DAYS = 730
_PIT_BETA_MIN_OBS = 60
_PIT_BETA_CLAMP = (0.3, 3.0)
# A rate print (implied-ERP row / DGS10 observation) older than this vs the
# anchor is treated as missing → honest fallback, category stays leaked.
_PIT_RATES_MAX_STALE_DAYS = 45
# The latest FY dividend/buyback print must end within ~1.5y of the anchor for
# the anchored carry to be meaningful.
_PIT_CARRY_MAX_STALE_DAYS = 550


def _anchored_beta(conn, symbol: str, region: str, anchor: Any,
                   benchmark: str = "SPY") -> float | None:
    """Regression beta (cov/var of daily returns vs SPY) computed ONLY from
    market_price_daily rows with ts <= anchor. The anchored replacement for the
    live symbol_beta/vol-proxy chain (whose rows are dated TODAY). None on thin
    (<_PIT_BETA_MIN_OBS) pre-anchor overlap; never raises."""
    try:
        end = _as_utc(anchor)
        if end is None:
            return None
        start = end - timedelta(days=_PIT_BETA_LOOKBACK_DAYS)
        with conn.begin_nested():
            sym_px = dict(common.daily_closes(conn, symbol, region, start, end))
            b_px = dict(common.daily_closes(conn, benchmark, region, start, end))
        days = sorted(set(sym_px) & set(b_px))
        if len(days) < _PIT_BETA_MIN_OBS + 1:
            return None
        rs: list[float] = []
        rb: list[float] = []
        for prev, cur in zip(days, days[1:]):
            p0, p1 = sym_px[prev], sym_px[cur]
            b0, b1 = b_px[prev], b_px[cur]
            if p0 > 0 and b0 > 0:
                rs.append(p1 / p0 - 1.0)
                rb.append(b1 / b0 - 1.0)
        if len(rs) < _PIT_BETA_MIN_OBS:
            return None
        mb = sum(rb) / len(rb)
        ms = sum(rs) / len(rs)
        var_b = sum((x - mb) ** 2 for x in rb)
        if var_b <= 0:
            return None
        cov = sum((x - ms) * (y - mb) for x, y in zip(rs, rb))
        return _clamp(cov / var_b, *_PIT_BETA_CLAMP)
    except Exception as e:
        log.debug("_anchored_beta(%s @ %s) failed: %s", symbol, anchor, e)
        return None


def _anchored_rates(conn, anchor: Any, region: str = "us") -> tuple[float | None, float | None]:
    """(risk_free, erp) as-of the anchor, from the two DATED rate series in the
    repo:
      1. equity_risk_premium (daily implied-ERP engine; computed_at <= anchor,
         fresh within _PIT_RATES_MAX_STALE_DAYS) → BOTH rf_10y and erp.
      2. macro_fred_series DGS10 (dated FRED observations, ~12y deep; a yield
         print is knowable same-day) → rf only, for anchors that predate the
         ERP engine's history.
    Either value unresolved/stale → None for that slot; the caller keeps the
    honest wacc_rates leak mark unless BOTH resolve. Never raises."""
    rf: float | None = None
    erp: float | None = None
    anchor_dt = _as_utc(anchor)
    if anchor_dt is None:
        return None, None
    cutoff = common._day_end(anchor)
    try:
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT erp, rf_10y, computed_at FROM equity_risk_premium "
                "WHERE region = :r AND computed_at <= :t "
                "ORDER BY computed_at DESC LIMIT 1"
            ), {"r": region, "t": cutoff}).fetchone()
        if row and row[0] is not None:
            ts = _as_utc(row[2])
            if ts is not None and (anchor_dt - ts).days <= _PIT_RATES_MAX_STALE_DAYS:
                erp = float(row[0])
                if row[1] is not None:
                    rf = float(row[1])
    except Exception as e:
        log.debug("_anchored_rates erp(%s) failed: %s", anchor, e)
    if rf is None:
        try:
            with conn.begin_nested():
                row = conn.execute(text(
                    "SELECT value, date FROM macro_fred_series "
                    "WHERE region = :r AND series_id = 'DGS10' "
                    "  AND value IS NOT NULL AND date <= :t "
                    "ORDER BY date DESC LIMIT 1"
                ), {"r": region, "t": cutoff}).fetchone()
            if row and row[0] is not None:
                ts = _as_utc(row[1])
                v = float(row[0])
                # stored in percent — same sanity band as the macro overlay
                if (ts is not None
                        and (anchor_dt - ts).days <= _PIT_RATES_MAX_STALE_DAYS
                        and 0.1 < v < 12.0):
                    rf = v / 100.0
        except Exception as e:
            log.debug("_anchored_rates dgs10(%s) failed: %s", anchor, e)
    return rf, erp


def _anchored_ev_sales_history(conn, symbol: str, region: str, anchor: Any) -> list[float]:
    """Per-fiscal-year EV/Sales multiples computed ONLY from company_facts rows
    FILED on/before the anchor, with each year-end price additionally bounded at
    the anchor — the anchored replacement for base_rate_engine.build_symbol_series
    inside _rerating_prior. Mirrors the live series' definitions (EV = year-end
    px × shares + debt − cash; 0 < EV/Sales <= _EV_SALES_MAX). [] on thin data;
    never raises."""
    try:
        from ..forward_model import _CONCEPT_MAP, _fetch_concept
        anchor_day = str(anchor)[:10]
        yr_max = int(anchor_day[:4]) + 1

        def _by_year(concept_key: str) -> dict[int, float]:
            out: dict[int, float] = {}
            for pe, v in _fetch_concept(symbol, conn, _CONCEPT_MAP[concept_key],
                                        limit=12, anchor_date=anchor_day):
                try:
                    yr = int(str(pe)[:4])
                    val = float(v)
                except (TypeError, ValueError):
                    continue
                # drop corrupt / future-dated fiscal years (same posture as
                # build_symbol_series) and keep the LATEST period per FY
                # (rows arrive period_end DESC).
                if bre._FY_YEAR_MIN <= yr <= yr_max and yr not in out:
                    out[yr] = val
            return out

        with conn.begin_nested():
            rev = _by_year("revenue")
            shares = _by_year("shares_outstanding")
            debt = _by_year("total_debt")
            cash = _by_year("cash_and_equivalents")
            evs: list[float] = []
            for yr, r in rev.items():
                if r is None or r <= 0:
                    continue
                sh = shares.get(yr)
                if not sh or sh <= 0:
                    continue
                # year-end price, bounded at the anchor for the anchor year
                # itself (its Dec-31 may postdate the anchor)
                px = common.px_on_or_before(
                    conn, symbol, region, min(f"{yr}-12-31", anchor_day))
                if not px:
                    continue
                ev = px * sh + (debt.get(yr) or 0.0) - (cash.get(yr) or 0.0)
                m = ev / r
                if 0.0 < m <= bre._EV_SALES_MAX:
                    evs.append(m)
        return evs
    except Exception as e:
        log.debug("_anchored_ev_sales_history(%s @ %s) failed: %s",
                  symbol, anchor, e)
        return []


def _carry_from_facts(conn, symbol: str, anchor: Any,
                      market_cap: float | None) -> float | None:
    """Anchored shareholder yield from company_facts FILED on/before the anchor:
    (|dividends paid| + |buybacks|) of the latest pre-anchor FY ÷ market cap at
    the anchor — the PIT replacement for the forensic_signals row (whose run_ts
    postdates historical anchors). None when the facts are missing/stale or the
    anchored market cap is absent; never raises."""
    if not market_cap or market_cap <= 0:
        return None
    try:
        from ..forensic_signals import BUYBACK_CONCEPTS, DIVIDENDS_CONCEPTS
        from ..forward_model import _fetch_concept
        anchor_dt = _as_utc(anchor)
        if anchor_dt is None:
            return None
        anchor_day = str(anchor)[:10]
        total = 0.0
        found = False
        with conn.begin_nested():
            for concepts in (DIVIDENDS_CONCEPTS, BUYBACK_CONCEPTS):
                series = _fetch_concept(symbol, conn, list(concepts), limit=2,
                                        anchor_date=anchor_day)
                if not series:
                    continue
                pe, v = series[0]
                pe_dt = _as_utc(pe)
                if pe_dt is None or (anchor_dt - pe_dt).days > _PIT_CARRY_MAX_STALE_DAYS:
                    continue
                total += abs(float(v))
                found = True
        if not found:
            return None
        return round(total / float(market_cap), 4)
    except Exception as e:
        log.debug("_carry_from_facts(%s @ %s) failed: %s", symbol, anchor, e)
        return None


# ---------------------------------------------------------------------------
# Per-parameter prior builders
# ---------------------------------------------------------------------------

def _consensus_ntm_growth(conn, symbol: str, rev0: float,
                          as_of: Any = None,
                          pit_meta: dict | None = None) -> float | None:
    """De-biased consensus NTM revenue growth (kept clamp). Reads the PIT-safe
    consensus snapshot's nearest-forward rev estimate. `as_of` (the PR-5.2 PIT
    anchor) filters the snapshot to estimates fetched ON OR BEFORE the anchor;
    None = now (live, unchanged).

    T1 (2026-07-05 leakage fix): when the PIT path is active (as_of set) and
    the anchor PREDATES the consensus_estimates snapshot era (the anchored
    snapshot read yields no usable rev estimate), fall back to the
    earnings_actuals VINTAGE reconstruction (common.consensus_vintage_ntm_growth
    — per-quarter revenue estimates frozen at their report dates). The SAME
    NTM clamp applies to the reconstructed value. `pit_meta` (PIT path only)
    collects provenance: consensus_source ("snapshot_pit"|"earnings_vintage")
    and, on the vintage path, the full consensus_vintage dict. Live path
    (as_of=None) is byte-identical to before: snapshot read only, never the
    vintage."""
    try:
        snap = common.consensus_snapshot(
            conn, symbol, "us", as_of or datetime.now(timezone.utc))
        ntm = snap.get("rev_est_mean")
        if ntm and rev0 and rev0 > 0:
            if pit_meta is not None:
                pit_meta["consensus_source"] = "snapshot_pit"
            return _clamp(float(ntm) / float(rev0) - 1.0, *_NTM_GROWTH_CLAMP)
    except Exception as e:
        log.debug("_consensus_ntm_growth(%s) failed: %s", symbol, e)
    # PIT-only vintage reconstruction — never taken on the live path.
    if as_of is not None:
        try:
            vint = common.consensus_vintage_ntm_growth(conn, symbol, as_of)
            if vint and vint.get("ntm_growth") is not None:
                if pit_meta is not None:
                    pit_meta["consensus_source"] = "earnings_vintage"
                    pit_meta["consensus_vintage"] = vint
                # kept clamp + de-biasing, applied to the reconstructed value
                return _clamp(float(vint["ntm_growth"]), *_NTM_GROWTH_CLAMP)
        except Exception as e:
            log.debug("_consensus_ntm_growth vintage(%s) failed: %s", symbol, e)
    return None


def _guidance_credibility(conn, symbol: str,
                          as_of: Any = None) -> tuple[str, float, bool]:
    """Guidance credibility band + reliability score (0..1) + whether the read
    was PIT-anchored. Reads earnings_actuals via
    quant_briefing.get_guidance_track_record. Band drives the guidance-leg
    weight in the year-1 growth blend.

    T2 (2026-07-05 PIT leakage fix): `as_of` restricts the beat/miss prints to
    reported_at <= anchor (the report date IS the knowable date). When the
    anchored read finds NO pre-anchor prints we fall back to the current-data
    read and return anchored=False so the caller keeps the honest
    guidance_track_record leak mark. Live path (as_of=None) unchanged."""
    from ..quant_briefing import get_guidance_track_record
    if as_of is not None:
        try:
            tr = get_guidance_track_record(symbol, conn, as_of=as_of)
            if int(tr.get("quarters_evaluated") or 0) > 0:
                rel = tr.get("reliability_score")
                return (tr.get("guidance_credibility_band", "INSUFFICIENT"),
                        float(rel) if rel is not None else 0.5, True)
        except Exception as e:
            log.debug("_guidance_credibility pit(%s) failed: %s", symbol, e)
        # no pre-anchor prints → current-data fallback below, leak-marked
    try:
        tr = get_guidance_track_record(symbol, conn)
        band = tr.get("guidance_credibility_band", "INSUFFICIENT")
        rel = tr.get("reliability_score")
        return band, (float(rel) if rel is not None else 0.5), False
    except Exception as e:
        log.debug("_guidance_credibility(%s) failed: %s", symbol, e)
        return "INSUFFICIENT", 0.5, False


def _year1_growth_prior(conn, symbol: str, historical: dict, cohort: dict | None,
                        rev0: float, as_of: Any = None,
                        vintage: str | None = None) -> dict:
    """Year-1 growth prior: de-biased consensus NTM blended 70/(30×credibility)
    with a guidance proxy, SD from the cohort 1y forward-CAGR dispersion.

    Guidance is proxied by the trailing revenue growth adjusted by the
    beat/miss reliability (a management with a HIGH credibility band that has
    been beating gets its trailing trajectory weighted; a LOW/INSUFFICIENT band
    contributes ~nothing and the prior leans fully on consensus).

    `as_of` (the PR-5.2 PIT anchor) filters the consensus read; None = now.
    `vintage` (T3) routes the cohort SD read to an as-of base-rate snapshot
    ('xbrl@YYYY-MM-DD'); None = live (current cohorts, unchanged)."""
    # PIT provenance is collected ONLY on the anchored path — the live path
    # passes pit_meta=None so its output dict (persisted into prior_json via
    # _detail) stays byte-identical.
    pit_meta: dict | None = {} if as_of is not None else None
    consensus_g = _consensus_ntm_growth(conn, symbol, rev0, as_of=as_of,
                                        pit_meta=pit_meta)
    trailing_g = historical.get("rev_cagr_5y")
    band, reliability, guide_anchored = _guidance_credibility(conn, symbol,
                                                              as_of=as_of)
    guide_mult = _CREDIBILITY_MULT.get(band, 0.0)

    # guidance proxy = trailing trajectory, nudged by reliability (a name that
    # consistently beats tends to keep beating the near-term guide).
    guide_g = None
    if trailing_g is not None:
        # reliability 0.5 = neutral; >0.5 tilts the guide slightly up, <0.5 down
        guide_g = float(trailing_g) * (0.85 + 0.30 * _clamp(reliability, 0.0, 1.0))

    if consensus_g is not None and guide_g is not None and guide_mult > 0:
        w_guide = _GUIDANCE_WEIGHT * guide_mult
        w_cons = 1.0 - w_guide
        mean = w_cons * consensus_g + w_guide * guide_g
        basis = "consensus_guidance_blend"
    elif consensus_g is not None:
        mean = consensus_g
        basis = "consensus_only"
    elif guide_g is not None:
        mean = guide_g
        basis = "guidance_only"
    elif trailing_g is not None:
        mean = float(trailing_g)
        basis = "trailing_only"
    else:
        mean = 0.05
        basis = "default"
    mean = _clamp(mean, *_NTM_GROWTH_CLAMP)

    # SD from the cohort 1y forward-CAGR distribution; else a conservative prior.
    g1_prior = bre.get_prior(cohort, "rev_cagr", 1, conn=conn, vintage=vintage)
    sd = None
    if g1_prior and g1_prior.get("sd") is not None:
        sd = float(g1_prior["sd"])
    if sd is None or sd <= 0:
        # trailing revenue-growth volatility, else 6%
        rsd = historical.get("rev_std_dev")
        sd = float(rsd) if (rsd and rsd > 0) else 0.06
    sd = _clamp(sd, 0.02, 0.30)
    out = {"mean": round(mean, 5), "sd": round(sd, 5), "basis": basis,
           "consensus_ntm": consensus_g, "guidance_band": band,
           "guidance_weight": round(_GUIDANCE_WEIGHT * guide_mult, 3)}
    if pit_meta:
        # PIT path only — vintage/snapshot provenance for the leakage_report.
        out["consensus_source"] = pit_meta.get("consensus_source")
        if pit_meta.get("consensus_vintage"):
            out["consensus_vintage"] = pit_meta["consensus_vintage"]
    if as_of is not None:
        # T2: whether the guidance track record was PIT-anchored (reported_at
        # <= anchor). PIT path only — the live output dict is unchanged.
        out["guidance_anchored"] = guide_anchored
    return out


def _growth_2_5_prior(conn, cohort: dict | None, y1_mean: float,
                      vintage: str | None = None) -> dict:
    """Years 2-5 growth prior: the cohort forward-CAGR conditional distribution
    at h=3 (mid-window) + the DIRECT persistence r that shapes the fade.

    The r_direct here is the cohort's DIRECT h-year growth persistence — for
    growth it is ≈ 0 (the asymmetry the whole engine rests on), so years 2-5
    regress hard to the cohort mean regardless of year-1. NEVER a compounded r.

    `vintage` (T3) routes the cohort read to an as-of snapshot; None = live."""
    prior = bre.get_prior(cohort, "rev_cagr", 3, conn=conn, vintage=vintage)
    if prior and prior.get("mean") is not None:
        mean = float(prior["mean"])
        sd = float(prior.get("sd") or 0.06)
        r = prior.get("r_direct")
        r = float(r) if r is not None else 0.0
    else:
        # cold-start: half-fade from year-1 toward a 3% steady state
        mean = 0.5 * y1_mean + 0.5 * 0.03
        sd = 0.06
        r = 0.0
    mean = _clamp(mean, -0.20, 0.45)
    sd = _clamp(sd, 0.02, 0.30)
    r = _clamp(r, -1.0, 1.0)
    # Thread the cohort SPARSITY provenance (n, low_confidence, fell_back) through
    # so the abstention gate's sparse-cohort trigger can actually fire — without
    # these the gate's n<floor / low_confidence checks were dead (the prior never
    # carried them). `n` is None when there was no cohort cell at all (cold-start
    # /seed fallback) → the gate treats that as no-cohort/sparse via cohort_level.
    return {"mean": round(mean, 5), "sd": round(sd, 5), "r_direct": round(r, 4),
            "cohort_level": (prior or {}).get("cohort_level"),
            "source": (prior or {}).get("source"),
            "n": (prior or {}).get("n"),
            "low_confidence": bool((prior or {}).get("low_confidence", False)),
            "fell_back": bool((prior or {}).get("fell_back", False))}


def _margin_prior(conn, cohort: dict | None, margin_now: float, y1_mean: float,
                  vintage: str | None = None) -> dict:
    """Terminal-margin prior from the LTM margin under the sector margin-
    persistence r (get_prior('margin_delta', 5)), with an operating-leverage
    beta coupling terminal margin to the growth innovation.

    margin persistence is HIGH (r ≈ 0.5-0.8 per the base rates), so the
    steady-state margin stays near today's level plus the cohort's expected 5y
    delta; the op-leverage beta scales how much faster-than-expected growth
    lifts the steady-state margin (scale economies).

    `vintage` (T3) routes the cohort read to an as-of snapshot; None = live."""
    md_prior = bre.get_prior(cohort, "margin_delta", 5, conn=conn, vintage=vintage)
    if md_prior and md_prior.get("mean") is not None:
        delta_mean = float(md_prior["mean"])
        delta_sd = float(md_prior.get("sd") or 0.05)
        persistence_r = md_prior.get("r_direct")
        persistence_r = float(persistence_r) if persistence_r is not None else 0.6
    else:
        delta_mean = 0.0
        delta_sd = 0.05
        persistence_r = 0.6
    mstar_mean = _clamp(margin_now + delta_mean, 0.01, 0.60)
    mstar_sd = _clamp(delta_sd, 0.02, 0.15)
    # op-leverage beta: scale by persistence (durable-margin businesses convert
    # growth to margin more reliably) and by the growth level (higher-growth
    # names have more scaling headroom). Bounded.
    op_beta = _clamp(0.25 * persistence_r + 0.5 * max(0.0, y1_mean - 0.05),
                     *_OP_LEVERAGE_BETA)
    return {"mstar_mean": round(mstar_mean, 5), "mstar_sd": round(mstar_sd, 5),
            "persistence_r": round(persistence_r, 4),
            "op_leverage_beta": round(op_beta, 4),
            "ramp_years": 5.0, "margin_start": round(margin_now, 5)}


def _terminal_prior(conn, cohort: dict | None, rf: float, y25_mean: float,
                    vintage: str | None = None) -> dict:
    """Terminal growth prior from the multiple-fade cohort draw, Gordon-capped
    at the risk-free rate. Zero LLM.

    A fading multiple (get_prior('multiple_fade') mean < 0) signals the market
    expects the business to mature — we map the cohort's terminal state to a
    steady-state growth anchored below GDP, tiered by the years-2-5 growth level
    and nudged by the multiple-fade sign, then HARD-CAPPED at rf so the
    perpetuity can never grow faster than the economy forever."""
    # base terminal growth tiered by the medium-term growth level
    if y25_mean > 0.15:
        base_tg = 0.035
    elif y25_mean > 0.08:
        base_tg = 0.028
    elif y25_mean > 0.0:
        base_tg = 0.022
    else:
        base_tg = 0.012
    mf_prior = bre.get_prior(cohort, "multiple_fade", 5, conn=conn, vintage=vintage)
    mf_mean = None
    tg = base_tg
    if mf_prior and mf_prior.get("mean") is not None:
        mf_mean = float(mf_prior["mean"])
        # a strongly negative multiple fade (de-rating cohort) pulls terminal
        # growth down modestly; a positive one lifts it — bounded ±50 bps.
        adj = _clamp(mf_mean * 0.05, -0.005, 0.005)
        tg = base_tg + adj
    cap = float(rf)
    # cap (=rf) is the HARD Gordon ceiling; drop the -0.02 floor below it in a
    # negative-rf regime so the floor can never win over the cap (else g_mean
    # could print above the published cap).
    floor = min(-0.02, cap)
    tg = _clamp(min(tg, cap), floor, cap)
    # dispersion on terminal growth is small (it is a long-run anchor)
    tg_sd = 0.004
    return {"g_mean": round(tg, 5), "g_sd": tg_sd, "cap": round(cap, 5),
            "multiple_fade_mean": mf_mean}


def _rerating_prior(conn, symbol: str, region: str, historical: dict,
                    spot: float, shares: float, as_of: Any = None) -> dict:
    """The symbol's OWN through-cycle EV/Sales multiple vs its current multiple
    — the input to the front-loaded rerating leg of decompose_expected_return.

    Uses base_rate_engine.build_symbol_series (which computes per-year ev_sales
    from year-end price × shares) to get the symbol's own multiple HISTORY, then
    the median as the through-cycle anchor. Mean-reversion to SELF (a within-name
    signal), never to a peer median.

    T2 (2026-07-05 PIT leakage fix): on the anchored path (`as_of` set) the
    multiple history is recomputed from company_facts FILED <= anchor + prices
    <= anchor (_anchored_ev_sales_history) and pit_anchored=True is set. When
    the anchored series is EMPTY we fall back to the current-data series and
    set pit_anchored=False so the caller keeps the honest leak mark. Live path
    (as_of=None) unchanged (no pit_anchored key)."""
    out: dict[str, Any] = {"current_multiple": None,
                           "own_through_cycle_multiple": None, "n_years": 0}
    rev0 = historical.get("latest_revenue")
    net_debt = (historical.get("total_debt") or 0) - (historical.get("cash_and_equivalents") or 0)
    if rev0 and rev0 > 0 and spot and shares and shares > 0:
        ev_now = spot * shares + net_debt
        out["current_multiple"] = round(ev_now / rev0, 4) if ev_now > 0 else None
    evs: list[float] = []
    if as_of is not None:
        evs = _anchored_ev_sales_history(conn, symbol, region, as_of)
        out["pit_anchored"] = bool(evs)
    if not evs:
        try:
            series = bre.build_symbol_series(conn, symbol, region)
        except Exception:
            series = None
        if series:
            evs = [rec.get("ev_sales") for rec in series.values()
                   if rec.get("ev_sales") is not None and rec["ev_sales"] > 0]
    if evs:
        evs_sorted = sorted(evs)
        m = len(evs_sorted) // 2
        median = evs_sorted[m] if len(evs_sorted) % 2 else (evs_sorted[m - 1] + evs_sorted[m]) / 2.0
        out["own_through_cycle_multiple"] = round(median, 4)
        out["n_years"] = len(evs_sorted)
    return out


def _carry(conn, symbol: str, as_of: Any = None,
           market_cap: float | None = None) -> dict:
    """Shareholder yield (dividends + net buybacks) for the carry leg. Reads
    forensic_signals.shareholder_yield directly (savepoint-wrapped so a missing
    table / bad row can't poison a shared transaction on Postgres).

    T2 (2026-07-05 PIT leakage fix): on the anchored path (`as_of` set) the
    yield is recomputed from company_facts filed <= anchor ÷ the anchored
    market cap (_carry_from_facts) — forensic_signals rows all postdate
    historical anchors. Insufficient pre-anchor facts → fall back to the live
    read with pit_anchored=False so the caller keeps the honest forensic_carry
    leak mark. Live path (as_of=None) unchanged (no pit_anchored key)."""
    out: dict[str, Any] = {"shareholder_yield": None}
    if as_of is not None:
        y = _carry_from_facts(conn, symbol, as_of, market_cap)
        if y is not None:
            out["shareholder_yield"] = y
            out["pit_anchored"] = True
            out["basis"] = "company_facts_pit"
            return out
        out["pit_anchored"] = False
    try:
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT shareholder_yield, buyback_yield FROM forensic_signals "
                "WHERE symbol = :s ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol.upper()}).fetchone()
        if row:
            if row[0] is not None:
                out["shareholder_yield"] = float(row[0])
            elif row[1] is not None:
                out["shareholder_yield"] = float(row[1])
    except Exception as e:
        log.debug("_carry(%s) failed: %s", symbol, e)
    return out


# ---------------------------------------------------------------------------
# Main assembly
# ---------------------------------------------------------------------------

def assemble_prior(symbol: str, region: str = "us", conn=None,
                   anchor_date: str | None = None,
                   anchor_pit: bool = False,
                   apply_fix: bool = False,
                   spot_override: float | None = None) -> dict:
    """Assemble the full per-parameter prior object for `symbol`. Zero LLM.

    Returns a dict ready for forward_model.run_dcf_distribution /
    decompose_expected_return. Banks / REITs / insurance and sparse-data names
    return {"ok": True, "invertible": False, "reason": ...}. Never raises.

    `anchor_pit=True` (PR-5.2) opts into the point-in-time path — the anchor is
    threaded through the PIT-safe reads + a leakage_report is attached. The live
    path (anchor_date=None) is unchanged.

    `apply_fix` (default False) opts this call into the implied-growth-inflation
    channels of the inversion. It is threaded rather than global because this
    function serves two kinds of caller: the product pipeline, which should see
    corrected expectations, and the eval/journal harnesses, whose recorded
    baselines must stay byte-identical. Default False keeps every existing caller
    unchanged without having to opt out."""
    own_conn = False
    if conn is None:
        try:
            conn = get_engine().connect()
            own_conn = True
        except Exception as e:
            return {"ok": False, "error": f"no_engine: {e}", "symbol": symbol}
    try:
        return _assemble(
            symbol.upper(), region, conn, anchor_date,
            anchor_pit=anchor_pit, apply_fix=apply_fix,
            spot_override=spot_override,
        )
    except Exception as e:
        log.exception("assemble_prior(%s) failed: %s", symbol, e)
        return {"ok": False, "error": str(e), "symbol": symbol.upper()}
    finally:
        if own_conn:
            try:
                conn.close()
            except Exception:
                pass


def _assemble(sym: str, region: str, conn, anchor_date: str | None,
              anchor_pit: bool = False, apply_fix: bool = False,
              spot_override: float | None = None) -> dict:
    from ..forward_model import (
        _extract_historical, _compute_wacc, WACC_TERMINAL_GROWTH_BASE,
        _DEFAULT_TAX_RATE, DCF_MIDYEAR_DISCOUNTING_ENABLED, WACC_RISK_FREE,
    )

    now = datetime.now(timezone.utc)
    # PIT anchoring (PR-5.2): the LIVE path passes anchor_date=None and is
    # byte-identical. A PIT call MUST opt in with anchor_pit=True; without it we
    # still FAIL CLOSED (a stray anchor_date can never silently produce a leaky
    # ledger seat). The anchor_pit path threads the anchor through the reads that
    # CAN be point-in-time filtered (historical facts, spot, consensus, the
    # inversion; when an as-of vintage snapshot exists (T3) the base-rate
    # cohorts; and (T2) the guidance track record, WACC beta, WACC rates, the
    # rerating multiple history, the forensic carry and idio-vol) and records an
    # EXPLICIT leakage_report — every anchor-attempted read that had to fall
    # back to current data stays leak-marked, so the harness never claims a
    # clean PIT when a read leaked; it records exactly how contaminated the
    # replay is.
    if anchor_date is not None and not anchor_pit:
        return {"ok": True, "symbol": sym, "region": region, "invertible": False,
                "reason": "anchor_pit_not_wired", "run_ts": now.isoformat()}
    as_of = anchor_date if anchor_pit else None
    leak_anchored: list[str] = []
    leak_leaked: list[str] = []
    cohort_vintage: str | None = None
    if anchor_pit:
        leak_anchored += ["historical_facts", "spot", "consensus", "inversion"]
        # T3 (2026-07-05): base_rate_cohorts is anchorable when an AS-OF vintage
        # snapshot exists (base_rate_engine.build_cohorts_asof persists a cohort
        # build restricted to facts filed <= anchor under source =
        # 'xbrl@YYYY-MM-DD'). resolve_vintage_tag picks the NEAREST tag <= this
        # anchor; every cohort read below then consumes ONLY that snapshot (or
        # the static Mauboussin seed — a published pre-anchor book), so the
        # regime-honesty leak (today's cohorts embedding 2023-2026 outcomes) is
        # closed. No vintage snapshot <= anchor → the reads fall back to the
        # CURRENT cohorts and base_rate_cohorts stays leak-marked, honestly.
        cohort_vintage = bre.resolve_vintage_tag(conn, anchor_date)
        if cohort_vintage:
            leak_anchored.append("base_rate_cohorts")
            # HONEST residual: the inversion's INTERNAL regularizer priors
            # (_driver_priors / score_driver inside expectations_inversion)
            # still read the CURRENT cohorts — not vintage-routed (outside
            # T3's file scope) — and they shape the implied drivers this
            # prior is re-centered on. Recorded leaked rather than silently
            # absorbed into the vintage win.
            leak_leaked.append("inversion_base_rate_regularizer")
        else:
            leak_leaked.append("base_rate_cohorts")
        # T2 (2026-07-05): guidance_track_record / wacc_beta / wacc_rates /
        # rerating_multiple_history / forensic_carry are now anchor-ATTEMPTED —
        # each is classified AFTER its read below (anchored on success, leaked
        # on the honest insufficient-pre-anchor-data fallback). The old single
        # "wacc_beta_rates" category is split: beta is recomputed from
        # pre-anchor returns (almost always anchorable), while rf/ERP need a
        # dated rates row <= anchor (equity_risk_premium / macro_fred_series
        # DGS10) and stay leak-marked when none exists. idio_vol starts leaked
        # here and is flipped in build_distribution (where the read happens) so
        # an early-return path never under-reports.
        # interval_calibration_map / cell_skill_weights are added by
        # run_engine_pit only when the maps have MATURED (cold-start maps carry
        # no post-anchor information, so labeling them leaked would be false too).
        leak_leaked += ["idio_vol"]
    historical = _extract_historical(sym, conn, anchor_date=anchor_date)
    if historical is None:
        return {"ok": True, "symbol": sym, "region": region, "invertible": False,
                "reason": "insufficient_history", "run_ts": now.isoformat()}
    historical["_symbol"] = sym
    sector = historical.get("sector")

    # sector routing — banks / REITs / insurance are not FCF-invertible
    skip, methods = inv._sector_not_invertible(sector)
    if skip:
        return {"ok": True, "symbol": sym, "region": region, "invertible": False,
                "reason": "sector_not_fcf_invertible", "sector": sector,
                "sector_methods": methods, "run_ts": now.isoformat()}

    spot = inv._clean_live_spot_override(spot_override, pit=anchor_pit)
    spot_override_used = spot is not None
    if spot is None:
        spot = inv._fetch_spot(conn, sym, region, anchor_date=as_of)
    shares = historical.get("shares_outstanding")
    rev0 = historical.get("latest_revenue")
    if not spot or not shares or shares <= 0 or not rev0 or rev0 <= 0:
        return {"ok": True, "symbol": sym, "region": region, "invertible": False,
                "reason": "insufficient_data", "sector": sector, "spot": spot,
                "run_ts": now.isoformat()}

    margin_now = historical.get("ebitda_margin_avg")
    if margin_now is None:
        margin_now = historical.get("ebitda_margin_latest") or 0.15
    # pre-profit / negative-margin names are not FCF-invertible (same posture as
    # the inversion) — a DCF distribution off negative unit economics is garbage.
    if margin_now <= 0:
        return {"ok": True, "symbol": sym, "region": region, "invertible": False,
                "reason": "non_fcf_invertible_fundamentals", "sector": sector,
                "spot": spot, "run_ts": now.isoformat()}

    # --- SPEC v3 hoist (2026-07-05): the expectations inversion is computed
    # ONCE, up front, because TWO consumers need it — the regime hook below
    # (name-level damping scale off the market-implied expectations
    # percentile) and the inversion-anchoring block further down (which now
    # REUSES this result instead of re-calling). Same call, same args, same
    # try/except containment as the original anchoring-block call site. Pure
    # move: the inversion reads only sym/region/conn/as_of (it derives its own
    # WACC, never the spine's), and nothing between here and the anchoring
    # block mutates state it consumes.
    imp_res: dict[str, Any] = {}
    try:
        if spot_override is not None and not anchor_pit:
            imp_res = inv.invert_expectations(
                sym, region, conn, anchor_date=as_of,
                apply_fix=apply_fix, spot_override=spot_override,
            )
        else:
            imp_res = inv.invert_expectations(
                sym, region, conn, anchor_date=as_of, apply_fix=apply_fix,
            )
    except TypeError as e:
        # A TypeError here is SIGNATURE DRIFT, not a data problem: invert_expectations never raises,
        # so the only way to land in this branch with a TypeError is a caller/callee mismatch. It
        # used to be logged at DEBUG alongside genuine failures, where it was invisible -- the
        # inversion would silently return {} and the prior would lose its anchoring in PRODUCTION
        # with no signal. (Found 2026-08-02: two test mocks predating the `apply_fix` parameter
        # failed this way, surfacing as a baffling `assert None == 0.95` three call frames away.)
        log.warning("inversion anchoring SIGNATURE MISMATCH for %s: %s -- anchoring is silently "
                    "disabled until this is fixed", sym, e)
    except Exception as e:  # invert_expectations never raises; belt-and-braces
        log.debug("inversion anchoring failed for %s: %s", sym, e)

    # WACC — kept CAPM chain, exposed with rf/erp/beta for MC perturbation.
    # T2 (2026-07-05): on the PIT path, beta is recomputed from pre-anchor
    # returns and rf/ERP are read as-of the anchor from the dated rate series;
    # any that resolve are passed through _compute_wacc's EXISTING assumptions
    # override mechanism (wacc_beta / wacc_risk_free, + the additive wacc_erp).
    # Live path passes assumptions=None — the exact call as before.
    market_cap = spot * shares
    pit_wacc_overrides: dict[str, Any] | None = None
    pit_beta_anchored = False
    pit_rates_anchored = False
    if anchor_pit and as_of is not None:
        _beta_pit = _anchored_beta(conn, sym, region, as_of)
        _rf_pit, _erp_pit = _anchored_rates(conn, as_of)
        ov: dict[str, Any] = {}
        if _beta_pit is not None:
            ov["wacc_beta"] = _beta_pit
            pit_beta_anchored = True
        if _rf_pit is not None:
            # also suppresses the macro overlay's CURRENT macro_panel read
            # (it only fires when wacc_risk_free is unset)
            ov["wacc_risk_free"] = _rf_pit
        if _erp_pit is not None:
            ov["wacc_erp"] = _erp_pit
        # rates count as anchored only when BOTH rf and ERP resolved as-of the
        # anchor; a partial resolve still improves the replay but the category
        # honestly stays leaked.
        pit_rates_anchored = _rf_pit is not None and _erp_pit is not None
        pit_wacc_overrides = ov or None

    # NEW knob XE_WACC_ERP (default UNSET → byte-identical): a tunable CAPM
    # equity-risk-premium threaded through _compute_wacc's EXISTING
    # assumptions["wacc_erp"] override (the same plumbing the PIT path uses).
    # Only applied when the PIT path did NOT already set an anchored wacc_erp —
    # the point-in-time as-of ERP read stays authoritative on the backtest path.
    _erp_knob = _wacc_erp_override()
    if _erp_knob is not None and not (pit_wacc_overrides
                                      and pit_wacc_overrides.get("wacc_erp") is not None):
        _ov_erp = dict(pit_wacc_overrides or {})
        _ov_erp["wacc_erp"] = _erp_knob
        pit_wacc_overrides = _ov_erp

    wacc_info = _compute_wacc(sym, conn, market_cap,
                              assumptions=pit_wacc_overrides,
                              historical=historical)
    wacc = wacc_info["wacc"]
    rf = wacc_info.get("risk_free") or WACC_RISK_FREE

    # --- Factor-conditioner #1 (2026-07-05): macro-regime countercyclical ERP.
    # SHIP-DARK (XE_REGIME_CONDITIONER_ENABLED, default 0 → this whole block is
    # a no-op, live and PIT). When ON: the deterministic PIT-valid regime
    # temperature (regime_conditioner) is computed as-of the anchor on the PIT
    # path / as-of now on the live path, and mapped to an ADDITIVE ERP
    # adjustment erp_adj = XE_REGIME_ERP_BPS_MAX × temperature / 10000. A hot
    # regime (temperature > 0) RAISES the risk premium (damps fair value); a
    # washed-out one lowers it slightly. Mechanism: _compute_wacc's
    # assumptions["wacc_erp"] is an OVERRIDE (not additive), so we let the
    # FIRST _compute_wacc call above resolve the base ERP through the full
    # chain (implied-ERP table / macro overlay / any PIT-anchored wacc_erp
    # override) and re-call it with wacc_erp = resolved_base + erp_adj, merged
    # ON TOP of the PIT overrides so anchored beta/rf are preserved. A failed /
    # data-missing temperature ({"ok": False}) leaves the unconditioned
    # wacc_info standing (neutral no-op, no regime provenance).
    regime_info: dict[str, Any] | None = None
    try:
        from . import regime_conditioner as rc
        if rc.conditioner_enabled():
            rt = rc.regime_temperature(conn, as_of=as_of, region=region)
            if rt.get("ok") and wacc_info.get("erp") is not None:
                # SPEC v2: the hook consumes damping_temperature (the
                # extension-gated value) — positive damping only when the
                # market is extended; raw temperature stays diagnostic.
                _t_eff = float(rt.get("damping_temperature",
                                      rt["temperature"]))
                # SPEC v3: NAME-LEVEL scaling of the froth-side damping — each
                # name's damping is scaled by its OWN market-implied
                # expectations percentile (growth_durability_pct from the
                # HOISTED inversion above). In froth the priced-for-perfection
                # names crack; the priced-for-decline names don't — uniform v2
                # damping degraded cross-sectional hit rates at tops by
                # pushing down the names that rallied. The scale applies ONLY
                # when damping_temperature > 0 (crack-risk logic is froth-side
                # only); NEGATIVE (credit) temperatures keep the exact v2
                # uniform mapping. Non-invertible / missing gd_pct → scale 1.0
                # (uniform v2 fallback).
                gd_pct = None
                if imp_res.get("invertible"):
                    gd_pct = (imp_res.get("implied") or {}).get(
                        "growth_durability_pct",
                        imp_res.get("growth_durability_pct"))
                # --- Factor-conditioner #2 (2026-07-05): the SECTOR-CYCLE
                # CONDITIONER — a 3-layer regime stack (market [Factor #1] →
                # sector [this] → name [the v3 scale below]). Gated by a SECOND
                # flag so it composes cleanly on TOP of Factor #1: when
                # XE_SECTOR_CONDITIONER_ENABLED is OFF, combined_temp == _t_eff
                # and every downstream number is byte-identical to v3
                # (sector_info stays None). Motivation: v3 damps a cyclical top
                # the same as a defensive name; XOM @2021-11 was over-damped
                # (implied +2%, realized +71%) because the engine had NO
                # sector-cycle read — a cheap/washed-out sector must UN-DAMP
                # (tilt < 0 → combined_temp < _t_eff → less ERP damping); a
                # hot/extended sector must DAMP MORE (tilt > 0 → combined_temp
                # up). The sector tilt is added to the macro damping temperature
                # (weighted by XE_SECTOR_TILT_WEIGHT), clamped to [-1, 1], and
                # consumed BELOW exactly where _t_eff was.
                from . import sector_conditioner as sc
                combined_temp = _t_eff
                sector_info = None
                if sc.conditioner_enabled():
                    try:
                        st = sc.sector_cycle_tilt(
                            conn, historical.get("sector"), None,
                            as_of=as_of, region=region)
                        if st.get("ok"):
                            combined_temp = _clamp(
                                _t_eff + sc.w_sector() * float(st["tilt"]),
                                -1.0, 1.0)
                            sector_info = {
                                "tilt": st["tilt"],
                                "level_used": st.get("level_used"),
                                "components": st.get("components"),
                                "industry_applied": st.get("industry_applied")}
                    except Exception as e:
                        log.debug("sector conditioner failed for %s: %s", sym, e)
                        sector_info = None  # neutral — combined_temp stays _t_eff
                _scale = (rc.name_damping_scale(gd_pct)
                          if combined_temp > 0 else 1.0)
                erp_adj_bps = round(rc.erp_bps_max() * combined_temp * _scale, 2)
                regime_info = {"temperature": rt["temperature"],
                               "damping_temperature": _t_eff,
                               "spec_version": rt.get("spec_version"),
                               "components": rt["components"],
                               "gd_pct": gd_pct,
                               "name_scale": _scale,
                               "erp_adj_bps": erp_adj_bps}
                # Factor #2 provenance ONLY when the sector conditioner fired —
                # keeps the sector-off regime dict byte-identical to v3 (no
                # null/duplicate keys for a regression diff to trip on).
                if sector_info is not None:
                    regime_info["combined_temp"] = combined_temp
                    regime_info["sector"] = sector_info
                if erp_adj_bps != 0.0:
                    ov_regime = dict(pit_wacc_overrides or {})
                    ov_regime["wacc_erp"] = (float(wacc_info["erp"])
                                             + erp_adj_bps / 10000.0)
                    wacc_info = _compute_wacc(sym, conn, market_cap,
                                              assumptions=ov_regime,
                                              historical=historical)
                    wacc = wacc_info["wacc"]
                    rf = wacc_info.get("risk_free") or WACC_RISK_FREE
    except Exception as e:
        log.debug("regime conditioner failed for %s: %s", sym, e)
        regime_info = None  # neutral no-op — the unconditioned WACC stands

    g_term_base = min(WACC_TERMINAL_GROWTH_BASE, wacc - 0.01)

    # cohort + breakpoints — under a PIT vintage (T3) the breakpoints come from
    # the SAME as-of snapshot (its own __meta__ row) so bucket assignment can't
    # leak post-anchor cross-sectional cuts; live (cohort_vintage=None) reads
    # the current 'xbrl' meta row exactly as before.
    breakpoints = bre.load_breakpoints(conn, vintage=cohort_vintage)
    cohort = bre.assign_cohort(historical, breakpoints)
    cohort_key = None
    if cohort:
        cohort_key = bre.build_cohort_key(
            cohort.get("sector"), cohort.get("size_decile"),
            cohort.get("growth_quintile"))

    # FCF-drag inputs — reuse the inversion's base-rate-plausible clamps so the
    # spine and the inversion consume identical drag assumptions (and neither
    # touches the shared forward_model extractor that feeds the live LA DCF).
    capex_in = historical.get("capex_pct_rev_avg")
    capex_in = 0.04 if capex_in is None else _clamp(capex_in, 0.0, 0.18)
    nwc_in = historical.get("nwc_delta_approx")
    nwc_in = 0.02 if nwc_in is None else _clamp(nwc_in, -0.04, 0.05)
    tax_in = historical.get("effective_tax_rate") or _DEFAULT_TAX_RATE
    net_debt = (historical.get("total_debt") or 0) - (historical.get("cash_and_equivalents") or 0)

    # --- per-parameter priors (base-rate / consensus centers) ---
    p_y1 = _year1_growth_prior(conn, sym, historical, cohort, rev0, as_of=as_of,
                               vintage=cohort_vintage)
    p_25 = _growth_2_5_prior(conn, cohort, p_y1["mean"], vintage=cohort_vintage)
    p_margin = _margin_prior(conn, cohort, margin_now, p_y1["mean"],
                             vintage=cohort_vintage)
    p_terminal = _terminal_prior(conn, cohort, rf, p_25["mean"],
                                 vintage=cohort_vintage)

    # --- inversion anchoring (the well-conditioned, unbiased construction) ---
    # Re-center the driver priors on the Phase-1 expectations inversion — the
    # driver vector that REPRODUCES spot — reverting toward the base-rate cohort
    # mean only by w_rev. This centers the fair-value distribution near spot
    # instead of the mean-reversion-biased forward-DCF-from-base-rates (which
    # valued mega-cap quality 40-70% below spot and blew the width to 10-100×).
    # The fair-value-vs-spot gap becomes a DAMPED base-rate reversion of the
    # market-implied drivers — the honest variant signal. Dispersions shrink
    # from the cross-sectional cohort sd toward single-firm forecast uncertainty.
    anchored = False
    anchored_drivers: list[str] | None = None
    try:
        # imp_res is the HOISTED inversion result (SPEC v3 — computed once,
        # before the WACC block, same call/args). Anchoring logic unchanged.
        if imp_res.get("invertible"):
            impd = imp_res.get("implied") or {}
            w = _fv_reversion_weight()
            sh = _fv_sd_shrink()

            def _anch(iv, bv):
                if iv is None:
                    return bv
                if bv is None:
                    return iv
                return (1.0 - w) * float(iv) + w * float(bv)

            # Year-1 growth stays pure CONSENSUS (analysts' explicit near-term
            # estimate is the best year-1 signal; the inverted g0 is a model
            # artifact) — only the medium/long-term drivers (years 2-5, terminal
            # margin) are inversion-anchored. Those drive the width + bias via
            # compounding; year-1 is a single, low-leverage year.
            p_25["mean"] = _anch(impd.get("implied_5y_cagr"), p_25["mean"])
            p_margin["mstar_mean"] = _anch(impd.get("terminal_margin"), p_margin["mstar_mean"])

            # --- ROOT-FIX (2026-07-06): EXTENDED inversion anchoring, SHIP-DARK
            # under XE_FV_FULL_INVERSION_ANCHOR. The base construction above
            # leaves year-1 growth on generic consensus and WACC on generic CAPM
            # (both MORE optimistic than the spot-consistent inversion), so the
            # fair value floats above spot even at reversion 0. When the flag is
            # ON we blend those TWO remaining drivers toward the inversion with
            # the SAME reversion weight w — pulling the whole driver vector back
            # onto the spot-reproducing construction. Each field is guarded: a
            # None inversion key leaves the current value (never anchors to
            # None). OFF → nothing here runs → byte-identical.
            if _fv_full_inversion_anchor():
                _anchored: list[str] = []
                # year-1 growth ← implied g0 (the inversion's near-term driver)
                _iv_y1 = impd.get("g0")
                if _iv_y1 is not None:
                    p_y1["mean"] = _anch(_iv_y1, p_y1["mean"])
                    _anchored.append("growth_y1")
                # terminal growth: the inversion exposes NO scalar terminal-growth
                # key (its perpetuity is implied via fade_lambda/fade_horizon/g0,
                # not a standalone driver), so there is nothing PIT-safe to anchor
                # to — left on the existing base-rate/Gordon-capped prior. (Guard
                # kept for forward-compat if a key is ever added.)
                _iv_tg = impd.get("terminal_growth")  # currently absent → skip
                if _iv_tg is not None:
                    _tg_anchored = _anch(_iv_tg, p_terminal["g_mean"])
                    # respect the existing Gordon cap (never > rf, never > wacc-1%)
                    p_terminal["g_mean"] = round(
                        _clamp(min(_tg_anchored, p_terminal["cap"]),
                               min(-0.02, p_terminal["cap"]), p_terminal["cap"]), 5)
                    _anchored.append("terminal_growth")
                # WACC ← dual implied_wacc (the spot-consistent discount rate).
                # implied_wacc lives under imp_res["dual"], NOT impd. Absent →
                # skip. When anchored, re-derive the terminal-growth base cap
                # consistently (g_term_base = min(base, wacc-1%)); rf is the CAPM
                # risk-free and is NOT re-derived (the inversion exposes only the
                # composite WACC, not its rf/beta decomposition).
                _iv_wacc = (imp_res.get("dual") or {}).get("implied_wacc")
                if _iv_wacc is not None:
                    wacc = _anch(_iv_wacc, wacc)
                    g_term_base = min(WACC_TERMINAL_GROWTH_BASE, wacc - 0.01)
                    _anchored.append("wacc")
                # base drivers are always anchored when we reach here
                anchored_drivers = ["growth_2_5", "terminal_margin"] + _anchored

            # base shrink (all drivers) toward single-firm forecast uncertainty,
            # plus an ADDITIONAL growth-specific shrink (growth's cohort sd most
            # overstates single-firm uncertainty + it compounds hardest — see
            # _fv_growth_sd_shrink).
            gsh = _fv_growth_sd_shrink()
            p_y1["sd"] = float(p_y1["sd"]) * sh * gsh
            p_25["sd"] = float(p_25["sd"]) * sh * gsh
            p_margin["mstar_sd"] = float(p_margin["mstar_sd"]) * sh
            anchored = True
    except Exception as e:
        log.debug("inversion anchoring failed for %s: %s", sym, e)

    # Bounded EV/EBITDA exit multiple for the terminal blend (caps the Gordon
    # (wacc-g) blow-up), computed from the ANCHORED growth level.
    from ..forward_model import _sector_exit_multiple
    _is_hg = (p_25["mean"] or 0.0) > 0.10 or (p_y1["mean"] or 0.0) > 0.15
    _roic = (historical.get("roic") or historical.get("roic_avg")
             or historical.get("roic_latest"))
    p_terminal["exit_multiple"] = _sector_exit_multiple(sector, _roic, _is_hg)
    p_terminal["exit_multiple_sd"] = 0.18
    p_terminal["is_high_growth"] = _is_hg
    p_rerating = _rerating_prior(conn, sym, region, historical, spot, shares,
                                 as_of=as_of)
    p_carry = _carry(conn, sym, as_of=as_of, market_cap=market_cap)

    if anchor_pit:
        # T2: classify the anchor-attempted categories by their actual read
        # outcome (anchored on success; leaked on the honest current-data
        # fallback). Order is stable for deterministic leakage_report bytes.
        def _mark(name: str, ok: bool) -> None:
            (leak_anchored if ok else leak_leaked).append(name)

        _mark("guidance_track_record", bool(p_y1.get("guidance_anchored")))
        _mark("wacc_beta", pit_beta_anchored)
        _mark("wacc_rates", pit_rates_anchored)
        _mark("rerating_multiple_history", bool(p_rerating.get("pit_anchored")))
        _mark("forensic_carry", bool(p_carry.get("pit_anchored")))

    prior = {
        "ok": True,
        "symbol": sym,
        "region": region,
        "invertible": True,
        "run_ts": now.isoformat(),
        "sector": sector,
        "cohort_key": cohort_key,
        "fv_anchored": anchored,
        "spot": spot,
        "spot_source": "caller_bound_override" if spot_override_used else "stored_market_data",
        "wacc": wacc,
        "ctx": {
            "rev0": rev0,
            "margin_start": margin_now,
            "capex": capex_in,
            "nwc": nwc_in,
            "tax": tax_in,
            "net_debt": net_debt,
            "shares": shares,
            "wacc": wacc,
            "g_term": g_term_base,
            "midyear": DCF_MIDYEAR_DISCOUNTING_ENABLED,
            "spot": spot,
        },
        "params": {
            "growth_y1": {"mean": p_y1["mean"], "sd": p_y1["sd"]},
            "growth_2_5": {"mean": p_25["mean"], "sd": p_25["sd"],
                           "r_direct": p_25["r_direct"]},
            "margin": {
                "mstar_mean": p_margin["mstar_mean"],
                "mstar_sd": p_margin["mstar_sd"],
                "op_leverage_beta": p_margin["op_leverage_beta"],
                "ramp_years": p_margin["ramp_years"],
            },
            "terminal": {"g_mean": p_terminal["g_mean"], "g_sd": p_terminal["g_sd"],
                         "cap": p_terminal["cap"],
                         "exit_multiple": p_terminal["exit_multiple"],
                         "exit_multiple_sd": p_terminal["exit_multiple_sd"],
                         "is_high_growth": p_terminal["is_high_growth"],
                         # thread the raw sector so run_dcf_distribution can look
                         # up the PER-SECTOR tv_exit calibration scale
                         # (XE_FV_EXIT_MULT_SCALE_BY_SECTOR). normalize_sector is
                         # applied downstream; a raw vendor string is fine here.
                         "_sector": sector},
            "wacc": {"base": wacc, "erp": wacc_info.get("erp") or 0.055,
                     "beta": wacc_info.get("beta") or 1.0, "rf": rf,
                     "size_premium": wacc_info.get("size_premium") or 0.0},
        },
        "glide": {"target": p_terminal["g_mean"]},
        "rerating": p_rerating,
        "carry": p_carry,
        # keep the fuller per-param provenance for the payload / diagnostics
        "_detail": {"growth_y1": p_y1, "growth_2_5": p_25, "margin": p_margin,
                    "terminal": p_terminal},
        "no_cohort": cohort is None,
    }
    if regime_info is not None:
        # Factor-conditioner #1 provenance — present ONLY when the conditioner
        # is enabled AND produced a temperature (flag off / data-missing → no
        # key, so the flag-off prior is byte-identical).
        prior["regime"] = regime_info
    if anchored_drivers is not None:
        # ROOT-FIX provenance — which drivers were inversion-anchored. Added
        # ONLY when the XE_FV_FULL_INVERSION_ANCHOR extension fired (base-only
        # anchoring leaves this None → flag-off prior is byte-identical).
        prior["_anchored_drivers"] = anchored_drivers
    if anchor_pit:
        # PR-5.2: attach the explicit PIT leakage accounting to the prior so the
        # harness can score exactly how contaminated the replay is (0 = clean).
        #
        # T1 (2026-07-05): the "consensus" category is now explicit. Three cases:
        #   snapshot_pit      — the anchor falls inside the consensus_estimates
        #                       snapshot era and the fetched_at<=anchor read
        #                       produced an estimate: genuinely anchored.
        #   earnings_vintage  — the anchor predates the snapshot era; NTM growth
        #                       was reconstructed from earnings_actuals revenue
        #                       vintages (estimates frozen at their report
        #                       dates). Anchored, with the post-anchor revision
        #                       drift disclosed (mean_drift_days — the forward
        #                       quarters' estimates were frozen up to ~a quarter
        #                       per step AFTER the anchor).
        #   neither           — no PIT-safe consensus exists at this anchor:
        #                       consensus moves to the LEAKED list (honest
        #                       fallback; the prior fell back to trailing/
        #                       guidance, and the replay must not claim an
        #                       anchored consensus read it never had).
        prior["anchor_date"] = anchor_date
        prior["anchor_pit"] = True
        vint = p_y1.get("consensus_vintage")
        if vint:
            consensus_detail: dict[str, Any] = {
                "anchored": "earnings_vintage",
                "mean_drift_days": vint.get("mean_drift_days"),
                "n_vintage_points": vint.get("n_vintage_points"),
            }
        elif p_y1.get("consensus_ntm") is not None:
            consensus_detail = {"anchored": "snapshot_pit",
                                "mean_drift_days": 0.0}
        else:
            leak_anchored = [x for x in leak_anchored if x != "consensus"]
            leak_leaked = leak_leaked + ["consensus"]
            consensus_detail = {"anchored": None,
                                "reason": "no_vintage_no_snapshot"}
        prior["leakage_report"] = {
            "anchored": leak_anchored, "leaked": leak_leaked,
            "consensus_available": p_y1.get("consensus_ntm") is not None,
            "consensus": consensus_detail,
            # T3: which as-of base-rate snapshot the cohort reads consumed
            # ('xbrl@YYYY-MM-DD'); None = no vintage <= anchor existed and the
            # cohort reads fell back to CURRENT cohorts (leak-marked above).
            "cohort_vintage": cohort_vintage,
        }
        if regime_info is not None:
            # Factor-conditioner #1 detail for the PIT replay: the regime
            # temperature was computed as-of the ANCHOR (all reads bounded at
            # it), so it is anchored by construction — surfaced here so the
            # harness can attribute conditioned-vs-unconditioned deltas.
            prior["leakage_report"]["regime"] = regime_info
    return prior


# ---------------------------------------------------------------------------
# Full spine: assemble → distribution → decompose (+ min-spread floor)
# ---------------------------------------------------------------------------

def build_distribution(symbol: str, region: str = "us", conn=None,
                       n: int | None = None, seed: int = 12345,
                       anchor_date: str | None = None,
                       anchor_pit: bool = False,
                       apply_fix: bool = False,
                       exit_mult_scale: float | None = None,
                       spot_override: float | None = None) -> dict:
    """The full prior-only spine for one symbol: assemble the prior, Monte-Carlo
    the fair-value distribution (seeded), enforce the idio-vol min-spread floor,
    and decompose the expected return. Returns a rich dict; never raises.

    Deterministic under a fixed `seed`. This is the object written to the ledger
    (as a scoreable baseline seat) and the read used by the renderer.

    `anchor_pit=True` (PR-5.2) opts into the point-in-time path (anchor threaded
    through PIT-safe reads; leakage_report surfaced). Live path unchanged.

    `apply_fix` (default False) forwards to the inversion's implied-growth
    correction. Because this function feeds BOTH the product renderer and the
    eval/journal baselines, the choice belongs to the caller: the product
    pipeline passes True, every research harness keeps the default so its
    recorded numbers do not move underneath it.

    `exit_mult_scale` (default None) OVERRIDES the per-sector terminal
    exit-multiple calibration for this call only — `1.0` is the `scales_off`
    variant. The ten production scales carry ~12pp of a ~36pp level bias and have
    no derivation anywhere in the repo, so the honest way to settle them is to run
    both variants and let outcomes arbitrate. It is a PARAMETER rather than an env
    flip because a flip is process-wide: it cannot produce both variants in one
    run, it moves the live product read as a side effect, and no stored row would
    record which setting produced it. Written onto the prior's terminal params, so
    `forecast_aggregator._apply_posterior_to_prior`'s deepcopy carries it into the
    posterior pass for free. None → nothing is written → byte-identical."""
    from ..forward_model import run_dcf_distribution, decompose_expected_return

    own_conn = False
    if conn is None:
        try:
            conn = get_engine().connect()
            own_conn = True
        except Exception as e:
            return {"ok": False, "error": f"no_engine: {e}", "symbol": symbol}
    try:
        n = n or _n_draws()
        prior = _assemble(
            symbol.upper(), region, conn, anchor_date,
            anchor_pit=anchor_pit, apply_fix=apply_fix,
            spot_override=spot_override,
        )
        if not prior.get("invertible", False):
            return {"ok": True, "invertible": False,
                    "reason": prior.get("reason", "not_invertible"),
                    "symbol": symbol.upper(), "sector": prior.get("sector"),
                    "spot": prior.get("spot"), "prior": prior}

        if exit_mult_scale is not None:
            # Written BEFORE the MC and left on the returned prior on purpose: the
            # aggregator's second pass reads the same object, and a row carrying
            # the variant is self-describing at readout.
            prior.setdefault("params", {}).setdefault(
                "terminal", {})["_exit_mult_scale_override"] = float(exit_mult_scale)

        dist = run_dcf_distribution(prior, n=n, seed=seed)
        if not dist.get("ok") or not dist.get("invertible", False):
            return {"ok": True, "invertible": False,
                    "reason": dist.get("reason", "distribution_failed"),
                    "symbol": symbol.upper(), "prior": prior}

        q = dict(dist.get("quantiles") or {})
        p50 = q.get("p50")

        # Degenerate-equity abstain: for a distressed / over-levered name almost
        # every draw yields negative equity and is clamped to the $0.01 floor, so
        # even p90 sits at the floor. Widening that to the min-spread band would
        # publish a false-precision ~$0.01 fair value — abstain instead (an FCF
        # DCF is meaningless when the equity distribution has collapsed).
        p90_raw = q.get("p90")
        if p50 is None or p50 <= 0 or (p90_raw is not None and p90_raw <= 0.02):
            return {"ok": True, "invertible": False,
                    "reason": "degenerate_negative_equity",
                    "symbol": symbol.upper(), "sector": prior.get("sector"),
                    "spot": prior.get("spot"), "prior": prior}

        # min-spread floor: widen a degenerate distribution to at least the
        # symbol's own realized idiosyncratic dispersion (never < 15%).
        # T2 (2026-07-05 PIT leakage fix): on the anchored path the idio-vol
        # window ends AT THE ANCHOR; success flips the idio_vol leak mark to
        # anchored. Too little pre-anchor history → fall back to the current-
        # data read and KEEP the leak mark (honest). Live path unchanged.
        pit = bool(anchor_pit and anchor_date is not None)
        iv = idio_vol_vs_sector(conn, symbol.upper(), prior.get("sector"), region,
                                as_of=anchor_date if pit else None)
        if pit:
            iv_anchored = iv is not None
            if not iv_anchored:
                iv = idio_vol_vs_sector(conn, symbol.upper(),
                                        prior.get("sector"), region)
            lr = prior.get("leakage_report")
            if iv_anchored and isinstance(lr, dict) and "idio_vol" in (lr.get("leaked") or []):
                lr["leaked"] = [x for x in lr["leaked"] if x != "idio_vol"]
                lr["anchored"] = list(lr.get("anchored") or []) + ["idio_vol"]
        floor_frac = min_spread_frac(iv)
        spread_floored = False
        if p50 and p50 > 0:
            cur_half = None
            if q.get("p10") is not None and q.get("p90") is not None:
                cur_half = (q["p90"] - q["p10"]) / (2.0 * p50)
            if cur_half is None or cur_half < floor_frac:
                spread_floored = True
                # symmetric widening around p50 to the floor half-spread
                half = floor_frac * p50
                q = {
                    "p10": max(0.01, p50 - half),
                    "p25": max(0.01, p50 - 0.5 * half),
                    "p50": p50,
                    "p75": p50 + 0.5 * half,
                    "p90": p50 + half,
                }

        decomp = decompose_expected_return(prior, fv_p50=p50)

        # subsample the raw sample for storage (determinism preserved — evenly
        # spaced picks from the sorted sample).
        samples = dist.get("samples") or []
        stored_sample = samples
        if len(samples) > _STORED_SAMPLE_MAX:
            step = len(samples) / _STORED_SAMPLE_MAX
            stored_sample = [samples[int(i * step)] for i in range(_STORED_SAMPLE_MAX)]

        return {
            "ok": True,
            "invertible": True,
            "symbol": symbol.upper(),
            "region": region,
            "run_ts": prior["run_ts"],
            "sector": prior.get("sector"),
            "cohort_key": prior.get("cohort_key"),
            "spot": prior.get("spot"),
            "spot_source": prior.get("spot_source"),
            "wacc": prior.get("wacc"),
            "n_draws": dist.get("n_draws"),
            "seed": seed,
            "fair_value": {"quantiles": q, "mean": dist.get("mean")},
            "expected_return": decomp,
            "idio_vol_daily": iv,
            "min_spread_frac": floor_frac,
            "spread_floored": spread_floored,
            "prior": prior,
            "sample": stored_sample,
        }
    except Exception as e:
        log.exception("build_distribution(%s) failed: %s", symbol, e)
        return {"ok": False, "error": str(e), "symbol": symbol.upper()}
    finally:
        if own_conn:
            try:
                conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Persistence — forecast_distributions row + the ledger baseline seat
# ---------------------------------------------------------------------------

def _persist_distribution(conn, result: dict) -> bool:
    """Write one forecast_distributions row + the scoreable ledger seat
    (price_quantiles @ 365d, model_version='baseline:prior:v1'). All booleans
    bound as Python bool (PG BOOLEAN); savepoint-wrapped. Returns True on write."""
    fv = result.get("fair_value") or {}
    q = fv.get("quantiles") or {}
    er = result.get("expected_return") or {}
    prior = result.get("prior") or {}
    now = result.get("run_ts") or datetime.now(timezone.utc).isoformat()
    params = {
        "sym": result["symbol"], "reg": result.get("region", "us"),
        "rts": now, "mv": MODEL_VERSION,
        "spot": result.get("spot"), "wacc": result.get("wacc"),
        # bool, never int — invertible/spread_floored are BOOLEAN on Postgres
        "inv": bool(result.get("invertible")),
        "reason": result.get("reason"),
        "sector": result.get("sector"), "ck": result.get("cohort_key"),
        "nd": result.get("n_draws"), "seed": result.get("seed"),
        "p10": q.get("p10"), "p25": q.get("p25"), "p50": q.get("p50"),
        "p75": q.get("p75"), "p90": q.get("p90"), "mean": fv.get("mean"),
        "er50": er.get("fv_gap_annualized"), "carry": er.get("carry"),
        "fund": er.get("fundamental"), "rer": er.get("rerating"),
        "iv": result.get("idio_vol_daily"), "msf": result.get("min_spread_frac"),
        "floored": bool(result.get("spread_floored")),
        "pj": json.dumps({k: prior.get(k) for k in ("params", "ctx", "_detail",
                                                    "rerating", "carry")}, default=str),
        "dj": json.dumps({"quantiles": q, "mean": fv.get("mean"),
                          "sample": result.get("sample")}, default=str),
        "payload": json.dumps({k: result.get(k) for k in (
            "fair_value", "expected_return", "spot", "sector", "cohort_key",
            "spread_floored", "min_spread_frac", "reason")}, default=str),
    }
    try:
        with conn.begin_nested():
            # once-per-day replace: delete any earlier same-day row for this
            # (symbol, region, model_version) so a re-run within the day upserts
            # rather than accumulating (the unique index is on exact run_ts, so a
            # plain run_ts DELETE would leave the older row and the new insert
            # would create a second row).
            conn.execute(text(
                "DELETE FROM forecast_distributions WHERE symbol = :sym "
                "AND region = :reg AND model_version = :mv "
                "AND run_ts >= :d0 AND run_ts <= :d1"
            ), {"sym": params["sym"], "reg": params["reg"], "mv": MODEL_VERSION,
                "d0": common._day_start(now), "d1": common._day_end(now)})
            conn.execute(text("""
                INSERT INTO forecast_distributions
                  (symbol, region, run_ts, model_version, spot, wacc, invertible,
                   reason, sector, cohort_key, n_draws, seed, fv_p10, fv_p25,
                   fv_p50, fv_p75, fv_p90, fv_mean, er_p50, er_carry,
                   er_fundamental, er_rerating, idio_vol_daily, min_spread_frac,
                   spread_floored, prior_json, distribution_json, payload_json)
                VALUES
                  (:sym, :reg, :rts, :mv, :spot, :wacc, :inv, :reason, :sector,
                   :ck, :nd, :seed, :p10, :p25, :p50, :p75, :p90, :mean, :er50,
                   :carry, :fund, :rer, :iv, :msf, :floored, :pj, :dj, :payload)
            """), params)
        return True
    except Exception as e:
        log.warning("_persist_distribution(%s) failed: %s", result.get("symbol"), e)
        return False


def _write_ledger_seat(conn, result: dict) -> bool:
    """Write the prior-only fair-value distribution as a scoreable ledger seat
    (price_quantiles, 365d, model_version='baseline:prior:v1'). Idempotent per
    (symbol, source, object, horizon, day). Returns True on write."""
    if not result.get("invertible"):
        return False
    fv = result.get("fair_value") or {}
    q = fv.get("quantiles") or {}
    if not (q.get("p10") and q.get("p50") and q.get("p90")):
        return False
    sym = result["symbol"]
    region = result.get("region", "us")
    run_ts = result.get("run_ts") or datetime.now(timezone.utc).isoformat()
    spot = result.get("spot")
    resolve_at = common._to_dt(run_ts) + timedelta(days=_LEDGER_HORIZON_DAYS)
    payload = {
        "quantiles": {"p10": q["p10"], "p50": q["p50"], "p90": q["p90"]},
        "basis": "prior_only_mc_dcf",
        "mean": fv.get("mean"),
        "expected_return": result.get("expected_return"),
        "spread_floored": result.get("spread_floored"),
    }
    # Contain EVERY DB op — the two leaf reads (ledger_row_exists,
    # consensus_snapshot, which swallow their own errors WITHOUT a savepoint) AND
    # the insert — inside ONE savepoint. On Postgres a swallowed error in a leaf
    # read leaves the tx aborted; without this the RELEASE of the caller's
    # per-symbol savepoint would fail and roll back the already-written
    # distribution row. begin_nested() recovers even from a swallowed abort.
    try:
        with conn.begin_nested():
            # once-per-day idempotency across sweeps
            if common.ledger_row_exists(conn, symbol=sym, region=region,
                                        model_version=MODEL_VERSION,
                                        object_type="price_quantiles",
                                        horizon_days=_LEDGER_HORIZON_DAYS,
                                        since=common._day_start(run_ts)):
                return False
            snap = common.consensus_snapshot(conn, sym, region, run_ts)
            return common.insert_ledger_row(
                conn, symbol=sym, region=region, run_ts=run_ts,
                model_version=MODEL_VERSION, object_type="price_quantiles",
                payload=payload, horizon_days=_LEDGER_HORIZON_DAYS,
                resolve_at=resolve_at, consensus_snapshot_json=snap or None,
                spot_at_publish=spot, idio_vol_at_publish=result.get("idio_vol_daily"),
            )
    except Exception as e:
        log.warning("_write_ledger_seat(%s) rolled back: %s", sym, e)
        return False


def run_prior_spine(symbols: list[str], region: str = "us", seed: int = 12345,
                    n: int | None = None) -> dict:
    """Batch entry point (script / nightly job): build the prior-only fair-value
    + return distribution for each symbol, persist a forecast_distributions row,
    and write the scoreable ledger seat. Flag-gated (XE_PRIOR_SPINE_ENABLED).
    Returns {"ok": bool, ...}; never raises."""
    if not _flag_enabled():
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    n = n or _n_draws()
    dist_written = ledger_written = invertible = abstained = errored = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for raw in symbols:
                sym = (raw or "").strip().upper()
                if not sym:
                    continue
                # Wrap EACH symbol in a savepoint so any uncontained leaf-query
                # error (a missing/unexpected relation, a bad row) rolls back
                # locally instead of aborting the whole batch transaction on
                # Postgres — the Phase-1 transaction-poison lesson. Several reused
                # helpers (consensus_snapshot, _fetch_spot, some base-rate reads)
                # use bare try/except that swallows on SQLite but poisons a shared
                # PG transaction; this savepoint is the containment boundary.
                try:
                    with conn.begin_nested():
                        result = build_distribution(sym, region, conn=conn, n=n, seed=seed)
                        if not result.get("ok"):
                            errored += 1
                            continue
                        if not result.get("invertible"):
                            abstained += 1
                            continue
                        invertible += 1
                        if _persist_distribution(conn, result):
                            dist_written += 1
                        if _write_ledger_seat(conn, result):
                            ledger_written += 1
                except Exception as e:
                    errored += 1
                    log.warning("run_prior_spine(%s) rolled back: %s", sym, e)
            conn.commit()
        return {"ok": True, "symbols": len(symbols), "invertible": invertible,
                "abstained": abstained, "errored": errored,
                "distributions_written": dist_written,
                "ledger_seats_written": ledger_written, "seed": seed, "n_draws": n}
    except Exception as e:
        log.exception("run_prior_spine failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_latest_distribution(symbol: str, region: str = "us") -> dict | None:
    """Read the most recent persisted prior-only distribution (renderer / read
    path). Returns the payload dict or None. Never raises."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT payload_json FROM forecast_distributions "
                "WHERE symbol = :s AND region = :r AND model_version = :mv "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol.upper(), "r": region, "mv": MODEL_VERSION}).fetchone()
            if row and row[0]:
                return json.loads(row[0]) if isinstance(row[0], str) else row[0]
    except Exception as e:
        log.debug("fetch_latest_distribution(%s) failed: %s", symbol, e)
    return None
