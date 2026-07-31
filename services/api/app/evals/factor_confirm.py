# app/evals/factor_confirm.py
"""Confirm the QUALITY+VALUE core beyond Sharpe (zero-LLM, survivorship-free Sharadar panel).

factor_blend.py established QV (quality+value) as the engine core on winsorized L/S Sharpe. Sharpe alone can
mislead; this stress-tests the conclusion on the metrics that could OVERTURN it:
  1. NET-OF-COST Sharpe + turnover  -- gross flatters high-turnover signals; momentum should degrade, QV survive.
  2. DECILE MONOTONICITY            -- is it a real factor (monotone across 10 deciles) or a tercile artefact?
  3. MAX DRAWDOWN / CALMAR / SORTINO -- risk profile (esp. the "quality = safe conservative sleeve" claim).
  4. LARGE-CAP-ONLY                 -- the investability acid test (does the edge survive without micro-caps?).

Core signals: value, quality, qv (core), momentum (turnover contrast). Horizon 180d (semi-annual anchors ->
~non-overlapping, clean Sharpe). All winsorized (sector p2/p98) per the factor_blend fat-tail lesson.

    python -m app.evals.factor_confirm
"""
from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from typing import Any

from . import forecast_significance as fs
from . import realized as _rz
from .deep_backbone import _finite
from .factor_library import build, _score_factors, semiannual_anchors
from .factor_blend import _add_blends, _sharpe, _pctl

log = logging.getLogger(__name__)

SIGS = ("value", "quality", "momentum", "qv")
H = 180
PPY = 2.0
COSTS = (0.0, 0.0010, 0.0020)   # one-way cost per side (0 / 10bps / 20bps)


def _prep(cells):
    _score_factors(cells)
    _add_blends(cells)
    for rows in cells.values():
        for r in rows:
            s = r.get("size")
            r["logmc"] = (-s) if _finite(s) else None   # size = -log(mktcap) -> logmc = -size
            for k in ("value_c", "quality_c", "momentum", "investment", "accruals", "lowvol", "size"):
                r.pop(k, None)


def _ls_detail(cells, sig, winsor=0.02, q=1 / 3, lc_frac=None):
    """per anchor -> {ls, long:set, short:set}. lc_frac: restrict to top lc_frac by logmc per anchor (large-cap)."""
    out = {}
    for a, rows in cells.items():
        univ = rows
        if lc_frac:
            mcs = sorted(r["logmc"] for r in rows if _finite(r.get("logmc")))
            if len(mcs) < 50:
                continue
            thr = _pctl(mcs, 1 - lc_frac)
            univ = [r for r in rows if _finite(r.get("logmc")) and r["logmc"] >= thr]
        bysec = defaultdict(list)
        for r in univ:
            v, rr = r.get(f"_z_{sig}"), r["realized"].get(H)
            if _finite(v) and rr is not None:
                bysec[r["sector"]].append((v, rr, r["ticker"]))
        sec_ls = []; L = set(); S = set()
        for s, arr in bysec.items():
            if len(arr) < 12:
                continue
            # F2: realized returns are NOT clipped by default — see app/evals/realized.py.
            _b = _rz.clip_bounds([x[1] for x in arr], winsor)
            if _b:
                arr = [(v, _rz.clip(rr, _b), sym) for v, rr, sym in arr]
            arr.sort(key=lambda x: x[0])
            k = max(1, int(len(arr) * q))
            longs = arr[-k:]; shorts = arr[:k]
            sec_ls.append(sum(x[1] for x in longs) / k - sum(x[1] for x in shorts) / k)
            L.update(x[2] for x in longs); S.update(x[2] for x in shorts)
        if sec_ls:
            out[a] = {"ls": sum(sec_ls) / len(sec_ls), "long": L, "short": S}
    return out


def _net_series(detail, cost):
    """gross series minus per-period turnover cost (fraction of each leg replaced x cost, both legs)."""
    anchors = sorted(detail)
    gross = [detail[a]["ls"] for a in anchors]
    net = []
    for i, a in enumerate(anchors):
        if i == 0 or cost == 0:
            c = 0.0
        else:
            p = detail[anchors[i - 1]]; cur = detail[a]
            fl = len(cur["long"] - p["long"]) / len(cur["long"]) if cur["long"] else 0
            fsh = len(cur["short"] - p["short"]) / len(cur["short"]) if cur["short"] else 0
            c = (fl + fsh) * cost
        net.append(gross[i] - c)
    return net


def _turnover(detail):
    anchors = sorted(detail); tl = []; ts = []
    for i in range(1, len(anchors)):
        p, c = detail[anchors[i - 1]], detail[anchors[i]]
        if c["long"] and p["long"]:
            tl.append(len(c["long"] - p["long"]) / len(c["long"]))
        if c["short"] and p["short"]:
            ts.append(len(c["short"] - p["short"]) / len(c["short"]))
    return round((sum(tl) / len(tl) if tl else 0), 3), round((sum(ts) / len(ts) if ts else 0), 3)


def _dd_calmar_sortino(series):
    if len(series) < 3:
        return None, None, None
    eq = 1.0; peak = 1.0; mdd = 0.0
    for r in series:
        eq *= (1 + r); peak = max(peak, eq); mdd = min(mdd, eq / peak - 1)
    mu = sum(series) / len(series)
    n_years = len(series) / PPY
    ann = (eq ** (1 / n_years) - 1) if (n_years > 0 and eq > 0) else None
    calmar = (ann / abs(mdd)) if (ann is not None and mdd < 0) else None
    downs = [x for x in series if x < 0]
    dd = math.sqrt(sum(x * x for x in downs) / len(downs)) if downs else 0
    sortino = (mu / dd * math.sqrt(PPY)) if dd > 0 else None
    return round(mdd, 3), (round(calmar, 2) if calmar is not None else None), (round(sortino, 2) if sortino is not None else None)


def _decile_means(cells, sig, winsor=0.02):
    buckets = defaultdict(list)
    for a, rows in cells.items():
        bysec = defaultdict(list)
        for r in rows:
            v, rr = r.get(f"_z_{sig}"), r["realized"].get(H)
            if _finite(v) and rr is not None:
                bysec[r["sector"]].append((v, rr))
        for s, arr in bysec.items():
            if len(arr) < 20:
                continue
            # F2: realized returns are NOT clipped by default — see app/evals/realized.py.
            _b = _rz.clip_bounds([x[1] for x in arr], winsor)
            if _b:
                arr = [(v, _rz.clip(rr, _b)) for v, rr in arr]
            arr.sort(key=lambda x: x[0])
            n = len(arr)
            for d in range(10):
                seg = arr[int(d * n / 10):int((d + 1) * n / 10)]
                if seg:
                    buckets[d].append(sum(x[1] for x in seg) / len(seg))
    means = [(round(sum(buckets[d]) / len(buckets[d]), 4) if buckets[d] else None) for d in range(10)]
    valid = [(d, m) for d, m in enumerate(means) if m is not None]
    mono = None
    if len(valid) >= 8:
        xs = [d for d, _ in valid]; ys = [m for _, m in valid]
        mx = sum(xs) / len(xs); my = sum(ys) / len(ys)
        sx = math.sqrt(sum((x - mx) ** 2 for x in xs)); sy = math.sqrt(sum((y - my) ** 2 for y in ys))
        mono = round(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy), 3) if (sx and sy) else None
    return means, mono


def run(*, anchors=None, with_vol=False, progress_path="/tmp/fc.sum") -> dict[str, Any]:
    anchors = anchors or semiannual_anchors()
    cells = build(anchors, with_vol=with_vol)
    _prep(cells)
    out: dict[str, Any] = {"n_anchors": len(cells), "sigs": {}}

    def _flush():
        if progress_path:
            try: open(progress_path, "w").write(_summary(out))
            except Exception: pass

    for sig in SIGS:
        detail = _ls_detail(cells, sig)
        gross = [detail[a]["ls"] for a in sorted(detail)]
        _, _, g_sh = _sharpe(gross, PPY)
        net_sh = {}
        for c in COSTS:
            _, _, sh = _sharpe(_net_series(detail, c), PPY)
            net_sh[c] = sh
        mdd, calmar, sortino = _dd_calmar_sortino(_net_series(detail, 0.0010))
        tl, ts = _turnover(detail)
        means, mono = _decile_means(cells, sig)
        lc = _ls_detail(cells, sig, lc_frac=0.40)   # top 40% by mktcap per anchor
        _, _, lc_sh = _sharpe([lc[a]["ls"] for a in sorted(lc)], PPY)
        out["sigs"][sig] = {
            "sharpe_gross": g_sh, "sharpe_net": net_sh, "turnover_long_short": [tl, ts],
            "maxdd": mdd, "calmar": calmar, "sortino": sortino,
            "decile_means": means, "decile_monotonicity": mono,
            "largecap_sharpe": lc_sh, "n_anchors": len(gross),
        }
        _flush()
    return out


def _summary(o):
    L = [f"anchors={o.get('n_anchors')} (winsor L/S @180d)"]
    L.append("SIG        Sh_gross  Sh_net(0/10/20bp)      turn(L/S)   maxDD  Calmar Sortino  LC-Sh  decileMono")
    for s in SIGS:
        d = o.get("sigs", {}).get(s)
        if not d:
            continue
        ns = d["sharpe_net"]
        L.append(f"  {s:8s} {str(d['sharpe_gross']):>7s}   "
                 f"{str(ns.get(0.0)):>5s}/{str(ns.get(0.0010)):>5s}/{str(ns.get(0.0020)):>5s}   "
                 f"{d['turnover_long_short']}   {str(d['maxdd']):>6s} {str(d['calmar']):>5s} {str(d['sortino']):>5s}  "
                 f"{str(d['largecap_sharpe']):>5s}   {str(d['decile_monotonicity']):>5s}")
    # decile curves
    for s in SIGS:
        d = o.get("sigs", {}).get(s)
        if d and d.get("decile_means"):
            L.append(f"  {s} deciles D1..D10: " + " ".join(f"{m:+.3f}" if m is not None else "  NA " for m in d["decile_means"]))
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[FACTOR-CONFIRM]\n" + _summary(res))
