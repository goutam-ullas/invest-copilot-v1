# app/evals/ff_alpha.py
"""FF5+MOM ALPHA SCORECARD — the instrument that separates ALPHA from repackaged factor premia.

Every result this session was sector-neutral rank IC. IC IS NOT ALPHA. A signal can have IC 0.045 and EXACTLY
ZERO alpha if it just loads on a known factor — and our momentum floor does so BY CONSTRUCTION (12-1 momentum
IS Carhart's MOM; the mom+fund blend is MOM + HML). "Our momentum 0.045 beats Street 0.019" compares a
purchasable factor premium (5bps in an ETF) to a name-specific forecast — close to meaningless.

The real test: form the strategy's dollar-neutral L/S book, get its monthly return series, and regress on
Fama-French 5 factors + Momentum (Ken French data library, free, back to 1926):
    r_strategy(t) = alpha + b1*(Mkt-RF) + b2*SMB + b3*HML + b4*RMW + b5*CMA + b6*MOM + e(t)
ALPHA (the intercept) with a significant positive t-stat is the only thing that means "edge beyond what anyone
can buy." This is also the correct lens for V4 later: if the LLM's fair values carry name-specific information
beyond factor loadings, it shows up as FF-alpha; if V4 is repackaged momentum/value, alpha ~= 0.

EXPECTED (and the point): momentum-L/S alpha vs MOM ~= 0 — that VALIDATES the instrument (a known factor shows
no alpha against itself) and honestly reframes the "better than Wall Street" claim. The live question is whether
the BLEND or V4 shows alpha BEYOND the factors.

Momentum strategies run on the survivorship-free PIT panel (pit_price_daily). Fundamental/blend strategies need
company_facts -> survivor universe (bias proven ~0 this session).

    python -m app.evals.ff_alpha
"""
from __future__ import annotations

import io
import json
import logging
import math
import urllib.request
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Callable

from sqlalchemy import text

from ..db import get_engine
from . import pit_survivorship_test as pit
from . import portfolio_metrics as pm

log = logging.getLogger(__name__)

_FF5_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_5_Factors_2x3_CSV.zip"
_MOM_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Momentum_Factor_CSV.zip"


# --------------------------------------------------------------------------- #
# Fama-French factor loader                                                   #
# --------------------------------------------------------------------------- #
def _dl_zip_csv(url: str) -> str:
    with urllib.request.urlopen(url, timeout=90) as r:
        z = zipfile.ZipFile(io.BytesIO(r.read()))
        return z.read(z.namelist()[0]).decode("latin-1")


def _parse_monthly(txt: str, n_vals: int) -> dict[str, list[float]]:
    """Ken French monthly CSV: a `YYYYMM, v1, v2, ...` block, then an annual block (YYYY) we must stop at.
    Returns {YYYYMM: [floats]} in DECIMAL (source is percent)."""
    out: dict[str, list[float]] = {}
    for line in txt.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < n_vals + 1:
            continue
        key = parts[0]
        if len(key) != 6 or not key.isdigit():   # 6-digit YYYYMM only (skips the annual YYYY section)
            continue
        try:
            vals = [float(parts[i]) / 100.0 for i in range(1, n_vals + 1)]
        except ValueError:
            continue
        out[key] = vals
    return out


def load_ff_factors() -> dict[str, dict[str, float]]:
    """{YYYYMM: {mkt_rf, smb, hml, rmw, cma, mom, rf}} in decimal monthly returns."""
    ff5 = _parse_monthly(_dl_zip_csv(_FF5_URL), 6)   # Mkt-RF, SMB, HML, RMW, CMA, RF
    mom = _parse_monthly(_dl_zip_csv(_MOM_URL), 1)   # Mom
    out: dict[str, dict[str, float]] = {}
    for k, v in ff5.items():
        if k not in mom:
            continue
        out[k] = {"mkt_rf": v[0], "smb": v[1], "hml": v[2], "rmw": v[3], "cma": v[4],
                  "rf": v[5], "mom": mom[k][0]}
    return out


# --------------------------------------------------------------------------- #
# OLS with HAC-lite t-stats                                                    #
# --------------------------------------------------------------------------- #
def _ols(y: list[float], X: list[list[float]]) -> dict[str, Any]:
    import numpy as np
    Y = np.asarray(y, float)
    Xm = np.asarray(X, float)                       # includes intercept column
    n, k = Xm.shape
    if n <= k:
        return {"ok": False, "reason": f"n={n} <= k={k}"}
    beta, *_ = np.linalg.lstsq(Xm, Y, rcond=None)
    resid = Y - Xm @ beta
    dof = n - k
    sigma2 = float(resid @ resid) / dof
    XtX_inv = np.linalg.inv(Xm.T @ Xm)
    se = np.sqrt(np.diag(sigma2 * XtX_inv))
    t = beta / se
    ss_tot = float(((Y - Y.mean()) ** 2).sum())
    r2 = 1.0 - float(resid @ resid) / ss_tot if ss_tot > 0 else None
    return {"ok": True, "beta": beta.tolist(), "se": se.tolist(), "t": t.tolist(),
            "n": n, "dof": dof, "r2": r2}


# --------------------------------------------------------------------------- #
# Strategy monthly return series                                               #
# --------------------------------------------------------------------------- #
def momentum_monthly_returns(anchors: list[str], hold_days: int = 30,
                             signal_key: str = "mom") -> dict[str, float]:
    """Dollar-neutral, sector-neutral 12-1-momentum L/S book at each monthly anchor, held `hold_days`.
    Returns {anchor: portfolio return}. Survivorship-free (from pit_price_daily)."""
    cells = pit.build(anchors, horizons=(hold_days,))
    series: dict[str, float] = {}
    for a, rows in cells.items():
        cross = [{"symbol": r["symbol"], "sector": r["sector"], "implied_return": r.get(signal_key),
                  "realized_return": r["realized"].get(hold_days)}
                 for r in rows
                 if isinstance(r.get(signal_key), float) and math.isfinite(r[signal_key])
                 and r["realized"].get(hold_days) is not None]
        if len(cross) < 30:
            continue
        w = pm._zscore_neutral(cross, sector_neutral=True)
        real = {r["symbol"]: r["realized_return"] for r in cross}
        series[a] = sum(w[s] * real[s] for s in w)
    return series


def _yyyymm(anchor: str) -> str:
    return anchor[:4] + anchor[5:7]


def regress_on_ff(strat: dict[str, float], ff: dict[str, dict[str, float]],
                  factors=("mkt_rf", "smb", "hml", "rmw", "cma", "mom"),
                  *, subtract_rf: bool = False) -> dict[str, Any]:
    """Regress the strategy's monthly return on the chosen FF factors. Alpha = intercept (MONTHLY);
    also reported annualized.

    `subtract_rf` SELECTS THE SPECIFICATION AND IS NOT COSMETIC.

      * FALSE (default) — for a SELF-FINANCING series: a long/short book, or any ACTIVE
        (book minus benchmark) series, where the risk-free rate cancels between the two legs.
        This is the original behaviour and every existing caller keeps it.
      * TRUE — for a FUNDED, LONG-ONLY ABSOLUTE return. `mkt_rf` is an EXCESS return, so
        regressing a raw total return against it puts the risk-free rate into the intercept:

            r_t = rf_t + a + b*mkt_rf_t + e   =>   alpha_reported = alpha_true + mean(rf)

        Over 2005-2026 mean rf is 1.72%/yr, so a long-only book regressed without this flag
        reports an alpha 1.72pp too HIGH. That is exactly how the QV long-only book's absolute
        alpha came to be recorded as -0.02% (t -0.01) when the correctly specified figure is
        about -1.77%/yr — the difference between "prices like the market" and "loses to it".

    Never raises."""
    rows = []
    for a, r in sorted(strat.items()):
        ym = _yyyymm(a)
        if ym in ff and math.isfinite(r):
            rr = r - (ff[ym].get("rf") or 0.0) if subtract_rf else r
            rows.append((rr, ff[ym]))
    if len(rows) < len(factors) + 4:
        return {"ok": False, "reason": f"only {len(rows)} aligned months"}
    y = [r for r, _ in rows]
    X = [[1.0] + [f[k] for k in factors] for _, f in rows]
    res = _ols(y, X)
    if not res.get("ok"):
        return res
    names = ["alpha"] + list(factors)
    coef = {names[i]: {"beta": round(res["beta"][i], 5), "t": round(res["t"][i], 2)}
            for i in range(len(names))}
    a_m = res["beta"][0]
    return {"ok": True, "n_months": res["n"], "r2": round(res["r2"], 3) if res["r2"] is not None else None,
            "alpha_monthly": round(a_m, 5), "alpha_annualized_pct": round(((1 + a_m) ** 12 - 1) * 100, 2),
            "alpha_t": round(res["t"][0], 2), "alpha_significant": abs(res["t"][0]) > 2.0,
            "loadings": coef,
            # Which specification produced this alpha. Recorded because the two differ by
            # mean(rf) (~1.72%/yr on 2005-2026) and a reader cannot tell them apart from the
            # number alone.
            "spec": ("excess (rf subtracted; funded long-only)" if subtract_rf
                     else "raw (self-financing L/S or active series; rf cancels)"),
            "subtract_rf": bool(subtract_rf),
            "raw_mean_monthly": round(sum(y) / len(y), 5),
            "raw_ann_pct": round(((1 + sum(y) / len(y)) ** 12 - 1) * 100, 2)}


def run(*, hold_days: int = 30) -> dict[str, Any]:
    ff = load_ff_factors()
    anchors = pit.monthly_anchors(start="2022-08-01", end="2026-04-01")
    strat = momentum_monthly_returns(anchors, hold_days=hold_days)
    # Full model (vs all 6 incl MOM) AND value-only model (FF5, NO mom) — the latter shows momentum's
    # RAW premium; the former shows whether momentum has alpha BEYOND the momentum factor (~0 expected).
    full = regress_on_ff(strat, ff, factors=("mkt_rf", "smb", "hml", "rmw", "cma", "mom"))
    ff5only = regress_on_ff(strat, ff, factors=("mkt_rf", "smb", "hml", "rmw", "cma"))
    return {"strategy": "within_sector_momentum_LS_monthly", "hold_days": hold_days,
            "n_strategy_months": len(strat), "ff_months_available": len(ff),
            "vs_FF5_plus_MOM": full, "vs_FF5_only": ff5only}


# ---------------------------------------------------------------------------
# F1 — point the instrument at the BOOKS, not just at momentum                #
# ---------------------------------------------------------------------------
# This module was written to "separate ALPHA from repackaged factor premia" and then only ever run
# on within-sector momentum (i.e. MOM tested against itself, a sanity check). It was never run on
# `qv_factor`, on any admitted pod, or on any sealed allocator track — so the flagship equity leg's
# alpha was untested. That matters more than a 60%-of-capital framing suggests: the measured
# baseline has the best allocator at Sharpe 1.661 against QV standalone at 1.698, so the book is
# very nearly its equity leg, and QV is `0.5*z(quality) + 0.5*z(value)` — definitionally an
# RMW + HML portfolio.
#
# READ THE OUTPUT CAREFULLY BY POD TYPE:
#   * EQUITY books (qv_factor, the ensemble, equity-selection pods) — alpha here is the real
#     question. ~0 means the book is purchasable factor premia in an ETF wrapper.
#   * NON-EQUITY books (futures, FX, carry, credit, merger-arb) — FF5+MOM are EQUITY factors, so a
#     near-zero loading is expected and a positive alpha mostly restates the pod's own Sharpe. For
#     these, the regression is an ORTHOGONALITY check (is this secretly equity beta?), NOT an alpha
#     test. Reported, but do not read it as skill.

EQUITY_BOOKS = {"qv_factor", "qv_factor_v2", "neutral_ls", "event_pead", "forensic_quality",
                "insider_flow", "rating_drift", "assumption_value_gap"}


def book_alpha(series: dict, label: str, ff: dict | None = None, *,
               subtract_rf: bool = False) -> dict:
    """FF5+MOM and FF5-only regressions for ONE book's monthly net-return series.

    `series` is {ym: net_return} (what every pod's net_return_series returns) or {anchor: return};
    `_yyyymm` handles both.

    `subtract_rf` must be TRUE for a FUNDED LONG-ONLY ABSOLUTE series and FALSE for a
    self-financing L/S book or an ACTIVE (book-minus-benchmark) series — see `regress_on_ff`.
    Passing it wrongly shifts alpha by mean(rf), ~1.72%/yr on 2005-2026. Every book in
    `EQUITY_BOOKS` and every pod series here is L/S or active, so the default is correct for
    them; a long-only absolute series must opt in.

    Never raises — a book that cannot be regressed reports why."""
    try:
        ff = ff if ff is not None else load_ff_factors()
        if not series:
            return {"book": label, "ok": False, "reason": "empty_series"}
        full = regress_on_ff(series, ff, factors=("mkt_rf", "smb", "hml", "rmw", "cma", "mom"),
                             subtract_rf=subtract_rf)
        ff5 = regress_on_ff(series, ff, factors=("mkt_rf", "smb", "hml", "rmw", "cma"),
                            subtract_rf=subtract_rf)
        is_eq = label in EQUITY_BOOKS
        return {"book": label, "ok": bool(full.get("ok")), "is_equity_book": is_eq,
                "interpretation": ("alpha is the real question — ~0 means purchasable factor premia"
                                   if is_eq else
                                   "NON-equity book: FF5+MOM are equity factors, so read this as an "
                                   "orthogonality check, not an alpha test"),
                "vs_FF5_plus_MOM": full, "vs_FF5_only": ff5}
    except Exception as e:  # noqa: BLE001
        log.warning("book_alpha(%s) failed: %s", label, e)
        return {"book": label, "ok": False, "reason": str(e)[:200]}


def run_books(*, qv_model_version: str | None = None) -> dict[str, Any]:
    """Run the FF scorecard over every book the fund track actually seals: the QV equity leg, each
    admitted diversifier pod, and each sealed allocator track. This is the F1 deliverable.

    `qv_model_version` lets the caller point the equity leg at a staged re-quote (e.g.
    'qv_factor:v1r2') instead of the canonical cached series. Never raises."""
    from . import combined_book as cb
    from . import qv_pod as qp
    ff = load_ff_factors()
    out: dict[str, Any] = {"test": "ff_alpha_books", "n_ff_months": len(ff), "books": {}}

    series_by: dict[str, dict] = {}
    for _mv, bt in cb.deterministic_multistrat_specs():
        try:
            s = cb._pod_net_series(bt) or {}
        except Exception as e:  # noqa: BLE001
            out["books"][bt] = {"book": bt, "ok": False, "reason": str(e)[:200]}
            continue
        if bt == "qv_factor" and qv_model_version:
            s = qp.net_return_series(model_version=qv_model_version) or s
        series_by[bt] = s

    for bt, s in series_by.items():
        out["books"][bt] = book_alpha(s, bt, ff)

    # Equal-capital combined book over the pods' common months — the simplest sealed aggregate.
    common = sorted(set.intersection(*[set(v) for v in series_by.values()])) if len(series_by) > 1 else []
    if common:
        n = len(series_by)
        combined = {m: sum(v[m] for v in series_by.values()) / n for m in common}
        out["books"]["_combined_equal_capital"] = book_alpha(combined, "_combined_equal_capital", ff)
    return out


def _summary_books(o) -> str:
    L = [f"FF5+MOM ALPHA BY BOOK (ff_months={o.get('n_ff_months')})",
         f"  {'book':24s} {'type':>7s} {'alpha_ann%':>11s} {'t':>6s} {'sig':>5s} "
         f"{'hml':>7s} {'rmw':>7s} {'mkt':>7s} {'R2':>6s}"]
    for bt, d in o.get("books", {}).items():
        if not d.get("ok"):
            L.append(f"  {bt:24s} {'':>7s} {d.get('reason', 'n/a')}")
            continue
        f = d["vs_FF5_plus_MOM"]
        ld = f.get("loadings", {})
        typ = "EQUITY" if d.get("is_equity_book") else "other"
        L.append(f"  {bt:24s} {typ:>7s} {f['alpha_annualized_pct']:>11.2f} {f['alpha_t']:>6.2f} "
                 f"{str(f['alpha_significant']):>5s} "
                 f"{ld.get('hml', {}).get('beta', 0):>7.3f} {ld.get('rmw', {}).get('beta', 0):>7.3f} "
                 f"{ld.get('mkt_rf', {}).get('beta', 0):>7.3f} {str(f.get('r2')):>6s}")
    L.append("  READ: for EQUITY books, alpha ~0 with large hml/rmw loadings = repackaged premia.")
    L.append("        for 'other' (futures/FX/carry/credit/merger), this is an ORTHOGONALITY check.")
    return "\n".join(L)


def _summary(o):
    lines = [f"strat={o['strategy']} months={o['n_strategy_months']}"]
    for label, key in (("FF5+MOM", "vs_FF5_plus_MOM"), ("FF5-only", "vs_FF5_only")):
        d = o[key]
        if not d.get("ok"):
            lines.append(f"[{label}] {d.get('reason')}")
            continue
        lines.append(f"[{label}] alpha_ann={d['alpha_annualized_pct']}% t={d['alpha_t']} "
                     f"sig={d['alpha_significant']} R2={d['r2']} | mom_load="
                     f"{d['loadings'].get('mom',{}).get('beta')} hml_load={d['loadings'].get('hml',{}).get('beta')} "
                     f"| raw_ann={d['raw_ann_pct']}%")
    return " || ".join(lines)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    from . import book_backtest as bb
    if sys.argv[1:2] == ["books"]:
        bb._ensure_env()
        mv = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--qv-version=")), None)
        res = run_books(qv_model_version=mv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary_books(res))
    else:
        res = run()
        print(json.dumps(res, indent=2, default=str))
        print("\n[FF-ALPHA] " + _summary(res))
