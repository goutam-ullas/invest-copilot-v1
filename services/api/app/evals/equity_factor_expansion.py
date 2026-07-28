# app/evals/equity_factor_expansion.py
"""EQUITY-LEG FACTOR EXPANSION — should we add fundamental/style factors as ENSEMBLE SEATS? (zero-LLM).

"Lever 2" of the breadth-gap plan: raise the equity leg's OWN Sharpe `s` (the multistrat ensemble Sharpe is
~sqrt(sum s_i^2), dominated by the equity leg). The deterministic equity leg is `qv_factor:v1` = QUALITY 0.5 +
VALUE 0.5 (qv_pod.py). MOMENTUM is already being tested as a QVM seat. This module asks, for the PRE-REGISTERED
FF5 + momentum + quality/BAB factor set, TWO questions on the survivorship-free Sharadar panel:

  (1) REAL PREMIUM here? — net-of-cost L/S Sharpe (0/10/20bps + turnover), decile monotonicity, per-regime
      SN-IC (all 7 regimes), overall SN-IC + anchor-block CI, large-cap-only Sharpe.
  (2) INCREMENTAL beyond the QV(M) seats? — the SEAT test: residualize the factor's within-sector rank-signal
      on the existing seats {quality,value} and {quality,value,momentum} per anchor, then incremental SN-IC with
      an anchor-block bootstrap. A factor that only re-expresses value/quality is REDUNDANT (reject as a seat).

PRE-REGISTERED SET (no mining — this is the whole universe reported, incl. rejects):
  have already in factor_library:  value, quality(RMW), momentum, investment(CMA), accruals, lowvol(BAB), size(SMB)
  ADDED here (missing from the library):  growth (sales+gross-profit YoY), str (1-month short-term reversal),
                                          nsi (net share issuance / buyback = -YoY share-count growth)

DISCIPLINE: PIT everywhere (SF1 datekey<=anchor; prior-year fields datekey<=anchor-300d; STR/NSI shifted strictly
before the forward window), survivorship-free (Sharadar delisted names included), WINSORIZE the L/S (sector
p2/p98), net-of-cost + turnover, per-regime, incremental-IC (residualized) not standalone-IC for the seat call.
Reuses factor_library.build/_score_factors + factor_confirm harness. DOES NOT modify qv_pod.py / factor_library.py.

    python -m app.evals.equity_factor_expansion build     # build+augment+cache the panel (~10-15 min)
    python -m app.evals.equity_factor_expansion run       # all tests off the cache
"""
from __future__ import annotations

import json
import logging
import math
import pickle
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from . import forecast_significance as fs
from .deep_backbone import HORIZONS, REGIMES, _finite, _z, _closeadj_asof
from .factor_library import build as _fl_build, _score_factors, semiannual_anchors, _ic_rows
from .factor_confirm import _ls_detail, _net_series, _turnover, _dd_calmar_sortino, _decile_means
from .factor_blend import _sharpe

log = logging.getLogger(__name__)

# factors MISSING from factor_library, added here (sign-aligned: higher = higher expected return).
# Round 2 (2026-07-28): grossprof (Novy-Marx gross profitability gp/assets — a DIFFERENT income-statement level
# than the library's quality=RMW operating profitability) + ocfassets (cash-based operating quality ncfo/assets,
# orthogonal to accrual-based quality). The genuinely-untested candidates after NSI.
NEW_FACTORS = ("growth", "str", "nsi", "grossprof", "ocfassets")
# full pre-registered set, existing-library + new. quality==RMW/profitability, lowvol==BAB/low-risk, size==SMB.
ALL_FACTORS = ("value", "quality", "momentum", "investment", "accruals", "lowvol", "size") + NEW_FACTORS
EXISTING_SEATS_QV = ("quality", "value")
EXISTING_SEATS_QVM = ("quality", "value", "momentum")

CACHE = "/tmp/efe_cells.pkl"
H_MAIN = 180                 # clean semi-annual (~non-overlapping) horizon for Sharpe + seat test
COSTS = (0.0, 0.0010, 0.0020)
STR_LOOKBACK = 35            # calendar days ~ 1 trading month for short-term reversal


# --------------------------------------------------------------------------- #
# Augment the factor_library cells with growth / str / nsi (PIT)               #
# --------------------------------------------------------------------------- #
def _sf1_growth_asof(conn, anchor: str) -> dict[str, dict]:
    """Current-vs-prior-year ART fundamentals (PIT) -> YoY growth + net share issuance per ticker.
    current: latest ART datekey<=anchor;  prior: latest ART datekey<=anchor-300d (knowable ~1yr earlier)."""
    d_prior = (datetime.strptime(anchor, "%Y-%m-%d").date() - timedelta(days=300)).isoformat()
    cur = conn.execute(text("""
        SELECT DISTINCT ON (ticker) ticker, revenue, gp, sharesbas, assets, ncfo
          FROM sharadar_sf1 WHERE dimension='ART' AND datekey <= :a
         ORDER BY ticker, datekey DESC"""), {"a": anchor}).fetchall()
    pri = conn.execute(text("""
        SELECT DISTINCT ON (ticker) ticker, revenue, gp, sharesbas
          FROM sharadar_sf1 WHERE dimension='ART' AND datekey <= :d
         ORDER BY ticker, datekey DESC"""), {"d": d_prior}).fetchall()
    cur_m = {str(r[0]): r for r in cur}
    pri_m = {str(r[0]): r for r in pri}
    out: dict[str, dict] = {}
    for t, rc in cur_m.items():
        rp = pri_m.get(t)
        if rp is None:
            continue
        rev, gp, sh = (float(rc[1]) if rc[1] is not None else None,
                       float(rc[2]) if rc[2] is not None else None,
                       float(rc[3]) if rc[3] is not None else None)
        rev0, gp0, sh0 = (float(rp[1]) if rp[1] is not None else None,
                          float(rp[2]) if rp[2] is not None else None,
                          float(rp[3]) if rp[3] is not None else None)
        comps = {}
        if rev is not None and rev0 and rev0 > 0:
            comps["rev_growth"] = rev / rev0 - 1.0          # sales growth
        if gp is not None and gp0 and gp0 > 0:
            comps["gp_growth"] = gp / gp0 - 1.0             # gross-profit growth (avoids neg-earnings blowups)
        nsi = None
        if sh is not None and sh0 and sh0 > 0:
            nsi = -(sh / sh0 - 1.0)                          # -share-count growth: buyback>0, issuance<0
        # current-period quality ratios (no prior year needed): gross profitability + operating-cash-flow quality
        assets = float(rc[4]) if rc[4] is not None else None
        ncfo = float(rc[5]) if rc[5] is not None else None
        grossprof = (gp / assets) if (gp is not None and assets and assets > 0) else None
        ocfassets = (ncfo / assets) if (ncfo is not None and assets and assets > 0) else None
        out[t] = {"growth_c": (comps or None), "nsi": nsi, "grossprof": grossprof, "ocfassets": ocfassets}
    return out


def _augment(cells: dict[str, list[dict]]) -> None:
    """Attach raw growth_c (composite dict), nsi (scalar), str (scalar) to every cell row, in place. PIT."""
    eng = get_engine()
    with eng.connect() as conn:
        for a, rows in cells.items():
            ad = datetime.strptime(a, "%Y-%m-%d").date()
            g = _sf1_growth_asof(conn, a)
            px_now = _closeadj_asof(conn, a)
            px_prev = _closeadj_asof(conn, (ad - timedelta(days=STR_LOOKBACK)).isoformat())
            for r in rows:
                t = r["ticker"]
                gd = g.get(t) or {}
                r["growth_c"] = gd.get("growth_c")
                r["nsi"] = gd.get("nsi")
                r["grossprof"] = gd.get("grossprof")
                r["ocfassets"] = gd.get("ocfassets")
                p0, p1 = px_prev.get(t), px_now.get(t)
                # short-term reversal = -(most-recent ~1m return), strictly BEFORE the forward window
                r["str"] = (-(p1 / p0 - 1.0)) if (p0 and p1 and p0 > 0) else None
            log.info("augment %s: growth=%d", a, sum(1 for r in rows if r.get("growth_c") or r.get("nsi") is not None))


def _score_new(cells: dict[str, list[dict]]) -> None:
    """Within-(anchor,sector) z for the 3 new factors. growth = z-avg of its components (like value/quality)."""
    for a, rows in cells.items():
        bysec = defaultdict(list)
        for r in rows:
            bysec[r["sector"]].append(r)
        for s, grp in bysec.items():
            for fac in ("str", "nsi", "grossprof", "ocfassets"):
                z = _z({r["ticker"]: r[fac] for r in grp if _finite(r.get(fac))})
                for r in grp:
                    r[f"_z_{fac}"] = z.get(r["ticker"])
            comps = defaultdict(dict)
            for r in grp:
                for cn, cv in (r.get("growth_c") or {}).items():
                    comps[cn][r["ticker"]] = cv
            compz = {cn: _z(cv) for cn, cv in comps.items()}
            for r in grp:
                vs = [compz[cn].get(r["ticker"]) for cn in compz if _finite(compz[cn].get(r["ticker"]))]
                r["_z_growth"] = (sum(vs) / len(vs)) if vs else None


def build_and_cache(anchors=None, path=CACHE) -> dict:
    anchors = anchors or semiannual_anchors()
    log.info("building %d anchors ...", len(anchors))
    cells = _fl_build(anchors, with_vol=True)
    _augment(cells)
    _score_factors(cells)   # z the 7 existing library factors (within anchor,sector)
    _score_new(cells)       # z the 3 new factors
    # strip raw payload -> keep _z_* + realized + sector + logmc (for large-cap gate)
    for rows in cells.values():
        for r in rows:
            s = r.get("size")
            r["logmc"] = (-s) if _finite(s) else None
            for k in ("value_c", "quality_c", "momentum", "investment", "accruals", "lowvol", "size",
                      "growth_c", "nsi", "str", "grossprof", "ocfassets"):
                r.pop(k, None)
    with open(path, "wb") as f:
        pickle.dump({"anchors": anchors, "cells": cells}, f)
    log.info("cached %d anchors -> %s", len(cells), path)
    return {"ok": True, "n_anchors": len(cells), "path": path,
            "avg_names": round(sum(len(v) for v in cells.values()) / max(1, len(cells)))}


def _load(path=CACHE):
    with open(path, "rb") as f:
        return pickle.load(f)["cells"]


# --------------------------------------------------------------------------- #
# (2) SEAT test: residualized incremental IC, anchor-block bootstrap          #
# --------------------------------------------------------------------------- #
def _resid_multi(y, Xcols):
    import numpy as np
    n = len(y)
    if n < 6 or not Xcols:
        return list(y)
    X = np.column_stack([np.ones(n)] + [np.array(c, dtype=float) for c in Xcols])
    try:
        beta, *_ = np.linalg.lstsq(X, np.array(y, dtype=float), rcond=None)
        return list(np.array(y, dtype=float) - X @ beta)
    except Exception:
        return list(y)


def _spearman_np(y, x):
    """Spearman rank corr of two numpy arrays (rank via argsort().argsort())."""
    import numpy as np
    n = len(y)
    if n < 8:
        return None
    ry = np.argsort(np.argsort(y)).astype(float)
    rx = np.argsort(np.argsort(x)).astype(float)
    ry -= ry.mean(); rx -= rx.mean()
    d = math.sqrt(float((ry * ry).sum()) * float((rx * rx).sum()))
    return float((ry * rx).sum() / d) if d > 0 else None


def _incremental_ic(cells, fac, ctrl_facs, h=H_MAIN, n_boot=600):
    """Incremental SN-IC (residualized), anchor-block bootstrap. Per (anchor,sector) residualize the factor's
    _z on the seats' _z; per-anchor pool the sector residuals -> one Spearman(residual, realized) = that anchor's
    incremental IC; the metric = MEAN per-anchor IC (matches the sn_ic convention). Bootstrap resamples anchors
    and averages their PRECOMPUTED per-anchor ICs (fast + tests generalisation across time)."""
    import numpy as np
    anchors = sorted(cells.keys())
    per_ic: list[float] = []
    for a in anchors:
        res_all, real_all = [], []
        bysec = defaultdict(list)
        for r in cells[a]:
            bysec[r["sector"]].append(r)
        for s, grp in bysec.items():
            rr = [(r.get(f"_z_{fac}"), [r.get(f"_z_{c}") for c in ctrl_facs], r["realized"].get(h)) for r in grp]
            rr = [x for x in rr if _finite(x[0]) and all(_finite(v) for v in x[1]) and x[2] is not None]
            if len(rr) < 8:
                continue
            y = [x[0] for x in rr]
            Xc = [[x[1][j] for x in rr] for j in range(len(ctrl_facs))]
            resid = _resid_multi(y, Xc)
            res_all += resid; real_all += [x[2] for x in rr]
        if len(res_all) >= 8:
            ic = _spearman_np(np.array(res_all), np.array(real_all))
            if ic is not None:
                per_ic.append(ic)
    na = len(per_ic)
    if na < 4:
        return {"point": None, "n_anchors": na}
    arr = np.array(per_ic)
    point = float(arr.mean())
    seed = 987654
    dist = []
    for _b in range(n_boot):
        idx = []
        for _ in range(na):
            seed = (1103515245 * seed + 12345) & 0x7FFFFFFF
            idx.append(seed % na)
        dist.append(float(arr[idx].mean()))
    s = sorted(dist)
    return {"point": round(point, 4),
            "p5": round(s[int(0.05 * len(s))], 4),
            "p50": round(s[len(s) // 2], 4),
            "p95": round(s[min(len(s) - 1, int(0.95 * len(s)))], 4),
            "frac_gt_0": round(sum(1 for x in dist if x > 0) / len(dist), 3),
            "n_anchors": na}


# --------------------------------------------------------------------------- #
# (1) real-premium harness (reuses factor_confirm) + blend candidates          #
# --------------------------------------------------------------------------- #
def _add_candidate_blends(cells):
    """Attach candidate SEAT blends onto each row: QV (control), QVM, and QVM+each surviving new factor at 0.15."""
    def blend(r, wts):
        num = wsum = 0.0
        for f, w in wts.items():
            z = r.get(f"_z_{f}")
            if _finite(z):
                num += w * z; wsum += w
        return (num / wsum) if wsum > 0 else None
    BL = {
        "qv":  {"quality": 0.50, "value": 0.50},                                      # control (the current leg)
        # candidate SEAT additions ON TOP OF QV (the real test — does the seat lift the QV leg net?)
        "qv_nsi10":    {"quality": 0.45, "value": 0.45, "nsi": 0.10},
        "qv_nsi15":    {"quality": 0.425, "value": 0.425, "nsi": 0.15},
        # round-2 candidate seats (2026-07-28): gross profitability + operating-cash-flow quality
        "qv_gp15":     {"quality": 0.425, "value": 0.425, "grossprof": 0.15},
        "qv_ocf15":    {"quality": 0.425, "value": 0.425, "ocfassets": 0.15},
        "qv_nsi_gp":   {"quality": 0.40, "value": 0.40, "nsi": 0.10, "grossprof": 0.10},
        "qv_lowvol10": {"quality": 0.45, "value": 0.45, "lowvol": 0.10},
        "qv_lowvol15": {"quality": 0.425, "value": 0.425, "lowvol": 0.15},
        "qv_nsi_lv":   {"quality": 0.40, "value": 0.40, "nsi": 0.10, "lowvol": 0.10},
        # QVM family (static momentum seat — for contrast; known to dilute QV)
        "qvm": {"quality": 0.45, "value": 0.35, "momentum": 0.20},
        "qvm_nsi":    {"quality": 0.42, "value": 0.33, "momentum": 0.18, "nsi": 0.07},
    }
    for rows in cells.values():
        for r in rows:
            for name, wts in BL.items():
                r[f"_z_{name}"] = blend(r, wts)
    return list(BL.keys())


def _real_premium(cells, sig) -> dict:
    detail = _ls_detail(cells, sig)
    gross = [detail[a]["ls"] for a in sorted(detail)]
    _, _, g_sh = _sharpe(gross, 2.0)
    net_sh = {c: _sharpe(_net_series(detail, c), 2.0)[2] for c in COSTS}
    mdd, calmar, sortino = _dd_calmar_sortino(_net_series(detail, 0.0010))
    tl, ts = _turnover(detail)
    means, mono = _decile_means(cells, sig)
    lc = _ls_detail(cells, sig, lc_frac=0.40)
    _, _, lc_sh = _sharpe([lc[a]["ls"] for a in sorted(lc)], 2.0)
    return {"sharpe_gross": g_sh, "sharpe_net": net_sh, "turnover_ls": [tl, ts],
            "maxdd": mdd, "calmar": calmar, "sortino": sortino,
            "decile_means": means, "decile_monotonicity": mono, "largecap_sharpe": lc_sh,
            "n_anchors": len(gross)}


def run(path=CACHE, n_boot=600) -> dict[str, Any]:
    cells = _load(path)
    # large-cap gate needs logmc (already stored); factor_confirm._ls_detail reads r['logmc'] + r['_z_<sig>'].
    blend_names = _add_candidate_blends(cells)
    out: dict[str, Any] = {"n_anchors": len(cells),
                           "avg_names": round(sum(len(v) for v in cells.values()) / max(1, len(cells))),
                           "real_premium": {}, "overall_ic": {}, "by_regime": {}, "seat": {}, "blends": {}}

    # (1) real premium — per factor
    for fac in ALL_FACTORS:
        out["real_premium"][fac] = _real_premium(cells, fac)
        d = {}
        for h in HORIZONS:
            R = _ic_rows(cells, fac, h)
            d[h] = {"ic": round(fs.sn_ic(R) or 0, 4), "n": len(R)}
        if n_boot:
            R = _ic_rows(cells, fac, 365)
            if len(R) > 30:
                ci = fs.bootstrap_ci(R, "sn_ic", n_boot=min(n_boot, 200), block="anchor")
                d["ci365"] = [round(x, 4) if x is not None else None for x in (ci.get("ci95") or [None, None])]
        out["overall_ic"][fac] = d

    for _lo, _hi, lab in REGIMES:
        out["by_regime"][lab] = {}
        for fac in ALL_FACTORS:
            R = _ic_rows(cells, fac, 365, regime=lab)
            out["by_regime"][lab][fac] = round(fs.sn_ic(R) or 0, 4)

    # (2) seat test — incremental IC over QV and QVM (residualized, anchor-block bootstrap)
    for fac in ALL_FACTORS:
        if fac in EXISTING_SEATS_QVM:
            continue
        out["seat"][fac] = {
            "over_qv": _incremental_ic(cells, fac, EXISTING_SEATS_QV, n_boot=n_boot),
            "over_qvm": _incremental_ic(cells, fac, EXISTING_SEATS_QVM, n_boot=n_boot),
        }

    # (3) blend comparison — net Sharpe of QV vs QVM vs candidate seat additions (in-sample + two halves OOS)
    for name in blend_names:
        detail = _ls_detail(cells, name)
        net = _net_series(detail, 0.0010)
        _, _, sh = _sharpe(net, 2.0)
        half = len(net) // 2
        _, _, sh1 = _sharpe(net[:half], 2.0)
        _, _, sh2 = _sharpe(net[half:], 2.0)
        mdd, calmar, _ = _dd_calmar_sortino(net)
        out["blends"][name] = {"sharpe_net": sh, "sharpe_h1": sh1, "sharpe_h2": sh2,
                               "maxdd": mdd, "calmar": calmar, "n": len(net)}
    return out


def _summary(o) -> str:
    L = [f"anchors={o.get('n_anchors')} avg_names={o.get('avg_names')}  (winsor L/S @{H_MAIN}d, net@10bps)"]
    L.append("\n(1) REAL PREMIUM per factor:")
    L.append("  FACTOR       IC365   Sh_net(0/10/20bp)      turn(L/S)   maxDD  Calmar  LC-Sh  decMono")
    for f in ALL_FACTORS:
        rp = o["real_premium"].get(f, {}); ic = o["overall_ic"].get(f, {})
        ns = rp.get("sharpe_net", {})
        L.append(f"  {f:11s} {ic.get(365, {}).get('ic', 0):+.4f}  "
                 f"{str(ns.get(0.0)):>5s}/{str(ns.get(0.0010)):>5s}/{str(ns.get(0.0020)):>5s}   "
                 f"{str(rp.get('turnover_ls')):>10s}  {str(rp.get('maxdd')):>6s} {str(rp.get('calmar')):>5s}  "
                 f"{str(rp.get('largecap_sharpe')):>5s}  {str(rp.get('decile_monotonicity')):>5s}")
    L.append("\n  BY REGIME @365d SN-IC:")
    header = "  " + " ".join(f"{f[:5]:>7s}" for f in ALL_FACTORS)
    L.append(header)
    for lab, d in o["by_regime"].items():
        L.append(f"  [{lab:11s}] " + " ".join(f"{d[f]:+7.3f}" for f in ALL_FACTORS))
    L.append("\n(2) SEAT TEST — residualized incremental IC (anchor-block bootstrap, +=adds beyond seats):")
    L.append("  FACTOR        incrIC_over_QV [p5,p95] frac>0    incrIC_over_QVM [p5,p95] frac>0")
    for f, d in o["seat"].items():
        q = d["over_qv"]; m = d["over_qvm"]
        L.append(f"  {f:11s}  {str(q['point']):>7s} [{q['p5']},{q['p95']}] {q['frac_gt_0']}    "
                 f"{str(m['point']):>7s} [{m['p5']},{m['p95']}] {m['frac_gt_0']}")
    L.append("\n(3) BLEND net Sharpe @180 (H1=2000-2012 H2=2012-2024):")
    for name, d in o["blends"].items():
        L.append(f"  {name:13s} netSh={d['sharpe_net']}  H1={d['sharpe_h1']} H2={d['sharpe_h2']}  "
                 f"maxDD={d['maxdd']} calmar={d['calmar']}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "build":
        print(json.dumps(build_and_cache(), indent=2, default=str))
    else:
        res = run()
        with open("/tmp/efe.json", "w") as f:
            json.dump(res, f, indent=2, default=str)
        with open("/tmp/efe.sum", "w") as f:
            f.write(_summary(res))
        print(json.dumps(res, indent=2, default=str))
        print("\n[EQUITY-FACTOR-EXPANSION]\n" + _summary(res))
