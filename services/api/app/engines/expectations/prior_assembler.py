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


# ---------------------------------------------------------------------------
# Idio-vol estimator vs the SECTOR ETF (PR-2.3) — the min-spread floor input.
# ---------------------------------------------------------------------------

def idio_vol_vs_sector(conn, symbol: str, sector: str | None, region: str = "us",
                       lookback_days: int = 365, min_obs: int = 60) -> float | None:
    """Daily idiosyncratic vol of the symbol vs its SECTOR ETF: stdev of
    (symbol daily return − sector-ETF daily return) over the trailing window.

    This is the sector-relative residual the min-spread floor uses (a symbol
    that co-moves tightly with its sector still has real idiosyncratic
    dispersion; a random-walk fair-value band must be at least this wide). Falls
    back to the market (SPY) idio vol from common when the sector ETF series is
    missing, then to None. Never raises."""
    etf = bre._SECTOR_ETF.get(bre.norm_sector(sector)) if sector else None
    if etf:
        try:
            end = datetime.now(timezone.utc)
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
        return common.idio_vol_daily(conn, symbol, region, datetime.now(timezone.utc),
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
# Per-parameter prior builders
# ---------------------------------------------------------------------------

def _consensus_ntm_growth(conn, symbol: str, rev0: float,
                          as_of: Any = None) -> float | None:
    """De-biased consensus NTM revenue growth (kept clamp). Reads the PIT-safe
    consensus snapshot's nearest-forward rev estimate. `as_of` (the PR-5.2 PIT
    anchor) filters the snapshot to estimates fetched ON OR BEFORE the anchor;
    None = now (live, unchanged)."""
    try:
        snap = common.consensus_snapshot(
            conn, symbol, "us", as_of or datetime.now(timezone.utc))
        ntm = snap.get("rev_est_mean")
        if ntm and rev0 and rev0 > 0:
            return _clamp(float(ntm) / float(rev0) - 1.0, *_NTM_GROWTH_CLAMP)
    except Exception as e:
        log.debug("_consensus_ntm_growth(%s) failed: %s", symbol, e)
    return None


def _guidance_credibility(conn, symbol: str) -> tuple[str, float]:
    """Guidance credibility band + reliability score (0..1). Reads
    earnings_actuals via quant_briefing.get_guidance_track_record. Band drives
    the guidance-leg weight in the year-1 growth blend."""
    try:
        from ..quant_briefing import get_guidance_track_record
        tr = get_guidance_track_record(symbol, conn)
        band = tr.get("guidance_credibility_band", "INSUFFICIENT")
        rel = tr.get("reliability_score")
        return band, (float(rel) if rel is not None else 0.5)
    except Exception as e:
        log.debug("_guidance_credibility(%s) failed: %s", symbol, e)
        return "INSUFFICIENT", 0.5


def _year1_growth_prior(conn, symbol: str, historical: dict, cohort: dict | None,
                        rev0: float, as_of: Any = None) -> dict:
    """Year-1 growth prior: de-biased consensus NTM blended 70/(30×credibility)
    with a guidance proxy, SD from the cohort 1y forward-CAGR dispersion.

    Guidance is proxied by the trailing revenue growth adjusted by the
    beat/miss reliability (a management with a HIGH credibility band that has
    been beating gets its trailing trajectory weighted; a LOW/INSUFFICIENT band
    contributes ~nothing and the prior leans fully on consensus).

    `as_of` (the PR-5.2 PIT anchor) filters the consensus read; None = now."""
    consensus_g = _consensus_ntm_growth(conn, symbol, rev0, as_of=as_of)
    trailing_g = historical.get("rev_cagr_5y")
    band, reliability = _guidance_credibility(conn, symbol)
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
    g1_prior = bre.get_prior(cohort, "rev_cagr", 1, conn=conn)
    sd = None
    if g1_prior and g1_prior.get("sd") is not None:
        sd = float(g1_prior["sd"])
    if sd is None or sd <= 0:
        # trailing revenue-growth volatility, else 6%
        rsd = historical.get("rev_std_dev")
        sd = float(rsd) if (rsd and rsd > 0) else 0.06
    sd = _clamp(sd, 0.02, 0.30)
    return {"mean": round(mean, 5), "sd": round(sd, 5), "basis": basis,
            "consensus_ntm": consensus_g, "guidance_band": band,
            "guidance_weight": round(_GUIDANCE_WEIGHT * guide_mult, 3)}


def _growth_2_5_prior(conn, cohort: dict | None, y1_mean: float) -> dict:
    """Years 2-5 growth prior: the cohort forward-CAGR conditional distribution
    at h=3 (mid-window) + the DIRECT persistence r that shapes the fade.

    The r_direct here is the cohort's DIRECT h-year growth persistence — for
    growth it is ≈ 0 (the asymmetry the whole engine rests on), so years 2-5
    regress hard to the cohort mean regardless of year-1. NEVER a compounded r."""
    prior = bre.get_prior(cohort, "rev_cagr", 3, conn=conn)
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


def _margin_prior(conn, cohort: dict | None, margin_now: float, y1_mean: float) -> dict:
    """Terminal-margin prior from the LTM margin under the sector margin-
    persistence r (get_prior('margin_delta', 5)), with an operating-leverage
    beta coupling terminal margin to the growth innovation.

    margin persistence is HIGH (r ≈ 0.5-0.8 per the base rates), so the
    steady-state margin stays near today's level plus the cohort's expected 5y
    delta; the op-leverage beta scales how much faster-than-expected growth
    lifts the steady-state margin (scale economies)."""
    md_prior = bre.get_prior(cohort, "margin_delta", 5, conn=conn)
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


def _terminal_prior(conn, cohort: dict | None, rf: float, y25_mean: float) -> dict:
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
    mf_prior = bre.get_prior(cohort, "multiple_fade", 5, conn=conn)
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
                    spot: float, shares: float) -> dict:
    """The symbol's OWN through-cycle EV/Sales multiple vs its current multiple
    — the input to the front-loaded rerating leg of decompose_expected_return.

    Uses base_rate_engine.build_symbol_series (which computes per-year ev_sales
    from year-end price × shares) to get the symbol's own multiple HISTORY, then
    the median as the through-cycle anchor. Mean-reversion to SELF (a within-name
    signal), never to a peer median."""
    out: dict[str, Any] = {"current_multiple": None,
                           "own_through_cycle_multiple": None, "n_years": 0}
    rev0 = historical.get("latest_revenue")
    net_debt = (historical.get("total_debt") or 0) - (historical.get("cash_and_equivalents") or 0)
    if rev0 and rev0 > 0 and spot and shares and shares > 0:
        ev_now = spot * shares + net_debt
        out["current_multiple"] = round(ev_now / rev0, 4) if ev_now > 0 else None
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


def _carry(conn, symbol: str) -> dict:
    """Shareholder yield (dividends + net buybacks) for the carry leg. Reads
    forensic_signals.shareholder_yield directly (savepoint-wrapped so a missing
    table / bad row can't poison a shared transaction on Postgres)."""
    out: dict[str, Any] = {"shareholder_yield": None}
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
                   anchor_pit: bool = False) -> dict:
    """Assemble the full per-parameter prior object for `symbol`. Zero LLM.

    Returns a dict ready for forward_model.run_dcf_distribution /
    decompose_expected_return. Banks / REITs / insurance and sparse-data names
    return {"ok": True, "invertible": False, "reason": ...}. Never raises.

    `anchor_pit=True` (PR-5.2) opts into the point-in-time path — the anchor is
    threaded through the PIT-safe reads + a leakage_report is attached. The live
    path (anchor_date=None) is unchanged."""
    own_conn = False
    if conn is None:
        try:
            conn = get_engine().connect()
            own_conn = True
        except Exception as e:
            return {"ok": False, "error": f"no_engine: {e}", "symbol": symbol}
    try:
        return _assemble(symbol.upper(), region, conn, anchor_date,
                         anchor_pit=anchor_pit)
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
              anchor_pit: bool = False) -> dict:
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
    # inversion) and records an EXPLICIT leakage_report for the reads that cannot
    # (guidance track record, the base-rate cohort snapshot, WACC beta/rates, the
    # rerating multiple history, idio-vol) — the harness never claims a clean PIT
    # when a read leaked; it records exactly how contaminated the replay is.
    if anchor_date is not None and not anchor_pit:
        return {"ok": True, "symbol": sym, "region": region, "invertible": False,
                "reason": "anchor_pit_not_wired", "run_ts": now.isoformat()}
    as_of = anchor_date if anchor_pit else None
    leak_anchored: list[str] = []
    leak_leaked: list[str] = []
    if anchor_pit:
        leak_anchored += ["historical_facts", "spot", "consensus", "inversion"]
        # Reads that CANNOT be point-in-time filtered on this path — each is a
        # genuine post-anchor contaminant, recorded so the leakage_score never
        # under-reports (the PIT-honesty contract). forensic_carry: _carry reads
        # the latest forensic_signals row with no as_of (a post-anchor
        # shareholder-yield/buyback signal feeding the carry leg of the return
        # decomposition). interval_calibration_map / cell_skill_weights are added
        # by run_engine_pit only when the maps have MATURED (cold-start maps carry
        # no post-anchor information, so labeling them leaked would be false too).
        leak_leaked += ["guidance_track_record", "base_rate_cohorts",
                        "wacc_beta_rates", "rerating_multiple_history",
                        "idio_vol", "forensic_carry"]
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

    # WACC — kept CAPM chain, exposed with rf/erp/beta for MC perturbation.
    market_cap = spot * shares
    wacc_info = _compute_wacc(sym, conn, market_cap, historical=historical)
    wacc = wacc_info["wacc"]
    rf = wacc_info.get("risk_free") or WACC_RISK_FREE
    g_term_base = min(WACC_TERMINAL_GROWTH_BASE, wacc - 0.01)

    # cohort + breakpoints
    breakpoints = bre.load_breakpoints(conn)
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
    p_y1 = _year1_growth_prior(conn, sym, historical, cohort, rev0, as_of=as_of)
    p_25 = _growth_2_5_prior(conn, cohort, p_y1["mean"])
    p_margin = _margin_prior(conn, cohort, margin_now, p_y1["mean"])
    p_terminal = _terminal_prior(conn, cohort, rf, p_25["mean"])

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
    try:
        imp_res = inv.invert_expectations(sym, region, conn, anchor_date=as_of)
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
    p_rerating = _rerating_prior(conn, sym, region, historical, spot, shares)
    p_carry = _carry(conn, sym)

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
                         "is_high_growth": p_terminal["is_high_growth"]},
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
    if anchor_pit:
        # PR-5.2: attach the explicit PIT leakage accounting to the prior so the
        # harness can score exactly how contaminated the replay is (0 = clean).
        prior["anchor_date"] = anchor_date
        prior["anchor_pit"] = True
        prior["leakage_report"] = {
            "anchored": leak_anchored, "leaked": leak_leaked,
            "consensus_available": p_y1.get("consensus_ntm") is not None,
        }
    return prior


# ---------------------------------------------------------------------------
# Full spine: assemble → distribution → decompose (+ min-spread floor)
# ---------------------------------------------------------------------------

def build_distribution(symbol: str, region: str = "us", conn=None,
                       n: int | None = None, seed: int = 12345,
                       anchor_date: str | None = None,
                       anchor_pit: bool = False) -> dict:
    """The full prior-only spine for one symbol: assemble the prior, Monte-Carlo
    the fair-value distribution (seeded), enforce the idio-vol min-spread floor,
    and decompose the expected return. Returns a rich dict; never raises.

    Deterministic under a fixed `seed`. This is the object written to the ledger
    (as a scoreable baseline seat) and the read used by the renderer.

    `anchor_pit=True` (PR-5.2) opts into the point-in-time path (anchor threaded
    through PIT-safe reads; leakage_report surfaced). Live path unchanged."""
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
        prior = _assemble(symbol.upper(), region, conn, anchor_date,
                          anchor_pit=anchor_pit)
        if not prior.get("invertible", False):
            return {"ok": True, "invertible": False,
                    "reason": prior.get("reason", "not_invertible"),
                    "symbol": symbol.upper(), "sector": prior.get("sector"),
                    "spot": prior.get("spot"), "prior": prior}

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
        iv = idio_vol_vs_sector(conn, symbol.upper(), prior.get("sector"), region)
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
