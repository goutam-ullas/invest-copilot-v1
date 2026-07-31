# app/evals/qv_capacity.py
"""C1 — QV size/capacity decomposition (zero-LLM). Replaces the mislabeled "$2B = investable" proxy with the
honest deployable picture: WHERE the edge lives by size, and how it decays under realistic construction + costs.

All QV = 0.5 z(quality) + 0.5 z(value), sector-neutral tercile L/S, winsorized, on the full survivorship-free
Sharadar panel (semi-annual 2000-2024). marketcap recovered from cell 'size' = -log(mktcap).
  A1 SIZE-QUINTILE Sharpe: run QV (and QV+trending-gated momentum) restricted to each market-cap quintile
     (Q1 smallest -> Q5 largest) -> the edge decay small->large (limits-to-arbitrage).
  A2 WEIGHTING: full-universe QV with EQUAL vs CAP vs LIQUIDITY(ADV) basket weighting -> equal-weight headline
     vs realistic cap/liq-weighted number.
  A3 CAPACITY: cap-weighted QV with SQUARE-ROOT market-impact from real ADV (sharadar_sep $volume), swept over
     AUM {50M..25B} -> a Sharpe-vs-AUM curve.

    python -m app.evals.qv_capacity
"""
from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from .factor_library import build, _score_factors, semiannual_anchors
from .factor_confirm import _pctl, _sharpe, _dd_calmar_sortino
from .deep_backbone import _finite
from . import factor_panel as fp
from . import realized as rz

log = logging.getLogger(__name__)

WM = 0.3
AUMS = (5e7, 2.5e8, 1e9, 5e9, 2.5e10)
IMPACT_COEF = 0.1
TURNOVER = 0.30
PPY = 2.0


def _trending(conn, anchors):
    sid = fp._SERIES_FOR_FACTOR.get("vol")
    rows = conn.execute(text("SELECT date, value FROM macro_fred_series WHERE series_id=:s AND region='us' "
                             "AND value IS NOT NULL ORDER BY date"), {"s": sid}).fetchall()
    ser = [(datetime(r[0].year, r[0].month, r[0].day), float(r[1])) for r in rows]
    out = {}
    for a in anchors:
        ad = datetime.strptime(a, "%Y-%m-%d")
        cur = None
        for d, v in ser:
            if d <= ad:
                cur = v
            else:
                break
        win = [v for d, v in ser if ad - timedelta(days=1825) <= d <= ad]
        out[a] = bool(len(win) >= 50 and cur is not None and cur < sum(win) / len(win))
    return out


def _adv(conn, anchor):
    ad = datetime.strptime(anchor, "%Y-%m-%d").date()
    d0 = (ad - timedelta(days=90)).isoformat()
    rows = conn.execute(text("""
        SELECT ticker, close, volume FROM sharadar_sep
         WHERE date <= :a AND date >= :d0 AND volume IS NOT NULL AND close IS NOT NULL
           AND EXTRACT(DOW FROM date)=3"""), {"a": anchor, "d0": d0}).fetchall()
    agg = defaultdict(list)
    for t, c, v in rows:
        if c and v:
            agg[str(t)].append(float(c) * float(v))
    return {t: sum(xs) / len(xs) for t, xs in agg.items() if xs}


def _score_qv(r, trending=False, gated=False):
    zq, zv = r.get("_z_quality"), r.get("_z_value")
    if not (_finite(zq) and _finite(zv)):
        return None
    s = 0.5 * zq + 0.5 * zv
    if gated and trending:
        zm = r.get("_z_momentum")
        if _finite(zm):
            s += WM * zm
    return s


def _ls(cells, h, weight="equal", capq=None, gated=False, trend=None, winsor=0.02, q=1 / 3):
    """sector-neutral tercile L/S per anchor. capq: restrict to cap-quintile int. Returns {anchor:(ls,wmap)}."""
    out = {}
    for a, rows in cells.items():
        tr = bool(trend.get(a)) if (gated and trend) else False
        bysec = defaultdict(list)
        for r in rows:
            if capq is not None and r.get("_capq") != capq:
                continue
            sc = _score_qv(r, tr, gated)
            rr = r["realized"].get(h)
            if _finite(sc) and rr is not None:
                bysec[r["sector"]].append((sc, rr, r["ticker"], r.get("_mktcap"), r.get("_advv")))
        sec_ls = []; wmap = defaultdict(float); nsec = 0
        for s, arr in bysec.items():
            if len(arr) < 12:
                continue
            # F2: realized returns are NOT clipped by default — see app/evals/realized.py.
            _b = rz.clip_bounds([x[1] for x in arr], winsor)
            if _b:
                arr = [(v, rz.clip(rr, _b), t, mc, av) for v, rr, t, mc, av in arr]
            arr.sort(key=lambda x: x[0]); k = max(1, int(len(arr) * q))
            longs, shorts = arr[-k:], arr[:k]

            def _wts(basket, sign):
                if weight == "cap":
                    tot = sum((x[3] or 0) for x in basket) or 1.0
                    ws = [((x[3] or 0) / tot) for x in basket]
                elif weight == "liq":
                    tot = sum((x[4] or 0) for x in basket) or 1.0
                    ws = [((x[4] or 0) / tot) for x in basket]
                else:
                    ws = [1.0 / len(basket)] * len(basket)
                r_ = sum(w * x[1] for x, w in zip(basket, ws))
                for x, w in zip(basket, ws):
                    wmap[x[2]] += sign * w
                return r_
            lr = _wts(longs, +1); sr = _wts(shorts, -1)
            sec_ls.append(lr - sr); nsec += 1
        if sec_ls and nsec:
            out[a] = (sum(sec_ls) / len(sec_ls), {t: w / nsec for t, w in wmap.items()})
    return out


def _stats(detail):
    ser = [v[0] for _, v in sorted(detail.items())]
    if len(ser) < 3:
        return {}
    _, _, sh = _sharpe(ser, PPY)
    mdd, cal, _ = _dd_calmar_sortino(ser)
    return {"sharpe": sh, "maxdd": mdd, "calmar": cal, "n": len(ser)}


def _capacity(detail, adv_all, aum):
    net = []
    for a, (ls, wmap) in sorted(detail.items()):
        adv = adv_all.get(a, {}); cost = 0.0
        for t, w in wmap.items():
            av = adv.get(t)
            if not av or av <= 0:
                continue
            imp = min(0.15, IMPACT_COEF * math.sqrt(abs(w) * aum * TURNOVER / av))
            cost += abs(w) * TURNOVER * imp
        net.append(ls - cost)
    _, _, sh = _sharpe(net, PPY)
    mdd, _, _ = _dd_calmar_sortino(net)
    return {"sharpe": sh, "maxdd": mdd}


def run(*, anchors=None) -> dict[str, Any]:
    anchors = anchors or semiannual_anchors()
    cells = build(anchors, with_vol=False)
    _score_factors(cells)
    eng = get_engine()
    adv_all = {}
    with eng.connect() as conn:
        trend = _trending(conn, list(cells.keys()))
        for a in cells:
            adv_all[a] = _adv(conn, a)
    # attach mktcap (=exp(-size)) + ADV + per-anchor cap quintile
    for a, rows in cells.items():
        adv = adv_all[a]
        for r in rows:
            sz = r.get("size")
            r["_mktcap"] = math.exp(-sz) if _finite(sz) else None
            r["_advv"] = adv.get(r["ticker"])
        valid = [r for r in rows if _finite(r.get("_mktcap"))]
        valid.sort(key=lambda r: r["_mktcap"])
        n = len(valid)
        for i, r in enumerate(valid):
            r["_capq"] = min(4, int(i * 5 / n)) if n else None

    out: dict[str, Any] = {"n_anchors": len(cells), "A1": {}, "A2": {}, "A3": {}}
    # A1 — size quintiles (Q0 smallest .. Q4 largest), QV + QV-gated-mom, @180 & @365
    for h in (180, 365):
        out["A1"][h] = {}
        for cq in range(5):
            out["A1"][h][f"Q{cq+1}_qv"] = _stats(_ls(cells, h, capq=cq))
            out["A1"][h][f"Q{cq+1}_qvm"] = _stats(_ls(cells, h, capq=cq, gated=True, trend=trend))
        out["A1"][h]["ALL_qv"] = _stats(_ls(cells, h))
        out["A1"][h]["ALL_qvm"] = _stats(_ls(cells, h, gated=True, trend=trend))
    # A2 — weighting (full universe, @180)
    for w in ("equal", "cap", "liq"):
        out["A2"][w] = _stats(_ls(cells, 180, weight=w))
    # A3 — capacity curve (cap-weighted, @180)
    detail_cap = _ls(cells, 180, weight="cap")
    out["A3"]["gross"] = _stats(detail_cap)
    for aum in AUMS:
        out["A3"][f"${aum:.0e}"] = _capacity(detail_cap, adv_all, aum)
    return out


def _summary(o):
    L = [f"anchors={o.get('n_anchors')}"]
    for h in (180, 365):
        a1 = o["A1"].get(h, {})
        L.append(f"[A1 @{h}d] QV (and QV+gated-mom) Sharpe by CAP QUINTILE (Q1 small..Q5 large):")
        for cq in range(5):
            qv = a1.get(f"Q{cq+1}_qv", {}); qvm = a1.get(f"Q{cq+1}_qvm", {})
            L.append(f"   Q{cq+1}  qv={qv.get('sharpe')}(dd={qv.get('maxdd')})  qvm={qvm.get('sharpe')}(dd={qvm.get('maxdd')})")
        al = a1.get("ALL_qv", {}); alm = a1.get("ALL_qvm", {})
        L.append(f"   ALL qv={al.get('sharpe')}(dd={al.get('maxdd')})  qvm={alm.get('sharpe')}(dd={alm.get('maxdd')})")
    L.append("[A2 @180d] QV Sharpe by BASKET WEIGHTING:")
    for w in ("equal", "cap", "liq"):
        d = o["A2"].get(w, {}); L.append(f"   {w:6s} sharpe={d.get('sharpe')} maxdd={d.get('maxdd')}")
    L.append("[A3 @180d] cap-weighted QV Sharpe vs AUM (sqrt market-impact from real ADV):")
    L.append(f"   gross  sharpe={o['A3'].get('gross',{}).get('sharpe')}")
    for aum in AUMS:
        d = o["A3"].get(f"${aum:.0e}", {}); L.append(f"   AUM ${aum:.0e}  sharpe={d.get('sharpe')} maxdd={d.get('maxdd')}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[QV-CAPACITY]\n" + _summary(res))
