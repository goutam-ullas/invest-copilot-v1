# app/engines/expectations/driver_reprice.py
"""Expectations Engine — the driver-override re-price bridge ("form your own view").

Given a symbol + a user's driver overrides (growth_y1 / growth_2_5 / margin /
terminal / wacc), re-price the DETERMINISTIC Monte-Carlo DCF and return the user's
fair-value distribution alongside Dawo's PUBLISHED posterior — so the UI can
overlay "You vs Dawo vs Street".

Pure reuse of the engine internals (no LLM, no writes):
  - prior_assembler.assemble_prior              → the RAW per-driver prior (zero-LLM;
                                                   NOT build_distribution, which floors/
                                                   winsorizes — we want the raw prior to
                                                   mutate)
  - forecast_aggregator._apply_posterior_to_prior → mutate driver means/sds (the SAME
                                                   writer the seat aggregator uses — gives
                                                   Gordon cap / glide consistency / sd
                                                   floors for free). WACC is not handled
                                                   there, so a wacc override sets
                                                   params.wacc.base directly.
  - forward_model.run_dcf_distribution          → the correlated MC-DCF (deterministic
                                                   under seed, LLM-free)
  - interval_calibration.widen_quantiles + expectations_pipeline._winsor_final_quantiles
                                                → the SAME calibration + spot-relative
                                                   winsor tail the published pipeline
                                                   applies, so the user distribution is
                                                   apples-to-apples with the published
                                                   Dawo posterior (which the user view is
                                                   compared against).

Ship-dark: gated by XE_REPRICE_ENABLED (default off → ship_dark passthrough). The
user's edit persists through the existing `valuation_edits` table (frontend), not here.

Engine contract: returns {"ok": bool, ...}; never raises.
"""
from __future__ import annotations

import json
import logging
import os

from sqlalchemy import text

from ...db import get_engine
from .. import forward_model
from . import forecast_aggregator
from . import interval_calibration
from . import prior_assembler

log = logging.getLogger(__name__)

MODEL_VERSION = "expectations_engine:v1"
_HORIZON_DAYS = 365

# Per-driver hard rails on the user's edited MEAN — the SAME clamps the MC kernel
# applies to its draws (run_dcf_distribution), so a slider can never push the
# distribution into a degenerate regime. `terminal` is handled specially (Gordon-
# capped at the prior's rf cap by _apply_posterior_to_prior + a small negative floor).
_MEAN_RAILS = {
    "growth_y1": (-0.35, 0.80),
    "growth_2_5": (-0.30, 0.60),
    "margin": (0.01, 0.60),
    "wacc": (0.05, 0.20),
}
_DRIVERS = ("growth_y1", "growth_2_5", "margin", "terminal", "wacc")


def _flag_enabled() -> bool:
    return os.getenv("XE_REPRICE_ENABLED", "0").lower() in ("1", "true", "yes")


def _prior_mean_sd(params: dict, drv: str):
    """The prior's (mean, sd) for a driver, in that driver's own param keys."""
    p = (params or {}).get(drv) or {}
    if drv == "margin":
        return p.get("mstar_mean"), p.get("mstar_sd")
    if drv == "terminal":
        return p.get("g_mean"), p.get("g_sd")
    return p.get("mean"), p.get("sd")


def _resolve_mean(ov, prior_mean, prior_sd, units: str):
    """`ov` is a scalar target mean OR {mean, sd}. In 'sigma' units the scalar is a
    z-delta added to prior_mean × prior_sd. Returns (new_mean, new_sd|None)."""
    if isinstance(ov, dict):
        raw, sd = ov.get("mean"), ov.get("sd")
    else:
        raw, sd = ov, None
    if raw is None:
        return prior_mean, sd
    try:
        raw = float(raw)
    except (TypeError, ValueError):
        return prior_mean, sd
    if units == "sigma" and prior_mean is not None and prior_sd:
        return prior_mean + raw * float(prior_sd), sd
    return raw, sd


def _dawo_baseline(conn, symbol: str, region: str) -> dict:
    """Dawo's published distribution for the "You vs Dawo" overlay:
      - quantiles + expected_return + spot from `forecast_distributions` (ALWAYS
        written — the ship-dark ledger table), so the comparison shows even during
        burn-in;
      - the posterior driver means/sds from the `analyst_research` compat checklist
        (written only at CUTOVER; empty during burn-in → the bridge falls back to
        the prior for the user's baseline).
    Each read is savepoint-wrapped; {} on miss. Never raises."""
    out: dict = {}
    try:
        with conn.begin_nested():
            r = conn.execute(text(
                "SELECT fv_p10, fv_p50, fv_p90, er_carry, er_fundamental, "
                "       er_rerating, er_p50, spot "
                "FROM forecast_distributions "
                "WHERE UPPER(symbol) = UPPER(:s) AND region = :r "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol, "r": region}).fetchone()
        if r:
            out["quantiles"] = {"p10": r[0], "p50": r[1], "p90": r[2]}
            out["expected_return"] = {"carry": r[3], "fundamental": r[4],
                                      "rerating": r[5], "expected_return": r[6]}
            out["spot"] = r[7]
    except Exception as e:
        log.debug("_dawo_baseline(%s) forecast_distributions miss: %s", symbol, e)
    try:
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT checklist_json FROM analyst_research "
                "WHERE UPPER(symbol) = UPPER(:s) AND model_version = :mv "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol, "mv": MODEL_VERSION}).fetchone()
        if row and row[0]:
            ck = row[0] if isinstance(row[0], dict) else json.loads(row[0])
            out["driver_posteriors"] = ck.get("driver_posteriors") or {}
    except Exception as e:
        log.debug("_dawo_baseline(%s) checklist miss: %s", symbol, e)
    return out


def reprice_with_driver_adjustments(
    symbol: str, driver_overrides: dict, *,
    region: str = "us", units: str = "absolute", seed: int = 12345, conn=None,
) -> dict:
    """Re-price the engine's MC-DCF with user driver overrides → the user's
    distribution + Dawo's published posterior + per-driver clamps/deltas.

    driver_overrides: {driver: target_mean}  OR  {driver: {mean, sd}}, keyed by
    growth_y1 | growth_2_5 | margin | terminal | wacc. `units='absolute'` (a target
    level) or 'sigma' (a z-delta off the prior). Never raises. Non-invertible sectors
    (banks/REITs) → {ok:True, invertible:False}. Off → {ok:True, invertible:False,
    reason:'ship_dark'}."""
    sym = (symbol or "").strip().upper()
    out: dict = {"ok": True, "invertible": True, "symbol": sym,
                 "applied_overrides": {}, "clamped": {}, "sigma_distance": {}}
    if not sym:
        return {**out, "ok": False, "reason": "no_symbol"}
    if not _flag_enabled():
        return {**out, "invertible": False, "reason": "ship_dark"}

    owns = conn is None
    try:
        if owns:
            conn = get_engine().connect()
    except Exception as e:
        log.debug("reprice(%s) connect failed: %s", sym, e)
        return {**out, "ok": False, "reason": "no_engine"}

    try:
        prior = prior_assembler.assemble_prior(sym, region, conn=conn)
        if not prior or not prior.get("ok"):
            return {**out, "ok": False,
                    "reason": (prior or {}).get("error", "no_prior")}
        if not prior.get("invertible"):
            return {**out, "invertible": False,
                    "reason": prior.get("reason", "not_invertible")}

        params = prior.get("params") or {}
        spot = (prior.get("ctx") or {}).get("spot") or prior.get("spot")
        sector = prior.get("sector")

        # Dawo's PUBLISHED posterior is the user's BASELINE — a no-edit "You"
        # reproduces Dawo, not the raw prior. Seed the merged driver estimates from
        # checklist.driver_posteriors; fall back to the prior's params for any driver
        # Dawo didn't publish (or when there's no engine row yet, e.g. under tests).
        dawo = _dawo_baseline(conn, sym, region)
        pub = dawo.get("driver_posteriors") or {}
        merged: dict = {}
        for drv in ("growth_y1", "growth_2_5", "margin", "terminal"):
            pv = pub.get(drv) if isinstance(pub.get(drv), dict) else None
            if pv and pv.get("mean") is not None:
                merged[drv] = {"mean": float(pv["mean"]),
                               "sd": max(1e-4, float(pv.get("sd") or 0.01))}
            else:
                pm, ps = _prior_mean_sd(params, drv)
                if pm is not None:
                    merged[drv] = {"mean": float(pm),
                                   "sd": max(1e-4, float(ps or 0.01))}

        # --- apply the user's overrides ON TOP of that baseline ---
        wacc_override = None
        for drv, ov in (driver_overrides or {}).items():
            if drv not in _DRIVERS:
                continue
            if drv == "wacc":
                base_mean, base_sd = (params.get("wacc") or {}).get("base"), None
            else:
                base_mean = (merged.get(drv) or {}).get("mean")
                base_sd = (merged.get(drv) or {}).get("sd")
            new_mean, new_sd = _resolve_mean(ov, base_mean, base_sd, units)
            if new_mean is None:
                continue
            new_mean = float(new_mean)
            # clamp to hard rails (terminal Gordon-capped at rf)
            if drv == "terminal":
                cap = (params.get("terminal") or {}).get("cap")
                hi = float(cap) if cap is not None else 0.03
                lo = min(-0.02, hi)
                clamped = max(lo, min(hi, new_mean))
                if clamped == hi and clamped < new_mean:
                    out["clamped"][drv] = f"capped at risk-free ({round(hi, 4)})"
                elif clamped != new_mean:
                    out["clamped"][drv] = f"clamped to [{round(lo, 4)}, {round(hi, 4)}]"
            else:
                lo, hi = _MEAN_RAILS[drv]
                clamped = max(lo, min(hi, new_mean))
                if clamped != new_mean:
                    out["clamped"][drv] = f"clamped to [{lo}, {hi}]"
            out["applied_overrides"][drv] = round(clamped, 6)
            # sigma distance = how far the edit sits from the baseline (Dawo's center)
            if base_sd:
                out["sigma_distance"][drv] = round(
                    (clamped - float(base_mean or 0.0)) / float(base_sd), 2)
            if drv == "wacc":
                wacc_override = clamped
            else:
                merged[drv] = {"mean": clamped, "sd": max(
                    1e-4, float(new_sd if new_sd is not None else base_sd or 0.01))}

        # --- mutate the prior with the merged driver estimates (aggregator's writer) ---
        user_prior = forecast_aggregator._apply_posterior_to_prior(prior, merged)
        if wacc_override is not None:
            user_prior.setdefault("params", {}).setdefault("wacc", {})["base"] = wacc_override
            user_prior.setdefault("ctx", {})["wacc"] = wacc_override
            user_prior["wacc"] = wacc_override

        # --- re-price + apply the SAME calibration+winsor tail as the published pipeline ---
        dist = forward_model.run_dcf_distribution(user_prior, seed=int(seed))
        if not dist.get("ok") or not dist.get("invertible", True):
            return {**out, "invertible": False,
                    "reason": dist.get("reason", "reprice_failed")}
        raw_q = dist.get("quantiles") or {}
        try:
            from . import expectations_pipeline  # lazy — avoid import cycle
            cal_map = interval_calibration.load_map(sector, _HORIZON_DAYS, conn=conn)
            user_q = interval_calibration.widen_quantiles(raw_q, cal_map=cal_map)
            user_q = expectations_pipeline._winsor_final_quantiles(user_q, spot)
        except Exception as e:
            log.debug("reprice(%s) calibration/winsor skipped: %s", sym, e)
            user_q = raw_q
        decomp = forward_model.decompose_expected_return(user_prior, fv_p50=user_q.get("p50"))

        deltas: dict = {}
        d_p50 = (dawo.get("quantiles") or {}).get("p50")
        u_p50 = user_q.get("p50")
        if d_p50 and u_p50:
            deltas["p50_pct"] = round((u_p50 - d_p50) / d_p50, 4)
        if spot and u_p50:
            deltas["upside_pct"] = round((u_p50 - spot) / spot, 4)

        out.update({
            "spot": spot,
            "dawo": dawo,
            "user": {"quantiles": user_q, "mean": dist.get("mean"),
                     "expected_return": decomp},
            "deltas": deltas,
        })
        return out
    except Exception as e:
        log.warning("reprice_with_driver_adjustments(%s) failed: %s", sym, e)
        return {**out, "ok": False, "reason": str(e)}
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
