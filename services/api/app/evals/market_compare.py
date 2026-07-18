# app/evals/market_compare.py
"""Market (S&P proxy) vs LONG-ONLY QV-tilt vs MARKET-NEUTRAL L/S -- apples-to-apples on the same panel.

Answers "does the S&P beat this?" by putting all three on one footing (monthly returns, same universe/period):
  MARKET      = cap-weighted portfolio of the universe (a broad-market / S&P proxy). LONG-ONLY, full market beta.
  LONG-TILT   = cap-weighted top-tercile by (QV + trending-gated momentum). LONG-ONLY = market beta + factor tilt.
  MN_LS       = sector-neutral top-minus-bottom tercile of the signal. MARKET-NEUTRAL (~zero beta), the pure premium.
Reports annualized return / vol / Sharpe / maxDD for each, + LONG-TILT active-return vs market, + MN_LS correlation
to the market (should be ~0). Monthly anchors; 21d holding (clean, non-overlapping monthly series) + 63d.
Universes: deployable top-2000-by-cap, and a MID-CAP cut (the C1 sweet spot).

    python -m app.evals.market_compare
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
from .factor_library import (_sectors, _closeadj_asof, _sf1_raw_asof, _value_composite, _quality_composite,
                             _z, MOM_LOOKBACK, MOM_SKIP)
from .factor_confirm import _pctl
from . import factor_panel as fp
from .deep_backbone import _finite

log = logging.getLogger(__name__)

HORIZONS = (21, 63)
WM = 0.3
TOP_N = 2000


def monthly_anchors(y0=2000, y1=2024):
    out = []
    for y in range(y0, y1 + 1):
        for m in range(1, 13):
            if y == y1 and m > 7:
                break
            out.append(f"{y}-{m:02d}-02")
    return out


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


def build(anchors, top_n=TOP_N):
    eng = get_engine(); cells = {}
    with eng.connect() as conn:
        sec = _sectors(conn); trend = _trending(conn, anchors)
        for a in anchors:
            ad = datetime.strptime(a, "%Y-%m-%d").date()
            at = _closeadj_asof(conn, a)
            back = _closeadj_asof(conn, (ad - timedelta(days=MOM_LOOKBACK)).isoformat())
            skip = _closeadj_asof(conn, (ad - timedelta(days=MOM_SKIP)).isoformat())
            fwd = {h: _closeadj_asof(conn, (ad + timedelta(days=h)).isoformat(), window=10) for h in HORIZONS}
            sf1 = _sf1_raw_asof(conn, a)
            rows = []
            for t, c0 in at.items():
                s = sec.get(t); f = sf1.get(t)
                if not s or not f or not f.get("marketcap"):
                    continue
                b, k = back.get(t), skip.get(t)
                mom = (k / b - 1.0) if (b and k and b > 0) else None
                realized = {h: (fwd[h].get(t) / c0 - 1.0) if (fwd[h].get(t) and c0 > 0) else None for h in HORIZONS}
                rows.append({"ticker": t, "sector": s, "mc": f["marketcap"], "realized": realized,
                             "vc": _value_composite(f), "qc": _quality_composite(f), "mom": mom})
            rows.sort(key=lambda r: r["mc"], reverse=True)
            rows = rows[:top_n]
            bysec = defaultdict(list)
            for r in rows:
                bysec[r["sector"]].append(r)
            for s, grp in bysec.items():
                momz = _z({r["ticker"]: r["mom"] for r in grp if _finite(r.get("mom"))})
                for r in grp:
                    r["_zm"] = momz.get(r["ticker"])
                for fac, key in (("q", "qc"), ("v", "vc")):
                    comps = defaultdict(dict)
                    for r in grp:
                        for cn, cv in (r.get(key) or {}).items():
                            comps[cn][r["ticker"]] = cv
                    cz = {cn: _z(cv) for cn, cv in comps.items()}
                    for r in grp:
                        vs = [cz[cn].get(r["ticker"]) for cn in cz if _finite(cz[cn].get(r["ticker"]))]
                        r[f"_z{fac}"] = (sum(vs) / len(vs)) if vs else None
            for r in rows:
                for kk in ("vc", "qc"):
                    r.pop(kk, None)
            cells[a] = rows
            log.info("anchor %s: %d names", a, len(rows))
    return cells, trend


def _score(r, tr):
    zq, zv = r.get("_zq"), r.get("_zv")
    if not (_finite(zq) and _finite(zv)):
        return None
    s = 0.5 * zq + 0.5 * zv
    if tr and _finite(r.get("_zm")):
        s += WM * r["_zm"]
    return s


def _stats(series, ppy):
    if len(series) < 6:
        return {}
    mu = sum(series) / len(series)
    sd = (sum((x - mu) ** 2 for x in series) / (len(series) - 1)) ** 0.5 or 1e-9
    eq = 1.0; peak = 1.0; mdd = 0.0
    for r in series:
        eq *= (1 + r); peak = max(peak, eq); mdd = min(mdd, eq / peak - 1)
    n_years = len(series) / ppy
    ann = (eq ** (1 / n_years) - 1) if (n_years > 0 and eq > 0) else None
    return {"ann_ret": round(ann, 4) if ann is not None else None, "ann_vol": round(sd * math.sqrt(ppy), 4),
            "sharpe": round(mu / sd * math.sqrt(ppy), 3), "maxdd": round(mdd, 3), "n": len(series)}


def _corr(a, b):
    n = min(len(a), len(b))
    if n < 6:
        return None
    a, b = a[:n], b[:n]
    ma, mb = sum(a) / n, sum(b) / n
    sa = math.sqrt(sum((x - ma) ** 2 for x in a)); sb = math.sqrt(sum((x - mb) ** 2 for x in b))
    return round(sum((a[i] - ma) * (b[i] - mb) for i in range(n)) / (sa * sb), 3) if (sa and sb) else None


def _portfolios(cells, trend, h, cap_lo=0, cap_hi=1.0, winsor=0.01, q=1 / 3):
    """returns per-anchor series for MARKET (cap-wt), LONG-TILT (top-tercile cap-wt), MN_LS (sector-neutral t-b)."""
    mkt = {}; lo = {}; ls = {}
    for a, rows in cells.items():
        tr = trend.get(a, False)
        n = len(rows)
        univ = rows[int(cap_lo * n):int(cap_hi * n)]   # rows are cap-desc -> [0..] = largest
        pool = [(r, r["realized"].get(h)) for r in univ if r["realized"].get(h) is not None]
        if len(pool) < 50:
            continue
        rr = sorted(x[1] for x in pool); wlo, whi = _pctl(rr, winsor), _pctl(rr, 1 - winsor)
        pool = [(r, min(whi, max(wlo, v))) for r, v in pool]
        # MARKET: cap-weighted all
        tot = sum(r["mc"] for r, _ in pool) or 1.0
        mkt[a] = sum(r["mc"] * v for r, v in pool) / tot
        # LONG-TILT: top-tercile by score, cap-weighted
        scored = [(r, v, _score(r, tr)) for r, v in pool if _finite(_score(r, tr))]
        if len(scored) >= 30:
            scored.sort(key=lambda x: x[2])
            k = max(1, int(len(scored) * q))
            top = scored[-k:]
            tt = sum(r["mc"] for r, _, _ in top) or 1.0
            lo[a] = sum(r["mc"] * v for r, v, _ in top) / tt
        # MN_LS: sector-neutral top-bottom tercile, cap-weighted, avg over sectors
        bysec = defaultdict(list)
        for r, v in pool:
            sc = _score(r, tr)
            if _finite(sc):
                bysec[r["sector"]].append((sc, v, r["mc"]))
        sec_ls = []
        for s, arr in bysec.items():
            if len(arr) < 12:
                continue
            arr.sort(key=lambda x: x[0]); k = max(1, int(len(arr) * q))
            L, S = arr[-k:], arr[:k]
            tl = sum(x[2] for x in L) or 1.0; tsh = sum(x[2] for x in S) or 1.0
            sec_ls.append(sum(x[2] * x[1] for x in L) / tl - sum(x[2] * x[1] for x in S) / tsh)
        if sec_ls:
            ls[a] = sum(sec_ls) / len(sec_ls)
    anch = sorted(set(mkt) & set(lo) & set(ls))
    return ([mkt[a] for a in anch], [lo[a] for a in anch], [ls[a] for a in anch])


def run(*, anchors=None) -> dict[str, Any]:
    anchors = anchors or monthly_anchors()
    cells, trend = build(anchors)
    ppy = {21: 12.0, 63: 12.0}   # monthly-rebalanced series
    out = {"n_anchors": len(cells), "by": {}}
    for uni_name, lo_hi in (("top2000", (0.0, 1.0)), ("midcap", (0.15, 0.75))):
        for h in HORIZONS:
            m, l, s = _portfolios(cells, trend, h, cap_lo=lo_hi[0], cap_hi=lo_hi[1])
            key = f"{uni_name}_{h}d"
            mkt_s = _stats(m, ppy[h]); lo_s = _stats(l, ppy[h]); ls_s = _stats(s, ppy[h])
            active = [l[i] - m[i] for i in range(min(len(l), len(m)))]
            out["by"][key] = {"market": mkt_s, "long_tilt": lo_s, "mn_ls": ls_s,
                              "tilt_active_sharpe": _stats(active, ppy[h]).get("sharpe"),
                              "tilt_active_annret": _stats(active, ppy[h]).get("ann_ret"),
                              "ls_corr_market": _corr(s, m), "tilt_corr_market": _corr(l, m)}
    return out


def _summary(o):
    L = [f"anchors={o.get('n_anchors')} (monthly, cap-weighted, ann.)"]
    for key, d in o.get("by", {}).items():
        L.append(f"[{key}]")
        for nm in ("market", "long_tilt", "mn_ls"):
            s = d.get(nm, {})
            L.append(f"   {nm:10s} ann_ret={s.get('ann_ret')} vol={s.get('ann_vol')} Sharpe={s.get('sharpe')} maxDD={s.get('maxdd')}")
        L.append(f"   long_tilt active vs market: Sharpe={d.get('tilt_active_sharpe')} annret={d.get('tilt_active_annret')}  |  corr(mn_ls,market)={d.get('ls_corr_market')} corr(tilt,market)={d.get('tilt_corr_market')}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[MARKET-COMPARE]\n" + _summary(res))
