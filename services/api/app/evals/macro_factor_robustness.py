# app/evals/macro_factor_robustness.py
"""P1 robustness — is the macro-factor-adds-to-momentum win STABLE? (deterministic, PIT)

The P1 backtest showed a regime/macro-factor tilt adds to momentum (clean 90d:
macro-alone L/S Sharpe 0.81 > mom 0.72; mom+macro 0.89). Before trusting it we
stress it along four axes, all at the clean 90d (non-overlapping) horizon:

  * leave-one-factor-out (LOFO) — no single factor drives the win;
  * ridge-alpha sensitivity — not an artifact of one shrinkage value;
  * lookback sensitivity — not an artifact of the 156w beta window;
  * sub-period stability — holds in 2015-2020 AND 2020-2026 separately.

Point metrics only (Sharpe + IC deltas) so the sweep is fast; the baseline's
bootstrap significance is already established in the P1 run. Preloads once and
recomputes betas only when the factor set / lookback changes. No LLM.

    python -m app.evals.macro_factor_robustness
"""
from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

from ..db import get_engine
from ..engines.expectations import common
from . import factor_panel as fpanel
from . import forecast_significance as fs
from . import macro_betas as mb
from . import pit_fundamentals as pf
from . import portfolio_metrics as pm
from . import quant_signals as qs
from . import research_config as rc
from .macro_factor_backtest import (MIN_TRAIN_ANCHORS, RIDGE_ALPHA, _ridge_fit,
                                     _ridge_pred, _zmap, extended_anchors)

HORIZON = 90


def _preload(conn, symbols, region):
    price_cache = {s: qs.load_price_series(conn, s, region) for s in symbols}
    factor_cache = fpanel.load_factor_cache(conn, region)
    sector_map = pf._sector_map(conn, symbols)
    latest = max((s[-1][0] for s in price_cache.values() if s), default=None)
    anchors = [a for a in extended_anchors()]
    ctx_all, mom_by_anchor = {}, {}
    for anc in anchors:
        a = common._to_dt(anc)
        if a is None:
            continue
        ctx, mom = {}, {}
        for s in symbols:
            series = price_cache.get(s)
            if not series:
                continue
            spot = qs._asof(series, a)
            if not spot or spot <= 0:
                continue
            fut_day = a + timedelta(days=HORIZON)
            realized = None
            if latest is not None and fut_day <= latest:
                fut = qs._asof(series, fut_day)
                realized = (fut / spot - 1.0) if fut else None
            ctx[(s, anc)] = {"sector": sector_map.get(s, "UNKNOWN"),
                             f"realized_{HORIZON}d": realized}
            m = qs._ret2(series, a, recent=30, old=365)
            if m is not None:
                mom[s] = m
        if ctx:
            ctx_all[anc] = ctx
            mom_by_anchor[anc] = mom
    return {"price_cache": price_cache, "factor_cache": factor_cache,
            "sorted_anchors": [a for a in anchors if a in ctx_all],
            "ctx_all": ctx_all, "mom_by_anchor": mom_by_anchor}


def _betas(conn, state, factors, lookback, anchors):
    out = {}
    for anc in anchors:
        out[anc] = mb.betas_for_universe(
            conn, symbols=list(state["price_cache"].keys()), as_of=anc,
            lookback_weeks=lookback, price_cache=state["price_cache"],
            factor_cache=state["factor_cache"], factors=factors)
    return out


def _walkforward(state, betas_by_anchor, factors, anchors, alpha):
    ctx_all, mom_by_anchor = state["ctx_all"], state["mom_by_anchor"]
    anchor_dt = {a: common._to_dt(a) for a in anchors}
    hd = timedelta(days=HORIZON)
    per_anchor = {}
    for a in anchors:
        Xa, ya = [], []
        for sym, bvec in betas_by_anchor.get(a, {}).items():
            meta = ctx_all[a].get((sym, a))
            r = meta.get(f"realized_{HORIZON}d") if meta else None
            if r is not None:
                Xa.append([bvec.get(f, 0.0) for f in factors])
                ya.append(float(r))
        per_anchor[a] = (Xa, ya)
    rows_mom, rows_macro, rows_both = [], [], []
    for ti, anc in enumerate(anchors):
        betas = betas_by_anchor.get(anc, {})
        train_X, train_y, n_tr = [], [], 0
        for tp in anchors[:ti]:
            if anchor_dt[tp] + hd <= anchor_dt[anc]:
                Xa, ya = per_anchor[tp]
                if ya:
                    train_X.extend(Xa); train_y.extend(ya); n_tr += 1
        macro_raw = {}
        if n_tr >= MIN_TRAIN_ANCHORS and len(train_y) >= 50:
            model = _ridge_fit(train_X, train_y, alpha)
            for sym, bvec in betas.items():
                macro_raw[sym] = _ridge_pred(model, [bvec.get(f, 0.0) for f in factors])
        macro_z = _zmap(macro_raw)
        mom_z = _zmap(mom_by_anchor.get(anc, {}))
        for sym in betas:
            meta = ctx_all[anc].get((sym, anc))
            if not meta:
                continue
            realized = meta.get(f"realized_{HORIZON}d")
            if realized is None:
                continue
            base = {"symbol": sym, "anchor": anc, "horizon": HORIZON,
                    "sector": meta.get("sector") or "UNKNOWN", "realized_return": realized}
            if sym in mom_z:
                rows_mom.append({**base, "implied_return": mom_z[sym]})
            if sym in macro_z:
                rows_macro.append({**base, "implied_return": macro_z[sym]})
                if sym in mom_z:
                    rows_both.append({**base, "implied_return": mom_z[sym] + macro_z[sym]})
    return rows_mom, rows_macro, rows_both


def _score(rows_mom, rows_macro, rows_both):
    macro_keys = {(r["symbol"], r["anchor"]) for r in rows_macro}
    rows_mom_m = [r for r in rows_mom if (r["symbol"], r["anchor"]) in macro_keys]
    pm_mom = pm.evaluate(rows_mom_m, horizon=HORIZON, sector_neutral=True)
    pm_mac = pm.evaluate(rows_macro, horizon=HORIZON, sector_neutral=True)
    pm_both = pm.evaluate(rows_both, horizon=HORIZON, sector_neutral=True)

    def sh(o):
        return round(o["long_short_net"]["sharpe"], 3) if o.get("ok") and o["long_short_net"].get("sharpe") is not None else None
    ic_m = fs.pooled_ic(rows_mom_m)
    ic_b = fs.pooled_ic(rows_both)
    ic_mac = fs.pooled_ic(rows_macro)
    sn_m = fs.sn_ic(rows_mom_m)
    sn_b = fs.sn_ic(rows_both)
    return {
        "n": len(rows_macro),
        "sharpe_mom": sh(pm_mom), "sharpe_macro": sh(pm_mac), "sharpe_both": sh(pm_both),
        "macro_beats_mom": (sh(pm_mac) or -9) > (sh(pm_mom) or -9),
        "both_beats_mom": (sh(pm_both) or -9) > (sh(pm_mom) or -9),
        "pooled_ic_macro": round(ic_mac, 4) if ic_mac is not None else None,
        "add_pooled_ic": round((ic_b - ic_m), 4) if (ic_b is not None and ic_m is not None) else None,
        "add_sn_ic": round((sn_b - sn_m), 4) if (sn_b is not None and sn_m is not None) else None,
    }


def run(*, symbols=None, region="us"):
    symbols = [s.upper() for s in (symbols or rc.EXPANDED_UNIVERSE)]
    eng = get_engine()
    results: dict[str, Any] = {}
    # Load everything into caches, THEN close the connection — the variant sweep is
    # pure in-memory compute (betas run off the caches), so holding a Neon connection
    # across ~10min of CPU would just get SSL-timed-out.
    with eng.connect() as conn:
        state = _preload(conn, symbols, region)
    anchors = state["sorted_anchors"]
    full = tuple(fpanel.FACTORS)

    def variant(name, factors, lookback, alpha, anchs):
        betas = _betas(None, state, factors, lookback, anchs)   # conn unused (caches)
        rm, rmac, rb = _walkforward(state, betas, list(factors), anchs, alpha)
        results[name] = _score(rm, rmac, rb)

    variant("baseline", full, mb.DEFAULT_LOOKBACK, RIDGE_ALPHA, anchors)
    for f in full:                                              # leave-one-factor-out
        variant(f"LOFO_drop_{f}", tuple(x for x in full if x != f),
                mb.DEFAULT_LOOKBACK, RIDGE_ALPHA, anchors)
    for al in (1.0, 20.0):                                      # ridge-alpha sensitivity
        variant(f"alpha_{al}", full, mb.DEFAULT_LOOKBACK, al, anchors)
    for lb in (104, 208):                                       # lookback sensitivity
        variant(f"lookback_{lb}", full, lb, RIDGE_ALPHA, anchors)
    early = [a for a in anchors if a < "2020-07-01"]            # sub-period stability
    late = [a for a in anchors if a >= "2020-07-01"]
    variant("subperiod_2015_2020", full, mb.DEFAULT_LOOKBACK, RIDGE_ALPHA, early)
    variant("subperiod_2020_2026", full, mb.DEFAULT_LOOKBACK, RIDGE_ALPHA, late)
    return results


def _summary(results: dict[str, Any]) -> str:
    base = results.get("baseline", {})
    n_variants = len(results)
    macro_wins = sum(1 for r in results.values() if r.get("macro_beats_mom"))
    both_wins = sum(1 for r in results.values() if r.get("both_beats_mom"))
    add_pos = sum(1 for r in results.values() if (r.get("add_pooled_ic") or -9) > 0)
    return (f"ROBUSTNESS: baseline macro Sharpe {base.get('sharpe_macro')} vs mom "
            f"{base.get('sharpe_mom')} | across {n_variants} variants: macro>mom Sharpe "
            f"{macro_wins}/{n_variants}, both>mom {both_wins}/{n_variants}, add_pooled_ic>0 "
            f"{add_pos}/{n_variants}")


if __name__ == "__main__":
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
