# app/evals/c2_monthly_power.py
"""C2 — monthly-anchor power-up of the QV + trending-gated momentum spine (zero-LLM, no macro betas -> cheap).

P3.2 found (at 40 semi-annual anchors) that a TRENDING-GATED momentum satellite beats static QV on Sharpe+maxDD.
C2 confirms it at POWER: MONTHLY anchors 2000-2024 (~290), deployable top-N-by-cap universe (mid+mega; excludes
the untradeable micro Q1 per C1), with anchor-block CIs on the gated-vs-QV delta. Short horizons (21/63d) where
monthly frequency adds real independent power + 180d for continuity.

Signals: QV = 0.5z(qual)+0.5z(val); GATED = QV + WM*z(mom) only when VIX<trailing-avg (trending); UNGATED = QV +
WM*z(mom) every month (the control -- should NOT help, per P3.2).

    python -m app.evals.c2_monthly_power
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
from .factor_confirm import _pctl, _sharpe
from . import forecast_significance as fs
from . import factor_panel as fp
from . import realized as _rz
from .deep_backbone import _finite

log = logging.getLogger(__name__)

HORIZONS = (21, 63, 180)
WM = 0.3
TOP_N = 2000                    # deployable mid+mega universe (excludes micro Q1)


def monthly_anchors(y0=2000, y1=2024) -> list[str]:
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
    eng = get_engine()
    cells = {}
    with eng.connect() as conn:
        sec = _sectors(conn)
        trend = _trending(conn, anchors)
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
            # z within (sector) at this anchor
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
                for kk in ("vc", "qc", "mom", "mc"):
                    r.pop(kk, None)
            cells[a] = rows
            log.info("anchor %s: %d names trending=%s", a, len(rows), trend[a])
    return cells, trend


def _score(r, mode, tr):
    zq, zv = r.get("_zq"), r.get("_zv")
    if not (_finite(zq) and _finite(zv)):
        return None
    s = 0.5 * zq + 0.5 * zv
    if mode == "gated" and tr and _finite(r.get("_zm")):
        s += WM * r["_zm"]
    elif mode == "ungated" and _finite(r.get("_zm")):
        s += WM * r["_zm"]
    return s


def _rows(cells, trend, mode, h):
    out = []
    for a, rows in cells.items():
        tr = trend.get(a, False)
        for r in rows:
            sc = _score(r, mode, tr); rr = r["realized"].get(h)
            if _finite(sc) and rr is not None:
                out.append({"symbol": r["ticker"], "anchor": a, "horizon": h, "sector": r["sector"],
                            "implied_return": sc, "realized_return": rr})
    return out


def _ls_sharpe(cells, trend, mode, h, ppy, winsor=0.02, q=1 / 3):
    ser_by = {}
    for a, rows in cells.items():
        tr = trend.get(a, False)
        bysec = defaultdict(list)
        for r in rows:
            sc = _score(r, mode, tr); rr = r["realized"].get(h)
            if _finite(sc) and rr is not None:
                bysec[r["sector"]].append((sc, rr))
        sec_ls = []
        for s, arr in bysec.items():
            if len(arr) < 12:
                continue
            # F2: realized returns are NOT clipped by default — see app/evals/realized.py.
            _b = _rz.clip_bounds([x[1] for x in arr], winsor)
            if _b:
                arr = [(v, _rz.clip(rr, _b)) for v, rr in arr]
            arr.sort(key=lambda x: x[0]); k = max(1, int(len(arr) * q))
            sec_ls.append(sum(x[1] for x in arr[-k:]) / k - sum(x[1] for x in arr[:k]) / k)
        if sec_ls:
            ser_by[a] = sum(sec_ls) / len(sec_ls)
    ser = [ser_by[a] for a in sorted(ser_by)]
    _, _, sh = _sharpe(ser, ppy)
    half = len(ser) // 2
    _, _, sh1 = _sharpe(ser[:half], ppy)
    _, _, sh2 = _sharpe(ser[half:], ppy)
    return sh, sh1, sh2, len(ser)


def run(*, anchors=None, n_boot=150, progress_path="/tmp/c2.sum") -> dict[str, Any]:
    anchors = anchors or monthly_anchors()
    cells, trend = build(anchors)
    ppy_by = {21: 12.0, 63: 4.0, 180: 2.0}
    out: dict[str, Any] = {"n_anchors": len(cells), "n_trending": sum(1 for a in cells if trend.get(a)),
                           "by_horizon": {h: {} for h in HORIZONS}}

    def _flush():
        if progress_path:
            try: open(progress_path, "w").write(_summary(out))
            except Exception: pass

    # PASS 1 — point estimates (sn_ic + Sharpe + halves), flush per horizon (the powered confirmation)
    for h in HORIZONS:
        hd = out["by_horizon"][h]
        for mode in ("qv", "gated", "ungated"):
            R = _rows(cells, trend, mode, h)
            sh, sh1, sh2, n = _ls_sharpe(cells, trend, mode, h, ppy_by[h])
            hd[mode] = {"sn_ic": round(fs.sn_ic(R) or 0, 4), "sharpe": sh, "sh_h1": sh1, "sh_h2": sh2, "n": len(R)}
        _flush()
    # PASS 2 — anchor-block CIs (the slow part): gated/ungated vs qv, flush per horizon
    for h in HORIZONS:
        hd = out["by_horizon"][h]
        qv_rows = _rows(cells, trend, "qv", h)
        for cand in ("gated", "ungated"):
            pd = fs.paired_diff(_rows(cells, trend, cand, h), qv_rows, "sn_ic", n_boot=n_boot, block="anchor")
            diff = pd.get("diff_point"); mde = pd.get("min_detectable_effect_80pw")
            hd[f"{cand}_vs_qv"] = {"diff": round(diff, 4) if diff is not None else None,
                                   "ci95": [round(x, 4) if x is not None else None for x in (pd.get("diff_ci95") or [None, None])],
                                   "mde": round(mde, 4) if mde is not None else None,
                                   "above_mde": (diff is not None and mde is not None and abs(diff) > mde),
                                   "p": pd.get("bootstrap_p_two_sided")}
        _flush()
    return out


def _summary(o):
    L = [f"anchors={o.get('n_anchors')} (trending={o.get('n_trending')})  monthly, top-{TOP_N}-by-cap"]
    for h, hd in o.get("by_horizon", {}).items():
        L.append(f"[{h}d]  sn_ic / Sharpe(H1,H2):")
        for mode in ("qv", "gated", "ungated"):
            d = hd.get(mode, {})
            L.append(f"     {mode:8s} sn_ic={d.get('sn_ic')}  Sharpe={d.get('sharpe')} (H1={d.get('sh_h1')} H2={d.get('sh_h2')})")
        for cand in ("gated", "ungated"):
            v = hd.get(f"{cand}_vs_qv", {})
            L.append(f"     {cand}_vs_qv sn_ic diff={v.get('diff')} ci={v.get('ci95')} mde={v.get('mde')} above_mde={v.get('above_mde')} p={v.get('p')}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[C2-MONTHLY]\n" + _summary(res))
