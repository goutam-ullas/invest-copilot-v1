# app/evals/s3_regime_model.py
"""S3 — regime-conditional within-sector selection model, OUT-OF-SAMPLE (PIT, zero LLM).

S3-lite found large, coherent, sign-flipping within-(regime,sector) IC in-sample, but
with only ~5 anchors/regime in 2021-2026 the generalization was untestable. This is the
decisive test: a walk-forward model on the DEEP panel (2010-2026, ~8 regime episodes)
where the prediction at each anchor uses ONLY prior anchors in the SAME macro regime.

Three nested fits per anchor t (regime R), each on resolved-before-t rows:
  global        ridge on ALL prior rows
  sector        ridge on prior rows in the name's sector, shrunk -> global     (= POOLED S1)
  regime_sector ridge on prior rows in the SAME REGIME + sector, shrunk -> sector (= S3)
Features standardized within (anchor, sector); target = within-(anchor,sector) demeaned
90d return (pure selection). We OOS-compare regime_sector vs pooled-sector vs momentum on
within-sector IC + sector-neutral Sharpe. KEEPER: regime-conditional beats pooled OOS,
significant. If not, S3-lite was episode-luck. No LLM, no eval-set tuning.

    python -m app.evals.s3_regime_model
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import timedelta
from typing import Any

from ..db import get_engine
from ..engines.expectations import common
from . import factor_panel as fpanel
from . import forecast_significance as fs
from . import portfolio_metrics as pm
from . import quant_signals as qs
from . import research_config as rc
from . import s2_category_features as s2
from .s3_regime_conditional import regime_label
from .sector_selection_model import _ridge

HORIZON = 90
RIDGE_ALPHA = 10.0
SHRINK_SECTOR = 250      # sector fit -> global
SHRINK_REGIME = 120      # regime+sector fit -> sector
MIN_GLOBAL = 150
FEATURES = s2.CATEGORY_FEATURES + ("mom_12_1",)


def deep_anchors() -> list[str]:
    out = []
    for yr in range(2010, 2027):
        for md in ("01-02", "04-01", "07-01", "10-01"):
            if yr == 2026 and md in ("07-01", "10-01"):
                continue
            out.append(f"{yr}-{md}")
    return out


def _assemble(conn, symbols, anchors, region):
    price_cache = {s: qs.load_price_series(conn, s, region) for s in symbols}
    fund_cache = s2.load_cache(conn, symbols)
    factor_cache = fpanel.load_factor_cache(conn, region)
    from . import pit_fundamentals as pf
    sector_map = pf._sector_map(conn, symbols)
    latest = max((s[-1][0] for s in price_cache.values() if s), default=None)
    reg_of = {a: regime_label(factor_cache, a) for a in anchors}
    cells = []
    for anc in anchors:
        a = common._to_dt(anc)
        reg = reg_of.get(anc)
        if a is None or reg is None:
            continue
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
            if realized is None:
                continue
            feats = s2.category_features(fund_cache.get(s.upper(), []), anc)
            m = qs._ret2(series, a, recent=30, old=365)
            if m is not None:
                feats["mom_12_1"] = m
            cells.append({"symbol": s.upper(), "anchor": anc, "regime": reg,
                          "sector": sector_map.get(s.upper(), "UNKNOWN"),
                          "realized": realized, "feats": feats})
    return cells


def _standardize(cells):
    groups = defaultdict(list)
    for c in cells:
        groups[(c["anchor"], c["sector"])].append(c)
    for grp in groups.values():
        ymean = sum(c["realized"] for c in grp) / len(grp)
        stats = {}
        for f in FEATURES:
            vals = [c["feats"].get(f) for c in grp
                    if c["feats"].get(f) is not None and math.isfinite(c["feats"].get(f))]
            if len(vals) >= 3:
                mu = sum(vals) / len(vals)
                sd = math.sqrt(sum((v - mu) ** 2 for v in vals) / len(vals)) or 1.0
                stats[f] = (mu, sd)
        for c in grp:
            xz = []
            for f in FEATURES:
                v = c["feats"].get(f)
                if f in stats and v is not None and math.isfinite(v):
                    mu, sd = stats[f]
                    xz.append((v - mu) / sd)
                else:
                    xz.append(0.0)
            c["xz"] = xz
            c["ydem"] = c["realized"] - ymean


def _shrink(coef_a, n_a, coef_b, k):
    w = n_a / (n_a + k)
    return [w * a + (1 - w) * b for a, b in zip(coef_a, coef_b)]


def run(*, symbols=None, region="us", n_boot=500):
    symbols = [s.upper() for s in (symbols or rc.EXPANDED_UNIVERSE)]
    anchors = deep_anchors()
    eng = get_engine()
    with eng.connect() as conn:
        cells = _assemble(conn, symbols, anchors, region)
    _standardize(cells)

    adt = {a: common._to_dt(a) for a in anchors}
    hd = timedelta(days=HORIZON)
    by_anchor = defaultdict(list)
    for c in cells:
        by_anchor[c["anchor"]].append(c)
    sorted_anchors = [a for a in anchors if a in by_anchor]

    S_reg, S_pool = {}, {}   # regime-conditional, pooled-sector
    for ti, t in enumerate(sorted_anchors):
        reg_t = by_anchor[t][0]["regime"]
        prior = [tp for tp in sorted_anchors[:ti] if adt[tp] + hd <= adt[t]]
        if not prior:
            continue
        gX, gy = [], []
        secX, secy = defaultdict(list), defaultdict(list)
        rsX, rsy = defaultdict(list), defaultdict(list)
        for tp in prior:
            for c in by_anchor[tp]:
                gX.append(c["xz"]); gy.append(c["ydem"])
                secX[c["sector"]].append(c["xz"]); secy[c["sector"]].append(c["ydem"])
                if c["regime"] == reg_t:
                    rsX[c["sector"]].append(c["xz"]); rsy[c["sector"]].append(c["ydem"])
        if len(gy) < MIN_GLOBAL:
            continue
        coef_g = _ridge(gX, gy, RIDGE_ALPHA)
        for sec in {c["sector"] for c in by_anchor[t]}:
            # pooled sector fit (shrunk to global)
            if len(secy[sec]) >= 40:
                coef_sec = _shrink(_ridge(secX[sec], secy[sec], RIDGE_ALPHA), len(secy[sec]), coef_g, SHRINK_SECTOR)
            else:
                coef_sec = list(coef_g)
            # regime+sector fit (shrunk to pooled sector)
            if len(rsy[sec]) >= 30:
                coef_rs = _shrink(_ridge(rsX[sec], rsy[sec], RIDGE_ALPHA), len(rsy[sec]), coef_sec, SHRINK_REGIME)
            else:
                coef_rs = coef_sec
            for c in by_anchor[t]:
                if c["sector"] != sec:
                    continue
                S_pool[(c["symbol"], c["anchor"])] = float(sum(a * b for a, b in zip(c["xz"], coef_sec)))
                S_reg[(c["symbol"], c["anchor"])] = float(sum(a * b for a, b in zip(c["xz"], coef_rs)))

    realized = {(c["symbol"], c["anchor"]): c["realized"] for c in cells}
    sector = {(c["symbol"], c["anchor"]): c["sector"] for c in cells}
    mom = {(c["symbol"], c["anchor"]): c["feats"].get("mom_12_1") for c in cells}

    def rows_of(sig):
        out = []
        for k, z in sig.items():
            r = realized.get(k)
            if z is None or r is None or not math.isfinite(z):
                continue
            out.append({"symbol": k[0], "anchor": k[1], "horizon": HORIZON,
                        "sector": sector.get(k, "UNKNOWN"), "implied_return": z, "realized_return": r})
        return out

    common_cells = set(S_reg) & set(S_pool)
    rows = {"mom": rows_of({k: mom.get(k) for k in common_cells if mom.get(k) is not None}),
            "pooled": rows_of({k: S_pool[k] for k in common_cells}),
            "regime": rows_of({k: S_reg[k] for k in common_cells})}

    def slim(o):
        if not o.get("ok"):
            return {"ok": False}
        return {"sn_sharpe": round(o["long_short_net"]["sharpe"], 3)
                if o["long_short_net"].get("sharpe") is not None else None, "n_reb": o["n_rebalances"]}

    out = {"n_cells": len(cells), "n_pred": len(common_cells),
           "regimes": dict((lambda cc: __import__("collections").Counter(c["regime"] for c in cc))(cells)),
           "within_sector_ic": {k: round(fs.sn_ic(v) or 0, 4) for k, v in rows.items()},
           "portfolio": {k: slim(pm.evaluate(v, horizon=HORIZON, sector_neutral=True)) for k, v in rows.items()}}

    def paired(a, b, label):
        res = {"label": label}
        for m in ("sn_ic", "top_bottom_spread"):
            pd = fs.paired_diff(rows[a], rows[b], m, n_boot=n_boot)
            res[m] = {"diff": round(pd["diff_point"], 4) if pd["diff_point"] is not None else None,
                      "p": pd["bootstrap_p_two_sided"], "sig": pd["significant_5pct"]}
        return res
    out["marginal"] = {"regime_vs_pooled": paired("regime", "pooled", "regime-cond vs pooled-sector (OOS)"),
                       "regime_vs_mom": paired("regime", "mom", "regime-cond vs momentum (OOS)")}
    return out


def _summary(o):
    ic, p, m = o["within_sector_ic"], o["portfolio"], o["marginal"]
    return (f"S3 OOS: within-sector IC — mom {ic['mom']} | pooled {ic['pooled']} | regime {ic['regime']}. "
            f"sector-neutral Sharpe — mom {p['mom'].get('sn_sharpe')} | pooled {p['pooled'].get('sn_sharpe')} | "
            f"regime {p['regime'].get('sn_sharpe')}. regime-vs-pooled sn_ic diff="
            f"{m['regime_vs_pooled']['sn_ic']['diff']} p={m['regime_vs_pooled']['sn_ic']['p']} "
            f"sig={m['regime_vs_pooled']['sn_ic']['sig']}")


if __name__ == "__main__":
    res = run()
    print("n_cells:", res["n_cells"], "n_pred:", res["n_pred"], "regimes:", res["regimes"])
    print("within_sector_ic:", res["within_sector_ic"])
    print("portfolio:", res["portfolio"])
    for k, v in res["marginal"].items():
        print(f"  {v['label']}:")
        for mm in ("sn_ic", "top_bottom_spread"):
            print(f"     {mm:18s} diff={v[mm]['diff']} p={v[mm]['p']} sig={v[mm]['sig']}")
    print("\n" + _summary(res))
    print("S3MODEL_DONE")
