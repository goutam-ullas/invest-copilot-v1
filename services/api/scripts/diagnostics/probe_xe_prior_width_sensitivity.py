# lam diagnostic — READ ONLY. No writes, no LLM, no prod mutation.
# Reproduces the frozen pre-Phase-0 kernel channel state, then re-solves each
# symbol under sigma/mu perturbations of the fade driver `lam` (plus placebo
# controls on mstar and T) to test whether the fade parameter is what lets a
# high g0 reprice to spot.
import os
os.environ["XE_INVERSION_BUYBACK_ENABLED"] = "1"
os.environ["XE_INVERSION_EXIT_MULTIPLE_ENABLED"] = "1"
os.environ["XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED"] = "0"
os.environ["XE_INVERSION_QUALITY_WACC_ENABLED"] = "0"
os.environ["XE_INVERSION_MARGIN_START_LATEST"] = "0"
os.environ["XE_NWC_OPERATING_ONLY"] = "0"
os.environ["XE_INVERSION_GROWTH_REINVESTMENT"] = "0"

import json, math, statistics as st, sys, traceback

_ART = os.path.join(os.path.dirname(__file__), "..", "..", "docs", "forecasting",
                    "artifacts", "xe_inversion_baseline_pre_phase0.json")
with open(os.path.abspath(_ART)) as _f:
    _B = json.load(_f)
BASELINE = {"per_symbol": _B["per_symbol"], "consensus": _B["consensus_rev_cagr"],
            "gap": _B["implied_minus_consensus"]}

import app.engines.expectations.expectations_inversion as XI
from app.db import get_engine

BASE = BASELINE["per_symbol"]
CONS = BASELINE["consensus"]
SYMS = sorted(BASE.keys())

_cap = {}
_orig_solve = XI._solve_regularized

def _spy(ctx, spot, mu, sigma):
    _cap["ctx"] = ctx; _cap["spot"] = spot
    _cap["mu"] = dict(mu); _cap["sigma"] = dict(sigma)
    return _orig_solve(ctx, spot, mu, sigma)

XI._solve_regularized = _spy

# --- also capture the RAW base-rate cells feeding mu/sigma -------------------
import app.engines.expectations.base_rate_engine as BRE
_orig_get_prior = BRE.get_prior
_priors = {}

def _gp_spy(cohort, metric, horizon, conn=None, vintage=None):
    r = _orig_get_prior(cohort, metric, horizon, conn=conn, vintage=vintage)
    if r is not None:
        _priors["%s@%s" % (metric, horizon)] = {
            "n": r.get("n"), "mean": r.get("mean"), "sd": r.get("sd"),
            "median": r.get("median"), "quantiles": r.get("quantiles"),
            "cohort_level": r.get("cohort_level"), "fell_back": r.get("fell_back"),
            "levels_skipped": r.get("levels_skipped"), "source": r.get("source"),
        }
    return r

BRE.get_prior = _gp_spy
XI.bre.get_prior = _gp_spy


def _robust_sd(pr):
    """Interquartile scale (p75-p25)/1.349 -- a Gaussian-consistent scale
    estimator that a +300%-clipped right tail cannot inflate. None if absent."""
    if not pr:
        return None
    q = pr.get("quantiles") or {}
    try:
        lo = q.get("p25", q.get("0.25")); hi = q.get("p75", q.get("0.75"))
        if lo is None or hi is None:
            return None
        v = (float(hi) - float(lo)) / 1.349
        return v if v > 0 else None
    except Exception:
        return None

PIN = 1e-6   # sigma value that pins a driver at its prior mean

def variants(mu, sigma, priors=None):
    """(name, mu, sigma) tuples. Only the prior is perturbed; the kernel,
    the ctx and the price constraint are untouched."""
    out = []
    out.append(("base", dict(mu), dict(sigma)))
    # --- lam: pin at the prior mean (sigma -> 0) -------------------------
    s = dict(sigma); s["lam"] = PIN
    out.append(("lam_pin_0.25", dict(mu), s))
    # --- lam: vary the prior WIDTH ---------------------------------------
    for sv in (0.05, 0.10, 0.50, 1.00):
        s = dict(sigma); s["lam"] = sv
        out.append(("lam_sig_%.2f" % sv, dict(mu), s))
    # --- lam: vary the prior MEAN, pinned (what does fade LEVEL do?) ------
    for mv in (0.10, 0.15, 0.35, 0.50, 0.80):
        m = dict(mu); m["lam"] = mv
        s = dict(sigma); s["lam"] = PIN
        out.append(("lam_pin_%.2f" % mv, m, s))
    # --- PLACEBO controls: is lam special, or does loosening ANY driver
    #     absorb the gap the same way? ------------------------------------
    s = dict(sigma); s["T"] = PIN
    out.append(("T_pin", dict(mu), s))
    s = dict(sigma); s["mstar"] = sigma["mstar"] * 4.0
    out.append(("mstar_sig_x4", dict(mu), s))
    s = dict(sigma); s["mstar"] = PIN
    out.append(("mstar_pin", dict(mu), s))
    s = dict(sigma); s["g0"] = sigma["g0"] * 4.0
    out.append(("g0_sig_x4", dict(mu), s))
    s = dict(sigma); s["g0"] = sigma["g0"] * 0.25
    out.append(("g0_sig_q4", dict(mu), s))
    # --- ROBUST prior scale: the stored SD is a MOMENT of a distribution
    #     winsorized only at +300% 1y growth, so a fat right tail inflates it.
    #     The interquartile scale is the same distribution's typical spread.
    rg = _robust_sd((priors or {}).get("rev_cagr@1"))
    rm = _robust_sd((priors or {}).get("margin_delta@5"))
    if rg:
        s = dict(sigma); s["g0"] = max(0.02, rg)
        out.append(("g0_sig_robust", dict(mu), s))
    if rg and rm:
        s = dict(sigma); s["g0"] = max(0.02, rg); s["mstar"] = max(0.02, rm)
        out.append(("both_sig_robust", dict(mu), s))
    return out

def sens(ctx, mu, sigma):
    """sigma_i * J_i at the prior point = each driver's share of the KKT step
    measured in prior-SD units (the KKT allocation is x_i-mu_i = nu*sigma_i^2*J_i)."""
    x = {k: XI._clampd(k, mu[k]) for k in XI._DRIVER_ORDER}
    c = XI.implied_price(x, ctx)
    out = {}
    for k in XI._DRIVER_ORDER:
        step = max(1e-4, abs(x[k]) * 1e-3)
        xp = dict(x); xp[k] = x[k] + step
        J = (XI.implied_price(xp, ctx) - c) / step
        out[k] = {"J": J, "sigJ": sigma[k] * J, "sig2J": (sigma[k] ** 2) * J}
    out["_prior_price"] = c
    return out

results = {}
eng = get_engine()
with eng.connect() as conn:
    for i, sym in enumerate(SYMS):
        try:
            _cap.clear(); _priors.clear()
            r = XI.invert_expectations(sym, region="us", conn=conn,
                                       persist=False, apply_fix=True)
            if not r.get("invertible") or "ctx" not in _cap:
                results[sym] = {"skip": r.get("reason") or "no_ctx"}
                continue
            ctx, spot = _cap["ctx"], _cap["spot"]
            mu, sigma = _cap["mu"], _cap["sigma"]
            rec = {"mu": mu, "sigma": sigma, "priors": dict(_priors),
                   "sens": sens(ctx, mu, sigma),
                   "spot": spot, "variants": {}}
            for name, mv, sv in variants(mu, sigma, dict(_priors)):
                d, pc, meth = _orig_solve(ctx, spot, mv, sv)
                resid = (pc - spot) / spot if spot > 0 else None
                conv = bool(resid is not None and abs(resid) <= XI._PRICE_TOL)
                at_bound = meth == "g0_bisection" and (
                    abs(d["g0"] - XI._BOUNDS["g0"][1]) < 1e-6
                    or abs(d["g0"] - XI._BOUNDS["g0"][0]) < 1e-6)
                capped = (not conv and at_bound and resid is not None
                          and abs(resid) <= XI._CAP_TOL)
                rec["variants"][name] = {
                    "g0": d["g0"], "lam": d["lam"], "mstar": d["mstar"], "T": d["T"],
                    "impl5y": XI._implied_5y_cagr(d, ctx),
                    "method": meth, "converged": conv, "capped": capped,
                    "resid": resid,
                    "margin_start": ctx.margin_start,
                }
            results[sym] = rec
            if i % 10 == 0:
                print("... %d/%d %s" % (i, len(SYMS), sym), flush=True)
        except Exception as e:
            results[sym] = {"skip": "exc: %s" % e}
            print("ERR %s: %s" % (sym, e), flush=True)

print("=== RESULTS_JSON_BEGIN ===", flush=True)
print(json.dumps({"results": results}, default=str))
print("=== RESULTS_JSON_END ===", flush=True)
