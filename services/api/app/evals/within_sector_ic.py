# app/evals/within_sector_ic.py
"""S0 — within-sector IC diagnostic (deterministic, PIT, zero LLM).

Cross-sector tilts (momentum, macro-factor A) don't pick winners INSIDE a sector.
Selection alpha is within-sector and sector/category-specific. This diagnostic
draws that map from data: for every feature we already have and every GICS sector,
the WITHIN-sector rank-IC (feature demeaned within (anchor, sector), correlated
with the forward 90d return). Output = which signal predicts inside which sector,
plus the gap list (sectors where no existing feature has within-sector power →
candidates for category-specific features in S2).

Features:
  technical    mom_12_1, trend_6m, trend_3m, low_vol
  fundamental  revenue_growth_1y, revenue_cagr, operating_margin_latest,
               operating_margin_trend, ebitda_margin_latest, buyback, earnings_yield
  surprise     eps_surprise, rev_surprise, surprise_mom
  macro-beta   rate_10y, curve, credit, usd, growth, infl_exp, vol

All features are strictly as-of anchor. IC is a raw correlation (no fitted premia),
so it needs no walk-forward split — only PIT features vs forward returns. Fundamentals
are cached per symbol (one company_facts query each) then computed in-memory. No LLM.

    python -m app.evals.within_sector_ic
"""
from __future__ import annotations

import json
import math
from datetime import timedelta
from statistics import pstdev
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import common
from . import demand_signals as dsig
from . import factor_panel as fpanel
from . import forecast_significance as fs
from . import macro_betas as mb
from . import quant_signals as qs
from . import research_config as rc
from .macro_factor_robustness import HORIZON
from .v4_fundamental_anchor_validation import (REVENUE_CONCEPTS, OPERATING_INCOME_CONCEPTS,
                                               DA_CONCEPTS, SHARES_CONCEPTS)

TECHNICAL = ("mom_12_1", "trend_6m", "trend_3m", "low_vol")
FUNDAMENTAL = ("revenue_growth_1y", "revenue_cagr", "operating_margin_latest",
               "operating_margin_trend", "ebitda_margin_latest", "buyback", "earnings_yield")
SURPRISE = ("eps_surprise", "rev_surprise", "surprise_mom")
BETAS = tuple(fpanel.FACTORS)
ALL_FEATURES = TECHNICAL + FUNDAMENTAL + SURPRISE + BETAS

_CONCEPT_GROUPS = {"rev": REVENUE_CONCEPTS, "oi": OPERATING_INCOME_CONCEPTS,
                   "da": DA_CONCEPTS, "sh": SHARES_CONCEPTS}
_ALL_CONCEPTS = tuple(sorted({c for g in _CONCEPT_GROUPS.values() for c in g}))


# --------------------------------------------------------------------------- #
# Fundamentals cache (one query/symbol, PIT compute in-memory)                #
# --------------------------------------------------------------------------- #
def load_fund_cache(conn, symbols) -> dict[str, list[tuple]]:
    cache: dict[str, list[tuple]] = {}
    for sym in symbols:
        rows = conn.execute(text("""
            SELECT concept, period_end, filed, value FROM company_facts
             WHERE symbol=:s AND fp='FY' AND unit IN ('USD','shares','pure')
               AND value IS NOT NULL AND filed IS NOT NULL AND period_end IS NOT NULL
               AND concept = ANY(:cs)
        """), {"s": sym.upper(), "cs": list(_ALL_CONCEPTS)}).fetchall()
        cache[sym.upper()] = [(r[0], str(r[1])[:10], str(r[2])[:10], float(r[3])) for r in rows]
    return cache


def _series_cached(rows, concepts, anchor, limit=6):
    """Replicate _fact_series over cached rows: first concept with filed<=anchor rows."""
    for concept in concepts:
        sel = [(pe, v) for (c, pe, filed, v) in rows if c == concept and filed <= anchor]
        if sel:
            sel.sort(key=lambda x: x[0], reverse=True)
            # dedup by period_end keeping the first (latest period order already)
            seen, out = set(), []
            for pe, v in sel:
                if pe not in seen:
                    seen.add(pe); out.append((pe, v))
            return out[:limit]
    return []


def fundamentals_cached(rows, anchor, spot) -> dict[str, float | None]:
    rev = _series_cached(rows, REVENUE_CONCEPTS, anchor)
    if len(rev) < 2 or rev[0][1] <= 0:
        return {}
    periods = [p for p, _ in rev]
    rvals = [v for _, v in rev]
    latest_rev = rvals[0]
    rev_growth_1y = (rvals[0] / rvals[1] - 1.0) if rvals[1] > 0 else None
    span = len(rvals) - 1
    rev_cagr = ((rvals[0] / rvals[-1]) ** (1.0 / span) - 1.0) if rvals[-1] > 0 and span > 0 else None
    oi = {p: v for p, v in _series_cached(rows, OPERATING_INCOME_CONCEPTS, anchor)}
    da = {p: v for p, v in _series_cached(rows, DA_CONCEPTS, anchor)}
    rev_by = {p: v for p, v in zip(periods, rvals)}
    oms = [(p, oi[p] / rev_by[p]) for p in periods if p in oi and rev_by.get(p, 0) > 0]
    op_latest = oms[0][1] if oms else None
    op_trend = (oms[0][1] - oms[-1][1]) if len(oms) >= 2 else None
    ebitda_margin = None
    if periods[0] in oi:
        ebitda_margin = (oi[periods[0]] + abs(da.get(periods[0], 0.0))) / latest_rev
    sh = _series_cached(rows, SHARES_CONCEPTS, anchor)
    share_growth = None
    if len(sh) >= 2 and sh[0][1] > 0 and sh[-1][1] > 0:
        share_growth = (sh[0][1] / sh[-1][1]) ** (1.0 / (len(sh) - 1)) - 1.0
    ey = None
    if spot and spot > 0 and sh and sh[0][1] > 0 and periods[0] in oi:
        shares = sh[0][1]
        if 0 < shares < 1_000_000:
            shares *= 1_000_000.0
        if shares > 50e9:
            shares /= 1000.0
        ni = oi.get(periods[0])           # operating income proxy for earnings yield
        if ni is not None and shares > 0:
            ey = ni / (spot * shares)
    return {
        "revenue_growth_1y": rev_growth_1y, "revenue_cagr": rev_cagr,
        "operating_margin_latest": op_latest, "operating_margin_trend": op_trend,
        "ebitda_margin_latest": ebitda_margin,
        "buyback": (-share_growth if share_growth is not None else None),
        "earnings_yield": ey,
    }


# --------------------------------------------------------------------------- #
# Feature assembly + IC                                                       #
# --------------------------------------------------------------------------- #
def _assemble(conn, symbols, anchors, region):
    price_cache = {s: qs.load_price_series(conn, s, region) for s in symbols}
    factor_cache = fpanel.load_factor_cache(conn, region)
    earn_cache = {s: dsig.load_earnings(conn, s) for s in symbols}
    fund_cache = load_fund_cache(conn, symbols)
    from . import pit_fundamentals as pf
    sector_map = pf._sector_map(conn, symbols)
    latest = max((s[-1][0] for s in price_cache.values() if s), default=None)

    cells = []   # {symbol, anchor, sector, realized, feats{}}
    for anc in anchors:
        a = common._to_dt(anc)
        if a is None:
            continue
        frame = fpanel.factor_frame(conn, as_of=a, lookback_weeks=mb.DEFAULT_LOOKBACK,
                                    region=region, cache=factor_cache)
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
            feats: dict[str, float] = {}
            feats.update({k: v for k, v in qs.technical_features(series, anc).items() if v is not None})
            fc = fundamentals_cached(fund_cache.get(s.upper(), []), anc, spot)
            feats.update({k: v for k, v in fc.items() if v is not None})
            df = dsig.demand_features_asof(earn_cache.get(s.upper(), []), anc)
            for k in SURPRISE:
                if df.get(k) is not None:
                    feats[k] = df[k]
            bres = mb.name_betas(conn, symbol=s, as_of=a, frame=frame, price_series=series)
            if bres and bres.get("betas"):
                for k, v in bres["betas"].items():
                    feats[k] = v
            cells.append({"symbol": s.upper(), "anchor": anc,
                          "sector": sector_map.get(s.upper(), "UNKNOWN"),
                          "realized": realized, "feats": feats})
    return cells


def _rows_for(cells, feature, sector=None):
    out = []
    for c in cells:
        if sector is not None and c["sector"] != sector:
            continue
        v = c["feats"].get(feature)
        if v is None or not math.isfinite(v):
            continue
        out.append({"symbol": c["symbol"], "anchor": c["anchor"], "horizon": HORIZON,
                    "sector": c["sector"], "implied_return": v, "realized_return": c["realized"]})
    return out


def run(*, symbols=None, region="us", min_cells=80):
    symbols = [s.upper() for s in (symbols or rc.EXPANDED_UNIVERSE)]
    from .macro_factor_backtest import extended_anchors
    anchors = extended_anchors()
    eng = get_engine()
    with eng.connect() as conn:
        cells = _assemble(conn, symbols, anchors, region)

    sectors = sorted({c["sector"] for c in cells if c["sector"] and c["sector"] != "UNKNOWN"})
    sector_n = {s: sum(1 for c in cells if c["sector"] == s) for s in sectors}

    # feature × sector within-sector IC (sn_ic on single-sector rows = within-anchor demean)
    matrix: dict[str, dict[str, Any]] = {}
    for feat in ALL_FEATURES:
        matrix[feat] = {"overall_pooled_ic": fs.pooled_ic(_rows_for(cells, feat)),
                        "overall_sn_ic": fs.sn_ic(_rows_for(cells, feat)), "by_sector": {}}
        for sec in sectors:
            rows = _rows_for(cells, feat, sec)
            if len(rows) < min_cells:
                continue
            matrix[feat]["by_sector"][sec] = {"within_ic": fs.sn_ic(rows), "n": len(rows)}

    # per-sector: best features (within-sector IC), and gaps
    routing: dict[str, Any] = {}
    for sec in sectors:
        scores = [(feat, matrix[feat]["by_sector"][sec]["within_ic"],
                   matrix[feat]["by_sector"][sec]["n"])
                  for feat in ALL_FEATURES if sec in matrix[feat]["by_sector"]
                  and matrix[feat]["by_sector"][sec]["within_ic"] is not None]
        scores.sort(key=lambda x: -(x[1] or -9))
        best = [(f, round(ic, 4), n) for f, ic, n in scores[:4]]
        top_ic = scores[0][1] if scores else None
        routing[sec] = {"n_cells": sector_n[sec], "best_features": best,
                        "gap": (top_ic is None or top_ic < 0.03)}
    return {"n_cells": len(cells), "n_features": len(ALL_FEATURES),
            "sectors": sector_n, "matrix": matrix, "routing": routing}


if __name__ == "__main__":
    res = run()
    print("n_cells:", res["n_cells"], "sectors:", res["sectors"])
    print("\n=== best within-sector features per sector (gaps flagged) ===")
    for sec, r in sorted(res["routing"].items(), key=lambda x: -x[1]["n_cells"]):
        flag = "  <-- GAP" if r["gap"] else ""
        print(f"\n{sec} (n={r['n_cells']}){flag}")
        for f, ic, n in r["best_features"]:
            print(f"    {f:26s} within_ic={ic:+.4f} (n={n})")
    print("\n=== overall (pooled / sector-neutral) IC per feature ===")
    for feat in ALL_FEATURES:
        m = res["matrix"][feat]
        print(f"  {feat:26s} pooled={m['overall_pooled_ic']} sn={m['overall_sn_ic']}")
    print("\nDIAG_DONE")
