# app/evals/demand_ablation.py
"""Does a PIT real-economy DEMAND signal ADD to the momentum floor? (zero LLM)

The L1+L2 scorecard established momentum as the memorization-free floor (dollar/
sector-neutral L/S net Sharpe ~+1.1) and showed a fundamental composite does NOT
add to it. This runner asks the same question for the one honestly-PIT demand
proxy we have — earnings/revenue-surprise from `earnings_actuals`
(`demand_signals`) — ablated against momentum:

    MOM      = within-anchor z of 12-1 price momentum      (the floor)
    DEM      = within-anchor z of the demand-surprise composite
    MOM+DEM  = equal-weight combine (each re-standardized within anchor)

For each horizon we build the three signals into `rank_rows`, run the institutional
portfolio scorecard (`portfolio_metrics`, sector-neutral L/S) and the significance
harness (`forecast_significance`) paired diff MOM+DEM − MOM. The keeper test:
MOM+DEM must beat MOM on net L/S Sharpe/IR AND the IC/spread lift must be
significant (paired CI excludes 0). If not, demand is not additive and momentum
stays the floor. Everything is PIT + leak-audited. No LLM, no fitting.

Run on a machine with prod DB access:
    python -m app.evals.demand_ablation           # 90/180/365d on the frozen grid
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from typing import Any

from ..db import get_engine
from . import demand_signals as ds
from . import forecast_significance as fs
from . import pit_fundamentals as pf
from . import portfolio_metrics as pm
from . import quant_signals as qs
from . import research_config as rc

HORIZONS = (90, 180, 365)


def _zmap(raw: dict[tuple[str, str], float]) -> dict[tuple[str, str], float]:
    """Standardize a {(sym,anchor): value} map WITHIN each anchor."""
    by_anchor: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for k in raw:
        by_anchor[k[1]].append(k)
    out: dict[tuple[str, str], float] = {}
    for keys in by_anchor.values():
        vals = [raw[k] for k in keys if raw[k] is not None and math.isfinite(raw[k])]
        if len(vals) < 3:
            continue
        m = sum(vals) / len(vals)
        sd = math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals)) or 1.0
        for k in keys:
            v = raw[k]
            if v is not None and math.isfinite(v):
                out[k] = (v - m) / sd
    return out


def _dem_composite(dem_mx: dict[tuple[str, str], dict[str, float]]
                   ) -> dict[tuple[str, str], float]:
    """Equal-weight the present demand z's per cell → one raw demand signal."""
    raw: dict[tuple[str, str], float] = {}
    for k, row in dem_mx.items():
        zs = [row[f] for f in ds.DEMAND_FEATURES if f in row]
        if zs:
            raw[k] = sum(zs) / len(zs)
    return raw


def _rows(sig: dict[tuple[str, str], float],
          ctx: dict[tuple[str, str], dict[str, Any]], horizon: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for (sym, anc), z in sig.items():
        meta = ctx.get((sym, anc))
        if not meta:
            continue
        realized = meta.get(f"realized_{horizon}d")
        if z is None or realized is None:
            continue
        rows.append({"symbol": sym, "anchor": anc, "horizon": horizon,
                     "sector": meta.get("sector") or "UNKNOWN",
                     "implied_return": float(z), "realized_return": float(realized)})
    return rows


def _slim(pf_out: dict[str, Any]) -> dict[str, Any]:
    """Pull the numbers that decide the keeper test out of a portfolio scorecard."""
    if not pf_out.get("ok"):
        return {"ok": False, "reason": pf_out.get("reason"), "n": pf_out.get("n")}
    lsn = pf_out["long_short_net"]
    lon = pf_out["long_only_vs_market_net"]
    mkt = pf_out["market_benchmark"]
    return {
        "ok": True, "n_rebalances": pf_out["n_rebalances"],
        "ls_net_sharpe": lsn.get("sharpe"), "ls_net_ann_return": lsn.get("ann_return"),
        "ls_net_sortino": lsn.get("sortino"), "ls_net_max_dd": lsn.get("max_drawdown"),
        "lo_net_ir": lon.get("information_ratio"), "lo_net_alpha_ann": lon.get("alpha_ann"),
        "lo_net_beta": lon.get("beta"), "market_ann_return": mkt.get("ann_return"),
        "avg_turnover_ls": pf_out["avg_turnover"]["long_short"],
    }


def run(*, symbols: tuple[str, ...] | None = None,
        anchors: tuple[str, ...] | None = None,
        horizons: tuple[int, ...] = HORIZONS, region: str = "us") -> dict[str, Any]:
    symbols = list(symbols or rc.EXPANDED_UNIVERSE)
    anchors = list(anchors or rc.QUARTERLY_ANCHORS)
    eng = get_engine()
    with eng.connect() as conn:
        ctx = pf.pit_context(conn, symbols=symbols, anchors=anchors,
                             horizons=list(horizons), region=region)
        audit = ds.leak_audit(conn, symbols=symbols, anchors=anchors, context=ctx)
        qmx = qs.feature_matrix(conn, symbols=symbols, anchors=anchors,
                                region=region, context=ctx, sector_neutral=False)
        dmx = ds.feature_matrix(conn, symbols=symbols, anchors=anchors,
                                context=ctx, sector_neutral=False)

    # --- assemble the three signals -----------------------------------------
    mom_raw = {k: row["mom_12_1"] for k, row in qmx.items() if "mom_12_1" in row}
    mom_z = _zmap(mom_raw)
    dem_z = _zmap(_dem_composite(dmx))
    both_z: dict[tuple[str, str], float] = {}
    for k in set(mom_z) & set(dem_z):
        both_z[k] = mom_z[k] + dem_z[k]          # equal-weight combine

    coverage = {
        "n_cells_ctx": len(ctx), "n_mom": len(mom_z), "n_dem": len(dem_z),
        "n_both": len(both_z), "leak_audit": audit,
    }

    out: dict[str, Any] = {"coverage": coverage, "by_horizon": {}}
    for h in horizons:
        rows_mom = _rows(mom_z, ctx, h)
        rows_dem = _rows(dem_z, ctx, h)
        rows_both = _rows(both_z, ctx, h)
        # portfolio scorecards (sector-neutral L/S = the alpha book)
        pf_mom = pm.evaluate(rows_mom, horizon=h, sector_neutral=True)
        pf_dem = pm.evaluate(rows_dem, horizon=h, sector_neutral=True)
        pf_both = pm.evaluate(rows_both, horizon=h, sector_neutral=True)
        # significance: does MOM+DEM beat MOM? (and is DEM alone any good vs MOM?)
        cmp_both = fs.compare(rows_both, rows_mom, label_a="mom+dem", label_b="mom")
        cmp_dem = fs.compare(rows_dem, rows_mom, label_a="dem", label_b="mom")
        keeper_metrics = ("pooled_ic", "sn_ic", "top_bottom_spread", "magnitude_corr")
        add_sig = {m: {
            "diff": cmp_both["paired_diff"][m]["diff_point"],
            "ci95": cmp_both["paired_diff"][m]["diff_ci95"],
            "p": cmp_both["paired_diff"][m]["bootstrap_p_two_sided"],
            "significant": cmp_both["paired_diff"][m]["significant_5pct"],
        } for m in keeper_metrics}
        out["by_horizon"][h] = {
            "n_rows": {"mom": len(rows_mom), "dem": len(rows_dem), "both": len(rows_both)},
            "portfolio": {"mom": _slim(pf_mom), "dem": _slim(pf_dem), "both": _slim(pf_both)},
            "add_significance_both_minus_mom": add_sig,
            "dem_ci": {m: cmp_dem["a_ci"][m]["point"] for m in keeper_metrics},
            "mom_ci": {m: cmp_both["b_ci"][m]["point"] for m in keeper_metrics},
            "both_ci": {m: cmp_both["a_ci"][m]["point"] for m in keeper_metrics},
        }
    return out


def _verdict(out: dict[str, Any]) -> str:
    """Headline: did demand add to momentum on the primary (90d) horizon?"""
    h = out["by_horizon"].get(90) or next(iter(out["by_horizon"].values()))
    pmom = h["portfolio"]["mom"]; pboth = h["portfolio"]["both"]
    sig = h["add_significance_both_minus_mom"]
    sharpe_up = ((pboth.get("ls_net_sharpe") or -9) > (pmom.get("ls_net_sharpe") or -9))
    ic_sig_up = sig["sn_ic"]["significant"] and (sig["sn_ic"]["diff"] or 0) > 0
    if sharpe_up and ic_sig_up:
        return "DEMAND ADDS: MOM+DEM beats momentum on net L/S Sharpe and IC lift is significant."
    if sharpe_up:
        return "WEAK: Sharpe improves but the IC lift is not significant — treat as noise."
    return "DEMAND DOES NOT ADD: momentum stays the floor (no significant, Sharpe-positive lift)."


if __name__ == "__main__":
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\nVERDICT:", _verdict(res))
