# app/evals/fund_backtest.py
"""STYLE/RISK scorecard for the fund suite (fund_specs.FUNDS) on the historical easy_games grid. Reuses the
book_backtest machinery (same cutoff-clean gpt-4o components + augmentation; frontier arm FIREWALLED out).

WHAT THIS REPORTS — a narrow, honest claim: the STYLE/RISK CHARACTER of each fund (annualized vol, beta &
correlation to the market proxy, maxDD, turnover, Sharpe) — which is legitimate to read in-sample because style
exposure is a real, measurable property. It is NOT a performance/alpha claim (in-sample, single-regime,
overlapping anchors); the sealed forward ledger is the only performance arbiter. Sanity expectations:
  - High-Growth: higher vol + higher beta + momentum-loaded vs Defensive.
  - Defensive: lower vol + shallower maxDD.
  - Market-Neutral: ~0 market beta + low/negative correlation to the market.

    python -m app.evals.fund_backtest            # full scorecard (needs DB for seat/macro_regime_tilt/ADV recompute)
    python -m app.evals.fund_backtest --no-db    # smoke on saved seats only (degraded; pipeline check)
"""
from __future__ import annotations

import json
import logging
import math
from collections import defaultdict

from . import book_backtest as bb
from . import fund_specs as fs

log = logging.getLogger(__name__)


def _pearson(a, b):
    n = len(a)
    if n < 3:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
    da = math.sqrt(sum((x - ma) ** 2 for x in a)); db = math.sqrt(sum((x - mb) ** 2 for x in b))
    return (num / (da * db)) if (da > 0 and db > 0) else None


def _fund_books(by_anchor, spec, adv_by_anchor):
    """Per anchor: fund_scores(spec) -> book_weights(spec.shape, spec knobs) -> realized book return. Threads the
    prior book for turnover control. Returns (detail{anchor:(ret,wmap)}, turnover_series)."""
    from . import forward_ledger as fl
    from .book_construction import book_weights, _one_way_turnover
    detail, turns, prev = {}, [], {}
    for a in sorted(by_anchor):
        grp = by_anchor[a]
        shaped = [bb._ledger_shape(r) for r in grp]
        scores = fl.fund_scores(shaped, spec)
        sectors = {r["sym"]: r.get("sector") for r in grp}
        realized = {r["sym"]: r["_wret"] for r in grp}
        w = book_weights(scores, sectors, adv=adv_by_anchor.get(a), prev=prev, book_type=spec.shape,
                         name_cap=spec.name_cap, sector_cap=spec.sector_cap,
                         turnover_budget=spec.turnover_budget, capacity_frac=spec.capacity_frac)
        if not w:
            continue
        detail[a] = (sum(wt * realized.get(s, 0.0) for s, wt in w.items()), w)
        turns.append(_one_way_turnover(w, prev)); prev = w
    return detail, turns


def run(*, use_db: bool = True) -> dict:
    """Full fund-suite style/risk scorecard. Never raises."""
    if use_db:
        bb._ensure_env()  # before ANY app.core.config import (settings caches NEON_CONN_STR at class-def)
    from . import portfolio_metrics as pm
    from . import qv_capacity as qc
    rows = bb._load_saved()
    adv_by_anchor = bb._augment(rows, use_db=use_db)
    keep = [r for r in rows if all(r.get(k) is not None for k in ("mom", "sig_tornado", "sig_sellside"))]
    by_anchor = defaultdict(list)
    for r in keep:
        by_anchor[r["anchor"]].append(r)
    by_anchor = {a: g for a, g in by_anchor.items() if len(g) >= 8}
    for a, g in by_anchor.items():
        bb._winsor_realized(g)
    ppy = 1.0  # 365d hold; overlapping monthly anchors (conservative annualization)
    anchors = sorted(by_anchor)
    market = [sum(g["_wret"] for g in by_anchor[a]) / len(by_anchor[a]) for a in anchors]  # equal-weight cohort proxy

    out = {"test": "fund_backtest", "use_db": use_db, "n_anchors": len(by_anchor),
           "avg_names_per_anchor": round(len(keep) / max(1, len(by_anchor)), 1),
           "market_proxy": "equal-weight easy_games cohort (NOT literal S&P)",
           "funds": {}, "fund_return_series": {},
           "caveats": ["IN-SAMPLE 2024-25 single-regime; STYLE/RISK character only, NOT a performance/alpha claim.",
                       "Monthly anchors x 365d hold => overlapping; the forward ledger is the performance arbiter.",
                       "Frontier/Opus arm firewalled out (cutoff-clean gpt-4o components only)."]}

    for spec in fs.FUNDS:
        detail, turns = _fund_books(by_anchor, spec, adv_by_anchor)
        common = sorted(detail)
        if len(common) < 3:
            out["funds"][spec.label] = {"note": "too_few_rebalances", "n": len(common)}
            continue
        rets = [detail[a][0] for a in common]
        bench = [market[anchors.index(a)] for a in common]
        net10 = bb._net_series(detail, turns, 10.0)
        perf = pm._perf(net10, ppy, benchmark=bench)
        cap = {}
        if use_db and adv_by_anchor and spec.shape == "ls":
            for aum in (5e7, 1e9, 2.5e10):
                cap[f"${aum:.0e}"] = qc._capacity(detail, adv_by_anchor, aum)
        out["fund_return_series"][spec.label] = {a: round(detail[a][0], 5) for a in common}
        out["funds"][spec.label] = {
            "name": spec.name, "shape": spec.shape, "seats": list(spec.seats),
            "extra": list(spec.extra_cols), "thesis": spec.thesis, "n_rebalances": len(common),
            "sharpe_net10": round((perf or {}).get("sharpe") or 0, 3),
            "ann_vol": round((perf or {}).get("ann_vol") or 0, 3),
            "max_drawdown": round((perf or {}).get("max_drawdown") or 0, 3),
            "beta_to_market": (round(perf["beta"], 3) if perf and perf.get("beta") is not None else None),
            "corr_to_market": (round(_pearson(rets, bench), 3) if _pearson(rets, bench) is not None else None),
            "alpha_ann_vs_market": (round(perf["alpha_ann"], 4) if perf and perf.get("alpha_ann") is not None else None),
            "avg_turnover": round(sum(turns) / len(turns), 3) if turns else None,
            "capacity_aum": cap,
        }
    return out


def _summary(o) -> str:
    L = [f"FUND SUITE STYLE/RISK (use_db={o['use_db']}): anchors={o['n_anchors']} "
         f"names/anchor~{o['avg_names_per_anchor']} | market={o['market_proxy']}",
         f"  {'fund':14s} {'shape':10s} {'Sharpe':>7} {'annVol':>7} {'maxDD':>7} {'betaMkt':>8} {'corrMkt':>8} {'turn':>6}"]
    for lab, f in o["funds"].items():
        if f.get("note"):
            L.append(f"  {lab:14s} {f['note']}"); continue
        L.append(f"  {lab:14s} {f['shape']:10s} {f['sharpe_net10']:>7} {f['ann_vol']:>7} {f['max_drawdown']:>7} "
                 f"{str(f['beta_to_market']):>8} {str(f['corr_to_market']):>8} {str(f['avg_turnover']):>6}")
    L.append("  (In-sample STYLE/RISK character — NOT performance. Sanity: growth>defensive on vol/beta; "
             "neutral ~0 beta.)")
    for c in o["caveats"]:
        L.append(f"    - {c}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    res = run(use_db="--no-db" not in sys.argv)
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
