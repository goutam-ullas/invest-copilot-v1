# app/evals/monthly_powerup.py
"""Sprint 3.1 — MONTHLY-anchor power-up of the two consistent-but-unconfirmed positives.

Every within-sector deterministic effect landed weak (~0.01-0.04) + below MDE at 22-64 quarterly anchors.
Two positives kept recurring: the always-on mom+fund BLEND (~+0.01 IC) and QUALITY-GATED momentum (equal IC
but much better SHARPE). Monthly anchors (~64) tighten the MDE — CLEANLY at short horizons (21/42d are ~non-
overlapping at monthly), with mild overlap at 63/126d. This run confirms/rejects those two at power, and adds
a SHARPE-DIFFERENCE bootstrap (resampling anchors) to capture the QMOM risk-adjusted win the sn_ic test misses.

Signals (within-sector, size/beta/sector-neutralized via conditional_ensemble._build, z within anchor):
  MOM, QMOM (mom·(1+clip(qual))), BLEND (mom+fund), FUND. Horizons 21/42/63/126d.
Judged: sn_ic + net Sharpe + decile spread; paired sn_ic + decile (with MDE) AND Sharpe-diff bootstrap.

    python -m app.evals.monthly_powerup
"""
from __future__ import annotations

import json
import math
import random
from collections import defaultdict
from typing import Any

from ..engines.expectations import common
from . import conditional_ensemble as ce
from . import forecast_significance as fs
from . import portfolio_metrics as pm
from . import within_sector_v2 as wv2

HORIZONS = (21, 42, 63, 126)
SEED = 12345


def _finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def monthly_anchors(start_year=2021, end="2026-05-01"):
    out = []
    for y in range(start_year, 2027):
        for m in range(1, 13):
            a = f"{y}-{m:02d}-02"
            if a >= "2021-01-01" and a < end:
                out.append(a)
    return out


def _sharpe(series, ppy):
    xs = [x for x in series if x is not None]
    if len(xs) < 3:
        return None
    m = sum(xs) / len(xs)
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))
    return (m / sd) * math.sqrt(ppy) if sd > 0 else None


def _ls_series(rows):
    """Per-anchor sector-neutral dollar-neutral L/S realized return series."""
    by_anchor = defaultdict(list)
    for r in rows:
        by_anchor[r["anchor"]].append(r)
    ser = {}
    for anc, cross in by_anchor.items():
        if len(cross) < 5:
            continue
        w = pm._zscore_neutral(cross, sector_neutral=True)
        realized = {r["symbol"]: r["realized_return"] for r in cross}
        ser[anc] = sum(w[s] * realized[s] for s in w)
    return ser


def _sharpe_diff_boot(sa: dict, sb: dict, ppy, n_boot=400, seed=SEED):
    anchors = sorted(set(sa) & set(sb))
    if len(anchors) < 6:
        return {"point": None, "p": None}
    va = [sa[x] for x in anchors]
    vb = [sb[x] for x in anchors]
    point = (_sharpe(va, ppy) or 0) - (_sharpe(vb, ppy) or 0)
    rng = random.Random(seed)
    diffs = []
    n = len(anchors)
    for _ in range(n_boot):
        idx = [rng.randrange(n) for _ in range(n)]
        da = _sharpe([va[i] for i in idx], ppy)
        db = _sharpe([vb[i] for i in idx], ppy)
        if da is not None and db is not None:
            diffs.append(da - db)
    if not diffs:
        return {"point": round(point, 3), "p": None}
    frac_pos = sum(1 for d in diffs if d > 0) / len(diffs)
    p = 2 * min(frac_pos, 1 - frac_pos)
    return {"point": round(point, 3), "p": round(p, 3),
            "ci95": [round(sorted(diffs)[int(0.025 * len(diffs))], 3),
                     round(sorted(diffs)[int(0.975 * len(diffs))], 3)]}


def run(*, symbols=None, sector_map=None, region="us", n_boot=400):
    anchor_cells, symbols, sector_map, _v, _va = wv2.assemble(
        symbols=symbols, sector_map=sector_map, anchors=monthly_anchors(), region=region,
        horizons=HORIZONS)
    feats = ce._build(anchor_cells)
    feats = [f for f in feats if _finite(f["mom"])]
    by_anchor = defaultdict(list)
    for f in feats:
        by_anchor[f["anchor"]].append(f)
    for grp in by_anchor.values():
        mz = ce._znorm({f["symbol"]: f["mom"] for f in grp})
        fz = ce._znorm({f["symbol"]: f["fund"] for f in grp if _finite(f["fund"])})
        qz = ce._znorm({f["symbol"]: f["qual"] for f in grp if _finite(f["qual"])})
        for f in grp:
            f["mom_z"] = mz.get(f["symbol"])
            f["fund_z"] = fz.get(f["symbol"])
            f["qual_z"] = qz.get(f["symbol"])

    def _mom(f): return f.get("mom_z")
    def _qmom(f):
        if not _finite(f.get("mom_z")):
            return None
        q = f.get("qual_z")
        return f["mom_z"] * (1.0 + max(-1.0, min(1.0, q))) if _finite(q) else None
    def _blend(f):
        return (f["mom_z"] + f["fund_z"]) if _finite(f.get("mom_z")) and _finite(f.get("fund_z")) else None
    def _fund(f): return f.get("fund_z")
    SIGS = {"MOM": _mom, "QMOM": _qmom, "BLEND": _blend, "FUND": _fund}

    def rows(fn, h):
        out = []
        for f in feats:
            r = f["realized"].get(h)
            v = fn(f)
            if not _finite(v) or r is None:
                continue
            out.append({"symbol": f["symbol"], "anchor": f["anchor"], "horizon": h,
                        "sector": f["sector"], "implied_return": v, "realized_return": r})
        return out

    out: dict[str, Any] = {"n_anchors": len(by_anchor), "n_feats": len(feats), "by_horizon": {}}
    for h in HORIZONS:
        ppy = 365.0 / h
        R = {k: rows(fn, h) for k, fn in SIGS.items()}
        ser = {k: _ls_series(R[k]) for k in R}
        table = {k: {"sn_ic": round(fs.sn_ic(R[k]) or 0, 4),
                     "sharpe": round(_sharpe(list(ser[k].values()), ppy) or 0, 3),
                     "decile": round(fs.top_bottom_spread(R[k], top_frac=0.1) or 0, 4),
                     "n": len(R[k])} for k in R}

        def pd_ic(a, b):
            pd = fs.paired_diff(R[a], R[b], "sn_ic", n_boot=n_boot)
            return {"diff": round(pd["diff_point"], 4) if pd["diff_point"] is not None else None,
                    "p": round(pd["bootstrap_p_two_sided"], 3) if pd["bootstrap_p_two_sided"] is not None else None,
                    "mde": round(pd["min_detectable_effect_80pw"], 4) if pd["min_detectable_effect_80pw"] else None,
                    "above_mde": (pd["diff_point"] is not None and pd["min_detectable_effect_80pw"] is not None
                                  and abs(pd["diff_point"]) > pd["min_detectable_effect_80pw"])}
        overlap = h > 30  # ~non-overlap only at 21d monthly
        out["by_horizon"][h] = {
            "overlap": overlap, "table": table,
            "ic": {"QMOM_vs_MOM": pd_ic("QMOM", "MOM"), "BLEND_vs_MOM": pd_ic("BLEND", "MOM"),
                   "FUND_vs_MOM": pd_ic("FUND", "MOM")},
            "sharpe_diff": {"QMOM_vs_MOM": _sharpe_diff_boot(ser["QMOM"], ser["MOM"], ppy, n_boot),
                            "BLEND_vs_MOM": _sharpe_diff_boot(ser["BLEND"], ser["MOM"], ppy, n_boot)},
        }
    return out


def _summary(o):
    lines = [f"n_anchors={o['n_anchors']}"]
    for h, d in o["by_horizon"].items():
        t = d["table"]
        sq = d["sharpe_diff"]["QMOM_vs_MOM"]
        lines.append(
            f"[{h}d{'*' if not d['overlap'] else ''}] mom ic={t['MOM']['sn_ic']} sh={t['MOM']['sharpe']} | "
            f"qmom ic={t['QMOM']['sn_ic']} sh={t['QMOM']['sharpe']} | blend ic={t['BLEND']['sn_ic']} sh={t['BLEND']['sharpe']} || "
            f"QMOM-MOM ic {d['ic']['QMOM_vs_MOM']['diff']}(amde={d['ic']['QMOM_vs_MOM']['above_mde']}) "
            f"sharpe_diff {sq['point']}(p={sq['p']}); BLEND-MOM ic {d['ic']['BLEND_vs_MOM']['diff']}"
            f"(amde={d['ic']['BLEND_vs_MOM']['above_mde']})")
    return " || ".join(lines)


if __name__ == "__main__":
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
