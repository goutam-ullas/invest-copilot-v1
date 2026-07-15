# app/evals/s2_category_features.py
"""S2 — category-specific fundamental features, PRE-REGISTERED per sector (PIT, zero LLM).

S0/S1 showed the GENERIC 21 features give only a weak, non-significant within-sector
signal, and data-selecting features per sector overfits (sparse-routing held-out fail).
S2 tests whether purpose-built, sector-appropriate HARD features do better — with the
feature->sector hypotheses fixed from finance DOMAIN KNOWLEDGE (not mined from the eval),
each judged on within-sector IC on the FULL sample AND the held-out 2020-2026 window.

Category features (PIT, latest FY filed <= anchor, from company_facts):
  rule_of_40      revenue_growth_1y + FCF margin   (growth-vs-profitability, growth sectors)
  rnd_intensity   R&D / revenue                    (innovation investment)
  asset_turnover  revenue / assets                 (capital efficiency, asset-heavy sectors)
  fcf_margin      (OCF - capex) / revenue          (cash quality)
  capex_intensity capex / revenue                  (capital cycle; oversupply risk in commodities)
  gross_margin    gross profit / revenue           (pricing power)

PRE-REGISTERED feature->sector (domain prior, frozen before looking at IC):
  rule_of_40      -> Technology, Communication Services
  rnd_intensity   -> Healthcare, Technology
  asset_turnover  -> Industrials, Consumer Cyclical, Consumer Defensive, Basic Materials
  fcf_margin      -> Technology, Industrials, Consumer Cyclical
  capex_intensity -> Energy, Basic Materials            (expect NEGATIVE: capex -> oversupply)
  gross_margin    -> Consumer Cyclical, Consumer Defensive, Technology

    python -m app.evals.s2_category_features
"""
from __future__ import annotations

import json
import math
from datetime import timedelta
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import common
from . import forecast_significance as fs
from . import quant_signals as qs
from . import research_config as rc
from .macro_factor_backtest import extended_anchors
from .v4_fundamental_anchor_validation import REVENUE_CONCEPTS

HORIZON = 90
TEST_START = "2020-07-01"

RND = ("ResearchAndDevelopmentExpense",)
GROSS = ("GrossProfit",)
COGS = ("CostOfGoodsAndServicesSold", "CostOfRevenue")
OCF = ("NetCashProvidedByUsedInOperatingActivities",)
CAPEX = ("PaymentsToAcquirePropertyPlantAndEquipment",)
ASSETS = ("Assets",)
_ALL = tuple(sorted(set(REVENUE_CONCEPTS + RND + GROSS + COGS + OCF + CAPEX + ASSETS)))

CATEGORY_FEATURES = ("rule_of_40", "rnd_intensity", "asset_turnover",
                     "fcf_margin", "capex_intensity", "gross_margin")

PREREGISTERED: dict[str, list[str]] = {
    "rule_of_40": ["Technology", "Communication Services"],
    "rnd_intensity": ["Healthcare", "Technology"],
    "asset_turnover": ["Industrials", "Consumer Cyclical", "Consumer Defensive", "Basic Materials"],
    "fcf_margin": ["Technology", "Industrials", "Consumer Cyclical"],
    "capex_intensity": ["Energy", "Basic Materials"],
    "gross_margin": ["Consumer Cyclical", "Consumer Defensive", "Technology"],
}


def load_cache(conn, symbols) -> dict[str, list[tuple]]:
    cache = {}
    for sym in symbols:
        rows = conn.execute(text("""
            SELECT concept, period_end, filed, value FROM company_facts
             WHERE symbol=:s AND fp='FY' AND unit IN ('USD','pure') AND value IS NOT NULL
               AND filed IS NOT NULL AND period_end IS NOT NULL AND concept = ANY(:cs)
        """), {"s": sym.upper(), "cs": list(_ALL)}).fetchall()
        cache[sym.upper()] = [(r[0], str(r[1])[:10], str(r[2])[:10], float(r[3])) for r in rows]
    return cache


def _series(rows, concepts, anchor, limit=4):
    for concept in concepts:
        sel = [(pe, v) for (c, pe, filed, v) in rows if c == concept and filed <= anchor]
        if sel:
            sel.sort(key=lambda x: x[0], reverse=True)
            seen, out = set(), []
            for pe, v in sel:
                if pe not in seen:
                    seen.add(pe); out.append((pe, v))
            return out[:limit]
    return []


def _latest(rows, concepts, anchor):
    s = _series(rows, concepts, anchor, limit=1)
    return s[0][1] if s else None


def category_features(rows, anchor) -> dict[str, float]:
    rev_s = _series(rows, REVENUE_CONCEPTS, anchor, limit=2)
    if not rev_s or rev_s[0][1] <= 0:
        return {}
    rev = rev_s[0][1]
    rev_prev = rev_s[1][1] if len(rev_s) > 1 else None
    rev_growth = (rev / rev_prev - 1.0) if (rev_prev and rev_prev > 0) else None
    assets = _latest(rows, ASSETS, anchor)
    rnd = _latest(rows, RND, anchor)
    ocf = _latest(rows, OCF, anchor)
    capex = _latest(rows, CAPEX, anchor)
    gross = _latest(rows, GROSS, anchor)
    cogs = _latest(rows, COGS, anchor)
    out: dict[str, float] = {}
    if assets and assets > 0:
        out["asset_turnover"] = rev / assets
    if rnd is not None:
        out["rnd_intensity"] = rnd / rev
    if ocf is not None and capex is not None:
        out["fcf_margin"] = (ocf - abs(capex)) / rev
    if capex is not None:
        out["capex_intensity"] = abs(capex) / rev
    if gross is not None:
        out["gross_margin"] = gross / rev
    elif cogs is not None:
        out["gross_margin"] = (rev - abs(cogs)) / rev
    if rev_growth is not None and "fcf_margin" in out:
        out["rule_of_40"] = rev_growth + out["fcf_margin"]
    return out


def _assemble(conn, symbols, anchors, region, sector_map=None):
    price_cache = {s: qs.load_price_series(conn, s, region) for s in symbols}
    cache = load_cache(conn, symbols)
    if sector_map is None:
        from . import pit_fundamentals as pf
        sector_map = pf._sector_map(conn, symbols)
    latest = max((s[-1][0] for s in price_cache.values() if s), default=None)
    cells = []
    for anc in anchors:
        a = common._to_dt(anc)
        if a is None:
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
            feats = category_features(cache.get(s.upper(), []), anc)
            if feats:
                cells.append({"symbol": s.upper(), "anchor": anc,
                              "sector": sector_map.get(s.upper(), "UNKNOWN"),
                              "realized": realized, "feats": feats})
    return cells


def _rows(cells, feat, sector, window=None):
    out = []
    for c in cells:
        if c["sector"] != sector:
            continue
        if window == "test" and c["anchor"] < TEST_START:
            continue
        if window == "train" and c["anchor"] >= TEST_START:
            continue
        v = c["feats"].get(feat)
        if v is None or not math.isfinite(v):
            continue
        out.append({"symbol": c["symbol"], "anchor": c["anchor"], "horizon": HORIZON,
                    "sector": sector, "implied_return": v, "realized_return": c["realized"]})
    return out


def wide_universe(conn, min_anchor="2021-09-01"):
    """The wide fundamental universe + sector map from screen_results (broad coverage).

    Returns (symbols, sector_map) for names with >=4 FY revenue periods, a sector,
    and price history reaching back to min_anchor (so the anchors resolve)."""
    rows = conn.execute(text("""
      WITH fund AS (SELECT symbol FROM company_facts WHERE fp='FY'
          AND concept IN ('Revenues','RevenueFromContractWithCustomerExcludingAssessedTax','SalesRevenueNet')
          AND value IS NOT NULL AND filed IS NOT NULL
        GROUP BY symbol HAVING count(DISTINCT period_end)>=4),
      px AS (SELECT symbol, min(ts) mn, max(ts) mx FROM market_price_daily WHERE region='us' GROUP BY symbol),
      sec AS (SELECT DISTINCT ON (symbol) symbol, sector FROM screen_results
              WHERE sector IS NOT NULL ORDER BY symbol, run_ts DESC)
      SELECT fund.symbol, sec.sector FROM fund
        JOIN px ON px.symbol=fund.symbol
        JOIN sec ON sec.symbol=fund.symbol
       WHERE px.mn <= :mn AND px.mx >= '2026-01-01'
    """), {"mn": min_anchor}).fetchall()
    syms = [r[0].upper() for r in rows]
    smap = {r[0].upper(): r[1] for r in rows}
    return syms, smap


def run(*, symbols=None, region="us", n_boot=500, sector_map=None, anchors=None, wide=False):
    eng = get_engine()
    if wide:
        with eng.connect() as conn:
            symbols, sector_map = wide_universe(conn)
        anchors = anchors or [a for a in extended_anchors() if a >= "2021-01-01"]
    symbols = [s.upper() for s in (symbols or rc.EXPANDED_UNIVERSE)]
    anchors = anchors or extended_anchors()
    with eng.connect() as conn:
        cells = _assemble(conn, symbols, anchors, region, sector_map=sector_map)
    results = []
    for feat, sectors in PREREGISTERED.items():
        for sec in sectors:
            full = _rows(cells, feat, sec)
            test = _rows(cells, feat, sec, window="test")
            if len(full) < 60:
                results.append({"feature": feat, "sector": sec, "n_full": len(full),
                                "skipped": "thin"})
                continue
            ci = fs.bootstrap_ci(full, "sn_ic", n_boot=n_boot)
            ci_t = fs.bootstrap_ci(test, "sn_ic", n_boot=n_boot) if len(test) >= 50 else None
            results.append({
                "feature": feat, "sector": sec, "n_full": len(full), "n_test": len(test),
                "full_within_ic": round(ci["point"], 4) if ci["point"] is not None else None,
                "full_ci95": [round(x, 4) if x is not None else None for x in ci["ci95"]],
                "full_sig": (ci["ci95"][0] is not None and ci["ci95"][0] > 0) or
                            (ci["ci95"][1] is not None and ci["ci95"][1] < 0),
                "heldout_within_ic": (round(ci_t["point"], 4) if ci_t and ci_t["point"] is not None else None),
                "heldout_ci95": ([round(x, 4) if x is not None else None for x in ci_t["ci95"]] if ci_t else None),
                "heldout_sig": (ci_t is not None and ((ci_t["ci95"][0] is not None and ci_t["ci95"][0] > 0)
                                or (ci_t["ci95"][1] is not None and ci_t["ci95"][1] < 0))),
            })
    return {"n_cells": len(cells), "results": results}


if __name__ == "__main__":
    res = run()
    print(f"n_cells={res['n_cells']}\n")
    print(f"{'feature':16s} {'sector':24s} {'nF':>4s} {'nT':>4s} {'fullIC':>7s} {'fullSig':>7s} {'heldIC':>7s} {'heldSig':>7s}")
    for r in res["results"]:
        if r.get("skipped"):
            print(f"{r['feature']:16s} {r['sector']:24s} {r['n_full']:>4d}  --- thin ---")
            continue
        print(f"{r['feature']:16s} {r['sector']:24s} {r['n_full']:>4d} {r['n_test']:>4d} "
              f"{str(r['full_within_ic']):>7s} {str(r['full_sig']):>7s} "
              f"{str(r['heldout_within_ic']):>7s} {str(r['heldout_sig']):>7s}")
    wins = [r for r in res["results"] if not r.get("skipped") and r.get("heldout_sig")
            and (r.get("heldout_within_ic") or 0) > 0]
    print(f"\nHELD-OUT SIGNIFICANT + POSITIVE: {[(r['feature'],r['sector'],r['heldout_within_ic']) for r in wins]}")
    print("S2_DONE")
