# app/evals/regime_gated_blend.py
"""Sprint 2 — REGIME-GATED fundamental blend (deterministic, PIT, observable-state, zero LLM).

Sprint 1 falsified FITTED conditioning (non-stationary → reverses OOS) but surfaced that the fundamental
composite BEATS momentum within-sector on the non-speculative 2024-2026 regime and LOSES in the 2021-2022
speculative regime. The fix is to condition on an OBSERVABLE CURRENT-REGIME STATE at each anchor — NOT learned
coefficients.

Gate = PIT trailing EFFICACY of the fundamental factor (factor-momentum, a RULE): at anchor t,
fund_efficacy(t,h) = mean top-minus-bottom-decile realized-h return of the fund signal over PRIOR anchors
resolved before t (last ~4). If >0 (fundamentals currently paying) → trust fundamentals; else momentum only.
Observable, PIT, no fitted params → no OOS-reversal risk; evaluated over the FULL 2021-2026 (both regimes).

Signals (within-sector, size/beta/sector-neutralized via conditional_ensemble._build):
  MOM, FUND, BLEND_UNCOND (mom+fund always), BLEND_GATED (mom + gate·fund), QMOM (quality-gated momentum).
Judged on net Sharpe + decile spread + sn_ic, paired vs momentum with MDE, over the full period.

    python -m app.evals.regime_gated_blend
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import timedelta
from typing import Any

from ..engines.expectations import common
from . import conditional_ensemble as ce
from . import forecast_significance as fs
from . import portfolio_metrics as pm
from . import within_sector_v2 as wv2

HORIZONS = (90, 180, 365)
TRAIL_N = 4          # prior resolved anchors averaged for the efficacy gate


def _finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def _decile_spread(pairs):
    pairs = [p for p in pairs if _finite(p[0]) and p[1] is not None]
    if len(pairs) < 20:
        return None
    pairs.sort(key=lambda x: x[0])
    k = max(1, len(pairs) // 10)
    top = pairs[-k:]
    bot = pairs[:k]
    return sum(r for _, r in top) / len(top) - sum(r for _, r in bot) / len(bot)


def _slim(o):
    if not o.get("ok"):
        return {"ok": False}
    lsn = o["long_short_net"]
    return {"sharpe": round(lsn["sharpe"], 3) if lsn.get("sharpe") is not None else None}


def run(*, symbols=None, sector_map=None, anchors=None, region="us", n_boot=300):
    anchor_cells, symbols, sector_map, _v, _va = wv2.assemble(
        symbols=symbols, sector_map=sector_map, anchors=anchors, region=region)
    feats = ce._build(anchor_cells)
    feats = [f for f in feats if _finite(f["mom"]) and _finite(f["fund"])]

    by_anchor: dict[str, list] = defaultdict(list)
    for f in feats:
        by_anchor[f["anchor"]].append(f)
    # z-score mom + fund within each anchor (comparable scale for blending)
    for grp in by_anchor.values():
        mz = ce._znorm({f["symbol"]: f["mom"] for f in grp})
        fz = ce._znorm({f["symbol"]: f["fund"] for f in grp})
        qz = ce._znorm({f["symbol"]: f["qual"] for f in grp if _finite(f["qual"])})
        for f in grp:
            f["mom_z"] = mz.get(f["symbol"])
            f["fund_z"] = fz.get(f["symbol"])
            f["qual_z"] = qz.get(f["symbol"])

    anchors_sorted = sorted(by_anchor)
    adt = {a: common._to_dt(a) for a in anchors_sorted}

    # fund factor realized decile spread per (anchor, h)
    fund_spread: dict[tuple, float] = {}
    for anc in anchors_sorted:
        grp = by_anchor[anc]
        for h in HORIZONS:
            fund_spread[(anc, h)] = _decile_spread([(f.get("fund_z"), f["realized"].get(h)) for f in grp])

    # PIT efficacy gate per (anchor, h)
    gate: dict[tuple, float] = {}
    gate_eff: dict[tuple, float] = {}
    for i, t in enumerate(anchors_sorted):
        for h in HORIZONS:
            hd = timedelta(days=h)
            prior = [fund_spread[(tp, h)] for tp in anchors_sorted[:i]
                     if adt[tp] + hd <= adt[t] and fund_spread.get((tp, h)) is not None]
            prior = prior[-TRAIL_N:]
            eff = (sum(prior) / len(prior)) if len(prior) >= 2 else None
            gate[(t, h)] = 1.0 if (eff is not None and eff > 0) else 0.0
            gate_eff[(t, h)] = eff

    gate_frac = {h: round(sum(gate[(a, h)] for a in anchors_sorted) / len(anchors_sorted), 3) for h in HORIZONS}

    def rows(sig_fn, h):
        out = []
        for f in feats:
            r = f["realized"].get(h)
            v = sig_fn(f, h)
            if not _finite(v) or r is None:
                continue
            out.append({"symbol": f["symbol"], "anchor": f["anchor"], "horizon": h,
                        "sector": f["sector"], "implied_return": v, "realized_return": r})
        return out

    def _mom(f, h): return f.get("mom_z")
    def _fund(f, h): return f.get("fund_z")
    def _bu(f, h):
        return (f["mom_z"] + f["fund_z"]) if _finite(f.get("mom_z")) and _finite(f.get("fund_z")) else None
    def _bg(f, h):
        if not (_finite(f.get("mom_z")) and _finite(f.get("fund_z"))):
            return None
        return f["mom_z"] + gate[(f["anchor"], h)] * f["fund_z"]
    def _qmom(f, h):
        if not _finite(f.get("mom_z")):
            return None
        q = f.get("qual_z")
        return f["mom_z"] * (1.0 + max(-1.0, min(1.0, q))) if _finite(q) else None
    SIGS = {"MOM": _mom, "FUND": _fund, "BLEND_UNCOND": _bu, "BLEND_GATED": _bg, "QMOM": _qmom}

    out: dict[str, Any] = {"n_feats": len(feats), "n_anchors": len(anchors_sorted),
                           "gate_on_fraction": gate_frac, "by_horizon": {}}
    for h in HORIZONS:
        R = {k: rows(fn, h) for k, fn in SIGS.items()}
        table = {k: {"sn_ic": round(fs.sn_ic(v) or 0, 4),
                     "sharpe": _slim(pm.evaluate(v, horizon=h, sector_neutral=True)).get("sharpe"),
                     "decile": round(fs.top_bottom_spread(v, top_frac=0.1) or 0, 4), "n": len(v)}
                 for k, v in R.items()}

        def paired(a, b):
            pd = fs.paired_diff(R[a], R[b], "sn_ic", n_boot=n_boot)
            return {"diff": round(pd["diff_point"], 4) if pd["diff_point"] is not None else None,
                    "p": pd["bootstrap_p_two_sided"],
                    "mde": round(pd["min_detectable_effect_80pw"], 4) if pd["min_detectable_effect_80pw"] else None,
                    "above_mde": (pd["diff_point"] is not None and pd["min_detectable_effect_80pw"] is not None
                                  and abs(pd["diff_point"]) > pd["min_detectable_effect_80pw"])}
        out["by_horizon"][h] = {
            "table": table,
            "GATED_vs_MOM": paired("BLEND_GATED", "MOM"),
            "GATED_vs_UNCOND": paired("BLEND_GATED", "BLEND_UNCOND"),
            "UNCOND_vs_MOM": paired("BLEND_UNCOND", "MOM"),
            "FUND_vs_MOM": paired("FUND", "MOM"),
            "QMOM_vs_MOM": paired("QMOM", "MOM"),
        }
    return out


def _summary(o):
    lines = [f"n_anchors={o['n_anchors']} gate_on_frac={o['gate_on_fraction']}"]
    for h, d in o["by_horizon"].items():
        t = d["table"]
        lines.append(
            f"[{h}d] mom ic={t['MOM']['sn_ic']} sh={t['MOM']['sharpe']} | gated ic={t['BLEND_GATED']['sn_ic']} "
            f"sh={t['BLEND_GATED']['sharpe']} | uncond ic={t['BLEND_UNCOND']['sn_ic']} | fund ic={t['FUND']['sn_ic']} || "
            f"GATED-MOM {d['GATED_vs_MOM']['diff']}(amde={d['GATED_vs_MOM']['above_mde']}) "
            f"UNCOND-MOM {d['UNCOND_vs_MOM']['diff']}(amde={d['UNCOND_vs_MOM']['above_mde']}) "
            f"FUND-MOM {d['FUND_vs_MOM']['diff']}(amde={d['FUND_vs_MOM']['above_mde']}) "
            f"QMOM-MOM {d['QMOM_vs_MOM']['diff']}(amde={d['QMOM_vs_MOM']['above_mde']})")
    return " || ".join(lines)


if __name__ == "__main__":
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
