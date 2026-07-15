# app/evals/macro_factor_backtest.py
"""P1 — does a regime/macro-factor tilt ADD to momentum? (deterministic, PIT, walk-forward)

Layer A of the structured real-economy engine. For each quarterly anchor over a deep
grid (2015+), we:
  1. recompute every name's macro factor betas PIT (`macro_betas`, from `factor_panel`);
  2. WALK-FORWARD predict the name's forward return by fitting a cross-sectional ridge
     of realized forward return on the beta vector using ONLY prior resolved anchors
     (expanding window — no look-ahead, premia never fit on the eval anchor);
  3. ablate the macro-factor signal, and momentum+macro, against momentum-alone on the
     institutional harness (`portfolio_metrics` + `forecast_significance`).

Keeper test: momentum+macro beats momentum on net L/S Sharpe AND the IC lift is
significant (paired CI excludes 0), walk-forward. No LLM, no fitting on the eval.

Run on a machine with prod DB (after `factor_panel.ensure_factor_panel`):
    python -m app.evals.macro_factor_backtest
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from typing import Any

from datetime import timedelta

from ..db import get_engine
from ..engines.expectations import common
from . import forecast_significance as fs
from . import macro_betas as mb
from . import pit_fundamentals as pf
from . import portfolio_metrics as pm
from . import quant_signals as qs
from . import research_config as rc
from . import factor_panel as fpanel

HORIZONS = (90, 180, 365)
MIN_TRAIN_ANCHORS = 6      # need this many prior resolved anchors before predicting
RIDGE_ALPHA = 5.0          # cross-sectional ridge shrinkage (standardized design)


def extended_anchors() -> list[str]:
    """Quarterly anchors 2015-01 .. 2026-04 (deep grid for multi-regime power)."""
    out: list[str] = []
    for yr in range(2015, 2027):
        for md in ("01-02", "04-01", "07-01", "10-01"):
            if yr == 2026 and md in ("07-01", "10-01"):
                continue
            out.append(f"{yr}-{md}")
    return out


def _zmap(raw: dict[str, float]) -> dict[str, float]:
    """Standardize a {symbol: value} map (one anchor's cross-section)."""
    vals = [v for v in raw.values() if v is not None and math.isfinite(v)]
    if len(vals) < 3:
        return {}
    m = sum(vals) / len(vals)
    sd = math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals)) or 1.0
    return {s: (v - m) / sd for s, v in raw.items() if v is not None and math.isfinite(v)}


def _ridge_fit(X: list[list[float]], y: list[float], alpha: float):
    import numpy as np
    A = np.array(X, dtype=float)
    yv = np.array(y, dtype=float)
    mu = A.mean(axis=0)
    sd = A.std(axis=0)
    sd[sd == 0] = 1.0
    As = (A - mu) / sd
    ybar = yv.mean()
    yc = yv - ybar
    p = As.shape[1]
    coef = np.linalg.solve(As.T @ As + alpha * np.eye(p), As.T @ yc)
    return (mu, sd, ybar, coef)


def _ridge_pred(model, x: list[float]) -> float:
    import numpy as np
    mu, sd, ybar, coef = model
    xs = (np.array(x, dtype=float) - mu) / sd
    return float(ybar + xs @ coef)


def run(*, symbols: tuple[str, ...] | None = None, anchors: list[str] | None = None,
        horizons: tuple[int, ...] = HORIZONS, region: str = "us",
        lookback_weeks: int = mb.DEFAULT_LOOKBACK, n_boot: int = 2000) -> dict[str, Any]:
    import os, time
    _prof = os.getenv("MFB_PROFILE") == "1"
    _t = {}

    def _mark(k, t0):
        if _prof:
            _t[k] = _t.get(k, 0.0) + (time.time() - t0)

    symbols = [s.upper() for s in (symbols or rc.EXPANDED_UNIVERSE)]
    anchors = list(anchors or extended_anchors())
    eng = get_engine()
    factors = list(fpanel.FACTORS)

    # ---- PRELOAD everything once (no per-anchor DB reads) ------------------ #
    _t0 = time.time()
    with eng.connect() as conn:
        price_cache = {s: qs.load_price_series(conn, s, region) for s in symbols}
        factor_cache = fpanel.load_factor_cache(conn, region)
        sector_map = pf._sector_map(conn, symbols)
        latest = max((series[-1][0] for series in price_cache.values() if series), default=None)
        _mark("preload", _t0)

        # ---- one in-memory pass: ctx (spot/sector/realized) + betas + momentum
        ctx_all: dict[str, dict] = {}
        betas_by_anchor: dict[str, dict[str, dict[str, float]]] = {}
        mom_by_anchor: dict[str, dict[str, float]] = {}
        for anc in anchors:
            a = common._to_dt(anc)
            if a is None:
                continue
            ctx: dict = {}
            mom: dict[str, float] = {}
            for s in symbols:
                series = price_cache.get(s)
                if not series:
                    continue
                spot = qs._asof(series, a)
                if not spot or spot <= 0:
                    continue
                meta = {"spot": spot, "sector": sector_map.get(s, "UNKNOWN")}
                for h in horizons:
                    fut_day = a + timedelta(days=int(h))
                    if latest is not None and fut_day > latest:
                        meta[f"realized_{h}d"] = None
                    else:
                        fut = qs._asof(series, fut_day)
                        meta[f"realized_{h}d"] = (fut / spot - 1.0) if fut else None
                ctx[(s, anc)] = meta
                m = qs._ret2(series, a, recent=30, old=365)   # 12-1 momentum
                if m is not None:
                    mom[s] = m
            if not ctx:
                continue
            ctx_all[anc] = ctx
            mom_by_anchor[anc] = mom
            _tb = time.time()
            betas_by_anchor[anc] = mb.betas_for_universe(
                conn, symbols=symbols, as_of=anc, lookback_weeks=lookback_weeks,
                region=region, price_cache=price_cache, factor_cache=factor_cache)
            _mark("betas", _tb)

    ok_anchors = [a for a in anchors if a in betas_by_anchor and betas_by_anchor[a]]
    coverage = {"anchors_total": len(anchors), "anchors_with_betas": len(ok_anchors),
                "factors": factors,
                "avg_names_with_betas": (sum(len(betas_by_anchor[a]) for a in ok_anchors) /
                                         len(ok_anchors)) if ok_anchors else 0}

    sorted_anchors = [a for a in anchors if a in ok_anchors]
    anchor_dt = {a: common._to_dt(a) for a in sorted_anchors}

    out: dict[str, Any] = {"coverage": coverage, "by_horizon": {}}
    for h in horizons:
        hd = timedelta(days=int(h))
        # per-anchor RESOLVED training rows (betas vec, realized) for this horizon
        per_anchor: dict[str, tuple[list[list[float]], list[float]]] = {}
        for a in sorted_anchors:
            Xa: list[list[float]] = []
            ya: list[float] = []
            for sym, bvec in betas_by_anchor[a].items():
                meta = ctx_all[a].get((sym, a))
                r = meta.get(f"realized_{h}d") if meta else None
                if r is not None:
                    Xa.append([bvec.get(f, 0.0) for f in factors])
                    ya.append(float(r))
            per_anchor[a] = (Xa, ya)

        rows_macro: list[dict] = []
        rows_mom: list[dict] = []
        rows_both: list[dict] = []
        for ti, anc in enumerate(sorted_anchors):
            ctx = ctx_all[anc]
            betas = betas_by_anchor[anc]
            # training = ONLY anchors whose label RESOLVED before this anchor (no overlap leak)
            train_X: list[list[float]] = []
            train_y: list[float] = []
            n_train_anchors = 0
            for tp in sorted_anchors[:ti]:
                if anchor_dt[tp] + hd <= anchor_dt[anc]:
                    Xa, ya = per_anchor[tp]
                    if ya:
                        train_X.extend(Xa)
                        train_y.extend(ya)
                        n_train_anchors += 1
            macro_raw: dict[str, float] = {}
            if n_train_anchors >= MIN_TRAIN_ANCHORS and len(train_y) >= 50:
                model = _ridge_fit(train_X, train_y, RIDGE_ALPHA)
                for sym, bvec in betas.items():
                    macro_raw[sym] = _ridge_pred(model, [bvec.get(f, 0.0) for f in factors])
            macro_z = _zmap(macro_raw)
            mom_z = _zmap(mom_by_anchor.get(anc, {}))
            for sym in betas:
                meta = ctx.get((sym.upper(), anc))
                if not meta:
                    continue
                realized = meta.get(f"realized_{h}d")
                if realized is None:
                    continue
                base = {"symbol": sym.upper(), "anchor": anc, "horizon": h,
                        "sector": meta.get("sector") or "UNKNOWN", "realized_return": realized}
                if sym in mom_z:
                    rows_mom.append({**base, "implied_return": mom_z[sym]})
                if sym in macro_z:
                    rows_macro.append({**base, "implied_return": macro_z[sym]})
                    if sym in mom_z:
                        rows_both.append({**base, "implied_return": mom_z[sym] + macro_z[sym]})

        # restrict momentum to the SAME cells the macro signal predicted (fair paired compare)
        macro_keys = {(r["symbol"], r["anchor"]) for r in rows_macro}
        rows_mom_matched = [r for r in rows_mom if (r["symbol"], r["anchor"]) in macro_keys]

        def _slim(o):
            if not o.get("ok"):
                return {"ok": False, "reason": o.get("reason"), "n": o.get("n")}
            lsn, lon, mkt = o["long_short_net"], o["long_only_vs_market_net"], o["market_benchmark"]
            return {"ok": True, "n_rebalances": o["n_rebalances"],
                    "ls_net_sharpe": lsn.get("sharpe"), "ls_net_ann_return": lsn.get("ann_return"),
                    "lo_net_ir": lon.get("information_ratio"), "lo_net_alpha_ann": lon.get("alpha_ann"),
                    "lo_net_beta": lon.get("beta"), "market_ann_return": mkt.get("ann_return")}

        _tp = time.time()
        pf_macro = pm.evaluate(rows_macro, horizon=h, sector_neutral=True)
        pf_mom = pm.evaluate(rows_mom_matched, horizon=h, sector_neutral=True)
        pf_both = pm.evaluate(rows_both, horizon=h, sector_neutral=True)
        _mark("portfolio", _tp)
        keeper = ("pooled_ic", "sn_ic", "top_bottom_spread", "magnitude_corr")

        def _pts(rows):   # point ICs — no bootstrap needed
            return {"pooled_ic": fs.pooled_ic(rows), "sn_ic": fs.sn_ic(rows),
                    "top_bottom_spread": fs.top_bottom_spread(rows),
                    "magnitude_corr": fs.magnitude_corr(rows)}

        # only the marginal-contribution paired diffs need the bootstrap (4 keepers)
        _tc = time.time()
        add_sig = {m: fs.paired_diff(rows_both, rows_mom_matched, m, n_boot=n_boot) for m in keeper}
        _mark("bootstrap", _tc)
        out["by_horizon"][h] = {
            "n_rows": {"macro": len(rows_macro), "mom_matched": len(rows_mom_matched),
                       "both": len(rows_both)},
            "portfolio": {"mom": _slim(pf_mom), "macro": _slim(pf_macro), "both": _slim(pf_both)},
            "ic_points": {"mom": _pts(rows_mom_matched), "macro": _pts(rows_macro),
                          "both": _pts(rows_both)},
            "add_significance_both_minus_mom": {m: {
                "diff": add_sig[m]["diff_point"], "ci95": add_sig[m]["diff_ci95"],
                "p": add_sig[m]["bootstrap_p_two_sided"],
                "significant": add_sig[m]["significant_5pct"]} for m in keeper},
        }
    if _prof:
        print("PROFILE(s):", {k: round(v, 1) for k, v in _t.items()})
    return out


def _verdict(out: dict[str, Any]) -> str:
    """Honest multi-horizon summary. 90d is the cleanest (quarterly anchors are
    non-overlapping at a 90d horizon); 180/365d overlap → read as directional."""
    lines = []
    for h, d in out["by_horizon"].items():
        pm_, pmac = d["portfolio"]["mom"], d["portfolio"]["macro"]
        if not (pm_.get("ok") and pmac.get("ok")):
            lines.append(f"{h}d: insufficient coverage")
            continue
        macro_beats = (pmac.get("ls_net_sharpe") or -9) > (pm_.get("ls_net_sharpe") or -9)
        sigs = [m for m, s in d["add_significance_both_minus_mom"].items()
                if s["significant"] and (s["diff"] or 0) > 0]
        note = "non-overlap" if h == 90 else "overlap"
        lines.append(f"{h}d[{note}]: macro-alone Sharpe {pmac.get('ls_net_sharpe'):.2f} "
                     f"vs mom {pm_.get('ls_net_sharpe'):.2f} ({'BEATS' if macro_beats else 'below'}); "
                     f"{len(sigs)}/4 add-metrics sig")
    h90 = out["by_horizon"].get(90)
    head = "INCONCLUSIVE"
    if h90 and h90["portfolio"]["mom"].get("ok"):
        beats = (h90["portfolio"]["macro"].get("ls_net_sharpe") or -9) > \
                (h90["portfolio"]["mom"].get("ls_net_sharpe") or -9)
        nsig = sum(1 for s in h90["add_significance_both_minus_mom"].values()
                   if s["significant"] and (s["diff"] or 0) > 0)
        head = ("MACRO FACTOR ADDS (clean 90d): macro beats momentum + significant IC lift"
                if beats and nsig >= 2 else
                "MARGINAL at clean 90d — inspect")
    return head + " | " + " | ".join(lines)


if __name__ == "__main__":
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\nVERDICT:", _verdict(res))
