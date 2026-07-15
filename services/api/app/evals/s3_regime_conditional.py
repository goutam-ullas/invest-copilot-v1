# app/evals/s3_regime_conditional.py
"""S3-lite — is within-sector selection REGIME-CONDITIONAL? (deterministic, PIT, zero LLM)

S2 (wide, powered) found category features pool to ~0 within-sector. But a signal
that pays in one macro regime and hurts in another ALSO pools to zero. This test
partitions the wide 2021-2026 panel into macro growth x inflation quadrants (PIT,
from the deep FRED factor panel) and measures within-(regime, sector) IC. If a
feature has a large, significant within-sector IC INSIDE a regime (that vanished
when pooled), regime-conditioning rescues within-sector selection and S3 is worth
building. If features are ~0 within every regime too, within-sector is a true null.

Regime per anchor (common macro state):
  growth  = INDPRO YoY now vs 12m ago  -> accelerating / decelerating
  infl    = 10y breakeven (T10YIE) now vs 12m ago -> rising / falling
  -> 4 quadrants: reflation / stagflation / goldilocks / disinflation.

Features: the S2 category set + momentum + revenue growth (broad within-sector set).

    python -m app.evals.s3_regime_conditional
"""
from __future__ import annotations

import json
import math
from datetime import timedelta
from typing import Any

from ..db import get_engine
from ..engines.expectations import common
from . import factor_panel as fpanel
from . import forecast_significance as fs
from . import quant_signals as qs
from . import s2_category_features as s2
from .macro_factor_backtest import extended_anchors

HORIZON = 90
MIN_CELLS = 120


def regime_label(factor_cache, anchor) -> str | None:
    """PIT growth x inflation quadrant from INDPRO + T10YIE."""
    a = common._to_dt(anchor)
    if a is None:
        return None

    def _asof(series, t):
        import bisect
        dates = [d for d, _ in series]
        vals = [v for _, v in series]
        i = bisect.bisect_right(dates, t) - 1
        return vals[i] if i >= 0 else None

    growth = factor_cache.get("growth")      # INDPRO
    infl = factor_cache.get("infl_exp")      # T10YIE
    if not growth or not infl:
        return None
    # growth: INDPRO YoY now vs YoY 12m ago (2nd difference of level -> accel)
    g_now = _asof(growth, a)
    g_1y = _asof(growth, a - timedelta(days=365))
    g_2y = _asof(growth, a - timedelta(days=730))
    if None in (g_now, g_1y, g_2y) or g_1y <= 0 or g_2y <= 0:
        return None
    yoy_now = g_now / g_1y - 1.0
    yoy_prev = g_1y / g_2y - 1.0
    growth_state = "gUP" if yoy_now >= yoy_prev else "gDN"
    # inflation expectations: breakeven now vs 12m ago
    i_now = _asof(infl, a)
    i_1y = _asof(infl, a - timedelta(days=365))
    if None in (i_now, i_1y):
        return None
    infl_state = "iUP" if i_now >= i_1y else "iDN"
    return f"{growth_state}|{infl_state}"


def _assemble(conn, symbols, anchors, region, sector_map):
    price_cache = {s: qs.load_price_series(conn, s, region) for s in symbols}
    fund_cache = s2.load_cache(conn, symbols)
    factor_cache = fpanel.load_factor_cache(conn, region)
    latest = max((s[-1][0] for s in price_cache.values() if s), default=None)
    regime_of = {a: regime_label(factor_cache, a) for a in anchors}
    cells = []
    for anc in anchors:
        a = common._to_dt(anc)
        reg = regime_of.get(anc)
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
            if feats:
                cells.append({"symbol": s.upper(), "anchor": anc, "regime": reg,
                              "sector": sector_map.get(s.upper(), "UNKNOWN"),
                              "realized": realized, "feats": feats})
    return cells


FEATURES = s2.CATEGORY_FEATURES + ("mom_12_1",)


def _rows(cells, feat, sector, regime):
    out = []
    for c in cells:
        if c["sector"] != sector or c["regime"] != regime:
            continue
        v = c["feats"].get(feat)
        if v is None or not math.isfinite(v):
            continue
        out.append({"symbol": c["symbol"], "anchor": c["anchor"], "horizon": HORIZON,
                    "sector": sector, "implied_return": v, "realized_return": c["realized"]})
    return out


def run(*, region="us", n_boot=400):
    eng = get_engine()
    with eng.connect() as conn:
        symbols, sector_map = s2.wide_universe(conn)
        anchors = [a for a in extended_anchors() if a >= "2021-01-01"]
        cells = _assemble(conn, symbols, anchors, region, sector_map)
    from collections import Counter
    regimes = Counter(c["regime"] for c in cells)
    sectors = sorted({c["sector"] for c in cells if c["sector"] not in (None, "UNKNOWN")})

    findings = []
    for feat in FEATURES:
        for sec in sectors:
            for reg in regimes:
                rows = _rows(cells, feat, sec, reg)
                if len(rows) < MIN_CELLS:
                    continue
                ci = fs.bootstrap_ci(rows, "sn_ic", n_boot=n_boot)
                lo, hi = ci["ci95"]
                sig = (lo is not None and lo > 0) or (hi is not None and hi < 0)
                if sig and abs(ci["point"] or 0) >= 0.05:
                    findings.append({"feature": feat, "sector": sec, "regime": reg,
                                     "within_ic": round(ci["point"], 4),
                                     "ci95": [round(lo, 4), round(hi, 4)], "n": len(rows)})
    findings.sort(key=lambda x: -abs(x["within_ic"]))
    return {"n_cells": len(cells), "regimes": dict(regimes), "sectors": len(sectors),
            "significant_regime_findings": findings}


if __name__ == "__main__":
    res = run()
    print("n_cells:", res["n_cells"], "regimes:", res["regimes"], "sectors:", res["sectors"])
    print(f"\n=== SIGNIFICANT within-(regime,sector) findings (|IC|>=0.05, CI excludes 0) ===")
    for f in res["significant_regime_findings"]:
        print(f"  {f['feature']:16s} {f['sector']:22s} {f['regime']:9s} "
              f"IC={f['within_ic']:+.4f} CI={f['ci95']} n={f['n']}")
    print(f"\nTOTAL significant regime-conditional signals: {len(res['significant_regime_findings'])}")
    print("S3_DONE")
