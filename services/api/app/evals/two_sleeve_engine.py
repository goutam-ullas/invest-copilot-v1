# app/evals/two_sleeve_engine.py
"""Two-sleeve portfolio test (P3.1): QV within-sector selection + Layer A CROSS-SECTOR allocation (zero-LLM).

The regime_qv_engine bake-off blended Layer A into a SECTOR-NEUTRAL within-sector L/S, which demeans away the
cross-sector signal Layer A actually operates on -> it understated Layer A. Correct architecture = TWO SEPARATE
SLEEVES at the PORTFOLIO level:
  SLEEVE 1 (QV)     = within-sector sector-neutral tercile L/S on quality+value (the selection sleeve).
  SLEEVE 2 (Layer A)= CROSS-sector rotation: aggregate the walk-forward macro tilt to the SECTOR level, long the
                      top-k sectors / short the bottom-k (guarded -> flat in credit crises). The allocation sleeve.
Question this answers (the within-sector bake-off could NOT): does adding the Layer A sleeve improve the COMBINED
portfolio's risk-adjusted return? Compare QV-only vs A-only vs combined (risk-parity + weight sweep), net-of-cost
Sharpe + maxDD + per-regime.

    python -m app.evals.two_sleeve_engine
"""
from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from datetime import datetime
from typing import Any

from . import realized as _rz
from .regime_qv_engine import build, _score_within, _macro_tilt, _ls_detail, HORIZONS
from .factor_confirm import _sharpe, _dd_calmar_sortino, _pctl, _net_series
from .deep_backbone import REGIMES, _regime, _finite

log = logging.getLogger(__name__)

TOP_K_SECTORS = 3          # long top-k sectors / short bottom-k by aggregated macro tilt


def _cross_sector_series(cells, state, h, winsor=0.02, top_k=TOP_K_SECTORS):
    """Cross-sector rotation L/S per anchor: rank sectors by mean macro-tilt-z, long top-k / short bottom-k;
    sector return = winsorized equal-weight mean forward return of its names. Guarded -> 0 in credit crises."""
    out = {}
    for a, rows in cells.items():
        if state[a]["crisis"]:
            out[a] = 0.0                       # credit-crisis guard: Layer A sleeve flat
            continue
        # F2: realized returns are NOT clipped by default — see app/evals/realized.py.
        rr_all = sorted(r["realized"].get(h) for r in rows if r["realized"].get(h) is not None)
        if len(rr_all) < 50:
            continue
        _b = _rz.clip_bounds(rr_all, winsor)
        sec_tilt = defaultdict(list); sec_ret = defaultdict(list)
        for r in rows:
            za = r.get("_z_macro"); rr = r["realized"].get(h)
            if rr is None:
                continue
            rc = _rz.clip(rr, _b)
            sec_ret[r["sector"]].append(rc)
            if _finite(za):
                sec_tilt[r["sector"]].append(za)
        sectors = [s for s in sec_tilt if len(sec_ret.get(s, [])) >= 5 and len(sec_tilt[s]) >= 5]
        if len(sectors) < 2 * top_k:
            continue
        score = {s: sum(sec_tilt[s]) / len(sec_tilt[s]) for s in sectors}
        ret = {s: sum(sec_ret[s]) / len(sec_ret[s]) for s in sectors}
        ranked = sorted(sectors, key=lambda s: score[s])
        longs = ranked[-top_k:]; shorts = ranked[:top_k]
        out[a] = sum(ret[s] for s in longs) / top_k - sum(ret[s] for s in shorts) / top_k
    return out


def _stats(series, ppy=2.0):
    if len(series) < 3:
        return {}
    _, _, sh = _sharpe(series, ppy)
    mdd, calmar, sortino = _dd_calmar_sortino(series)
    by_reg = {}
    return {"sharpe": sh, "maxdd": mdd, "calmar": calmar, "sortino": sortino, "n": len(series)}


def _regime_means(anchor_series):
    d = {}
    for lab in [r[2] for r in REGIMES]:
        vals = [v for a, v in anchor_series.items() if _regime(a) == lab]
        d[lab] = round(sum(vals) / len(vals), 4) if vals else None
    return d


def run(*, anchors=None, universe_cap=2500, weights=(0.5, 1.0, 1.5)) -> dict[str, Any]:
    from .macro_deep_validate import semiannual_anchors
    anchors = anchors or semiannual_anchors()
    cells, betas_by_a, state = build(anchors, universe_cap=universe_cap)
    _score_within(cells)
    out: dict[str, Any] = {"n_anchors": len(cells),
                           "crisis_anchors": [a for a in sorted(anchors) if state[a]["crisis"]],
                           "by_horizon": {}}
    for h in HORIZONS:
        _macro_tilt(cells, betas_by_a, h)
        # SLEEVE 1: QV within-sector (net-of-cost)
        qv_detail = _ls_detail(cells, "qv_static", state, h)
        common_anchors = sorted(qv_detail.keys())
        qv_net = dict(zip(common_anchors, _net_series(qv_detail, 0.0010)))
        # SLEEVE 2: Layer A cross-sector rotation (guarded)
        a_series = _cross_sector_series(cells, state, h)
        # align on common anchors
        A = {a: a_series.get(a, 0.0) for a in common_anchors}
        qv = qv_net
        qv_list = [qv[a] for a in common_anchors]; A_list = [A[a] for a in common_anchors]
        sig_qv = (sum((x - sum(qv_list)/len(qv_list))**2 for x in qv_list)/len(qv_list))**0.5 or 1e-9
        sig_A = (sum((x - sum(A_list)/len(A_list))**2 for x in A_list)/len(A_list))**0.5 or 1e-9
        w_rp = sig_qv / sig_A               # risk-parity: equal vol from each sleeve

        configs = {"qv_only": {a: qv[a] for a in common_anchors},
                   "A_only": A,
                   "combined_riskparity": {a: qv[a] + w_rp * A[a] for a in common_anchors}}
        for w in weights:
            configs[f"combined_w{w}"] = {a: qv[a] + w * A[a] for a in common_anchors}

        hd = {"w_riskparity": round(w_rp, 3), "sig_qv": round(sig_qv, 4), "sig_A": round(sig_A, 4)}
        for name, ser_map in configs.items():
            ser = [ser_map[a] for a in common_anchors]
            st = _stats(ser)
            st["by_regime"] = _regime_means(ser_map)
            hd[name] = st
        out["by_horizon"][h] = hd
    return out


def _summary(o):
    L = [f"anchors={o.get('n_anchors')}  crisis={o.get('crisis_anchors')}"]
    for h, hd in o.get("by_horizon", {}).items():
        L.append(f"[{h}d]  w_riskparity={hd.get('w_riskparity')} (sig_qv={hd.get('sig_qv')} sig_A={hd.get('sig_A')})")
        L.append("       config               Sharpe  maxDD   Calmar  Sortino    GFC     COVID   inflation")
        for name in ("qv_only", "A_only", "combined_riskparity", "combined_w0.5", "combined_w1.0", "combined_w1.5"):
            d = hd.get(name)
            if not d:
                continue
            br = d.get("by_regime", {})
            L.append(f"       {name:20s} {str(d.get('sharpe')):>6s}  {str(d.get('maxdd')):>6s}  "
                     f"{str(d.get('calmar')):>6s}  {str(d.get('sortino')):>6s}   "
                     f"{str(br.get('GFC')):>7s} {str(br.get('COVID')):>7s} {str(br.get('inflation')):>7s}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[TWO-SLEEVE]\n" + _summary(res))
