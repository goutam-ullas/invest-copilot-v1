# app/evals/qv_decomp.py
"""QV Sharpe reconciliation: is 1.25 (factor_confirm) vs 0.53 (regime_qv_engine) a bug, or universe x window?

factor_confirm measured QV net Sharpe 1.25 / maxDD -3.9% on the FULL survivorship-free universe (~5,700 names)
over 2000-2024. regime_qv_engine measured QV 0.53/0.62 / maxDD -13/-23% on the ever>=$2B universe (~2,000 names)
over 2005-2024. Same QV formula. This isolates the two levers with a 2x2 (universe x window start), holding the
QV computation, winsor, net-of-cost, and Sharpe method identical -> confirms the endpoints (~1.25 and ~0.53) and
shows each lever's contribution (no hidden bug).

    python -m app.evals.qv_decomp
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from . import realized as _rz
from .factor_library import build, _score_factors, semiannual_anchors
from .factor_confirm import _pctl, _sharpe, _dd_calmar_sortino, _net_series
from .deep_backbone import COMMON_CATEGORIES, _finite

log = logging.getLogger(__name__)


def _ever2b(conn) -> set[str]:
    rows = conn.execute(text("""
        SELECT DISTINCT t.ticker FROM sharadar_tickers t
         WHERE t.category = ANY(:c)
           AND EXISTS (SELECT 1 FROM sharadar_sf1 f
                        WHERE f.ticker=t.ticker AND f.dimension='ART' AND f.marketcap >= 2e9)"""),
        {"c": list(COMMON_CATEGORIES)}).fetchall()
    return {str(r[0]) for r in rows}


def _qv_ls(cells, h, winsor=0.02, q=1 / 3):
    """sector-neutral winsor tercile L/S of QV = 0.5 z(quality)+0.5 z(value), per anchor, with name tracking."""
    out = {}
    for a, rows in cells.items():
        bysec = defaultdict(list)
        for r in rows:
            zq, zv = r.get("_z_quality"), r.get("_z_value")
            rr = r["realized"].get(h)
            if _finite(zq) and _finite(zv) and rr is not None:
                bysec[r["sector"]].append((0.5 * zq + 0.5 * zv, rr, r["ticker"]))
        sec_ls = []; L = set(); S = set()
        for s, arr in bysec.items():
            if len(arr) < 12:
                continue
            # F2: realized returns are NOT clipped by default — see app/evals/realized.py.
            _b = _rz.clip_bounds([x[1] for x in arr], winsor)
            if _b:
                arr = [(v, _rz.clip(rr, _b), t) for v, rr, t in arr]
            arr.sort(key=lambda x: x[0]); k = max(1, int(len(arr) * q))
            longs, shorts = arr[-k:], arr[:k]
            sec_ls.append(sum(x[1] for x in longs) / k - sum(x[1] for x in shorts) / k)
            L.update(x[2] for x in longs); S.update(x[2] for x in shorts)
        if sec_ls:
            out[a] = {"ls": sum(sec_ls) / len(sec_ls), "long": L, "short": S}
    return out


def run(*, universe_cap_full=None) -> dict[str, Any]:
    anchors = semiannual_anchors()   # 2000-2024
    cells = build(anchors, with_vol=False)
    eng = get_engine()
    with eng.connect() as conn:
        ever2b = _ever2b(conn)
    out: dict[str, Any] = {}
    for uni in ("full", "ever2b"):
        view = {a: [r for r in rows if (uni == "full" or r["ticker"] in ever2b)] for a, rows in cells.items()}
        _score_factors(view)          # z within THIS universe (per anchor,sector)
        avg_names = round(sum(len(r) for r in view.values()) / max(1, len(view)))
        for h in (180, 365):
            detail = _qv_ls(view, h)
            for wstart in ("2000", "2005"):
                anchs = sorted(a for a in detail if a >= f"{wstart}-01-01")
                if len(anchs) < 6:
                    continue
                sub = {a: detail[a] for a in anchs}
                net = _net_series(sub, 0.0010)
                _, _, sh = _sharpe(net, 2.0)
                mdd, cal, _ = _dd_calmar_sortino(net)
                out[f"{uni}_{wstart}_{h}d"] = {"sharpe": sh, "maxdd": mdd, "calmar": cal,
                                               "n_anchors": len(net), "avg_names": avg_names}
        log.info("universe=%s avg_names=%d done", uni, avg_names)
    return out


def _summary(o):
    L = ["QV net Sharpe / maxDD  (same formula; only universe x window differ)"]
    L.append("  universe   window   horizon   avg_names  Sharpe   maxDD    Calmar   n")
    for uni in ("full", "ever2b"):
        for w in ("2000", "2005"):
            for h in (180, 365):
                k = f"{uni}_{w}_{h}d"; d = o.get(k)
                if d:
                    L.append(f"  {uni:8s}   {w}     {h}d       {d['avg_names']:>5d}     "
                             f"{str(d['sharpe']):>5s}   {str(d['maxdd']):>6s}   {str(d['calmar']):>5s}   {d['n_anchors']}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[QV-DECOMP]\n" + _summary(res))
