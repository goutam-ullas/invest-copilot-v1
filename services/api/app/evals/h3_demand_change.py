# app/evals/h3_demand_change.py
"""H3 (deterministic structure validation) — industry demand-CHANGE, within-sector (PIT, zero LLM).

P2 tested demand LEVEL, industry-level, cross-sector → failed (level is contrarian). This fixes 2 of the 3
failure modes deterministically, at the granularity current maps support:
  * LEVEL → CHANGE: each demand driver's ACCELERATION = YoY(anchor) − YoY(anchor−180d), sign-adjusted.
  * CROSS-sector → WITHIN-sector: neutralize {sector,size,beta}, evaluate within sector (a sector spans
    multiple FMP industries → industry demand-change HAS within-sector variation).
The 3rd mode (industry-level → NAME-level end-market exposure) needs a name→end-market map that doesn't exist
(segment_industry_map = 51 names, wrong taxonomy) — that is exactly the LLM feature-factory's job. So this test
is the GATE: if industry demand-CHANGE has no within-sector signal, the LLM's finer name-level map won't help;
if it does, the map is worth building.

Name→industry via company_profiles.industry (FMP taxonomy real_economy_map was validated against). Reuses
demand_supply_signals (driver FRED cache + YoY) + real_economy_map (industry→drivers) + within_sector_v2.assemble.

    python -m app.evals.h3_demand_change
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import timedelta
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines import real_economy_map as rem
from ..engines.expectations import common
from . import conditional_ensemble as ce
from . import demand_supply_signals as dss
from . import forecast_significance as fs
from . import monthly_powerup as mpu
from . import portfolio_metrics as pm
from . import within_sector_v2 as wv2

HORIZONS = (90, 180, 365)
MONTHLY_HORIZONS = (21, 42, 63, 126)


def _finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def _fmp_industry_map(conn, symbols) -> dict[str, str]:
    rows = conn.execute(text(
        "SELECT symbol, industry FROM company_profiles WHERE symbol = ANY(:s) AND industry IS NOT NULL"),
        {"s": [x.upper() for x in symbols]}).fetchall()
    return {str(r[0]).upper(): r[1] for r in rows}


def _driver_accel(series, anchor_dt) -> float | None:
    """Demand CHANGE = YoY(anchor) − YoY(anchor−180d) (acceleration of the driver)."""
    now = dss._yoy_reading(series, anchor_dt)
    prev = dss._yoy_reading(series, anchor_dt - timedelta(days=180))
    if now is None or prev is None:
        return None
    return now - prev


def _industry_demand_change(driver_cache, anchor_dt) -> dict[str, float]:
    """{FMP industry: mean sign-adjusted driver-acceleration over its demand drivers}."""
    # per-driver acceleration once
    accel = {}
    for k, series in driver_cache.items():
        a = _driver_accel(series, anchor_dt)
        if a is not None:
            accel[k] = dss._direction(k) * a
    out: dict[str, float] = {}
    # collect all demand-mapped industries, compute each industry's mean signed driver-acceleration
    industries = set()
    for spec in rem.DEMAND_DRIVERS.values():
        industries.update(spec.get("industries", []))
    for ind in industries:
        drv = [s["indicator"] for s in rem.drivers_for_industry(ind) if s.get("indicator") in accel]
        if drv:
            out[ind] = sum(accel[k] for k in drv) / len(drv)
    return out


def run(*, symbols=None, sector_map=None, anchors=None, region="us", n_boot=300, horizons=None):
    hs = tuple(horizons or HORIZONS)
    eng = get_engine()
    anchor_cells, symbols, sector_map, _v, _va = wv2.assemble(
        symbols=symbols, sector_map=sector_map, anchors=anchors, region=region, horizons=hs)
    with eng.connect() as conn:
        fmp_ind = _fmp_industry_map(conn, symbols)
        driver_cache = dss.load_driver_cache(conn, region)

    # per anchor: industry demand-change → assign to names by FMP industry
    covered = 0
    for anc, cells in anchor_cells.items():
        a = common._to_dt(anc)
        idc = _industry_demand_change(driver_cache, a) if a else {}
        for c in cells:
            ind = fmp_ind.get(c["symbol"])
            v = None
            if ind:
                # fuzzy match to a demand-mapped industry
                for mapped, val in idc.items():
                    if rem._industry_matches(ind, mapped):
                        v = val
                        break
            c["h3_demand"] = v
            if v is not None:
                covered += 1

    feats = ce._build(anchor_cells)  # gives neutralized mom + mktcap/sector + realized (NO beta on feats)
    # attach h3 + raw beta to feats (match by symbol+anchor; beta lives on the cells, not on _build output)
    h3_by = {(c["symbol"], c["anchor"]): c.get("h3_demand")
             for cells in anchor_cells.values() for c in cells}
    beta_by = {(c["symbol"], c["anchor"]): c.get("beta")
               for cells in anchor_cells.values() for c in cells}
    for f in feats:
        f["h3"] = h3_by.get((f["symbol"], f["anchor"]))
        f["beta"] = beta_by.get((f["symbol"], f["anchor"]))

    # neutralize h3 within (anchor, sector) on {sector,size,beta}
    by_anchor = defaultdict(list)
    for f in feats:
        by_anchor[f["anchor"]].append(f)
    for grp in by_anchor.values():
        groups = {f["symbol"]: f["sector"] for f in grp}
        logmc = {f["symbol"]: math.log(f["mktcap"]) for f in grp if f.get("mktcap") and f["mktcap"] > 0}
        beta = {f["symbol"]: f.get("beta") for f in grp if _finite(f.get("beta"))}
        # beta isn't on feats from _build; skip if absent (residualize handles missing)
        h3 = {f["symbol"]: f["h3"] for f in grp if _finite(f.get("h3"))}
        mom = {f["symbol"]: f["mom"] for f in grp if _finite(f.get("mom"))}
        h3n = wv2._residualize(h3, groups, logmc, beta) if h3 else {}
        mz = ce._znorm(mom)
        hz = ce._znorm(h3n)
        for f in grp:
            f["mom_z"] = mz.get(f["symbol"])
            f["h3_z"] = hz.get(f["symbol"])

    def rows(key, h):
        out = []
        for f in feats:
            r = f["realized"].get(h)
            v = f.get(key)
            if not _finite(v) or r is None:
                continue
            out.append({"symbol": f["symbol"], "anchor": f["anchor"], "horizon": h,
                        "sector": f["sector"], "implied_return": v, "realized_return": r})
        return out

    n_h3 = sum(1 for f in feats if _finite(f.get("h3_z")))
    out: dict[str, Any] = {"n_feats": len(feats), "n_h3_cells": n_h3, "n_anchors": len(by_anchor),
                           "h3_names": len({f["symbol"] for f in feats if _finite(f.get("h3_z"))}),
                           "by_horizon": {}}
    for h in hs:
        R_mom = rows("mom_z", h)
        R_h3 = rows("h3_z", h)
        # blends on cells having both — NORMAL (mom + h3) and CONTRARIAN (mom - h3, fade demand-accel)
        for f in feats:
            both = _finite(f.get("mom_z")) and _finite(f.get("h3_z"))
            f["_momh3"] = (f["mom_z"] + f["h3_z"]) if both else None
            f["_momMinusH3"] = (f["mom_z"] - f["h3_z"]) if both else None
            f["_contra"] = (-f["h3_z"]) if _finite(f.get("h3_z")) else None
        R_blend = rows("_momh3", h)
        R_contra_blend = rows("_momMinusH3", h)
        R_contra = rows("_contra", h)

        def slim(rws):
            o = pm.evaluate(rws, horizon=h, sector_neutral=True)
            return {"sn_ic": round(fs.sn_ic(rws) or 0, 4),
                    "sharpe": round(o["long_short_net"]["sharpe"], 3) if o.get("ok") and o["long_short_net"].get("sharpe") is not None else None,
                    "n": len(rws)}
        def paired_vs_mom(R_sig):
            m = [r for r in R_mom if (r["symbol"], r["anchor"]) in
                 {(x["symbol"], x["anchor"]) for x in R_sig}]
            pd = fs.paired_diff(R_sig, m, "sn_ic", n_boot=n_boot)
            return {"diff": round(pd["diff_point"], 4) if pd["diff_point"] is not None else None,
                    "p": pd["bootstrap_p_two_sided"],
                    "mde": round(pd["min_detectable_effect_80pw"], 4) if pd["min_detectable_effect_80pw"] else None,
                    "above_mde": (pd["diff_point"] is not None and pd["min_detectable_effect_80pw"] is not None
                                  and abs(pd["diff_point"]) > pd["min_detectable_effect_80pw"])}
        # anchor-resampled Sharpe-difference bootstrap (captures the risk-adjusted edge sn_ic misses)
        ppy = 365.0 / h
        s_mom = mpu._ls_series(R_mom)
        s_contra_blend = mpu._ls_series(R_contra_blend)
        s_contra = mpu._ls_series(R_contra)
        out["by_horizon"][h] = {
            "mom": slim(R_mom), "h3": slim(R_h3), "contra(-h3)": slim(R_contra),
            "mom+h3": slim(R_blend), "mom-h3": slim(R_contra_blend),
            "H3blend_vs_mom": paired_vs_mom(R_blend),
            "ContraBlend_vs_mom": paired_vs_mom(R_contra_blend),
            "H3_vs_mom": paired_vs_mom(R_h3),
            "Contra_vs_mom": paired_vs_mom(R_contra),
            "sharpe_diff": {
                "ContraBlend_vs_mom": mpu._sharpe_diff_boot(s_contra_blend, s_mom, ppy, n_boot),
                "Contra_vs_mom": mpu._sharpe_diff_boot(s_contra, s_mom, ppy, n_boot),
            },
        }
    return out


def _summary(o):
    lines = [f"n_anchors={o.get('n_anchors')} n_h3_cells={o['n_h3_cells']} h3_names={o['h3_names']}"]
    for h, d in o["by_horizon"].items():
        sc = d.get("sharpe_diff", {}).get("Contra_vs_mom", {})
        scb = d.get("sharpe_diff", {}).get("ContraBlend_vs_mom", {})
        lines.append(
            f"[{h}d] mom ic={d['mom']['sn_ic']} sh={d['mom']['sharpe']} | "
            f"contra(-h3) ic={d['contra(-h3)']['sn_ic']} sh={d['contra(-h3)']['sharpe']} | "
            f"mom-h3 ic={d['mom-h3']['sn_ic']} sh={d['mom-h3']['sharpe']} "
            f"|| ContraBlend-mom ic {d['ContraBlend_vs_mom']['diff']}(amde={d['ContraBlend_vs_mom']['above_mde']},p={d['ContraBlend_vs_mom']['p']}) "
            f"sh_diff {scb.get('point')}(p={scb.get('p')}) "
            f"|| Contra-mom ic {d['Contra_vs_mom']['diff']}(amde={d['Contra_vs_mom']['above_mde']}) "
            f"sh_diff {sc.get('point')}(p={sc.get('p')})")
    return " || ".join(lines)


if __name__ == "__main__":
    import sys
    monthly = "--monthly" in sys.argv
    if monthly:
        res = run(anchors=mpu.monthly_anchors(), horizons=MONTHLY_HORIZONS, n_boot=400)
    else:
        res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n" + ("[MONTHLY] " if monthly else "[QUARTERLY] ") + _summary(res))
