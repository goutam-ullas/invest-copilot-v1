# app/evals/sector_selection_model.py
"""S1 — sector-conditional within-sector SELECTION model (deterministic, PIT, walk-forward).

S0 showed the signal->return relationship is sector-conditional: fundamentals are
null pooled but strong within the right sector (growth in staples/REITs, low-vol in
utilities, credit/rate betas in financials). A single global model averages these
contradictions to ~0. S1 fits the relationship PER SECTOR (shrunk to a global fit so
thin sectors don't overfit), producing a within-sector selection signal.

Construction (all within (anchor, sector), so this is pure security selection):
  * standardize each feature within (anchor, sector) -> within-sector z (missing -> 0);
  * demean the forward return within (anchor, sector) -> the selection target;
  * WALK-FORWARD per sector: at anchor t fit ridge on that sector's resolved-before-t
    rows, shrink coef toward the global (all-sector) fit by w = n_s/(n_s+K), predict t;
  * compare the sector-conditional signal S vs a GLOBAL ridge (same features, one fit)
    vs momentum — on within-sector IC (sn_ic) and sector-neutral L/S Sharpe.

Keeper: S significantly beats both momentum AND the global model on within-sector IC,
walk-forward. No LLM, no fitting on the eval anchor.

    python -m app.evals.sector_selection_model
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import timedelta
from typing import Any

from ..db import get_engine
from ..engines.expectations import common
from . import forecast_significance as fs
from . import portfolio_metrics as pm
from . import research_config as rc
from .macro_factor_backtest import extended_anchors
from .within_sector_ic import ALL_FEATURES, _assemble

HORIZON = 90
MIN_TRAIN = 150          # min rows to fit a per-sector model
SHRINK_K = 300           # James-Stein-ish: w_sector = n / (n + K)
RIDGE_ALPHA = 10.0


def _ridge(X, y, alpha):
    import numpy as np
    A = np.array(X, dtype=float)
    yv = np.array(y, dtype=float)
    p = A.shape[1]
    return np.linalg.solve(A.T @ A + alpha * np.eye(p), A.T @ yv)


def _standardize_cells(cells):
    """Precompute per-cell within-(anchor,sector) z-features (missing->0) + demeaned y."""
    groups = defaultdict(list)
    for c in cells:
        groups[(c["anchor"], c["sector"])].append(c)
    for grp in groups.values():
        # demean realized (the selection target)
        ys = [c["realized"] for c in grp]
        ymean = sum(ys) / len(ys)
        # per-feature mean/std over present values
        stats = {}
        for f in ALL_FEATURES:
            vals = [c["feats"].get(f) for c in grp if c["feats"].get(f) is not None
                    and math.isfinite(c["feats"].get(f))]
            if len(vals) >= 3:
                m = sum(vals) / len(vals)
                sd = math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals)) or 1.0
                stats[f] = (m, sd)
        for c in grp:
            xz = []
            for f in ALL_FEATURES:
                v = c["feats"].get(f)
                if f in stats and v is not None and math.isfinite(v):
                    m, sd = stats[f]
                    xz.append((v - m) / sd)
                else:
                    xz.append(0.0)
            c["xz"] = xz
            c["ydem"] = c["realized"] - ymean


def run(*, symbols=None, region="us", n_boot=500):
    symbols = [s.upper() for s in (symbols or rc.EXPANDED_UNIVERSE)]
    anchors = extended_anchors()
    eng = get_engine()
    with eng.connect() as conn:
        cells = _assemble(conn, symbols, anchors, region)
    _standardize_cells(cells)

    anchor_dt = {a: common._to_dt(a) for a in anchors}
    hd = timedelta(days=HORIZON)
    by_anchor_sector = defaultdict(list)
    by_anchor = defaultdict(list)
    for c in cells:
        by_anchor_sector[(c["anchor"], c["sector"])].append(c)
        by_anchor[c["anchor"]].append(c)
    sorted_anchors = [a for a in anchors if a in by_anchor]

    S_pred: dict[tuple[str, str], float] = {}   # sector-conditional
    G_pred: dict[tuple[str, str], float] = {}   # global-only baseline
    for ti, t in enumerate(sorted_anchors):
        # global training pool (resolved before t)
        gX, gy = [], []
        for tp in sorted_anchors[:ti]:
            if anchor_dt[tp] + hd <= anchor_dt[t]:
                for c in by_anchor[tp]:
                    gX.append(c["xz"]); gy.append(c["ydem"])
        if len(gy) < MIN_TRAIN:
            continue
        coef_g = _ridge(gX, gy, RIDGE_ALPHA)
        # global predictions at t
        for c in by_anchor[t]:
            G_pred[(c["symbol"], c["anchor"])] = float(sum(a * b for a, b in zip(c["xz"], coef_g)))
        # per-sector fits shrunk to global
        sectors_t = {c["sector"] for c in by_anchor[t]}
        for sec in sectors_t:
            sX, sy = [], []
            for tp in sorted_anchors[:ti]:
                if anchor_dt[tp] + hd <= anchor_dt[t]:
                    for c in by_anchor_sector.get((tp, sec), []):
                        sX.append(c["xz"]); sy.append(c["ydem"])
            n_s = len(sy)
            if n_s >= 40:
                coef_s = _ridge(sX, sy, RIDGE_ALPHA)
                w = n_s / (n_s + SHRINK_K)
                coef = [w * cs + (1 - w) * cg for cs, cg in zip(coef_s, coef_g)]
            else:
                coef = list(coef_g)                 # too thin -> global
            for c in by_anchor_sector.get((t, sec), []):
                S_pred[(c["symbol"], c["anchor"])] = float(sum(a * b for a, b in zip(c["xz"], coef)))

    # ---- evaluation (sector-neutral = within-sector selection) --------------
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
                        "sector": sector.get(k, "UNKNOWN"), "implied_return": z,
                        "realized_return": r})
        return out

    common_cells = set(S_pred) & set(G_pred)
    mom_sig = {k: mom.get(k) for k in common_cells}
    rows = {"mom": rows_of({k: mom_sig[k] for k in common_cells if mom_sig.get(k) is not None}),
            "global": rows_of({k: G_pred[k] for k in common_cells}),
            "sector_cond": rows_of({k: S_pred[k] for k in common_cells})}

    def slim(o):
        if not o.get("ok"):
            return {"ok": False, "reason": o.get("reason")}
        lsn = o["long_short_net"]
        return {"sn_sharpe": round(lsn["sharpe"], 3) if lsn.get("sharpe") is not None else None,
                "n_reb": o["n_rebalances"]}

    out: dict[str, Any] = {"n_cells": len(cells), "n_pred_cells": len(common_cells),
                           "portfolio": {}, "within_sector_ic": {}}
    for name, rw in rows.items():
        out["portfolio"][name] = slim(pm.evaluate(rw, horizon=HORIZON, sector_neutral=True))
        out["within_sector_ic"][name] = round(fs.sn_ic(rw) or 0, 4)

    def paired(a, b, label):
        res = {"label": label}
        for m in ("sn_ic", "top_bottom_spread"):
            pd = fs.paired_diff(rows[a], rows[b], m, n_boot=n_boot)
            res[m] = {"diff": round(pd["diff_point"], 4) if pd["diff_point"] is not None else None,
                      "p": pd["bootstrap_p_two_sided"], "sig": pd["significant_5pct"]}
        return res
    out["marginal"] = {
        "sector_cond_vs_mom": paired("sector_cond", "mom", "sector-cond vs momentum"),
        "sector_cond_vs_global": paired("sector_cond", "global", "sector-cond vs global model"),
    }
    return out


def _summary(o):
    ic = o["within_sector_ic"]; p = o["portfolio"]; m = o["marginal"]
    return (f"S1: within-sector IC — mom {ic['mom']} | global {ic['global']} | "
            f"sector-cond {ic['sector_cond']}. sector-neutral L/S Sharpe — mom "
            f"{p['mom'].get('sn_sharpe')} | global {p['global'].get('sn_sharpe')} | "
            f"sector-cond {p['sector_cond'].get('sn_sharpe')}. "
            f"vs mom sn_ic diff={m['sector_cond_vs_mom']['sn_ic']['diff']} "
            f"(sig={m['sector_cond_vs_mom']['sn_ic']['sig']}); "
            f"vs global diff={m['sector_cond_vs_global']['sn_ic']['diff']} "
            f"(sig={m['sector_cond_vs_global']['sn_ic']['sig']})")


if __name__ == "__main__":
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
