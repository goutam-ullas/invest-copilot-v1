# app/evals/uncovered_demand_gate.py
"""POWERED GATE — name-level demand exposure across ALL currently-uncovered sectors (PIT, zero LLM).

The single-sector Financials gate (fin_demand_gate) was UNDERPOWERED: MDE 0.115-0.184 vs realistic effects
0.01-0.03. Two causes, both fixed here:
  1. `wv2.assemble(symbols=...)` SILENTLY IGNORES symbols unless sector_map is ALSO passed
     (`if symbols is None or sector_map is None: symbols, sector_map = wide_universe(conn)`).
     That capped the test at ~67 financial names/anchor when 399 financials actually have price history.
  2. Single-sector cross-sections are underpowered by construction. POOL the uncovered sectors and judge with
     sector-neutral IC -> ~1200 names/anchor instead of ~67.

Universe = every name with price history in the SIX sectors real_economy_map leaves at ZERO demand resolution:
Financials (399), Healthcare (372), Real Estate (148), Energy (129), Comm Services (101), Utilities (73).

Applies every H3 lesson:
  * CHANGE not LEVEL (yoy-accel for stock/flow series; 6m level-diff for rates/percents).
  * Neutralize {SECTOR, size, beta} — sector dummies are fine here because the signal varies by SUB-INDUSTRY
    WITHIN each sector (that is the variation under test); never residualize on sub-industry itself.
  * Judge with sector-neutral IC + paired_diff vs momentum + MDE. Never conclude from a bare p-value.
  * Test the CONTRARIAN variant (H3's demand-change was contrarian/priced-in).

GATE: signal here -> the LLM coverage-extension map is justified (it would build exactly this map, but better and
at scale). No signal at THIS power -> within-sector deterministic demand is closed.

    python -m app.evals.uncovered_demand_gate
"""
from __future__ import annotations

import json
import logging
import math
import uuid
from collections import defaultdict
from datetime import timedelta
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import common
from . import factor_panel as fpanel
from . import fin_demand_gate as fin
from . import forecast_significance as fs
from . import portfolio_metrics as pm
from . import within_sector_v2 as wv2

log = logging.getLogger(__name__)

HORIZONS = (90, 180, 365)

# driver_key -> (FRED series_id, transform). "yoy" = YoY acceleration; "diff" = 6m level change.
EXTRA_FRED: dict[str, tuple[str, str]] = {
    "oil":           ("DCOILWTICO", "yoy"),
    "natgas":        ("DHHNGSP", "yoy"),
    "gasoline":      ("GASREGW", "yoy"),
    "retail_sales":  ("RSAFS", "yoy"),
    "real_pce":      ("PCEC96", "yoy"),
    "sentiment":     ("UMCSENT", "diff"),
    "rent_cpi":      ("CUSR0000SEHA", "yoy"),
    "medical_cpi":   ("CPIMEDSL", "yoy"),
    "electric_cpi":  ("CUSR0000SEHF01", "yoy"),
    "indpro":        ("INDPRO", "yoy"),
    "housing_starts_u": ("HOUST", "yoy"),
}
ALL_FRED: dict[str, tuple[str, str]] = {**fin.FIN_FRED, **EXTRA_FRED}

# sector -> {sub-industry -> [(driver_key, sign)]}; sign=+1 if a RISING driver is a demand TAILWIND.
SECTOR_DRIVERS: dict[str, dict[str, list[tuple[str, int]]]] = {
    "Financial Services": fin.FIN_DRIVERS,
    "Energy": {
        "Oil & Gas E&P":                  [("oil", 1), ("natgas", 1)],
        "Oil & Gas Midstream":            [("oil", 1), ("natgas", 1)],
        "Oil & Gas Equipment & Services": [("oil", 1)],
        "Oil & Gas Integrated":           [("oil", 1)],
        "Oil & Gas Refining & Marketing": [("gasoline", 1), ("oil", -1)],   # crack spread
        "Oil & Gas Drilling":             [("oil", 1)],
        "Thermal Coal":                   [("natgas", 1), ("electric_cpi", 1)],
        "Uranium":                        [("electric_cpi", 1)],
        "Solar":                          [("electric_cpi", 1), ("ust10", -1)],
    },
    "Utilities": {
        "Utilities - Regulated Electric":            [("ust10", -1), ("natgas", -1)],
        "Utilities - Regulated Gas":                 [("ust10", -1)],
        "Utilities - Independent Power Producers":   [("electric_cpi", 1), ("natgas", 1)],
        "Utilities - Renewable":                     [("ust10", -1), ("electric_cpi", 1)],
        "Utilities - Regulated Water":               [("ust10", -1)],
        "Utilities - Diversified":                   [("ust10", -1)],
    },
    "Real Estate": {
        "REIT - Retail":               [("retail_sales", 1), ("ust10", -1)],
        "REIT - Mortgage":             [("term_spread", 1), ("ust10", -1)],
        "REIT - Residential":          [("rent_cpi", 1), ("mortgage_rate", 1), ("ust10", -1)],
        "REIT - Specialty":            [("ust10", -1)],
        "REIT - Industrial":           [("indpro", 1), ("retail_sales", 1), ("ust10", -1)],
        "REIT - Healthcare Facilities": [("medical_cpi", 1), ("ust10", -1)],
        "REIT - Office":               [("unemployment", -1), ("ust10", -1)],
        "Real Estate Services":        [("housing_starts_u", 1), ("mortgage_rate", -1)],
        "REIT - Hotel & Motel":        [("real_pce", 1), ("sentiment", 1), ("ust10", -1)],
        "REIT - Diversified":          [("ust10", -1)],
        "Real Estate - Development":   [("housing_starts_u", 1), ("mortgage_rate", -1)],
    },
    "Communication Services": {
        "Telecom Services":                [("ust10", -1), ("cpi", 1)],
        "Internet Content & Information":  [("real_pce", 1), ("unemployment", -1)],
        "Entertainment":                   [("real_pce", 1), ("sentiment", 1)],
        "Advertising Agencies":            [("real_pce", 1), ("unemployment", -1)],
        "Publishing":                      [("real_pce", 1)],
        "Broadcasting":                    [("real_pce", 1), ("unemployment", -1)],
        "Electronic Gaming & Multimedia":  [("real_pce", 1), ("sentiment", 1)],
    },
    "Healthcare": {
        "Biotechnology":                          [("ust10", -1)],   # long-duration; weak real-economy linkage
        "Drug Manufacturers - Specialty & Generic": [("medical_cpi", 1)],
        "Drug Manufacturers - General":           [("medical_cpi", 1)],
        "Medical Devices":                        [("medical_cpi", 1), ("unemployment", -1)],
        "Medical Care Facilities":                [("medical_cpi", 1), ("unemployment", -1)],
        "Diagnostics & Research":                 [("medical_cpi", 1)],
        "Medical Instruments & Supplies":         [("medical_cpi", 1)],
        "Health Information Services":            [("medical_cpi", 1)],
        "Healthcare Plans":                       [("medical_cpi", -1), ("unemployment", -1)],  # cost trend hurts
        "Medical Distribution":                   [("medical_cpi", 1)],
        "Pharmaceutical Retailers":               [("retail_sales", 1)],
    },
}
TARGET_SECTORS = tuple(SECTOR_DRIVERS)


def _finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def drivers_for(sector: str, industry: str | None) -> list[tuple[str, int]]:
    m = SECTOR_DRIVERS.get(sector) or {}
    if not industry:
        return []
    best, best_len = [], -1
    for key, drv in m.items():
        if fin._match(industry, key) and len(key) > best_len:
            best, best_len = drv, len(key)
    return best


def ensure_panel(conn, *, region="us", refresh=False) -> dict:
    written: dict[str, int] = {}
    for sid, _t in set(ALL_FRED.values()):
        try:
            have = conn.execute(text(
                "SELECT count(*) FROM macro_fred_series WHERE series_id=:s AND region=:r"),
                {"s": sid, "r": region}).scalar() or 0
            if have and not refresh:
                written[sid] = 0
                continue
            obs = fpanel._fetch_csv(sid)
            if not obs:
                written[sid] = -1
                continue
            params = [{"rid": uuid.uuid4().hex, "r": region, "s": sid, "d": d, "v": v,
                       "src": f"fred_csv:{sid}"} for d, v in obs]
            with conn.begin_nested():
                conn.execute(text("DELETE FROM macro_fred_series WHERE series_id=:s AND region=:r"),
                             {"s": sid, "r": region})
                conn.execute(text("""
                    INSERT INTO macro_fred_series
                      (row_id, region, series_id, date, value, source_ref, created_at, updated_at)
                    VALUES (:rid, :r, :s, :d, :v, :src, now(), now())
                """), params)
            written[sid] = len(obs)
        except Exception as e:
            log.warning("panel backfill %s failed: %s", sid, e)
            written[sid] = -1
    try:
        conn.commit()
    except Exception:
        pass
    return written


def _universe(conn) -> tuple[dict[str, str], dict[str, str]]:
    """({symbol: sector}, {symbol: sub-industry}) for target sectors WITH price history."""
    rows = conn.execute(text("""
        SELECT sr.symbol, sr.sector, sr.industry
          FROM (SELECT DISTINCT ON (symbol) symbol, sector, industry FROM screen_results
                 WHERE sector IS NOT NULL AND industry IS NOT NULL AND industry <> ''
                 ORDER BY symbol, run_ts DESC) sr
         WHERE sr.sector = ANY(:secs)
           AND EXISTS (SELECT 1 FROM market_price_daily p
                        WHERE p.symbol = sr.symbol AND p.ts >= '2020-06-01')
    """), {"secs": list(TARGET_SECTORS)}).fetchall()
    sec = {str(r[0]).upper(): r[1] for r in rows}
    ind = {str(r[0]).upper(): r[2] for r in rows}
    return sec, ind


def load_cache(conn, region="us") -> dict[str, list]:
    return {k: fpanel.load_series(conn, sid, region) for k, (sid, _t) in ALL_FRED.items()}


def driver_changes(cache, t) -> dict[str, float]:
    out = {}
    for k, (_sid, tr) in ALL_FRED.items():
        c = fin.driver_change(cache.get(k) or [], t, tr)
        if c is not None and math.isfinite(c):
            out[k] = c
    return out


def run(*, anchors=None, region="us", n_boot=300, horizons=None, backfill=True):
    hs = tuple(horizons or HORIZONS)
    eng = get_engine()
    with eng.connect() as conn:
        bf = ensure_panel(conn, region=region) if backfill else {}
        sec_map, ind_map = _universe(conn)
        cache = load_cache(conn, region)

    mapped = {s for s, sec in sec_map.items() if drivers_for(sec, ind_map.get(s))}
    syms = sorted(mapped)
    per_sector = defaultdict(int)
    for s in syms:
        per_sector[sec_map[s]] += 1
    log.info("uncovered gate: %d mapped names %s", len(syms), dict(per_sector))

    # CRITICAL: pass BOTH symbols AND sector_map — assemble silently overwrites symbols if sector_map is None
    anchor_cells, _syms, _sm, _v, _va = wv2.assemble(
        symbols=syms, sector_map={s: sec_map[s] for s in syms},
        anchors=anchors, region=region, horizons=hs)

    feats = []
    for anc, cells in anchor_cells.items():
        t = common._to_dt(anc)
        chg = driver_changes(cache, t) if t else {}
        raw_sig, mom, logmc, beta, groups = {}, {}, {}, {}, {}
        for c in cells:
            s = c["symbol"]
            sec = sec_map.get(s)
            drv = drivers_for(sec, ind_map.get(s)) if sec else []
            vals = [sign * chg[k] for k, sign in drv if k in chg]
            if vals:
                raw_sig[s] = sum(vals) / len(vals)
            m = c["raw"].get("raw_mom")
            if _finite(m):
                mom[s] = m
            if c.get("mktcap") and c["mktcap"] > 0:
                logmc[s] = math.log(c["mktcap"])
            if _finite(c.get("beta")):
                beta[s] = c["beta"]
            groups[s] = sec or "UNK"   # SECTOR dummies: signal varies by SUB-industry within sector
        sig_n = wv2._residualize(raw_sig, groups, logmc, beta) if raw_sig else {}
        mom_n = wv2._residualize(mom, groups, logmc, beta) if mom else {}

        def _z(d):
            vals = [v for v in d.values() if _finite(v)]
            if len(vals) < 3:
                return {}
            mu = sum(vals) / len(vals)
            sd = math.sqrt(sum((v - mu) ** 2 for v in vals) / len(vals)) or 1.0
            return {k: (v - mu) / sd for k, v in d.items() if _finite(v)}
        sz, mz = _z(sig_n), _z(mom_n)
        meta = {c["symbol"]: c for c in cells}
        for s in set(list(sz) + list(mz)):
            feats.append({"symbol": s, "anchor": anc, "sector": sec_map.get(s, "UNK"),
                          "industry": ind_map.get(s), "sig_z": sz.get(s), "mom_z": mz.get(s),
                          "realized": meta[s]["realized"]})

    def rows(key, h, sector=None):
        out = []
        for f in feats:
            if sector and f["sector"] != sector:
                continue
            r = f["realized"].get(h)
            v = f.get(key)
            if not _finite(v) or r is None:
                continue
            out.append({"symbol": f["symbol"], "anchor": f["anchor"], "horizon": h,
                        "sector": f["sector"], "implied_return": v, "realized_return": r})
        return out

    out: dict[str, Any] = {
        "backfill": {k: v for k, v in bf.items() if v},
        "n_mapped": len(syms), "per_sector": dict(per_sector),
        "n_anchors": len({f["anchor"] for f in feats}), "n_feats": len(feats),
        "n_sig_cells": sum(1 for f in feats if _finite(f.get("sig_z"))),
        "by_horizon": {}, "by_sector": {}}

    for h in hs:
        for f in feats:
            both = _finite(f.get("mom_z")) and _finite(f.get("sig_z"))
            f["_blend"] = (f["mom_z"] + f["sig_z"]) if both else None
            f["_contra_blend"] = (f["mom_z"] - f["sig_z"]) if both else None
            f["_contra"] = (-f["sig_z"]) if _finite(f.get("sig_z")) else None
        R_mom, R_sig = rows("mom_z", h), rows("sig_z", h)
        R_bl, R_cbl, R_con = rows("_blend", h), rows("_contra_blend", h), rows("_contra", h)

        def slim(rws):
            o = pm.evaluate(rws, horizon=h, sector_neutral=True)
            sh = None
            if o.get("ok") and o.get("long_short_net", {}).get("sharpe") is not None:
                sh = round(o["long_short_net"]["sharpe"], 3)
            return {"sn_ic": round(fs.sn_ic(rws) or 0, 4), "sharpe": sh,
                    "decile": round(fs.top_bottom_spread(rws, top_frac=0.1) or 0, 4), "n": len(rws)}

        def vs_mom(R_x):
            pd = fs.paired_diff(R_x, R_mom, "sn_ic", n_boot=n_boot)
            return {"diff": round(pd["diff_point"], 4) if pd["diff_point"] is not None else None,
                    "p": round(pd["bootstrap_p_two_sided"], 3) if pd["bootstrap_p_two_sided"] is not None else None,
                    "mde": round(pd["min_detectable_effect_80pw"], 4) if pd["min_detectable_effect_80pw"] else None,
                    "n_paired": pd["n_paired_cells"],
                    "above_mde": (pd["diff_point"] is not None and pd["min_detectable_effect_80pw"] is not None
                                  and abs(pd["diff_point"]) > pd["min_detectable_effect_80pw"])}
        out["by_horizon"][h] = {
            "mom": slim(R_mom), "sig": slim(R_sig), "contra(-sig)": slim(R_con),
            "mom+sig": slim(R_bl), "mom-sig": slim(R_cbl),
            "Sig_vs_mom": vs_mom(R_sig), "Blend_vs_mom": vs_mom(R_bl),
            "ContraBlend_vs_mom": vs_mom(R_cbl), "Contra_vs_mom": vs_mom(R_con),
        }

    # per-sector: point IC + PAIRED TEST vs momentum with MDE (pooling masks sign heterogeneity)
    for sec in TARGET_SECTORS:
        d = {}
        for h in hs:
            rs = rows("sig_z", h, sector=sec)
            rm = rows("mom_z", h, sector=sec)
            rc = rows("_contra_blend", h, sector=sec)
            pd_s = fs.paired_diff(rs, rm, "pooled_ic", n_boot=n_boot)
            pd_c = fs.paired_diff(rc, rm, "pooled_ic", n_boot=n_boot)

            def _pk(pd):
                return {"diff": round(pd["diff_point"], 4) if pd["diff_point"] is not None else None,
                        "p": round(pd["bootstrap_p_two_sided"], 3) if pd["bootstrap_p_two_sided"] is not None else None,
                        "mde": round(pd["min_detectable_effect_80pw"], 4) if pd["min_detectable_effect_80pw"] else None,
                        "above_mde": (pd["diff_point"] is not None and pd["min_detectable_effect_80pw"] is not None
                                      and abs(pd["diff_point"]) > pd["min_detectable_effect_80pw"])}
            d[h] = {"sig_ic": round(fs.pooled_ic(rs) or 0, 4), "mom_ic": round(fs.pooled_ic(rm) or 0, 4),
                    "n": len(rs), "Sig_vs_mom": _pk(pd_s), "ContraBlend_vs_mom": _pk(pd_c)}
        out["by_sector"][sec] = d
    return out


def _summary(o):
    lines = [f"mapped={o['n_mapped']} {o['per_sector']} anchors={o['n_anchors']} sig_cells={o['n_sig_cells']}"]
    for h, d in o["by_horizon"].items():
        lines.append(
            f"[{h}d] mom ic={d['mom']['sn_ic']} sh={d['mom']['sharpe']} | sig ic={d['sig']['sn_ic']} "
            f"sh={d['sig']['sharpe']} | mom+sig ic={d['mom+sig']['sn_ic']} | mom-sig ic={d['mom-sig']['sn_ic']} "
            f"|| Sig-mom {d['Sig_vs_mom']['diff']}(MDE={d['Sig_vs_mom']['mde']},amde={d['Sig_vs_mom']['above_mde']}) "
            f"Blend-mom {d['Blend_vs_mom']['diff']}(MDE={d['Blend_vs_mom']['mde']},amde={d['Blend_vs_mom']['above_mde']},p={d['Blend_vs_mom']['p']}) "
            f"ContraBlend-mom {d['ContraBlend_vs_mom']['diff']}(amde={d['ContraBlend_vs_mom']['above_mde']})")
    for sec, v in o["by_sector"].items():
        h = list(v)[1]   # middle horizon
        d = v[h]
        s, c = d["Sig_vs_mom"], d["ContraBlend_vs_mom"]
        lines.append(
            f"<{sec[:14]} @{h}d n={d['n']}> sig_ic={d['sig_ic']} mom_ic={d['mom_ic']} | "
            f"Sig-mom {s['diff']}(MDE={s['mde']},amde={s['above_mde']},p={s['p']}) | "
            f"ContraBlend-mom {c['diff']}(MDE={c['mde']},amde={c['above_mde']},p={c['p']})")
    return " || ".join(lines)


if __name__ == "__main__":
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[UNCOVERED-GATE] " + _summary(res))
