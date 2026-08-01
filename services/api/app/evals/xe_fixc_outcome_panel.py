# app/evals/xe_fixc_outcome_panel.py
"""Arbitrate Phase-0 fix C (`XE_INVERSION_GROWTH_REINVESTMENT`) against REALISED
OUTCOMES on the `xe_iter_context` PIT panel, rather than against the
implied-vs-consensus gap.

WHY THIS EXISTS
---------------
Fix C (commit `194fd5df`, flag default OFF) makes growth cost capital inside
`expectations_inversion.implied_price`: reinvestment is decomposed into
maintenance (D&A % of revenue) + growth capital (Δrevenue / sales-to-capital),
disjoint by construction so growth is charged exactly once. Without it `capex`
and `nwc` are fixed ratios of revenue, fully decoupled from the solved growth
path `g_t`, so growth is nearly FREE in the objective — a structural defect.

Fix C was rejected on 2026-08-01 because implied growth moved the "wrong way" on
the implied-vs-consensus gap (ABT 15.5→29.1, KO 20.3→30.0, T −6.3→+5.6). That
sign is CORRECT and expected: implied growth is the growth that makes DCF value
equal SPOT, so making growth costlier means a fixed price requires MORE growth.
The consensus gap was chosen to diagnose over-attribution; it is not an arbiter
of correctness. Realised outcomes are.

This module answers exactly one question: **does fix C make the inversion's
output more predictive of realised forward returns?** It answers it by
re-running the inversion at 794 historical anchors with the flag OFF and ON.

DESIGN — the pairing is the whole point
---------------------------------------
Fix C changes ONLY `implied_price`. Everything upstream of the solve (the PIT
fundamentals, spot, WACC, the cohort priors, the projection context) is
IDENTICAL between the two arms. So this harness builds the per-cell context
ONCE and runs `_solve_regularized` twice against it, toggling the module flag.
That guarantees a byte-identical context and isolates fix C exactly — a
per-arm rebuild would re-read the DB and could differ for unrelated reasons.

`assumption_formation.build_pit_kernel` is deliberately NOT used: it constructs
`_Ctx` WITHOUT `s2c` / `maint_pct`, which both default to None, so fix C is
silently INERT there (see `_invert`, which does pass them). Measuring through it
would have measured nothing. See the artifact for the write-up.

ZERO LLM SPEND. This is a deterministic re-computation over cached prices and
`company_facts`; no model is called anywhere in this file.

Run on the Fly worker (read-only; writes nothing to prod):

    PYTHONPATH=/app python -m app.evals.xe_fixc_outcome_panel dump > cells.json
    PYTHONPATH=/app python -m app.evals.xe_fixc_outcome_panel verify
"""
from __future__ import annotations

import json
import logging
import math
import sys
from datetime import datetime, timezone

from sqlalchemy import text

log = logging.getLogger(__name__)

REGION_DEFAULT = "us"

# Reference growth for the price-units value gap: the firm's own trailing 5y
# revenue CAGR, PIT (derived by `_extract_historical(anchor_date=...)` from
# filings with `filed <= anchor`). Chosen because it is (a) available for every
# invertible cell, (b) free of any consensus/vendor vintage problem, and (c)
# identical across the two arms, so the paired difference is attributable to
# the kernel change alone.
REF_GROWTH_KEY = "rev_cagr_5y"


# ---------------------------------------------------------------------------
# Panel
# ---------------------------------------------------------------------------

def load_panel(conn, region: str = REGION_DEFAULT) -> list[dict]:
    """Every anchored cell with a realised outcome. Ordered for determinism."""
    rows = conn.execute(text("""
        SELECT symbol, region, anchor, spot, realized_180d, realized_365d
          FROM xe_iter_context
         WHERE region = :r
         ORDER BY anchor ASC, symbol ASC
    """), {"r": region}).fetchall()
    return [dict(r._mapping) for r in rows]


# ---------------------------------------------------------------------------
# Shared (arm-independent) context — mirrors expectations_inversion._invert
# ---------------------------------------------------------------------------

def build_shared(sym: str, anchor: str, conn, region: str = REGION_DEFAULT) -> dict:
    """Build everything `_invert` builds up to (but excluding) the solve.

    Returns {"ok": True, ...} or {"ok": False, "reason": ...}. Never raises.
    `apply_fix=False` throughout — the eval/seat convention, and the setting the
    cached panel itself was built under, so buyback / exit-multiple / bond-proxy
    WACC stay off and fix C is the only thing in motion.
    """
    from ..engines.expectations import expectations_inversion as xe
    from ..engines.expectations import base_rate_engine as bre
    from ..engines.forward_model import (
        _extract_historical, _compute_wacc, WACC_TERMINAL_GROWTH_BASE,
        _DEFAULT_TAX_RATE, DCF_MIDYEAR_DISCOUNTING_ENABLED,
    )

    try:
        historical = _extract_historical(sym, conn, anchor_date=anchor)
    except Exception as e:
        return {"ok": False, "reason": f"extract_raised:{e}"}
    if historical is None:
        return {"ok": False, "reason": "insufficient_history"}
    historical["_symbol"] = sym
    sector = historical.get("sector")

    skip, _methods = xe._sector_not_invertible(sector)
    if skip:
        return {"ok": False, "reason": "sector_not_fcf_invertible", "sector": sector}

    spot = xe._fetch_spot(conn, sym, region, anchor_date=anchor)
    shares = historical.get("shares_outstanding")
    rev0 = historical.get("latest_revenue")
    if not spot or not shares or shares <= 0 or not rev0 or rev0 <= 0:
        return {"ok": False, "reason": "insufficient_data", "sector": sector}

    market_cap = spot * shares
    wacc_info = _compute_wacc(sym, conn, market_cap, historical=historical)
    wacc = wacc_info["wacc"]  # apply_fix=False -> no bond-proxy compression

    margin_now = xe._margin_now(historical)          # honours fix A (env)
    g_term = min(WACC_TERMINAL_GROWTH_BASE, wacc - 0.01)

    capex_in = historical.get("capex_pct_rev_avg")
    capex_in = 0.04 if capex_in is None else max(0.0, min(0.18, capex_in))
    nwc_in = historical.get("nwc_delta_approx")      # honours fix B (env, inside extractor)
    nwc_in = 0.02 if nwc_in is None else max(-0.04, min(0.05, nwc_in))

    s2c = None
    if (historical.get("invested_capital") or 0) > 0 and (historical.get("latest_revenue") or 0) > 0:
        s2c = float(historical["latest_revenue"]) / float(historical["invested_capital"])

    ctx = xe._Ctx(
        rev0=rev0,
        margin_start=margin_now,
        s2c=s2c,
        maint_pct=historical.get("da_pct_rev"),
        capex=capex_in,
        nwc=nwc_in,
        tax=historical.get("effective_tax_rate") or _DEFAULT_TAX_RATE,
        net_debt=(historical.get("total_debt") or 0) - (historical.get("cash_and_equivalents") or 0),
        shares=shares,
        wacc=wacc,
        g_term=g_term,
        midyear=DCF_MIDYEAR_DISCOUNTING_ENABLED,
        share_growth=0.0,
        exit_multiple=None,
        tv_gordon_weight=1.0,
    )

    breakpoints = bre.load_breakpoints(conn)
    cohort = bre.assign_cohort(historical, breakpoints)
    mu, sigma = xe._driver_priors(historical, cohort, conn)

    # Does fix C have anything to bite on for this cell? (Same predicate as
    # implied_price. A cell where this is False is byte-identical in both arms
    # BY CONSTRUCTION and carries zero information about fix C.)
    fixc_active = bool(s2c and historical.get("da_pct_rev") is not None
                       and xe._S2C_LO <= s2c <= xe._S2C_HI)

    return {
        "ok": True, "ctx": ctx, "spot": float(spot), "mu": mu, "sigma": sigma,
        "sector": sector, "wacc": float(wacc),
        "margin_start": float(margin_now),
        "ref_growth": historical.get(REF_GROWTH_KEY),
        "s2c": s2c, "maint_pct": historical.get("da_pct_rev"),
        "capex": capex_in, "nwc": nwc_in,
        "fixc_active": fixc_active,
        "market_cap": float(market_cap),
        "levered_unstable": bool(ctx.net_debt > 0 and market_cap > 0
                                 and ctx.net_debt > 3.0 * market_cap),
    }


# ---------------------------------------------------------------------------
# Per-arm solve — mirrors the rest of _invert, including every drop gate
# ---------------------------------------------------------------------------

def solve_arm(shared: dict, flag_on: bool) -> dict:
    """Solve the shared context with fix C forced OFF/ON. Restores the module
    flag afterwards so nothing leaks between arms."""
    from ..engines.expectations import expectations_inversion as xe

    prev = xe.XE_INVERSION_GROWTH_REINVESTMENT
    xe.XE_INVERSION_GROWTH_REINVESTMENT = bool(flag_on)
    try:
        ctx, spot, mu, sigma = shared["ctx"], shared["spot"], shared["mu"], shared["sigma"]

        # FCF-invertibility guard. Runs INSIDE the arm because implied_price
        # itself changes: a name can be monotone in g0 under one arm and not the
        # other, and that is a real drop-out we must count, not paper over.
        g_lo, g_hi = xe._BOUNDS["g0"]
        probe = {"g0": mu["g0"], "lam": mu["lam"], "mstar": mu["mstar"], "T": mu["T"]}
        p_lo = xe.implied_price({**probe, "g0": g_lo}, ctx)
        p_hi = xe.implied_price({**probe, "g0": g_hi}, ctx)
        if ctx.margin_start <= 0 or not (p_hi > p_lo):
            return {"ok": False, "reason": "non_fcf_invertible_fundamentals"}

        drivers, price_check, method = xe._solve_regularized(ctx, spot, mu, sigma)
        residual = (price_check - spot) / spot if spot > 0 else None
        converged = bool(residual is not None and abs(residual) <= xe._PRICE_TOL)
        at_bound = method == "g0_bisection" and (
            abs(drivers["g0"] - g_hi) < 1e-6 or abs(drivers["g0"] - g_lo) < 1e-6)
        capped = (not converged and at_bound and residual is not None
                  and abs(residual) <= xe._CAP_TOL)
        bound_side = None
        if capped:
            bound_side = "ceiling" if drivers["g0"] >= g_hi - 1e-6 else "floor"
        if not converged and not capped:
            return {"ok": False, "reason": "solve_did_not_converge",
                    "residual": residual, "method": method}

        implied_5y = xe._implied_5y_cagr(drivers, ctx)

        # Price-units value gap: re-price the reference growth through the SAME
        # (arm-specific) kernel, holding the solved fade shape and terminal
        # margin. fv/spot - 1 > 0 => the kernel says the name is cheap relative
        # to its own trailing growth.
        value_gap = None
        ref = shared.get("ref_growth")
        if ref is not None:
            fv = _reprice_to_cagr(ctx, drivers, float(ref))
            if fv is not None and spot > 0:
                value_gap = fv / spot - 1.0

        return {
            "ok": True,
            "g0": drivers["g0"], "lam": drivers["lam"],
            "mstar": drivers["mstar"], "T": drivers["T"],
            "implied_5y_cagr": implied_5y,
            "value_gap": value_gap,
            "method": method, "residual": residual, "converged": converged,
            "capped_at_bound": capped, "bound_side": bound_side,
            "multi_driver": method == "newton_kkt",
        }
    except Exception as e:      # pragma: no cover - defensive
        return {"ok": False, "reason": f"arm_raised:{e}"}
    finally:
        xe.XE_INVERSION_GROWTH_REINVESTMENT = prev


def _reprice_to_cagr(ctx, base_drivers: dict, target_5y_cagr: float) -> float | None:
    """Per-share value of a driver vector whose implied 5y revenue CAGR equals
    `target_5y_cagr`, holding the solved lam / mstar / T. Mirrors
    `assumption_formation.reprice_cagr` (which holds the market fade shape and
    bisects g0), but reads the live module so the fix-C flag applies."""
    from ..engines.expectations import expectations_inversion as xe
    try:
        base = dict(base_drivers)
        lo, hi = xe._BOUNDS["g0"]

        def cagr_at(g0: float) -> float:
            d = dict(base); d["g0"] = g0
            return xe._implied_5y_cagr(d, ctx)

        t = float(target_5y_cagr)
        if t <= cagr_at(lo):
            g0 = lo
        elif t >= cagr_at(hi):
            g0 = hi
        else:
            for _ in range(60):
                mid = (lo + hi) / 2.0
                if cagr_at(mid) < t:
                    lo = mid
                else:
                    hi = mid
                if abs(hi - lo) < 1e-6:
                    break
            g0 = (lo + hi) / 2.0
        d = dict(base); d["g0"] = g0
        return xe.implied_price(d, ctx)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# PIT verification — proves the anchoring rather than trusting it
# ---------------------------------------------------------------------------

def pit_probe(sym: str, anchor: str, conn, region: str = REGION_DEFAULT) -> dict:
    """Independent evidence that no post-anchor data enters a cell.

    * `spot_row_date`  — the date of the price row `_fetch_spot` actually used.
    * `max_filed_used` — the newest `filed` among the `company_facts` rows the
      extractor was allowed to see, and `n_filed_after` — how many rows the
      anchor filter EXCLUDED (a non-zero count proves the filter is load-bearing
      rather than vacuous).
    * `panel_spot`     — the spot stored on the panel row, which is the base of
      `realized_365d`; a mismatch would mis-align signal and outcome.
    """
    out: dict = {"symbol": sym, "anchor": anchor}
    try:
        from ..engines.expectations.expectations_inversion import _fetch_spot
        out["spot_used"] = _fetch_spot(conn, sym, region, anchor_date=anchor)
    except Exception as e:
        out["spot_used_error"] = str(e)
    try:
        r = conn.execute(text("""
            SELECT max(ts) FROM market_price_daily
             WHERE symbol=:s AND region=:r AND ts <= :a
        """), {"s": sym, "r": region, "a": anchor}).scalar()
        out["spot_row_date"] = str(r) if r is not None else None
    except Exception as e:
        out["spot_row_date_error"] = str(e)
    try:
        r = conn.execute(text("""
            SELECT max(filed) FROM company_facts
             WHERE symbol=:s AND filed IS NOT NULL AND filed <= :a
        """), {"s": sym, "a": anchor}).scalar()
        out["max_filed_used"] = str(r) if r is not None else None
        n_after = conn.execute(text("""
            SELECT count(*) FROM company_facts
             WHERE symbol=:s AND filed IS NOT NULL AND filed > :a
        """), {"s": sym, "a": anchor}).scalar()
        out["n_filed_after_anchor_excluded"] = int(n_after or 0)
    except Exception as e:
        out["filed_error"] = str(e)
    try:
        r = conn.execute(text("""
            SELECT spot, realized_365d FROM xe_iter_context
             WHERE symbol=:s AND region=:r AND anchor=:a
        """), {"s": sym, "r": region, "a": anchor}).fetchone()
        if r is not None:
            out["panel_spot"] = float(r[0]) if r[0] is not None else None
            out["panel_realized_365d"] = float(r[1]) if r[1] is not None else None
    except Exception as e:
        out["panel_error"] = str(e)
    return out


def verify_faithfulness(conn, sample: list[tuple[str, str]],
                        region: str = REGION_DEFAULT) -> list[dict]:
    """With fix C OFF this harness must reproduce the DEPLOYED
    `invert_expectations` exactly. If it does not, every number below is about a
    different model than the one prod would run."""
    from ..engines.expectations import expectations_inversion as xe
    out = []
    for sym, anchor in sample:
        shared = build_shared(sym, anchor, conn, region)
        mine = solve_arm(shared, False) if shared.get("ok") else {"ok": False,
                                                                 "reason": shared.get("reason")}
        prev = xe.XE_INVERSION_GROWTH_REINVESTMENT
        xe.XE_INVERSION_GROWTH_REINVESTMENT = False
        try:
            real = xe.invert_expectations(sym, region, conn, anchor_date=anchor,
                                          persist=False, apply_fix=False)
        finally:
            xe.XE_INVERSION_GROWTH_REINVESTMENT = prev
        rec = {"symbol": sym, "anchor": anchor,
               "mine_ok": bool(mine.get("ok")), "real_ok": bool(real.get("invertible")),
               "mine_reason": mine.get("reason"), "real_reason": real.get("reason")}
        if mine.get("ok") and real.get("invertible"):
            ri = real.get("implied") or {}
            rec["d_implied_5y"] = abs(float(mine["implied_5y_cagr"])
                                      - float(ri.get("implied_5y_cagr")))
            rec["d_g0"] = abs(float(mine["g0"]) - float(ri.get("g0")))
            rec["d_mstar"] = abs(float(mine["mstar"]) - float(ri.get("terminal_margin")))
            rec["method_match"] = mine["method"] == (real.get("solve") or {}).get("method")
        out.append(rec)
    return out


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def _flag_snapshot() -> dict:
    import os
    from ..engines.expectations import expectations_inversion as xe
    from ..engines import forward_model as fm
    return {
        "XE_INVERSION_MARGIN_START_LATEST": xe.XE_INVERSION_MARGIN_START_LATEST,
        "XE_NWC_OPERATING_ONLY": os.getenv("XE_NWC_OPERATING_ONLY", "0"),
        "XE_INVERSION_BUYBACK_ENABLED": xe.XE_INVERSION_BUYBACK_ENABLED,
        "XE_INVERSION_EXIT_MULTIPLE_ENABLED": xe.XE_INVERSION_EXIT_MULTIPLE_ENABLED,
        "XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED": xe.XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED,
        "XE_INVERSION_QUALITY_WACC_ENABLED": xe.XE_INVERSION_QUALITY_WACC_ENABLED,
        "DCF_MIDYEAR_DISCOUNTING_ENABLED": fm.DCF_MIDYEAR_DISCOUNTING_ENABLED,
        "apply_fix_used_by_harness": False,
        "note": ("fix C is toggled IN-PROCESS on the module attribute; the env "
                 "var is never set, so nothing about the machine changes."),
    }


def run_dump(region: str = REGION_DEFAULT, limit: int | None = None) -> dict:
    """Re-solve every panel cell under both arms. Emits raw per-cell records;
    computes NO statistics (those live in scripts/xe_fixc_panel_stats.py so the
    pre-declared analysis is separable from the data generation)."""
    from ..db import get_engine
    conn = get_engine().connect()
    try:
        panel = load_panel(conn, region)
        if limit:
            panel = panel[:limit]
        cells = []
        for i, row in enumerate(panel):
            sym, anchor = row["symbol"], row["anchor"]
            rec = {
                "symbol": sym, "anchor": anchor,
                "panel_spot": _f(row.get("spot")),
                "realized_365d": _f(row.get("realized_365d")),
                "realized_180d": _f(row.get("realized_180d")),
            }
            shared = build_shared(sym, anchor, conn, region)
            if not shared.get("ok"):
                rec["shared_ok"] = False
                rec["shared_reason"] = shared.get("reason")
                cells.append(rec)
            else:
                rec["shared_ok"] = True
                rec.update({
                    "sector": shared.get("sector"),
                    "spot": shared["spot"], "wacc": shared["wacc"],
                    "margin_start": shared["margin_start"],
                    "ref_growth": _f(shared.get("ref_growth")),
                    "s2c": _f(shared.get("s2c")), "maint_pct": _f(shared.get("maint_pct")),
                    "capex": _f(shared.get("capex")), "nwc": _f(shared.get("nwc")),
                    "fixc_active": shared["fixc_active"],
                    "market_cap": shared["market_cap"],
                    "levered_unstable": shared["levered_unstable"],
                })
                rec["off"] = solve_arm(shared, False)
                rec["on"] = solve_arm(shared, True)
                cells.append(rec)
            if (i + 1) % 25 == 0:
                print(f"# progress {i+1}/{len(panel)}", file=sys.stderr, flush=True)
        return {
            "artifact": "xe_fixc_outcome_panel",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "region": region,
            "n_panel_rows": len(panel),
            "flags": _flag_snapshot(),
            "ref_growth_key": REF_GROWTH_KEY,
            "cells": cells,
        }
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _f(v):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and not math.isinf(f) else None


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "dump"
    from ..db import get_engine
    if cmd == "dump":
        limit = int(argv[2]) if len(argv) > 2 else None
        print(json.dumps(run_dump(limit=limit), default=str))
        return 0
    if cmd == "verify":
        conn = get_engine().connect()
        try:
            panel = load_panel(conn)
            step = max(1, len(panel) // 24)
            sample = [(p["symbol"], p["anchor"]) for p in panel[::step]][:24]
            out = {
                "faithfulness": verify_faithfulness(conn, sample),
                "pit": [pit_probe(s, a, conn) for s, a in sample],
                "flags": _flag_snapshot(),
            }
            print(json.dumps(out, default=str))
        finally:
            conn.close()
        return 0
    print(f"unknown command {cmd!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
