# app/engines/expectations/expectations_pipeline.py
"""Expectations Engine Phase 3 (PR-3.5) — the pipeline ORCHESTRATOR + the
COMPATIBILITY ADAPTER.

`run_symbol(symbol, region)` wires the whole engine end to end:

    build_pack(blind=True)            # price-blind evidence
      → pack_leak_check.guard_pack    # Haiku backstop (redact any residual price)
      → invert_expectations           # market-implied driver vector (leak-check
                                       #   runs BEFORE any seat consumes the pack)
      → prior_assembler.build_distribution   # inversion-anchored prior + its
                                       #   prior-only fair-value distribution
      → forecast_seats.run_seats_for_symbol  # the 9 price-blind grader seats
      → forecast_aggregator.aggregate # skill-weighted median notch → Mauboussin
                                       #   shrinkage → variance widening →
                                       #   Vincentized paths → posterior MC DCF
      → interval_calibration          # cold-start-underconfident calibration
      → abstention.evaluate           # first-class regret-tracked abstain gate
      → write forecast_ledger + forecast_distributions + the COMPAT rows

The COMPATIBILITY ADAPTER is the load-bearing piece: it writes
`analyst_rankings` + `analyst_research` rows under
`model_version='expectations_engine:v1'` in the EXACT shape the existing product
surfaces read, derived from the calibrated distribution:

    view       = P(beat sector) band (≥60→POSITIVE / ≤40→NEGATIVE / else NEUTRAL)
    conviction = calibrated P × 100
    target_range = {low: p10, base: p50, high: p90}   (the calibrated quantiles)
    upside_pct = p50/spot − 1
    variant_perception = the fv-vs-spot gap = the damped base-rate reversion of
                         the market-implied drivers (Phase 2.1 — the honest
                         variant signal)
    thesis_json  = {checklist: {...}} carrying the diagnostics the frontend
                   already renders (stress_summary, decomposition, driver
                   posteriors, calibration provenance)

This is what makes every existing product surface render the new engine at
cutover with ZERO frontend change. **We only WRITE the compat rows — no read
path is flipped to expectations_engine:v1.** Cutover (Gate 3) is a separate,
later step.

Flag XE_ENGINE_ENABLED (default 0) gates the BATCH persistence path
(run_symbol_batch). run_symbol itself is pure + safe-on and returns the object
without persisting when persist=False (tests + smoke).

Engine contract: entry points return {"ok": bool, ...}; never raise. Every write
is savepoint-wrapped so one bad row can't poison a Postgres batch. Watch
`compat_rows_written` vs `symbols_ok` — a silent 0 with symbols>0 is the
Postgres write-failure signature.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ...db import get_engine
from . import common

log = logging.getLogger(__name__)

MODEL_VERSION = "expectations_engine:v1"
_LEDGER_HORIZON_DAYS = 365

# `scales_off` — the exit-multiple VARIANT, scored as its own ledger seat.
#
# The ten XE_FV_EXIT_MULT_SCALE_BY_SECTOR constants carry ~12pp of a ~36pp
# below-spot level bias, were fitted 2026-07-06 to correct a +50pp BULLISH bias
# that has since become −28pp, and their derivation exists nowhere in this repo.
# Arguing about whether they should be 1.0 has now consumed three analytical
# passes without resolving it, and the last change to them went ~78pp wrong on a
# plausible diagnosis. So: publish both, and let realised prices decide.
#
# NOT a registry arm, deliberately. An arm there is (family, model, prompt_ver,
# pack_tier, elicitation_ver) — a judgement source — and `registration_sha()`
# hashes ARMS, so adding one forks a registration with 136 cells already sealed
# under it. This variant changes none of those things: the same seats judge the
# same pack, and only the deterministic spine prices it differently. The
# forecast_ledger already discriminates by `model_version` and already carries a
# `resolve_at`, so a second seat under a second model_version is the whole
# mechanism. Verified: the per-sector scale is applied ONLY in
# `run_dcf_distribution` (spine), never in `_sector_exit_multiple` — so the
# inversion kernel, and therefore every arm cell, is untouched by it.
SCALES_OFF_MODEL_VERSION = "expectations_engine:scales_off_v1"


def variant_model_version(exit_mult_scale: float | None) -> str:
    """The ledger tag for an exit-multiple variant. None → the published engine."""
    if exit_mult_scale is None:
        return MODEL_VERSION
    s = float(exit_mult_scale)
    if s == 1.0:
        return SCALES_OFF_MODEL_VERSION
    return f"expectations_engine:exit_scale_{s:g}_v1"

# E0.3 — fundamental-path ledger journaling (ship-dark).
# Max forward quarters journaled per fundamental_path row (plan: 2-4Q paths).
_FUNDAMENTAL_MAX_QUARTERS = 4
# resolve_at for fundamental rows = last forecasted period_end + this report
# lag (earnings typically print ~2-6 weeks after the fiscal quarter closes;
# the resolver's early pass scores printed quarters BEFORE resolve_at anyway,
# so this only bounds the "all quarters must have printed by now" fallback).
_FUNDAMENTAL_REPORT_LAG_DAYS = 45


def _ledger_horizons() -> list[int]:
    """Price-quantiles ledger horizons (days), from XE_LEDGER_HORIZONS.

    Default "365" == TODAY'S behavior (one 365d row — byte-identical). The plan
    wants "90,180,365" but that flip happens at deploy/config time, never as a
    code default. Garbage / empty / non-positive tokens are dropped; a fully
    unparseable value falls back to [365]. Deduped + sorted ascending."""
    raw = os.getenv("XE_LEDGER_HORIZONS", "365")
    out: list[int] = []
    for tok in str(raw).split(","):
        tok = tok.strip()
        if not tok:
            continue
        try:
            hz = int(tok)
        except ValueError:
            continue
        if hz > 0 and hz not in out:
            out.append(hz)
    return sorted(out) or [_LEDGER_HORIZON_DAYS]


def _ledger_fundamental_enabled() -> bool:
    """SHIP-DARK gate for the fundamental_path ledger WRITE (E0.3). Default OFF —
    flipped at deploy time, never as a code default. The resolver side
    (forecast_resolver._score_fundamental_path) is always able to score the
    rows; only the writer is gated."""
    return os.getenv("XE_LEDGER_FUNDAMENTAL_PATH", "0").lower() in ("1", "true", "yes")

# P(beat sector) → view bands (percent).
_VIEW_POSITIVE_AT = 60.0
_VIEW_NEGATIVE_AT = 40.0


def _flag_enabled() -> bool:
    return os.getenv("XE_ENGINE_ENABLED", "0").lower() in ("1", "true", "yes")


def _scales_off_variant_enabled() -> bool:
    """Accrue the `scales_off` twin beside every published row. Default OFF.

    A seat nobody calls accrues nothing, which is the failure this whole
    workstream started from: the arm registry carried a pre-registered comparison
    and an 18-month kill criterion for a month while writing zero cells, because
    the writer did not exist. Building `run_scales_off_variant` and never wiring
    it would have reproduced that exactly one layer up — so the call site exists
    and the DECISION to accrue is one env var, not a code change.

    Off by default because turning it on doubles the deterministic MC work per
    symbol (the LLM seats are reused, so there is no model spend) and starts
    writing a second scoreable row per name. That is a deliberate act.
    """
    return os.getenv("XE_SCALES_OFF_VARIANT_ENABLED", "0").lower() in ("1", "true", "yes")


def _write_compat_enabled() -> bool:
    """SHIP-DARK SAFETY (the CUTOVER gate): BOTH compat writes — analyst_research
    AND analyst_rankings — are gated behind this flag, default OFF even when the
    engine runs.

    NEITHER table is safely model-version-isolated at the READ path. SEVEN live
    analyst_research readers pick the FRESHEST row (run_ts DESC / DISTINCT ON)
    with NO model_version filter — advisor chat ground-truth, the copilot
    stress/Monte-Carlo signals + valuation_deep_dive, enrich_holdings' fallback,
    portfolio_rebalance, reanalysis_triggers, analysis_eligibility,
    shared_news_event — and analyst_rankings has no model_version column at all.
    So an UNGATED compat write (run_ts=now → freshest) would HIJACK all those
    live surfaces the moment burn-in is enabled — the exact silent cutover the
    ship-dark contract forbids.

    Burn-in (XE_ENGINE_ENABLED=1, XE_ENGINE_WRITE_COMPAT=0) therefore writes ONLY
    forecast_ledger + forecast_distributions (the resolver scores those). The
    compat rows only render the engine at cutover, so withholding them during
    burn-in loses nothing. Flip XE_ENGINE_WRITE_COMPAT=1 ONLY at cutover, together
    with pointing the read paths at expectations_engine:v1."""
    return os.getenv("XE_ENGINE_WRITE_COMPAT", "0").lower() in ("1", "true", "yes")


def _n_draws() -> int:
    try:
        return max(200, int(os.getenv("XE_PRIOR_SPINE_N_DRAWS", "2000")))
    except ValueError:
        return 2000


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _winsor_final_quantiles(q: dict, spot: float) -> dict:
    """Clamp each published fair-value quantile to a WIDE spot-relative band
    [XE_FV_FINAL_CLAMP_LO×spot, XE_FV_FINAL_CLAMP_HI×spot]. This is the LAST
    width control (after the calibration widening) and bounds the degenerate
    thin-margin×leverage / low-WACC tails the DCF over-produces. Clamping is
    monotonic → quantile order (p10≤p50≤p90) is preserved, and the band is wide
    enough (0.35×–3× by default) that the median + normal names are untouched —
    only the degenerate tails are trimmed. No-op when spot is unknown.

    The clamp is monotone but NOT strictly increasing: everything below `lo` maps
    ONTO `lo`. When a name's whole fair-value distribution sits under the floor
    the quantiles pile up there and the published target degenerates (base==low,
    or the entire range collapsed to one point, with upside_pct landing on
    exactly -65%). `_degenerate_target_reason` below detects that shape on the
    FINAL quantiles and routes the row to the abstention path instead."""
    if not q or not spot or spot <= 0:
        return q
    bounds = common.published_clamp_bounds(spot)
    if bounds is None:
        return q
    lo, hi = bounds
    out = {}
    for k, v in q.items():
        try:
            out[k] = max(lo, min(hi, float(v)))
        except (TypeError, ValueError):
            out[k] = v
    return out


def _clamp01_pos(x: float) -> float:
    # Retained for callers/tests; the clamp-bound math now lives in
    # common.published_clamp_bounds (single source of truth for the band).
    return max(0.01, min(1.0, x))


def _degenerate_target_guard_enabled() -> bool:
    """Kill-switch for the degenerate published-target guard.

    Defaults ON — unlike the ship-dark feature flags in this module, this gate
    can only ever SUPPRESS a number the engine already proved is an artifact of
    the spot-relative clamp (base==low, a one-point range, or a median sitting
    exactly on 0.35x/3.00x spot). It never fabricates or moves a published
    valuation, so the safe default is the guarded one. Set
    XE_DEGENERATE_TARGET_GUARD=0 to restore the pre-fix behaviour."""
    return os.getenv("XE_DEGENERATE_TARGET_GUARD", "1").lower() not in ("0", "false", "no")


def _degenerate_target_reason(q: dict | None, spot: float | None) -> str | None:
    """Degeneracy reason for the FINAL published quantiles, or None. Returns None
    outright when the guard is switched off so every call site reverts together."""
    if not _degenerate_target_guard_enabled():
        return None
    try:
        return common.degenerate_target_reason(q, spot)
    except Exception:
        return None


def _force_abstain(decision: dict | None, reason: str, detail: dict) -> dict:
    """Turn a PUBLISH decision into an abstention, preserving the gate's own
    reasons/triggers/regret_key. Used by the degenerate-target guard, which runs
    AFTER the abstention gate because the final width/centering transforms
    (contested widen, kappa, gap cap, width scale) can each re-introduce the
    degeneracy the gate cleared."""
    d = dict(decision or {})
    d["abstain"] = True
    d["contested"] = False           # a hard abstain always wins over contested
    d["reasons"] = list(d.get("reasons") or []) + [reason]
    triggers = dict(d.get("triggers") or {})
    triggers["degenerate_target"] = detail
    d["triggers"] = triggers
    return d


def _fv_convergence_kappa() -> float:
    """Convergence rate κ for the FINAL published fair-value re-centering (A1).

    Read call-time from XE_FV_CONVERGENCE_KAPPA, clamped to [0.0, 1.0]. Default
    "1.0" == IDENTITY (byte-identical published output — prod untouched until this
    is harness-tuned and explicitly lowered). NaN / blank / garbage → 1.0.

    κ<1 pulls the whole fair-value distribution toward spot (median → spot*(1+κ*gap),
    width preserved) as the LAST re-centering step after all source-level de-bias
    (exit-mult scale, ERP, reversion, inversion anchoring) — the honest completion
    given the deterministic spine has rank-IC≈0 (per-name variation is noise)."""
    raw = os.getenv("XE_FV_CONVERGENCE_KAPPA", "1.0")
    try:
        k = float(raw)
    except (TypeError, ValueError):
        return 1.0
    if k != k:  # NaN
        return 1.0
    return max(0.0, min(1.0, k))


def _apply_convergence_kappa(widened_q: dict, spot: float,
                             provenance: dict | None = None) -> dict:
    """Re-center the FINAL published quantiles toward spot by the κ knob. This is
    the SINGLE final-quantile chokepoint for the convergence transform — applied
    AFTER winsorization (and, in the live path, after the contested widen), so it
    is strictly downstream of every source-level de-bias.

    κ==1.0 → identity → the input dict is returned UNCHANGED (no provenance key,
    so the default is byte-identical). When κ != 1.0 and spot>0 and a p50 exists,
    the transform re-centers to spot*(1+κ*gap) with width preserved; the optional
    `provenance` dict records κ + pre/post p50 for audit. Never raises."""
    kappa = _fv_convergence_kappa()
    if kappa == 1.0 or not widened_q or not spot or spot <= 0:
        return widened_q
    if widened_q.get("p50") is None:
        return widened_q  # no median → leave unchanged
    try:
        pre_p50 = widened_q.get("p50")
        converged = common.converge_quantiles(widened_q, spot, kappa)
        if converged is None:
            return widened_q
        if provenance is not None:
            provenance["fv_convergence"] = {
                "kappa": kappa,
                "pre_p50": pre_p50,
                "post_p50": converged.get("p50"),
                "spot": spot,
            }
        return converged
    except Exception as e:
        log.warning("_apply_convergence_kappa failed (spot=%s): %s", spot, e)
        return widened_q


def _fv_gap_cap() -> float:
    """Cap on the published fair-value gap g = p50/spot - 1 (roadmap D interim).

    Read call-time from XE_FV_GAP_CAP, default "0" == DISABLED (byte-identical
    published output). Parsed as a float; <=0 / blank / NaN / garbage → 0.0
    (disabled). When >0 the cap is clamped to [0.10, 3.0] — a cap below 10% is
    absurd (would shrink nearly every name), 300%+ is effectively a no-op.

    The deterministic spine has rank-IC≈0 (it calibrates the aggregate but does
    NOT rank names), so per-NAME fair-value EXTREMES are noise. The aggregate is
    already unbiased, so we must NOT shrink every name (that is what κ does, and
    it over-corrects the aggregate). This cap touches ONLY the extreme names and
    leaves moderate names BYTE-IDENTICAL — a per-name ADAPTIVE κ: for a name with
    implied gap g, κ_eff = cap/|g| when |g|>cap (in (0,1)) else 1.0 (identity)."""
    raw = os.getenv("XE_FV_GAP_CAP", "0")
    try:
        c = float(raw)
    except (TypeError, ValueError):
        return 0.0
    if c != c:  # NaN
        return 0.0
    if c <= 0:
        return 0.0
    return max(0.10, min(3.0, c))


def _apply_gap_cap(widened_q: dict, spot: float,
                   provenance: dict | None = None) -> dict:
    """CAP the published fair-value gap g = p50/spot - 1 at ±_fv_gap_cap() via a
    per-name adaptive κ, reusing the PROVEN converge_quantiles TRANSLATE (uniform
    shift, width preserved, positivity-clamp + re-sort, None-safe).

    Applied at the final-quantile site AFTER κ and BEFORE width: the cap moves the
    CENTER like κ (so it must precede width, which scales the spread around the
    capped median). Only extreme names (|g|>cap) are touched; moderate names and
    the whole disabled path are BYTE-IDENTICAL (no provenance key). Never raises."""
    cap = _fv_gap_cap()
    p50 = widened_q.get("p50") if widened_q else None
    if cap <= 0 or p50 is None or spot is None or spot <= 0:
        return widened_q  # disabled / no median / no spot → unchanged
    try:
        g = float(p50) / float(spot) - 1.0
    except (TypeError, ValueError):
        return widened_q
    if g != g:  # NaN
        return widened_q
    if abs(g) <= cap + 1e-9:  # tolerance: a gap sitting exactly on the cap (to
        return widened_q      # float precision) short-circuits — moderate name →
                              # BYTE-IDENTICAL, no cosmetic no-op provenance key
    try:
        kappa_eff = cap / abs(g)  # strictly in (0,1)
        out = common.converge_quantiles(widened_q, spot, kappa_eff)
        if out is None:
            return widened_q
        if provenance is not None:
            out_p50 = out.get("p50")
            post_gap = (float(out_p50) / float(spot) - 1.0) if out_p50 is not None else None
            provenance["fv_gap_cap"] = {
                "cap": cap,
                "pre_gap": round(g, 4),
                "post_gap": round(post_gap, 4) if post_gap is not None else None,
                "kappa_eff": round(kappa_eff, 4),
            }
        return out
    except Exception as e:
        log.warning("_apply_gap_cap failed (spot=%s): %s", spot, e)
        return widened_q


def _fv_width_scale() -> float:
    """Width scale for the FINAL published fair-value interval (B).

    Read call-time from XE_FV_WIDTH_SCALE, clamped to [0.3, 2.0]. Default "1.0"
    == IDENTITY (byte-identical published output — prod untouched until this is
    harness-tuned by COVERAGE and explicitly changed). NaN / blank / garbage → 1.0.

    scale<1 NARROWS the interval toward the median (the published bands run wide,
    ~93-96% P10-P90 coverage vs 80% nominal, inflating CRPS); scale>1 widens.
    Applied AFTER κ (κ translates the center preserving width; this scales the
    spread preserving the κ-recentered median), the LAST spread adjustment on the
    published fair value."""
    raw = os.getenv("XE_FV_WIDTH_SCALE", "1.0")
    try:
        s = float(raw)
    except (TypeError, ValueError):
        return 1.0
    if s != s:  # NaN
        return 1.0
    return max(0.3, min(2.0, s))


def _apply_width_scale(widened_q: dict, spot: float,
                       provenance: dict | None = None) -> dict:
    """Scale the SPREAD of the FINAL published quantiles around the median by the
    width knob. Mirrors _apply_convergence_kappa: the SINGLE final-quantile
    chokepoint for the width transform, applied at the SAME site right AFTER κ so
    it is strictly downstream of every source-level de-bias and the κ re-center.

    scale==1.0 → identity → the input dict is returned UNCHANGED (no provenance
    key, so the default is byte-identical). When scale != 1.0 and a p50 exists,
    the transform holds the median fixed and multiplies every spread by `scale`;
    the optional `provenance` dict records scale + pre/post (p90-p10) width for
    audit. Never raises."""
    scale = _fv_width_scale()
    if scale == 1.0 or not widened_q:
        return widened_q
    if widened_q.get("p50") is None:
        return widened_q  # no median → leave unchanged
    try:
        pre_p10 = widened_q.get("p10")
        pre_p90 = widened_q.get("p90")
        scaled = common.scale_quantile_width(widened_q, scale, spot)
        if scaled is None:
            return widened_q
        if provenance is not None:
            pre_w = (pre_p90 - pre_p10) if (pre_p10 is not None and pre_p90 is not None) else None
            post_p10 = scaled.get("p10")
            post_p90 = scaled.get("p90")
            post_w = (post_p90 - post_p10) if (post_p10 is not None and post_p90 is not None) else None
            provenance["fv_width_scale"] = {
                "scale": scale,
                "pre_width": pre_w,
                "post_width": post_w,
            }
        return scaled
    except Exception as e:
        log.warning("_apply_width_scale failed (spot=%s): %s", spot, e)
        return widened_q


def _resolve_compat_industry(conn, symbol: str) -> str | None:
    """Resolve the symbol's GICS industry for the compat analyst_research row so
    the industry calibrator (assumptions_researcher._lookup_industry_growth_anchor
    → analyst_research.industry → industry_outlook) can resolve engine rows at
    cutover. Reads company_profiles first (the authoritative FMP-fed source),
    then symbol_enrichment. Each leaf read is savepoint-wrapped (both are legacy
    runtime tables that may be absent on a fresh DB → a bare missing-relation
    error would poison the shared PG transaction). Never raises → None on miss."""
    for tbl in ("company_profiles", "symbol_enrichment"):
        try:
            with conn.begin_nested():
                row = conn.execute(text(
                    f"SELECT industry FROM {tbl} "
                    "WHERE symbol = :s AND industry IS NOT NULL LIMIT 1"
                ), {"s": symbol.upper()}).fetchone()
            if row and row[0]:
                cleaned = str(row[0]).strip()
                if cleaned:
                    return cleaned
        except Exception as e:
            log.debug("_resolve_compat_industry(%s) %s miss: %s", symbol, tbl, e)
    return None


# ---------------------------------------------------------------------------
# P(beat sector) from the calibrated distribution
# ---------------------------------------------------------------------------

def _p_beat_sector(dist_quantiles: dict, spot: float | None,
                   p_exceed: dict | None) -> float:
    """The publishable probability the name BEATS its sector over the horizon,
    ∈ [0,1] (pre-calibration). Combines two blind-safe reads:

      - the FAIR-VALUE distribution vs spot: the fraction of the fair-value mass
        above spot (a positive fv-gap → likely outperformance). Approximated from
        the quantile ladder (p10<p50<p90) by locating spot in it.
      - the seats' aggregated growth p_exceed (does the name beat its own growth
        prior) as a mild tilt.

    This is the RAW probability the calibration layer then shrinks toward the
    baseline. Never raises."""
    q = dist_quantiles or {}
    p10, p50, p90 = q.get("p10"), q.get("p50"), q.get("p90")
    # locate spot within the fair-value quantile ladder → an approximate
    # P(fair_value > spot). If p50 is already above spot the name looks cheap.
    p_fv_above = 0.5
    if spot and spot > 0 and p50:
        # piecewise-linear CDF through (p10→0.10, p50→0.50, p90→0.90)
        pts = [(p10, 0.10), (p50, 0.50), (p90, 0.90)]
        pts = [(float(v), c) for v, c in pts if v is not None]
        pts.sort()
        # CDF(spot) = the mass BELOW spot → P(fv>spot) = 1 − CDF(spot)
        cdf = _interp_cdf(spot, pts)
        p_fv_above = 1.0 - cdf
    # seat growth tilt (mild): a strong growth p_exceed nudges the probability.
    # Use `is not None` — a legitimate 0.0 growth vote (all seats say the name
    # will NOT beat its growth prior) is the MOST bearish signal and must not be
    # dropped by a falsy-zero `or`.
    growth_p = None
    if isinstance(p_exceed, dict):
        growth_p = p_exceed.get("growth_y1")
        if growth_p is None:
            growth_p = p_exceed.get("growth_2_5")
    if growth_p is not None:
        try:
            gp = float(growth_p)
            # blend 75% fv-based, 25% growth tilt
            return max(0.0, min(1.0, 0.75 * p_fv_above + 0.25 * gp))
        except (TypeError, ValueError):
            pass
    return max(0.0, min(1.0, p_fv_above))


def _interp_cdf(x: float, pts: list[tuple[float, float]]) -> float:
    """Piecewise-linear CDF value at x through sorted (value, cum_prob) points.
    Below the first / above the last point the CDF is CLAMPED to the endpoint's
    cumulative probability (NOT extrapolated past it). Clamping (rather than the
    old ±0.05 nudge) avoids a spuriously over-confident ~0.95 beat probability
    for names whose spot sits outside [p10, p90] — the raw probability there is
    already at its most-extreme modeled value; extrapolating further is false
    precision the calibration layer shouldn't be handed."""
    if not pts:
        return 0.5
    if x <= pts[0][0]:
        return max(0.0, pts[0][1])   # e.g. p10 → CDF 0.10 (P(fv>spot) ≤ 0.90)
    if x >= pts[-1][0]:
        return min(1.0, pts[-1][1])  # e.g. p90 → CDF 0.90 (P(fv>spot) ≥ 0.10)
    for (v0, c0), (v1, c1) in zip(pts, pts[1:]):
        if v0 <= x <= v1 and v1 > v0:
            frac = (x - v0) / (v1 - v0)
            return c0 + frac * (c1 - c0)
    return 0.5


def _view_from_conviction(p_beat_pct: float) -> str:
    """P(beat sector) percent → the categorical view band."""
    if p_beat_pct >= _VIEW_POSITIVE_AT:
        return "POSITIVE"
    if p_beat_pct <= _VIEW_NEGATIVE_AT:
        return "NEGATIVE"
    return "NEUTRAL"


# ---------------------------------------------------------------------------
# run_symbol — the full pipeline for one symbol
# ---------------------------------------------------------------------------

def run_symbol(symbol: str, region: str = "us", *, conn=None,
               run_llm: bool = True, seed: int = 12345,
               n: int | None = None,
               exit_mult_scale: float | None = None,
               seats: list | None = None,
               spot_override: float | None = None) -> dict:
    """Run the whole engine for one symbol and RETURN the assembled object
    (the pipeline does NOT persist here — the batch runner persists). Steps:

      1. prior_assembler.build_distribution    (inversion-anchored prior + fv)
      2. forecast_seats.run_seats_for_symbol   (the 9 grader seats; the price-
         blind pack build + the leak-check backstop run INSIDE this, BEFORE any
         LLM seat sees the pack — refinement c)
      3. forecast_aggregator.aggregate         (posterior driver MC DCF)
      4. interval_calibration                  (underconfident cold-start)
      5. abstention.evaluate                   (regret-tracked gate)
      6. build the compat-adapter payload

    Returns a rich dict {ok, symbol, abstain, distribution, compat, ...}; never
    raises. When run_llm is False only the deterministic seats run (cheap smoke).

    `exit_mult_scale` (default None) is the `scales_off` VARIANT parameter: pass
    `1.0` to price this symbol with the per-sector terminal exit-multiple
    calibration disabled, leaving everything else identical. It is a parameter and
    not an env flip so both variants can be produced in ONE process, without
    moving the live product read and without a stored row being unable to say
    which setting produced it.

    **The seats do not depend on it.** Step 4 is price-blind by construction, so a
    variant pass reuses the same seat outputs and costs ZERO additional LLM spend
    — which is what makes running the variant on every anchor affordable. The
    parameter reaches the aggregator's second MC pass by riding on the prior, not
    by a second argument.

    `seats` (default None) INJECTS an already-computed seat vector and skips step
    4 entirely. This is what makes the variant free: the seats are the only paid
    step, and they are price-blind, so the published run's seats are valid for the
    variant by construction. Supplying seats computed for a DIFFERENT symbol or
    anchor would silently mis-pair a judgement with a company — so the only
    supported caller is `run_scales_off_variant`, which passes the seats from the
    run it is the variant OF."""
    from . import prior_assembler
    from . import forecast_seats
    from . import forecast_aggregator
    from . import interval_calibration
    from . import abstention

    sym = (symbol or "").strip().upper()
    now = datetime.now(timezone.utc)
    result: dict[str, Any] = {
        "ok": True, "symbol": sym, "region": region,
        "run_ts": now.isoformat(),
        "model_version": variant_model_version(exit_mult_scale),
        "abstain": False, "abstain_decision": None,
        "distribution": None, "compat": None,
        # Self-describing: a result that cannot say which variant produced it is
        # not comparable to one from the other variant. None = as published.
        "exit_mult_scale_variant": exit_mult_scale,
    }
    if not sym:
        return {**result, "ok": False, "reason": "no_symbol"}

    owns_conn = conn is None
    try:
        if owns_conn:
            conn = get_engine().connect()
    except Exception as e:
        log.debug("run_symbol(%s) connect failed: %s", sym, e)
        return {**result, "ok": False, "reason": "no_engine"}

    integrity_flags: list[str] = []
    leak_check = None
    try:
        # LEAK-CHECK ORDERING (refinement c): the price-blind leak-check backstop
        # (pack_leak_check.guard_pack_for_seats) runs INSIDE
        # run_seats_for_symbol (step 4) BEFORE any LLM seat consumes the pack —
        # that is the load-bearing invariant, and its result is surfaced back to
        # this pipeline via seats_res["leak_check"] (read at step 4 below) and
        # fed to the abstention gate. We deliberately do NOT re-build the pack +
        # re-run the Haiku leak-check here at the pipeline level: that would
        # DOUBLE the pack assembly + the Haiku leak-check spend per symbol across
        # the whole burn-in universe for no benefit (the seats redo both from
        # scratch anyway). The prior-abstain path (step 3) short-circuits before
        # seats run, where the leak-check is moot (we abstain regardless).

        # 3: inversion-anchored prior + the prior-only fair-value distribution.
        # apply_fix=True: this is the product write path — the rows produced here
        # land in analyst_research/analyst_rankings and are what a user reads. The
        # uncorrected inversion attributes a company's whole valuation premium to
        # revenue growth (no buyback channel, terminal multiple pinned), which
        # reads out as an implausible implied growth bar and a fair value far
        # below spot for premium names. Eval and journal callers of
        # build_distribution keep the default False so their recorded baselines
        # stay byte-identical, and the sealed forward-ledger seat never reaches
        # this path at all (it goes through assumption_formation.build_pit_kernel).
        _prior_kwargs = {
            "conn": conn, "n": n or _n_draws(), "seed": seed,
            "apply_fix": True, "exit_mult_scale": exit_mult_scale,
        }
        if spot_override is not None:
            _prior_kwargs["spot_override"] = spot_override
        prior_dist = prior_assembler.build_distribution(sym, region, **_prior_kwargs)
        prior = prior_dist.get("prior") if isinstance(prior_dist, dict) else None
        result["prior_distribution"] = {
            k: prior_dist.get(k) for k in
            ("invertible", "reason", "sector", "spot", "spot_source", "fair_value",
             "expected_return", "min_spread_frac", "spread_floored")
        } if isinstance(prior_dist, dict) else None

        if not prior_dist.get("ok") or not prior_dist.get("invertible"):
            # prior abstained — record the abstention (a valid outcome)
            decision = abstention.evaluate(
                symbol=sym, region=region, prior=prior or {},
                aggregate_result={}, leak_check=leak_check,
                integrity_flags=integrity_flags)
            result["abstain"] = True
            result["abstain_decision"] = decision
            result["reason"] = prior_dist.get("reason", "prior_not_invertible")
            return result

        spot = prior_dist.get("spot") or (prior or {}).get("spot")
        sector = prior_dist.get("sector")

        # 4: the price-blind grader seats. REUSED when the caller supplies them —
        # the whole reason a variant pass costs nothing. `seats_reused` is recorded
        # rather than inferred: a run that silently skipped the only paid step
        # should say so on its own face.
        if seats is not None:
            seats_res = {"seats": seats, "n_seats": len(seats),
                         "n_abstained": sum(1 for s in seats if s.get("abstained")),
                         "pack_content_hash": None, "reused": True}
        else:
            seats_res = forecast_seats.run_seats_for_symbol(
                sym, region, conn=conn, run_llm=run_llm)
        seats = seats_res.get("seats") or []
        result["seats_summary"] = {
            "n_seats": seats_res.get("n_seats"),
            "n_abstained": seats_res.get("n_abstained"),
            "pack_content_hash": seats_res.get("pack_content_hash"),
            "seats_reused": bool(seats_res.get("reused")),
        }
        # Persist the seats we JUST computed (gated by XE_SEATS_ENABLED) so the
        # per-seat calibration monitor has data — reuses the in-hand seats, with NO
        # re-run (the standalone seat-batch would re-invoke the LLM seats). Runs on
        # every path incl. abstain (the seats still voted). Fully guarded.
        # Thread the computed seats to persist_symbol, which writes them on the
        # COMMITTED write_conn — run_symbol computes on the read_conn, which the
        # batch (run_symbol_batch: read_conn + write_conn) never commits. Persisted
        # + gated (XE_SEATS_ENABLED) downstream so the calibration monitor has data.
        result["_seats"] = seats
        result["_seat_meta"] = {
            "symbol": sym, "region": region, "run_ts": now,
            "pack_content_hash": seats_res.get("pack_content_hash"),
        }
        if seats_res.get("leak_check") is not None:
            leak_check = seats_res.get("leak_check")
        # Surface the seats' leak-check abstain into the integrity flags: the
        # guard's abstain_recommended is reflected as every LLM seat abstaining
        # with reason "pack_leak_abstain" (run_seats_for_symbol's behavior). This
        # replaces the removed pipeline-level leak-check as the abstention-gate
        # integrity signal, without doubling the Haiku spend.
        if any(s.get("abstain_reason") == "pack_leak_abstain"
               for s in seats if s.get("seat_kind") == "llm"):
            integrity_flags.append("pack_leak_abstain")

        # 5: aggregate the seats → posterior driver MC DCF distribution.
        agg = forecast_aggregator.aggregate(
            sym, region, prior, seats, conn=conn,
            horizon_days=_LEDGER_HORIZON_DAYS, n=n or _n_draws(), seed=seed)

        if not agg.get("ok") or not agg.get("invertible"):
            decision = abstention.evaluate(
                symbol=sym, region=region, prior=prior, aggregate_result=agg,
                seats=seats, leak_check=leak_check,
                integrity_flags=integrity_flags)
            result["abstain"] = True
            result["abstain_decision"] = decision
            result["reason"] = agg.get("reason", "aggregate_failed")
            result["aggregate"] = agg
            return result

        # 6: calibration (cold-start underconfident). Widen the fair-value band +
        # compute the calibrated P(beat sector) → conviction.
        cal_map = interval_calibration.load_map(sector, _LEDGER_HORIZON_DAYS,
                                                conn=conn)
        raw_q = (agg.get("fair_value") or {}).get("quantiles") or {}
        widened_q = interval_calibration.widen_quantiles(raw_q, cal_map=cal_map)
        # Bound the FINAL published quantiles to a spot-relative band. The
        # cold-start underconfident widening above is applied AFTER the
        # aggregator's draw-level winsorization, so it can re-inflate the tails
        # past the band (a thin-margin levered name's p10 fell back toward $0).
        # This is the authoritative published-width control: it trims the
        # degenerate thin-margin/leverage + low-WACC tails uniformly while leaving
        # the median + normal names untouched (band is wide — a name can still be
        # worth 0.35×–3× its price, a −65%/+200% variant range).
        widened_q = _winsor_final_quantiles(widened_q, spot)

        # baseline for the logit-shrink = the scenario_prior seat's implied
        # P(beat) if present, else 0.50.
        baseline_p = _baseline_p_beat(seats)
        raw_p_beat = _p_beat_sector(widened_q, spot, agg.get("p_exceed"))
        cal = interval_calibration.calibrate_probability(
            raw_p_beat, baseline_p=baseline_p, cal_map=cal_map)
        p_beat_pct = round(float(cal["calibrated"]) * 100.0, 1)

        # 7: abstention gate (the calibrated distribution + widened band).
        agg_for_gate = dict(agg)
        agg_for_gate["fair_value"] = {"quantiles": widened_q,
                                      "mean": (agg.get("fair_value") or {}).get("mean")}
        cell_skill = _fetch_cell_skill_for_gate(conn, sector)
        decision = abstention.evaluate(
            symbol=sym, region=region, prior=prior,
            aggregate_result=agg_for_gate, seats=seats, cal_map=cal_map,
            cell_skill=cell_skill, leak_check=leak_check,
            integrity_flags=integrity_flags)

        # 7b: CONTESTED (soft-band seat disagreement) — publish, but widen the
        # published interval to honestly reflect the split (p50 fixed). Re-winsor
        # so the widened tails stay inside the spot-relative band.
        if decision.get("contested") and not decision.get("abstain"):
            widened_q = _apply_contested_widen(widened_q, decision)
            widened_q = _winsor_final_quantiles(widened_q, spot)

        # 7c: CONVERGENCE κ — the LAST re-centering of the published fair value
        # (A1). Applied AFTER winsor + the contested widen, so it is strictly
        # downstream of every source-level de-bias (exit-mult scale, ERP,
        # reversion, inversion anchoring). Default κ=1.0 → identity → the
        # published quantiles are byte-identical. Provenance recorded only when
        # κ != 1.0 (keeps the default output unchanged).
        kappa_prov: dict = {}
        widened_q = _apply_convergence_kappa(widened_q, spot, kappa_prov)

        # 7c': GAP CAP (roadmap D interim) — a per-name ADAPTIVE κ that clamps
        # ONLY the extreme fair-value gaps (|p50/spot-1| > cap), leaving moderate
        # names BYTE-IDENTICAL. Applied AFTER κ and BEFORE width: the cap moves the
        # center like κ, so width (which scales the spread around the capped
        # median) must come after. Default XE_FV_GAP_CAP unset/"0" → disabled →
        # byte-identical. Provenance recorded only when the cap engaged.
        gap_cap_prov: dict = {}
        widened_q = _apply_gap_cap(widened_q, spot, gap_cap_prov)

        # 7d: WIDTH SCALE (B) — the LAST spread adjustment of the published fair
        # value, applied right AFTER κ (κ translates the center preserving width;
        # this scales the spread preserving the κ-recentered median). Tuned by
        # COVERAGE (empirical ~80% target) — the published bands run wide, so a
        # scale<1 narrows the interval to un-inflate CRPS. Default scale=1.0 →
        # identity → byte-identical. Provenance recorded only when scale != 1.0.
        width_prov: dict = {}
        widened_q = _apply_width_scale(widened_q, spot, width_prov)

        # 7e: DEGENERATE-TARGET GUARD — the LAST look at the numbers a user will
        # actually read. The spot-relative winsor floor is a hard clamp, so a name
        # whose whole fair-value distribution sits below 0.35×spot has p10/p50
        # (and sometimes p90) mapped onto the floor: the published target reads
        # base==low with an upside of exactly −65%, or collapses to a single
        # point. That is a clamp constant, not a valuation — a collapsed target is
        # strictly worse than no target, so we ABSTAIN. This runs AFTER the
        # contested widen / κ / gap cap / width scale because each of those can
        # re-introduce a degeneracy the step-7 gate had cleared, and it is a
        # no-op on a genuinely deep-discount name whose band is actually wide
        # (p10 on the floor with p50 above it leaves base > low → publishes).
        degen_reason = _degenerate_target_reason(widened_q, spot)
        if degen_reason:
            detail = {"reason": degen_reason, "spot": spot,
                      "quantiles": dict(widened_q or {})}
            if decision.get("abstain"):
                # The step-7 gate runs the SAME detector on the pre-transform
                # quantiles, so it usually catches this first. Record the
                # canonical detail either way so downstream readers (the batch
                # health report, regret tracking) have one place to look.
                decision = dict(decision)
                decision["triggers"] = {**(decision.get("triggers") or {}),
                                        "degenerate_target": detail}
            else:
                log.info("degenerate published target for %s (%s): q=%s spot=%s "
                         "— abstaining instead of publishing", sym, degen_reason,
                         widened_q, spot)
                decision = _force_abstain(
                    decision, f"integrity:degenerate_target:{degen_reason}",
                    detail)

        # 8: assemble the distribution object + the compat payload.
        distribution = _build_distribution_object(
            sym, region, now, spot, sector, prior, prior_dist, agg,
            widened_q, cal, p_beat_pct)
        if exit_mult_scale is not None:
            # Re-tag AFTER assembly: the distribution object is what persistence
            # reads, and a variant row landing under the published model_version
            # would overwrite the thing it is supposed to be compared against.
            distribution["model_version"] = variant_model_version(exit_mult_scale)
            distribution["exit_mult_scale_variant"] = float(exit_mult_scale)
        if kappa_prov.get("fv_convergence"):
            distribution["fv_convergence"] = kappa_prov["fv_convergence"]
        if gap_cap_prov.get("fv_gap_cap"):
            distribution["fv_gap_cap"] = gap_cap_prov["fv_gap_cap"]
        if width_prov.get("fv_width_scale"):
            distribution["fv_width_scale"] = width_prov["fv_width_scale"]
        # Phase 4 (ship-dark, additive): attach bear/base/bull scenarios (+
        # falsifier triggers) and the narrated brief for PUBLISHED names only —
        # both are moot on an abstain and cost real compute/LLM, so we skip them
        # there. Each is independently flag-gated inside _enrich_phase4, so
        # burn-in (all Phase-4 flags off) is unchanged.
        if not decision.get("abstain"):
            _enrich_phase4(distribution, agg, conn=conn, run_llm=run_llm,
                           seed=seed, n=n or _n_draws())
        result["distribution"] = distribution

        if decision.get("abstain"):
            result["abstain"] = True
            result["abstain_decision"] = decision
            # still surface the (uncertain) distribution for diagnostics, but the
            # compat adapter publishes an abstention view (NEUTRAL, low conviction).
            result["compat"] = _build_compat_row(
                sym, region, now, spot, sector, distribution, cal,
                abstained=True, decision=decision)
            return result

        result["abstain_decision"] = decision
        result["compat"] = _build_compat_row(
            sym, region, now, spot, sector, distribution, cal,
            abstained=False, decision=decision)
        return result
    except Exception as e:
        log.warning("run_symbol(%s) failed: %s", sym, e)
        return {**result, "ok": False, "error": str(e)}
    finally:
        if owns_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _baseline_p_beat(seats: list[dict]) -> float:
    """The scenario_prior seat's implied P(beat) → the calibration baseline the
    cold-start logit-shrink pulls toward. Falls back to 0.50."""
    for s in seats or []:
        if s.get("seat_id") == "seat_scenario_prior" and not s.get("abstained"):
            p = (s.get("p_exceed") or {}).get("growth_y1")
            if p is not None:
                try:
                    return max(0.05, min(0.95, float(p)))
                except (TypeError, ValueError):
                    pass
    return 0.50


def _fetch_cell_skill_for_gate(conn, sector) -> dict[str, dict]:
    """Read the engine's own cell skill (for the below-naive abstain trigger).
    Uses the aggregator's helper. Never raises → {}."""
    try:
        from . import forecast_aggregator
        return forecast_aggregator._fetch_cell_skill(conn, sector, _LEDGER_HORIZON_DAYS)
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Distribution object + variant_perception
# ---------------------------------------------------------------------------

def _build_distribution_object(symbol, region, now, spot, sector, prior,
                               prior_dist, agg, widened_q, cal, p_beat_pct) -> dict:
    """The calibrated distribution + decomposition + variant perception. This is
    what the ledger + forecast_distributions + compat adapter all read."""
    p50 = widened_q.get("p50")
    upside = None
    if p50 and spot and spot > 0:
        upside = round(p50 / spot - 1.0, 4)
    # variant_perception = the fv-vs-spot gap (the damped base-rate reversion of
    # the market-implied drivers — Phase 2.1's honest variant signal).
    variant = _variant_perception(symbol, spot, p50, prior, prior_dist)
    # the prior-only expected-return decomposition travels through for the brief
    decomp = (prior_dist.get("expected_return")
              if isinstance(prior_dist, dict) else None)
    return {
        "symbol": symbol, "region": region, "run_ts": now.isoformat(),
        "model_version": MODEL_VERSION, "sector": sector, "spot": spot,
        "wacc": (prior or {}).get("wacc"),
        # The HEADLINE fair value is the MEDIAN (p50), NOT the mean: the MC-DCF
        # fair-value MEAN shifts convexly with driver dispersion (wider driver sd
        # → higher mean via 1/(wacc−g) convexity), so it would leak "dispersion
        # widens variance not mean" back into the headline. p50 is robust to that
        # convexity. `mean` is retained as a DIAGNOSTIC only — view/conviction/
        # target_range/upside all read the quantiles (p10/p50/p90), never mean.
        "fair_value": {"quantiles": widened_q,
                       "mean": (agg.get("fair_value") or {}).get("mean")},
        "raw_quantiles": (agg.get("fair_value") or {}).get("quantiles"),
        "upside_pct": upside,
        "p_beat_sector_pct": p_beat_pct,
        "calibration": cal,
        "variant_perception": variant,
        "expected_return": decomp,
        "posteriors": agg.get("posteriors"),
        "p_exceed": agg.get("p_exceed"),
        "fundamental_path": agg.get("fundamental_path"),
        "n_seats_used": agg.get("n_seats_used"),
        "n_seats_abstained": agg.get("n_seats_abstained"),
        "cohort_key": (prior or {}).get("cohort_key"),
    }


def _scenarios_enabled() -> bool:
    return os.getenv("XE_SCENARIOS_ENABLED", "0").lower() in ("1", "true", "yes")


def _narrator_enabled() -> bool:
    return os.getenv("XE_NARRATOR_ENABLED", "0").lower() in ("1", "true", "yes")


def _enrich_phase4(distribution: dict, agg: dict, *, conn, run_llm: bool,
                   seed: int, n: int) -> None:
    """Attach Phase-4 product layers onto the (published) distribution IN PLACE:

      distribution["scenarios"] — bear/base/bull quantile slices + triggers
                                  (deterministic; XE_SCENARIOS_ENABLED)
      distribution["narrative"] — the narrated brief (one Sonnet call over the
                                  LOCKED object; XE_NARRATOR_ENABLED + run_llm)

    Each is independently gated + fully guarded — a failure in one never touches
    the other or the locked numbers. Never raises."""
    # scenarios FIRST — the narrator's context + number-validator both consume
    # the scenario fair values/thresholds, so they must exist before narrate().
    if _scenarios_enabled():
        try:
            from . import scenario_cluster
            sc = scenario_cluster.cluster_scenarios(
                distribution, agg.get("posterior_prior"),
                conn=conn, seed=seed, n=n)
            if sc.get("ok"):
                distribution["scenarios"] = sc.get("scenarios")
        except Exception as e:
            log.warning("_enrich_phase4 scenarios(%s) failed: %s",
                        distribution.get("symbol"), e)
    if _narrator_enabled() and run_llm:
        try:
            from . import narrator
            nar = narrator.narrate(distribution, run_llm=run_llm)
            distribution["narrative"] = nar
        except Exception as e:
            log.warning("_enrich_phase4 narrate(%s) failed: %s",
                        distribution.get("symbol"), e)


def _cohort_label(prior: dict | None) -> str:
    """Human-readable cohort phrase for the variant prose from the raw cohort_key
    (e.g. 'Technology|sd9|gq1' → 'large-cap Technology names') — the key must never
    surface verbatim to a user. Falls back to 'its cohort'."""
    key = (prior or {}).get("cohort_key")
    if not key or not isinstance(key, str):
        return "its cohort"
    parts = [p.strip() for p in key.split("|")]
    sector = parts[0] if parts and parts[0] else None
    size = None
    for p in parts[1:]:
        if p.startswith("sd"):
            try:
                d = int(p[2:])
                size = "large-cap" if d >= 8 else ("mid-cap" if d >= 4 else "small-cap")
            except ValueError:
                pass
    if not sector or sector.upper() in ("GLOBAL", "ALL", ""):
        return "its cohort"
    return f"{size} {sector} names" if size else f"comparable {sector} names"


def _variant_perception(symbol, spot, p50, prior, prior_dist) -> str:
    """One sentence: how far the base-rate-plausible fair value sits from the
    market price, and which way. The fv-vs-spot gap is the damped base-rate
    reversion of the market-implied drivers (Phase 2.1). Deterministic."""
    if not (p50 and spot and spot > 0):
        return ("The market-implied drivers could not be re-anchored to a "
                "base-rate-plausible fair value for this name.")
    gap = p50 / spot - 1.0
    pct = abs(round(gap * 100.0))
    cohort = _cohort_label(prior)
    if gap > 0.05:
        lean = (f"Base-rate-plausible drivers imply a fair value ~{pct}% ABOVE "
                f"the current price — the market appears to under-price this "
                f"name's forward path relative to {cohort}.")
    elif gap < -0.05:
        lean = (f"Base-rate-plausible drivers imply a fair value ~{pct}% BELOW "
                f"the current price — the market appears to extrapolate a "
                f"forward path richer than {cohort} historically sustains.")
    else:
        lean = ("The market price sits within ~5% of the base-rate-plausible "
                "fair value — the implied drivers are consistent with the "
                "cohort's history (no strong variant view).")
    return lean


def _contested_widen_max() -> float:
    """Max extra fractional widening of the p10..p90 spread for a CONTESTED name
    (seat IQR in the soft band). Applied at the hard boundary; scaled to 0 at the
    soft onset. 0.35 → up to 1.35× the spread."""
    try:
        return max(0.0, float(os.getenv("XE_CONTESTED_WIDEN_MAX", "0.35")))
    except ValueError:
        return 0.35


def _apply_contested_widen(q: dict, decision: dict) -> dict:
    """The seats are CONTESTED (soft-band disagreement) → we PUBLISH rather than
    abstain, but the interval must honestly reflect the disagreement. Widen p10/p90
    AWAY from p50 by a factor that scales with how far the seat IQR sits into the
    soft band (0 at the onset, _contested_widen_max() at the hard boundary). p50 is
    held FIXED — direction / upside / view / conviction are unchanged; only the
    honest width grows. Never raises → returns q untouched on any problem."""
    try:
        p10, p50, p90 = q.get("p10"), q.get("p50"), q.get("p90")
        if not (p10 and p50 and p90 and p50 > 0):
            return q
        det = ((decision or {}).get("triggers") or {}).get("seats_contested") or {}
        iqr = float(det.get("iqr") or 0.0)
        soft = float(det.get("soft_threshold") or 3.0)
        hard = float(det.get("hard_threshold") or 5.0)
        frac = 0.0 if hard <= soft else max(0.0, min(1.0, (iqr - soft) / (hard - soft)))
        factor = 1.0 + _contested_widen_max() * frac
        out = dict(q)
        out["p10"] = max(0.01 * p50, p50 - (p50 - p10) * factor)
        out["p90"] = p50 + (p90 - p50) * factor
        return out
    except Exception:
        return q


# ---------------------------------------------------------------------------
# THE COMPATIBILITY ADAPTER — the analyst_rankings/analyst_research payload
# ---------------------------------------------------------------------------

def _build_compat_row(symbol, region, now, spot, sector, distribution, cal,
                      *, abstained: bool, decision: dict | None) -> dict:
    """Build the compat payload the adapter persists into analyst_rankings +
    analyst_research under model_version='expectations_engine:v1', in the EXACT
    shape the existing readers query.

    Mapping (from the calibrated distribution):
      view       = P(beat sector) band (≥60 POS / ≤40 NEG / else NEU)
      conviction = calibrated P × 100  (0-100 int)
      target_range = {low: p10, base: p50, high: p90}
      upside_pct = p50/spot − 1
      variant_perception + thesis_json.checklist = renderable diagnostics
    An ABSTENTION publishes NEUTRAL + a low conviction + the abstain reasons so
    the surface shows an honest 'no confident call' rather than a fabricated
    number — and, since 'no confident call' has to mean no NUMBER either, an
    abstained (or degenerate) row carries target_range=None / upside_pct=None and
    a blanked stress_summary. The suppressed quantiles are kept under
    checklist.suppressed_target for diagnostics; the frontend already treats a
    null target_range/upside_pct as 'no target' (the same shape the tier-3
    entitlement scrub produces)."""
    q = (distribution.get("fair_value") or {}).get("quantiles") or {}
    p10, p50, p90 = q.get("p10"), q.get("p50"), q.get("p90")
    p25, p75 = q.get("p25"), q.get("p75")   # the fuller grid → MC probability curve
    # `is None` — a legitimate 0.0 P(beat sector) is the MOST bearish call and
    # must map to NEGATIVE/low-conviction, not be flipped to NEUTRAL/50 by a
    # falsy-zero `or`.
    _pbs = distribution.get("p_beat_sector_pct")
    p_beat_pct = 50.0 if _pbs is None else float(_pbs)
    upside = distribution.get("upside_pct")

    # CONTESTED (soft seat disagreement): we PUBLISH but flag it low-conviction +
    # wide. view/conviction stay as computed (they encode P(beat sector) direction);
    # the "low conviction" signal is the widened band + this badge, NOT a mangled
    # conviction number (capping a confident-bearish P(beat) would misrepresent it).
    contested = bool((decision or {}).get("contested")) and not abstained
    if abstained:
        view = "NEUTRAL"
        # conviction collapses toward 50 (no confident directional call)
        conviction = 50
        thesis = ("Expectations Engine abstained on this name — "
                  + _abstain_summary(decision))
    else:
        view = _view_from_conviction(p_beat_pct)
        conviction = int(round(p_beat_pct))
        thesis = distribution.get("variant_perception") or ""
        if contested:
            thesis = (thesis + " — Contested: the blind graders genuinely disagree "
                      "on this name, so treat this as a low-conviction, wide-range "
                      "read (both sides are live).").strip()

    # the target_range shape the existing readers expect: {low, base, high}
    target_range = {"low": p10, "base": p50, "high": p90}

    # SUPPRESSION — an abstained row, or one whose quantiles degenerated against
    # the spot-relative clamp, must not publish ANY number. Nulling target_range
    # alone is not enough: the published headline price is read from
    # checklist.stress_summary.expected_price, so that block is blanked too. The
    # raw quantiles move to checklist.suppressed_target so diagnostics (and the
    # telemetry that found this bug) can still see what was withheld and why.
    # Behind the same kill-switch as the rest of the guard, so
    # XE_DEGENERATE_TARGET_GUARD=0 restores the pre-fix payload in full —
    # including the (incoherent) "we abstained, and here is a precise target".
    degen_reason = _degenerate_target_reason(q, spot)
    suppressed = _degenerate_target_guard_enabled() and (
        bool(abstained) or degen_reason is not None)
    suppressed_target = None
    stress_summary = {
        "fair_value_p10": p10, "fair_value_p25": p25, "fair_value_p50": p50,
        "fair_value_p75": p75, "fair_value_p90": p90,
        "expected_price": p50, "spot": spot,
    }
    if suppressed:
        suppressed_target = {
            "reason": degen_reason or "abstained",
            "target_range": target_range,
            "quantiles": {"p10": p10, "p25": p25, "p50": p50,
                          "p75": p75, "p90": p90},
            "upside_pct": upside, "spot": spot,
        }
        target_range = None
        upside = None
        stress_summary = {
            "fair_value_p10": None, "fair_value_p25": None,
            "fair_value_p50": None, "fair_value_p75": None,
            "fair_value_p90": None,
            "expected_price": None, "spot": spot,
            "suppressed_reason": degen_reason or "abstained",
        }

    checklist = {
        # THE HORIZON THIS VERDICT'S CLAIM IS MADE OVER.
        #
        # The view is P(beat sector) banded (>=60 POSITIVE / <=40 NEGATIVE), and that
        # probability is computed from the aggregator's distribution built at
        # `_LEDGER_HORIZON_DAYS`. So the claim has always been a dated, benchmark-
        # relative one — it was simply never written down, which made all 449 stored
        # XE verdicts look undated and therefore unscoreable. (Measured 2026-08-22:
        # 0/449 carried any horizon, against lead_analyst:v1 at 62/69.)
        #
        # NOT `time_to_catalyst_days`. That is the Lead Analyst's per-name judgement
        # about WHEN a catalyst lands; this is the horizon the claim is EVALUATED
        # over. Overloading one key with both would make the two engines' rows look
        # comparable when they are answering different questions.
        "claim_horizon_days": _LEDGER_HORIZON_DAYS,
        "claim_horizon_basis": "xe_ledger_horizon",
        "claim_reference": "sector",
        # the renderable diagnostics the frontend already reads
        "variant_perception": distribution.get("variant_perception"),
        "expected_return": distribution.get("expected_return"),
        "stress_summary": stress_summary,
        # The "frame" — the engine's valuation archetype (analogous to the LA's
        # select_framework): the base-rate cohort it scored against + the method.
        "frame": {
            "cohort": _cohort_label({"cohort_key": distribution.get("cohort_key")}),
            "sector": sector,
            "method": ("Base-rate-anchored reverse-DCF"
                       if not abstained else "Abstained — no confident method"),
        },
        "driver_posteriors": distribution.get("posteriors"),
        "p_exceed": distribution.get("p_exceed"),
        "fundamental_path": distribution.get("fundamental_path"),
        "calibration": {
            "method": (cal or {}).get("method"),
            "is_cold_start": (cal or {}).get("is_cold_start"),
            "raw_p_beat": (cal or {}).get("raw"),
            "calibrated_p_beat": (cal or {}).get("calibrated"),
            "baseline_p": (cal or {}).get("baseline"),
        },
        "p_beat_sector_pct": p_beat_pct,
        "n_seats_used": distribution.get("n_seats_used"),
        "engine": "expectations_engine:v1",
        # Phase 4 product layers (None when their flags are off → the frontend
        # renders numbers-only / no chips, which is a valid state).
        "scenarios": distribution.get("scenarios"),
        "narrative": distribution.get("narrative"),
        "abstained": bool(abstained),
        "abstain_reasons": (decision or {}).get("reasons") if abstained else None,
        # CONTESTED: published (not abstained) but the graders are split — the
        # frontend renders a low-conviction/"evidence is split" badge over the
        # (widened) band instead of a blank card.
        "contested": bool(contested),
        "contested_reasons": (decision or {}).get("soft_flags") if contested else None,
        "contested_detail": (((decision or {}).get("triggers") or {}).get("seats_contested")
                             if contested else None),
        # What was withheld and why (diagnostics only — never a published target).
        "target_suppressed": bool(suppressed),
        "target_suppressed_reason": (degen_reason or "abstained") if suppressed else None,
        "suppressed_target": suppressed_target,
    }

    risks_list: list[str] = []
    if abstained and decision:
        risks_list = [f"Abstained: {r}" for r in (decision.get("reasons") or [])]

    return {
        "symbol": symbol, "region": region, "run_ts": now,
        "model_version": MODEL_VERSION,
        "view": view, "conviction": conviction,
        "upside_pct": upside,
        "target_range": target_range,
        "variant_perception": distribution.get("variant_perception"),
        "thesis": thesis,
        "risks": "\n".join(f"- {r}" for r in risks_list) if risks_list else "",
        "checklist": checklist,
        "spot": spot, "sector": sector,
    }


def _sanitize_compat_target(compat: dict) -> dict:
    """PERSISTENCE-TIME GUARD — the last thing between a degenerate target and
    the product tables. Returns a copy of `compat` with target_range/upside_pct
    (and the stress_summary the frontend reads the headline price from) nulled
    whenever the {low, base, high} shape is an artifact rather than a valuation:

      * base == low   (the spot-relative floor bound on p10 AND p50)
      * low == base == high (the whole range collapsed to one point)
      * base sitting exactly on 0.35x / 3.00x spot (upside_pct pinned to the
        clamp, e.g. exactly -0.6500)

    `run_symbol` already routes these to abstention at step 7e, so in the normal
    flow this is a no-op. It exists because analyst_research/analyst_rankings are
    read UNFILTERED by seven live surfaces: any future caller of
    persist_compat_rows — a backfill, a repair script, a new entry point — gets
    the same protection without having to remember it. Never raises; on any
    unexpected error the payload is returned untouched (the pipeline guard has
    already run)."""
    try:
        if not isinstance(compat, dict):
            return compat
        tr = compat.get("target_range")
        if not isinstance(tr, dict):
            return compat
        q = {"p10": tr.get("low"), "p50": tr.get("base"), "p90": tr.get("high")}
        reason = _degenerate_target_reason(q, compat.get("spot"))
        if not reason:
            return compat
        log.warning("persist guard: refusing degenerate target for %s (%s): %s",
                    compat.get("symbol"), reason, tr)
        out = dict(compat)
        out["target_range"] = None
        out["upside_pct"] = None
        checklist = dict(out.get("checklist") or {})
        checklist["target_suppressed"] = True
        checklist["target_suppressed_reason"] = reason
        checklist.setdefault("suppressed_target", {
            "reason": reason, "target_range": tr,
            "upside_pct": compat.get("upside_pct"), "spot": compat.get("spot"),
        })
        ss = checklist.get("stress_summary")
        if isinstance(ss, dict):
            ss = dict(ss)
            for k in ("fair_value_p10", "fair_value_p25", "fair_value_p50",
                      "fair_value_p75", "fair_value_p90", "expected_price"):
                ss[k] = None
            ss["suppressed_reason"] = reason
            checklist["stress_summary"] = ss
        out["checklist"] = checklist
        return out
    except Exception as e:
        log.warning("_sanitize_compat_target failed (%s): %s",
                    (compat or {}).get("symbol"), e)
        return compat


def _abstain_summary(decision: dict | None) -> str:
    if not decision:
        return "reason unavailable."
    reasons = decision.get("reasons") or []
    return (", ".join(reasons[:4]) or "no confident call") + "."


# ---------------------------------------------------------------------------
# Persistence — ledger + forecast_distributions + the COMPAT rows
# ---------------------------------------------------------------------------

def _persist_ledger(conn, distribution: dict) -> bool:
    """Write the calibrated fair-value distribution as scoreable ledger row(s)
    (price_quantiles, model_version='expectations_engine:v1') — one row per
    horizon in XE_LEDGER_HORIZONS (E0.3; default "365" == the original single
    365d row, byte-identical). Idempotent per (symbol, source, object, horizon,
    day) — horizon_days is part of the ledger's unique key, so multiple horizons
    coexist natively. Each horizon's write is independently savepoint-wrapped.
    Returns True when at least one row was written."""
    q = (distribution.get("fair_value") or {}).get("quantiles") or {}
    if not (q.get("p10") and q.get("p50") and q.get("p90")):
        return False
    # The distribution's OWN tag wins, so an exit-multiple variant lands as its
    # own scoreable seat instead of overwriting the published one. Absent (every
    # existing caller) it is MODEL_VERSION — byte-identical.
    model_version = distribution.get("model_version") or MODEL_VERSION
    sym = distribution["symbol"]
    region = distribution.get("region", "us")
    run_ts = distribution.get("run_ts")
    spot = distribution.get("spot")
    from datetime import timedelta
    run_dt = common._to_dt(run_ts)
    payload = {
        "quantiles": {"p10": q["p10"], "p50": q["p50"], "p90": q["p90"]},
        "basis": "calibrated_seat_aggregate",
        "p_beat_sector_pct": distribution.get("p_beat_sector_pct"),
        "variant_perception": distribution.get("variant_perception"),
        "expected_return": distribution.get("expected_return"),
    }
    wrote_any = False
    snap: dict | None = None
    snap_loaded = False  # fetch the consensus snapshot once, lazily (only when
    #                      at least one horizon actually needs a write — keeps
    #                      the all-deduped re-run as cheap as before)
    for horizon_days in _ledger_horizons():
        resolve_at = run_dt + timedelta(days=horizon_days)
        try:
            with conn.begin_nested():
                if common.ledger_row_exists(conn, symbol=sym, region=region,
                                            model_version=model_version,
                                            object_type="price_quantiles",
                                            horizon_days=horizon_days,
                                            since=common._day_start(run_ts)):
                    continue
                if not snap_loaded:
                    snap = common.consensus_snapshot(conn, sym, region, run_ts)
                    snap_loaded = True
                if common.insert_ledger_row(
                        conn, symbol=sym, region=region, run_ts=run_ts,
                        model_version=model_version, object_type="price_quantiles",
                        payload=payload, horizon_days=horizon_days,
                        resolve_at=resolve_at, consensus_snapshot_json=snap or None,
                        spot_at_publish=spot):
                    wrote_any = True
        except Exception as e:
            log.warning("_persist_ledger(%s @ %sd) rolled back: %s",
                        sym, horizon_days, e)
    return wrote_any


def _persist_fundamental_ledger(conn, distribution: dict) -> int:
    """E0.3 — journal the engine's forward FUNDAMENTAL view as scoreable
    forecast_ledger rows (object_type='fundamental_path'): one row metric='eps'
    + one row metric='revenue', each with ABSOLUTE per-quarter quantiles in the
    EXACT payload shape forecast_resolver._score_fundamental_path scores
    ({"metric", "quarters": [{"period_end", "p10", "p50", "p90"}, ...]}).
    Quarterly resolution (earnings prints) instead of waiting 365d — the fast
    clean feedback loop. SHIP-DARK: gated by XE_LEDGER_FUNDAMENTAL_PATH
    (default OFF). Savepoint-wrapped per row; never raises. Returns the count
    of rows written.

    UNIT CONTRACT (the 100x-class lesson — why the Vincentized relative path is
    NOT consumed numerically): the seats' fundamental_path is only loosely
    specified ("RELATIVE/normalized ... e.g. y/y revenue growth %, or a
    normalized index" — forecast_seats._SEAT_SCHEMA/_normalize_fundamental_path)
    with NO unit tag: percent-vs-fraction is unresolvable, the metric (revenue
    growth vs EPS) is unpinned, and y/y growth needs a same-quarter-year-ago
    base that was never frozen. Converting it to absolute dollars would be a
    guess. Instead the absolute path is derived through a VERIFIED unit chain:

      base    = the publish-time-frozen per-quarter consensus vintage
                (common.consensus_snapshot → eps_forward_periods
                [{period_end, eps_est_mean, rev_est_mean}]) — absolute $, true
                fiscal period_end dates (this also answers the fiscal-calendar
                question exactly: the dates are the company's own consensus
                fiscal periods, which is what the resolver's ±45d matcher joins
                against), and the SAME frozen object the resolver's consensus
                baseline reads — a fair skill comparison by construction.
      tilt    = the engine's posterior year-1 growth vs its prior
                (distribution.posteriors.growth_y1 {mean, sd, prior_mean}) —
                FRACTION units verified end-to-end (prior_assembler:
                ntm/rev0 − 1, clamped; aggregator: notch-shifted, sd widened).
                The seats' evidence enters exactly here (their notches moved
                the posterior mean; their disagreement widened the sd), so the
                journaled path encodes the engine's differentiated view rather
                than restating consensus.
      quarter k (1..N): value_q(k) = base_k × ((1+g_q)/(1+g_prior))^(k/4)
                for g_q ∈ {mean − z·sd, mean, mean + z·sd}, z = Z_10_90; the
                three values are sorted after computing (a negative-EPS base
                flips the order under multiplication). For EPS the same revenue
                tilt is applied — an explicit consensus-margin-pass-through
                assumption recorded in the payload's normalization block.

    The raw Vincentized relative path is attached to the payload for AUDIT ONLY.
    Journaling is conditioned on the aggregate carrying a non-empty
    fundamental_path (the seats did express a quarterly view — spec contract).

    KEY DISAMBIGUATION: the ledger's unique key is (symbol, region,
    model_version, object_type, horizon_days, run_ts) — two same-run rows with
    object_type='fundamental_path' would collide (insert_ledger_row is ON
    CONFLICT DO NOTHING → the revenue row would be SILENTLY dropped, the
    rows_written:0 signature). Minimal fix: the revenue row's horizon_days is
    offset by +1 day. resolve_at stays the true expected-print date for both;
    horizon_days on fundamental rows is informational (the resolver scores on
    payload period_ends + resolve_at, never horizon_days)."""
    if not _ledger_fundamental_enabled():
        return 0
    rel_path = distribution.get("fundamental_path") or []
    if not rel_path:
        return 0  # the seats expressed no quarterly view — nothing to journal
    posteriors = distribution.get("posteriors") or {}
    g = posteriors.get("growth_y1") or {}
    try:
        g_mean = float(g["mean"])
        g_prior = float(g.get("prior_mean", g["mean"]))
        g_sd = max(0.0, float(g.get("sd") or 0.0))
    except (KeyError, TypeError, ValueError):
        return 0
    if (1.0 + g_prior) <= 0.05:
        return 0  # degenerate prior — no sane tilt ratio
    sym = distribution["symbol"]
    region = distribution.get("region", "us")
    run_ts = distribution.get("run_ts")
    spot = distribution.get("spot")
    from datetime import timedelta
    from .scoring import Z_10_90
    run_dt = common._to_dt(run_ts) or datetime.now(timezone.utc)
    try:
        # savepoint: consensus_snapshot swallows SQL errors internally, which on
        # Postgres would poison the enclosing transaction for every later write
        with conn.begin_nested():
            snap = common.consensus_snapshot(conn, sym, region, run_ts)
    except Exception as e:
        log.debug("_persist_fundamental_ledger(%s) snapshot failed: %s", sym, e)
        return 0
    periods = [p for p in (snap.get("eps_forward_periods") or [])
               if isinstance(p, dict) and p.get("period_end")]
    if not periods:
        return 0  # no publish-time-frozen absolute base → no absolute path
    periods = periods[:_FUNDAMENTAL_MAX_QUARTERS]

    written = 0
    for metric, field in (("eps", "eps_est_mean"), ("revenue", "rev_est_mean")):
        quarters: list[dict] = []
        for k, p in enumerate(periods, start=1):
            try:
                base = float(p[field])
            except (KeyError, TypeError, ValueError):
                continue
            # ANNUAL growth tilt compounded over the ACTUAL time from the run
            # date to this period's fiscal end. Consensus period spacing varies
            # by name (FMP serves quarterly for some, annual for others — e.g.
            # AAPL's are annual FY-end), so a fixed k/4 exponent under-applies
            # the engine's differentiated view for annual-period names. Deriving
            # t from the real year-fraction is correct for BOTH spacings; falls
            # back to k/4 only if the period_end is unparseable.
            _pe = common._to_dt(str(p.get("period_end"))[:10])
            if _pe is not None:
                t = max(0.0, (_pe.date() - run_dt.date()).days / 365.0)
            else:
                t = k / 4.0
            vals = []
            for g_q in (g_mean - Z_10_90 * g_sd, g_mean, g_mean + Z_10_90 * g_sd):
                # clamp the growth numerator away from <=0 so an extreme sd
                # can't produce a negative/complex power base
                vals.append(base * ((max(0.02, 1.0 + g_q) / (1.0 + g_prior)) ** t))
            vals.sort()  # negative-EPS bases flip the order under multiplication
            quarters.append({"period_end": str(p["period_end"])[:10],
                             "p10": round(vals[0], 6), "p50": round(vals[1], 6),
                             "p90": round(vals[2], 6)})
        if not quarters:
            continue
        last_pe = common._to_dt(quarters[-1]["period_end"])
        if last_pe is None:
            continue
        resolve_at = last_pe + timedelta(days=_FUNDAMENTAL_REPORT_LAG_DAYS)
        # date-level horizon (stable across same-day re-runs → the day-dedup
        # below can't be defeated by an intraday .days truncation flip)
        horizon_days = max(1, (resolve_at.date() - run_dt.date()).days)
        if metric == "revenue":
            horizon_days += 1  # the key-disambiguation offset (see docstring)
        payload = {
            "metric": metric,
            "quarters": quarters,
            "basis": "consensus_vintage_x_posterior_growth_tilt",
            "normalization": {
                # audit trail: every input of the relative→absolute conversion
                "base_source": f"consensus_snapshot.eps_forward_periods.{field}",
                "growth_posterior": {"mean": g_mean, "sd": g_sd,
                                     "prior_mean": g_prior},
                "tilt_ratio_ntm": round((1.0 + g_mean) / (1.0 + g_prior), 6),
                "z_10_90": Z_10_90,
                **({"eps_margin_assumption": "consensus_pass_through"}
                   if metric == "eps" else {}),
            },
            # AUDIT ONLY — unit-ambiguous, never consumed numerically (see the
            # UNIT CONTRACT note above)
            "relative_path_vincentized": rel_path,
        }
        try:
            with conn.begin_nested():
                if common.ledger_row_exists(conn, symbol=sym, region=region,
                                            model_version=MODEL_VERSION,
                                            object_type="fundamental_path",
                                            horizon_days=horizon_days,
                                            since=common._day_start(run_ts)):
                    continue
                if common.insert_ledger_row(
                        conn, symbol=sym, region=region, run_ts=run_ts,
                        model_version=MODEL_VERSION,
                        object_type="fundamental_path", payload=payload,
                        horizon_days=horizon_days, resolve_at=resolve_at,
                        consensus_snapshot_json=snap or None,
                        spot_at_publish=spot):
                    written += 1
        except Exception as e:
            log.warning("_persist_fundamental_ledger(%s/%s) rolled back: %s",
                        sym, metric, e)
    return written


def _persist_forecast_distribution(conn, distribution: dict) -> bool:
    """Write a forecast_distributions row for the calibrated engine output
    (model_version='expectations_engine:v1'). Reuses the Phase-2 table + its
    once-per-day replace. Savepoint-wrapped; bools bound as bool. Returns True."""
    q = (distribution.get("fair_value") or {}).get("quantiles") or {}
    sym = distribution["symbol"]
    region = distribution.get("region", "us")
    run_ts = distribution.get("run_ts")
    er = distribution.get("expected_return") or {}
    params = {
        "sym": sym, "reg": region, "rts": run_ts, "mv": MODEL_VERSION,
        "spot": distribution.get("spot"), "wacc": distribution.get("wacc"),
        "inv": True, "reason": None,
        "sector": distribution.get("sector"), "ck": distribution.get("cohort_key"),
        "nd": None, "seed": None,
        "p10": q.get("p10"), "p25": q.get("p25"), "p50": q.get("p50"),
        "p75": q.get("p75"), "p90": q.get("p90"),
        "mean": (distribution.get("fair_value") or {}).get("mean"),
        "er50": er.get("fv_gap_annualized"), "carry": er.get("carry"),
        "fund": er.get("fundamental"), "rer": er.get("rerating"),
        "iv": None, "msf": None, "floored": False,
        "pj": json.dumps({"posteriors": distribution.get("posteriors"),
                          "p_exceed": distribution.get("p_exceed"),
                          "calibration": distribution.get("calibration")},
                         default=str),
        "dj": json.dumps({"quantiles": q,
                          "mean": (distribution.get("fair_value") or {}).get("mean"),
                          "raw_quantiles": distribution.get("raw_quantiles")},
                         default=str),
        "payload": json.dumps({k: distribution.get(k) for k in (
            "fair_value", "expected_return", "spot", "sector", "cohort_key",
            "p_beat_sector_pct", "variant_perception", "upside_pct",
            "fundamental_path", "calibration")}, default=str),
    }
    try:
        with conn.begin_nested():
            conn.execute(text(
                "DELETE FROM forecast_distributions WHERE symbol = :sym "
                "AND region = :reg AND model_version = :mv "
                "AND run_ts >= :d0 AND run_ts <= :d1"
            ), {"sym": sym, "reg": region, "mv": MODEL_VERSION,
                "d0": common._day_start(run_ts), "d1": common._day_end(run_ts)})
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
        log.warning("_persist_forecast_distribution(%s) failed: %s", sym, e)
        return False


def _scenario_triggers_enabled() -> bool:
    return os.getenv("XE_SCENARIO_TRIGGERS_ENABLED", "0").lower() in ("1", "true", "yes")


def _persist_scenario_triggers(conn, distribution: dict,
                               model_version: str | None = None) -> int:
    """Write the engine-authored scenario triggers (one row per bear/base/bull)
    into scenario_triggers, idempotent per (symbol, region, run_ts, kind). These
    are the falsifier-watchers the reanalysis job scans (and the ACC revisit
    suggestions). Gated by the CALLER behind XE_SCENARIO_TRIGGERS_ENABLED. Each
    write is savepoint-wrapped. Returns the count written. Never raises."""
    scenarios = distribution.get("scenarios") or []
    if not scenarios:
        return 0
    sym = distribution["symbol"]
    region = distribution.get("region", "us")
    run_ts = distribution.get("run_ts")
    written = 0
    for sc in scenarios:
        trig = sc.get("trigger") or {}
        params = {
            "sym": sym, "reg": region, "rts": run_ts,
            # The WRITER's version, not this module's. A row written by the
            # unified pipeline that claims to come from the engine makes the
            # ledger lie about its own provenance.
            "mv": model_version or MODEL_VERSION,
            "kind": sc.get("kind"),
            "dom": sc.get("dominant_driver") or trig.get("dominant_driver"),
            "metric": trig.get("metric"), "comp": trig.get("comparator"),
            "thr": trig.get("threshold"), "unit": trig.get("unit"),
            "dl": trig.get("deadline"), "fv": sc.get("fair_value"),
            "rat": trig.get("rationale"),
        }
        if not params["metric"] or not params["comp"]:
            continue
        try:
            with conn.begin_nested():
                # SUPERSEDE all prior UN-FIRED triggers for this (symbol, kind) —
                # not just same-day — so a fresh run's thresholds fully replace
                # stale ones and the watcher can never fire a superseded
                # fair_value against today's price. FIRED rows are KEPT (audit of
                # what actually fired). This makes the watcher's "freshest run
                # only" contract true at the source.
                conn.execute(text(
                    "DELETE FROM scenario_triggers WHERE symbol = :sym "
                    "AND region = :reg AND scenario_kind = :kind "
                    "AND fired_at IS NULL"
                ), {"sym": sym, "reg": region, "kind": params["kind"]})
                conn.execute(text("""
                    INSERT INTO scenario_triggers
                      (symbol, region, run_ts, model_version, scenario_kind,
                       dominant_driver, trigger_metric, comparator, threshold,
                       unit, deadline, fair_value, rationale)
                    VALUES
                      (:sym, :reg, :rts, :mv, :kind, :dom, :metric, :comp, :thr,
                       :unit, :dl, :fv, :rat)
                """), params)
            written += 1
        except Exception as e:
            log.warning("_persist_scenario_triggers(%s/%s) rolled back: %s",
                        sym, params.get("kind"), e)
    return written


def persist_compat_rows(conn, compat: dict) -> dict:
    """THE COMPATIBILITY ADAPTER's write (CUTOVER-ONLY). Upsert one
    analyst_research row + one analyst_rankings row under
    model_version='expectations_engine:v1', matching the EXACT column shape (+
    types) the existing readers use. Each write is savepoint-wrapped so a
    Postgres failure in one can't poison the other or the batch. Returns
    {research: bool, rankings: bool}. Never raises.

    SHIP-DARK: the caller (persist_symbol) gates this ENTIRE function behind
    XE_ENGINE_WRITE_COMPAT — it is NOT called during burn-in. When it IS called
    (cutover), BOTH rows are written. analyst_rankings has NO model_version column
    (the engine's rows there are distinguished only by run_ts/analyst_view);
    analyst_research carries model_version='expectations_engine:v1'."""
    out = {"research": False, "rankings": False}
    if not compat:
        return out
    # LAST-LINE GUARD: a degenerate target_range can never reach the tables,
    # whatever produced the payload. Independent of the pipeline's own step-7e
    # guard on purpose — this is the write path every compat row goes through.
    compat = _sanitize_compat_target(compat)
    is_sqlite = conn.engine.dialect.name == "sqlite"
    sym = compat["symbol"]
    region = compat.get("region", "us")
    run_ts = compat.get("run_ts")
    view = compat.get("view", "NEUTRAL")
    conviction = int(compat.get("conviction", 50))
    upside = compat.get("upside_pct")
    target_range = compat.get("target_range")
    checklist = compat.get("checklist") or {}
    thesis = compat.get("thesis") or ""
    risks = compat.get("risks") or ""

    # jsonb dialect-branch CAST for every json column
    def _ph(name: str) -> str:
        return f":{name}" if is_sqlite else f"CAST(:{name} AS jsonb)"

    # A suppressed target binds SQL NULL (not "{}"): "no target" is the shape the
    # readers already handle, an empty object is a truthy value they would keep.
    tr_json = json.dumps(target_range, default=str) if target_range else None
    checklist_json = json.dumps(checklist, default=str)
    thesis_json = json.dumps({"checklist": checklist}, default=str)
    eids_json = json.dumps([], default=str)
    price_snapshot_json = json.dumps({"price": compat.get("spot")}, default=str)

    # industry (so the industry calibrator can resolve the engine rows at
    # cutover) + valuation_rank (a 0-100 percentile the frontend/readers expect).
    # valuation_rank is derived from the calibrated P(beat sector): a name the
    # engine judges likely to beat is a better relative valuation → higher rank.
    industry = _resolve_compat_industry(conn, sym)
    valuation_rank = None
    _pb = (checklist or {}).get("p_beat_sector_pct")
    if _pb is not None:
        try:
            valuation_rank = int(round(_clamp01(float(_pb) / 100.0) * 100.0))
        except (TypeError, ValueError):
            valuation_rank = None

    # --- analyst_research (HAS model_version; ON CONFLICT (run_ts, symbol)) ---
    research_params = {
        "run_ts": run_ts, "srt": run_ts, "sym": sym, "region": region,
        "user_id": None, "sources_used": "expectations_engine",
        "thesis": thesis, "risks": risks, "view": view,
        "conviction": conviction, "notes": None,
        "thesis_json": thesis_json, "eids": eids_json,
        "confidence": None, "confidence_reason": None,
        "model_version": MODEL_VERSION, "insight": None,
        "checklist": checklist_json, "price_snapshot": price_snapshot_json,
        "target_range": tr_json, "upside_pct": upside, "why_now": None,
        "industry": industry, "valuation_rank": valuation_rank,
    }
    research_sql = f"""
      INSERT INTO analyst_research (
        run_ts, screener_run_ts, symbol, region, user_id, sources_used,
        thesis, risks, view, conviction, notes, thesis_json, evidence_ids,
        confidence, confidence_reason, model_version, insight, checklist_json,
        price_snapshot, target_range, upside_pct, why_now, industry, valuation_rank
      ) VALUES (
        :run_ts, :srt, :sym, :region, :user_id, :sources_used,
        :thesis, :risks, :view, :conviction, :notes, {_ph('thesis_json')},
        {_ph('eids')}, :confidence, :confidence_reason, :model_version, :insight,
        {_ph('checklist')}, {_ph('price_snapshot')}, {_ph('target_range')},
        :upside_pct, :why_now, :industry, :valuation_rank
      )
      ON CONFLICT (run_ts, symbol) DO UPDATE SET
        industry = COALESCE(EXCLUDED.industry, analyst_research.industry),
        valuation_rank = EXCLUDED.valuation_rank,
        screener_run_ts = EXCLUDED.screener_run_ts,
        region = EXCLUDED.region, user_id = EXCLUDED.user_id,
        sources_used = EXCLUDED.sources_used, thesis = EXCLUDED.thesis,
        risks = EXCLUDED.risks, view = EXCLUDED.view,
        conviction = EXCLUDED.conviction, notes = EXCLUDED.notes,
        thesis_json = EXCLUDED.thesis_json, evidence_ids = EXCLUDED.evidence_ids,
        confidence = EXCLUDED.confidence,
        confidence_reason = EXCLUDED.confidence_reason,
        model_version = EXCLUDED.model_version, insight = EXCLUDED.insight,
        checklist_json = EXCLUDED.checklist_json,
        price_snapshot = EXCLUDED.price_snapshot,
        target_range = EXCLUDED.target_range, upside_pct = EXCLUDED.upside_pct,
        why_now = EXCLUDED.why_now
    """
    try:
        with conn.begin_nested():
            conn.execute(text(research_sql), research_params)
        out["research"] = True
    except Exception as e:
        log.warning("persist_compat_rows(%s) analyst_research failed: %s", sym, e)

    # --- analyst_rankings (NO model_version; ON CONFLICT (run_ts, symbol)) ---
    # NOTE: the ship-dark cutover gate (XE_ENGINE_WRITE_COMPAT) is enforced by the
    # caller (persist_symbol) BEFORE this function runs — so if we reach here,
    # compat writes are authorized (cutover) and BOTH tables are written.
    rankings_params = {
        "run_ts": run_ts, "srt": run_ts, "sym": sym, "region": region,
        "user_id": None, "rank": 1, "analyst_view": view,
        "conviction": conviction,
        # analyst_score is a float ∈ 0-100 downstream; use the conviction
        "analyst_score": float(conviction),
        "explanation_short": (compat.get("variant_perception") or "")[:400],
        "eids": eids_json, "sources_used": "expectations_engine",
        "cfg": json.dumps({"engine": MODEL_VERSION}, default=str),
        "checklist": checklist_json, "price_snapshot": price_snapshot_json,
        "target_range": tr_json, "upside_pct": upside, "why_now": None,
        "probability_bull": None, "primary_risk": None, "key_disagreements": None,
    }
    rankings_sql = f"""
      INSERT INTO analyst_rankings (
        run_ts, screener_run_ts, symbol, region, user_id, rank, analyst_view,
        conviction, analyst_score, explanation_short, evidence_ids, sources_used,
        config_snapshot, checklist_json, price_snapshot, target_range, upside_pct,
        why_now, probability_bull, primary_risk, key_disagreements
      ) VALUES (
        :run_ts, :srt, :sym, :region, :user_id, :rank, :analyst_view,
        :conviction, :analyst_score, :explanation_short, {_ph('eids')},
        :sources_used, {_ph('cfg')}, {_ph('checklist')}, {_ph('price_snapshot')},
        {_ph('target_range')}, :upside_pct, :why_now, :probability_bull,
        :primary_risk, :key_disagreements
      )
      ON CONFLICT (run_ts, symbol) DO UPDATE SET
        screener_run_ts = EXCLUDED.screener_run_ts, region = EXCLUDED.region,
        user_id = EXCLUDED.user_id, rank = EXCLUDED.rank,
        analyst_view = EXCLUDED.analyst_view, conviction = EXCLUDED.conviction,
        analyst_score = EXCLUDED.analyst_score,
        explanation_short = EXCLUDED.explanation_short,
        evidence_ids = EXCLUDED.evidence_ids, sources_used = EXCLUDED.sources_used,
        config_snapshot = EXCLUDED.config_snapshot,
        checklist_json = EXCLUDED.checklist_json,
        price_snapshot = EXCLUDED.price_snapshot,
        target_range = EXCLUDED.target_range, upside_pct = EXCLUDED.upside_pct,
        why_now = EXCLUDED.why_now, probability_bull = EXCLUDED.probability_bull,
        primary_risk = EXCLUDED.primary_risk,
        key_disagreements = EXCLUDED.key_disagreements
    """
    try:
        with conn.begin_nested():
            conn.execute(text(rankings_sql), rankings_params)
        out["rankings"] = True
    except Exception as e:
        log.warning("persist_compat_rows(%s) analyst_rankings failed: %s", sym, e)

    return out


# ---------------------------------------------------------------------------
# `scales_off` — the exit-multiple variant, run and persisted as its own seat
# ---------------------------------------------------------------------------

def run_scales_off_variant(published: dict, region: str = "us", *, conn=None,
                           seed: int = 12345, n: int | None = None,
                           exit_mult_scale: float = 1.0) -> dict | None:
    """Re-price ONE already-published `run_symbol` result with the per-sector exit
    multiple disabled, reusing its seats. Returns a `run_symbol`-shaped result
    tagged with the variant model_version, or None when there is nothing to vary.

    ZERO LLM SPEND. The seats are the only paid step and they are price-blind, so
    the published run's seats are valid here by construction — they are passed in
    rather than recomputed, which is the property that makes running this on every
    anchor affordable rather than a doubling of cost.

    An abstained publication produces no variant: an abstention is not a scoreable
    price forecast, so a variant of one would be a row with nothing to resolve
    against. The pair must be scoreable on BOTH sides or it cannot be paired.
    """
    if not isinstance(published, dict) or not published.get("ok"):
        return None
    if published.get("abstain"):
        return None
    if published.get("exit_mult_scale_variant") is not None:
        return None                       # already a variant — never recurse
    sym = published.get("symbol")
    seats = published.get("_seats")
    if not sym or not seats:
        return None
    try:
        out = run_symbol(sym, region, conn=conn, run_llm=False, seed=seed, n=n,
                         exit_mult_scale=exit_mult_scale, seats=seats)
    except Exception as e:               # pragma: no cover - run_symbol is guarded
        log.warning("run_scales_off_variant(%s) failed: %s", sym, e)
        return None
    # Do NOT let the variant carry the seats forward: `persist_symbol` writes them
    # from `_seats`, and a second write of the same seat vector under a variant run
    # would double-count every seat in the calibration monitor.
    out.pop("_seats", None)
    out.pop("_seat_meta", None)
    return out


def persist_variant_ledger(conn, variant: dict) -> bool:
    """Persist ONLY the scoreable ledger row of a variant run.

    Deliberately NOT `persist_symbol`. The variant must never reach
    `analyst_research` / `analyst_rankings` / `forecast_distributions`: those are
    what the product reads, and a second row per symbol competing for "freshest"
    is precisely how an experiment becomes a user-visible regression. The ledger
    is the only place it belongs, because the ledger is the only place with a
    `resolve_at` — which is the entire point of running the variant.

    Returns False (never raises) when the variant abstained or has no
    distribution.
    """
    if not isinstance(variant, dict) or variant.get("abstain"):
        return False
    dist = variant.get("distribution")
    if not dist:
        return False
    if dist.get("model_version") in (None, MODEL_VERSION):
        # A variant that lost its tag would overwrite the published seat it is
        # supposed to be compared against. Refuse rather than corrupt the pair.
        log.warning("persist_variant_ledger(%s): untagged variant refused",
                    variant.get("symbol"))
        return False
    try:
        with conn.begin_nested():
            return _persist_ledger(conn, dist)
    except Exception as e:
        log.warning("persist_variant_ledger(%s) rolled back: %s",
                    variant.get("symbol"), e)
        return False


def persist_symbol(conn, result: dict) -> dict:
    """Persist ALL of one run_symbol result. During BURN-IN
    (XE_ENGINE_WRITE_COMPAT=0) this writes ONLY the scoreable ledger seat +
    forecast_distributions row — the compat rows (analyst_research +
    analyst_rankings) are WITHHELD so the uncalibrated cold-start engine never
    leaks into the live surfaces that read the freshest row without a
    model_version filter. Both compat writes flip on together AT CUTOVER
    (XE_ENGINE_WRITE_COMPAT=1). Each write is independently savepoint-wrapped.
    Returns the per-write bools. Never raises."""
    written = {"ledger": False, "distribution": False,
               "research": False, "rankings": False, "compat_skipped": False,
               "scenario_triggers": 0, "seats": 0, "fundamental_ledger": 0}
    # Persist the grader seats (gated by XE_SEATS_ENABLED) on THIS committed
    # write_conn so the per-seat calibration monitor has data. Independent of the
    # compat gate + the abstain path (the seats voted either way). Fully guarded.
    try:
        from . import forecast_seats  # local import — the module imports it inside
        _sm = result.get("_seat_meta") or {}   # run_symbol, not at module scope
        _seats = result.get("_seats")
        if _seats and _sm.get("symbol") and forecast_seats._flag_enabled():
            forecast_seats._persist_seats(
                conn, _sm["symbol"], _sm.get("region", "us"), _sm.get("run_ts"),
                _sm.get("pack_content_hash"), _seats)
            written["seats"] = len(_seats)
    except Exception as e:
        log.debug("persist_symbol: seats skip: %s", e)
    dist = result.get("distribution")
    if dist:
        # only write the scoreable ledger + distribution when NOT abstaining
        # (an abstention is not a scoreable price forecast)
        if not result.get("abstain"):
            written["ledger"] = _persist_ledger(conn, dist)
            written["distribution"] = _persist_forecast_distribution(conn, dist)
            # E0.3 fundamental-path journaling (ship-dark; own gate
            # XE_LEDGER_FUNDAMENTAL_PATH inside — default OFF writes nothing).
            written["fundamental_ledger"] = _persist_fundamental_ledger(conn, dist)
            # scenario triggers (ship-dark; own gate). Additive to a NEW table
            # nothing reads until the watcher flag is on — safe to write during
            # burn-in when XE_SCENARIOS_ENABLED produced them, but gated so the
            # default burn-in (scenarios off) writes nothing.
            if _scenario_triggers_enabled():
                written["scenario_triggers"] = _persist_scenario_triggers(conn, dist)
    # SHIP-DARK: withhold BOTH compat rows unless the cutover gate is on.
    if not _write_compat_enabled():
        written["compat_skipped"] = True
        return written
    compat = result.get("compat")
    if compat:
        cw = persist_compat_rows(conn, compat)
        written["research"] = cw.get("research", False)
        written["rankings"] = cw.get("rankings", False)
    return written


# ---------------------------------------------------------------------------
# Batch entry point (flag-gated)
# ---------------------------------------------------------------------------

# A PUBLISHED forecast whose fair-value width (p90/p10) exceeds this, or whose
# left tail collapses toward zero, is flagged `degenerate` in the batch health
# report so the phased-sweep operator catches a WMT-class pathology mid-run
# (Phase 3.1) instead of after the whole universe. Diagnostic only — never gates.
_BURNIN_DEGENERATE_WIDTH = float(os.getenv("XE_BURNIN_DEGENERATE_WIDTH", "12.0"))


def _symbol_health(sym: str, res: dict) -> dict:
    """One compact health record per symbol for the batch/sweep report — enough
    to spot a degenerate distribution without re-reading the DB. Never raises."""
    d = res.get("distribution") or {}
    q = (d.get("fair_value") or {}).get("quantiles") or {}
    spot = d.get("spot")
    p10, p90 = q.get("p10"), q.get("p90")
    width = round(p90 / p10, 1) if (p10 and p90 and p10 > 0) else None
    degenerate = False
    if res.get("ok") and not res.get("abstain"):
        if width is not None and width > _BURNIN_DEGENERATE_WIDTH:
            degenerate = True
        if p10 is not None and spot and spot > 0 and p10 < 0.08 * spot:
            degenerate = True
    # The clamp-artifact shape (base==low / one-point range / median on a clamp
    # bound) abstains at step 7e, so it shows up here as abstain=True; carry the
    # reason so the sweep operator can tell it apart from a seats-disagree
    # abstention without re-reading the DB.
    return {"symbol": sym, "ok": bool(res.get("ok")),
            "abstain": bool(res.get("abstain")), "width": width,
            "degenerate": degenerate,
            "degenerate_target": (
                ((res.get("abstain_decision") or {}).get("triggers") or {})
                .get("degenerate_target") or {}).get("reason"),
            "view": (res.get("compat") or {}).get("view")}


def run_symbol_batch(symbols: list[str], region: str = "us", *,
                     run_llm: bool = True, seed: int = 12345,
                     n: int | None = None) -> dict:
    """Batch entry point (script / nightly job). Runs + persists the full engine
    for each symbol. Flag-gated (XE_ENGINE_ENABLED). Returns {"ok": bool, ...};
    never raises. Watch `compat_rows_written` vs `symbols_ok` — a silent 0 with
    symbols>0 is the Postgres write-failure signature."""
    if not _flag_enabled():
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    symbols_ok = abstained = errored = degenerate = 0
    ledger_written = dist_written = compat_research = compat_rankings = 0
    scenario_triggers_written = fundamental_ledger_written = 0
    # Attempted AND written, not just written. This docstring's own warning —
    # "a silent 0 with symbols>0 is the Postgres write-failure signature" — only
    # works if the denominator is reported too.
    scales_off_attempted = scales_off_written = scales_off_errored = 0
    health: list[dict] = []
    try:
        eng = get_engine()
        # Separate read + write connections: the per-symbol READS (pack, seats,
        # inversion, options, base rates) can poison their own transaction on
        # Postgres; keeping the WRITE transaction distinct means a poisoned read
        # can never abort the write savepoint (the Phase-1 transaction-poison
        # lesson).
        with eng.connect() as read_conn, eng.connect() as write_conn:
            for raw in symbols:
                sym = (raw or "").strip().upper()
                if not sym:
                    continue
                res = run_symbol(sym, region, conn=read_conn, run_llm=run_llm,
                                 seed=seed, n=n)
                # release the read connection's transaction/locks between symbols
                try:
                    read_conn.rollback()
                except Exception:
                    pass
                h = _symbol_health(sym, res)
                health.append(h)
                if h["degenerate"]:
                    degenerate += 1
                if not res.get("ok"):
                    errored += 1
                    continue
                if res.get("abstain"):
                    abstained += 1
                try:
                    with write_conn.begin_nested():
                        w = persist_symbol(write_conn, res)
                    ledger_written += 1 if w["ledger"] else 0
                    dist_written += 1 if w["distribution"] else 0
                    compat_research += 1 if w["research"] else 0
                    compat_rankings += 1 if w["rankings"] else 0
                    scenario_triggers_written += int(w.get("scenario_triggers") or 0)
                    fundamental_ledger_written += int(w.get("fundamental_ledger") or 0)
                    symbols_ok += 1
                except Exception as e:
                    errored += 1
                    log.warning("run_symbol_batch(%s) write rolled back: %s", sym, e)

                # `scales_off` twin — the exit-multiple variant, accrued as its own
                # scoreable ledger seat so realised prices can settle whether the
                # ten per-sector constants should be 1.0. Runs AFTER the published
                # write and in its own savepoint: an experiment must never be able
                # to fail the row a user reads. Zero LLM spend (the published run's
                # price-blind seats are reused).
                if _scales_off_variant_enabled() and not res.get("abstain"):
                    scales_off_attempted += 1
                    try:
                        variant = run_scales_off_variant(
                            res, region, conn=read_conn, seed=seed, n=n)
                        if variant is not None:
                            with write_conn.begin_nested():
                                if persist_variant_ledger(write_conn, variant):
                                    scales_off_written += 1
                    except Exception as e:
                        scales_off_errored += 1
                        log.warning("run_symbol_batch(%s) scales_off variant "
                                    "skipped: %s", sym, e)
                    try:
                        read_conn.rollback()
                    except Exception:
                        pass
            write_conn.commit()
        return {
            "ok": True, "symbols": len(symbols), "symbols_ok": symbols_ok,
            "abstained": abstained, "errored": errored,
            "degenerate": degenerate,
            "ledger_written": ledger_written,
            "distributions_written": dist_written,
            "compat_research_written": compat_research,
            "compat_rankings_written": compat_rankings,
            "compat_rows_written": compat_research + compat_rankings,
            "scenario_triggers_written": scenario_triggers_written,
            "fundamental_ledger_written": fundamental_ledger_written,
            "scales_off_enabled": _scales_off_variant_enabled(),
            "scales_off_attempted": scales_off_attempted,
            "scales_off_written": scales_off_written,
            "scales_off_errored": scales_off_errored,
            "health": health,
        }
    except Exception as e:
        log.exception("run_symbol_batch failed: %s", e)
        return {"ok": False, "error": str(e)}
