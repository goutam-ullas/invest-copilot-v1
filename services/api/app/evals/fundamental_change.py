# app/evals/fundamental_change.py
"""F5 DETERMINISTIC backbone — expectations-CHANGE from fundamentals (survivorship-free, zero-LLM).

Cycle 3, Track T3. The whole deterministic program's core lesson is "LEVELS don't predict; CHANGE /
SURPRISE / DISPERSION do." F5 (the LLM guidance-change extractor) is data-bottlenecked (transcripts thin
2024+, analyst-revision history absent). BUT the DETERMINISTIC backbone of expectations-change — the SECOND
derivative of fundamentals (revenue-growth ACCELERATION + margin CHANGE) — is fully available survivorship-free
on the Sharadar SF1 panel (17,692 tickers, 1993+). Per program discipline (F2/F3), prove the deterministic
structure at power BEFORE any LLM spend on the guidance-change extractor.

SIGNAL (within-sector, orthogonal to QV + 12-1 momentum):
  rev_accel   = YoY_growth(anchor) - YoY_growth(anchor-1yr)      (2nd derivative — acceleration)
  margin_chg  = gp/rev(anchor) - gp/rev(anchor-1yr)              (operating-leverage change)
  signal      = 0.5*z(rev_accel) + 0.5*z(margin_chg)

TEST: does fundamental-CHANGE add orthogonal-to-(QV+momentum) SN-IC at power, survivorship-free, across the
deep 7-regime grid? Judge on sn_ic + winsorized L/S Sharpe + anchor-block CI vs MDE, per regime, never pooled.
CRITICAL: on the Sharadar SFA panel — NOT EXPANDED_UNIVERSE / market_price_daily (the C2 survivor trap).

    python -m app.evals.fundamental_change
"""
from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import text

from ..db import get_engine
from . import forecast_significance as fs
from .deep_backbone import _finite, _regime, _z, _sectors, _closeadj_asof
from .factor_library import _value_composite, _quality_composite

log = logging.getLogger(__name__)

MOM_LB = 365
MOM_SK = 30


def _sf1_asof(conn, anchor: str) -> dict[str, dict]:
    """Latest ART (as-reported trailing) row with datekey <= anchor -> {ticker: {revenue, gp, + QV fields}}."""
    rows = conn.execute(text("""
        SELECT DISTINCT ON (ticker) ticker, revenue, gp, assets, roe, roic, ebitda, ev, fcf, marketcap, ps, pe
          FROM sharadar_sf1 WHERE dimension='ART' AND datekey <= :a AND revenue IS NOT NULL
          ORDER BY ticker, datekey DESC"""), {"a": anchor}).fetchall()
    out = {}
    for r in rows:
        m = r._mapping
        out[str(m["ticker"])] = {k: (float(m[k]) if m[k] is not None else None)
                                 for k in ("revenue", "gp", "assets", "roe", "roic", "ebitda", "ev",
                                           "fcf", "marketcap", "ps", "pe")}
    return out


def _px(conn, d: str, window: int = 7):
    return _closeadj_asof(conn, d, window=window)


def _build(anchors, horizons=(180, 365)) -> dict:
    eng = get_engine()
    cells = {}
    with eng.connect() as conn:
        sec = _sectors(conn)
        for a in anchors:
            ad = datetime.strptime(a, "%Y-%m-%d").date()
            now = _sf1_asof(conn, a)
            y1 = _sf1_asof(conn, (ad - timedelta(days=365)).isoformat())
            y2 = _sf1_asof(conn, (ad - timedelta(days=730)).isoformat())
            p_now = _px(conn, a)
            p_mb = _px(conn, (ad - timedelta(days=MOM_LB)).isoformat())
            p_sk = _px(conn, (ad - timedelta(days=MOM_SK)).isoformat())
            fwd = {h: _px(conn, (ad + timedelta(days=h)).isoformat(), window=15) for h in horizons}
            rows = []
            for t, c0 in p_now.items():
                s = sec.get(t)
                f0 = now.get(t)
                if not s or not c0 or c0 <= 0 or not f0:
                    continue
                f1, f2 = y1.get(t), y2.get(t)
                rev0 = f0.get("revenue")
                rev1 = f1.get("revenue") if f1 else None
                rev2 = f2.get("revenue") if f2 else None
                # revenue-growth acceleration (2nd derivative)
                accel = None
                if rev0 and rev1 and rev2 and rev1 > 0 and rev2 > 0:
                    accel = (rev0 / rev1 - 1.0) - (rev1 / rev2 - 1.0)
                # gross-margin change YoY
                mchg = None
                if rev0 and rev1 and rev0 > 0 and rev1 > 0 and f0.get("gp") is not None and f1 and f1.get("gp") is not None:
                    mchg = (f0["gp"] / rev0) - (f1["gp"] / rev1)
                b, k = p_mb.get(t), p_sk.get(t)
                mom = (k / b - 1.0) if (b and k and b > 0) else None
                realized = {h: ((fwd[h].get(t) / c0 - 1.0) if fwd[h].get(t) else None) for h in horizons}
                rows.append({"ticker": t, "anchor": a, "sector": s, "realized": realized,
                             "value_c": _value_composite(f0), "quality_c": _quality_composite(f0),
                             "momentum": mom, "rev_accel": accel, "margin_chg": mchg})
            cells[a] = rows
            log.info("anchor %s: %d names (with change signal: %d)",
                     a, len(rows), sum(1 for r in rows if r["rev_accel"] is not None))
    return cells


def _score(cells) -> None:
    for a, rows in cells.items():
        bysec = defaultdict(list)
        for r in rows:
            bysec[r["sector"]].append(r)
        for s, grp in bysec.items():
            for fac in ("momentum", "rev_accel", "margin_chg"):
                z = _z({r["ticker"]: r[fac] for r in grp if _finite(r.get(fac))})
                for r in grp:
                    r[f"_z_{fac}"] = z.get(r["ticker"])
            for fac, key in (("value", "value_c"), ("quality", "quality_c")):
                comps = defaultdict(dict)
                for r in grp:
                    for cn, cv in (r.get(key) or {}).items():
                        comps[cn][r["ticker"]] = cv
                compz = {cn: _z(cv) for cn, cv in comps.items()}
                for r in grp:
                    vs = [compz[cn].get(r["ticker"]) for cn in compz if _finite(compz[cn].get(r["ticker"]))]
                    r[f"_z_{fac}"] = (sum(vs) / len(vs)) if vs else None
        for r in rows:
            ra, mc = r.get("_z_rev_accel"), r.get("_z_margin_chg")
            parts = [x for x in (ra, mc) if _finite(x)]
            r["_z_change"] = (sum(parts) / len(parts)) if parts else None
            v, q = r.get("_z_value"), r.get("_z_quality")
            r["_z_qv"] = (0.5 * v + 0.5 * q) if (_finite(v) and _finite(q)) else (v if _finite(v) else q)


def _orthogonalize(cells) -> None:
    import numpy as np
    for a, rows in cells.items():
        X, Y, idx = [], [], []
        for i, r in enumerate(rows):
            ch, qv, mo = r.get("_z_change"), r.get("_z_qv"), r.get("_z_momentum")
            if _finite(ch) and _finite(qv) and _finite(mo):
                X.append([qv, mo, 1.0]); Y.append(ch); idx.append(i)
        for r in rows:
            r["_z_change_orth"] = None
        if len(idx) < 10:
            for i in idx:
                rows[i]["_z_change_orth"] = rows[i].get("_z_change")
            continue
        try:
            beta, *_ = np.linalg.lstsq(np.array(X), np.array(Y), rcond=None)
            resid = np.array(Y) - np.array(X) @ beta
        except Exception:
            resid = np.array(Y)
        for j, i in enumerate(idx):
            rows[i]["_z_change_orth"] = float(resid[j])


def _ic_rows(cells, fac, h, regime=None):
    out = []
    for a, rows in cells.items():
        if regime and _regime(a) != regime:
            continue
        for r in rows:
            v, rr = r.get(f"_z_{fac}"), r["realized"].get(h)
            if not _finite(v) or rr is None:
                continue
            out.append({"symbol": r["ticker"], "anchor": r["anchor"], "horizon": h,
                        "sector": r["sector"], "implied_return": v, "realized_return": rr})
    return out


def _winsor_ls_sharpe(cells, fac, h):
    per = []
    for a, rows in cells.items():
        pairs = [(r.get(f"_z_{fac}"), r["realized"].get(h)) for r in rows
                 if _finite(r.get(f"_z_{fac}")) and r["realized"].get(h) is not None]
        if len(pairs) < 30:
            continue
        rets = sorted(p[1] for p in pairs)
        lo = rets[max(0, int(0.02 * len(rets)))]; hi = rets[min(len(rets) - 1, int(0.98 * len(rets)))]
        pw = sorted(((z, min(max(rr, lo), hi)) for z, rr in pairs), key=lambda x: x[0])
        k = len(pw) // 3
        if k < 5:
            continue
        per.append(sum(rr for _, rr in pw[-k:]) / k - sum(rr for _, rr in pw[:k]) / k)
    if len(per) < 4:
        return None
    mu = sum(per) / len(per); sd = (sum((x - mu) ** 2 for x in per) / (len(per) - 1)) ** 0.5 or 1e-9
    return round((mu / sd) * math.sqrt(365 / h), 3)


def semiannual_anchors(start=2003, end=2024):
    return [f"{y}-{m}" for y in range(start, end + 1) for m in ("01-03", "07-02")]


def run(*, n_boot=200, progress="/tmp/fc.sum"):
    anchors = semiannual_anchors()
    cells = _build(anchors)
    _score(cells); _orthogonalize(cells)
    out = {"n_anchors": len(cells),
           "avg_names": round(sum(len(v) for v in cells.values()) / max(1, len(cells))), "by_horizon": {}}
    for h in (180, 365):
        raw = _ic_rows(cells, "change", h)
        orth = _ic_rows(cells, "change_orth", h)
        qv = _ic_rows(cells, "qv", h); mom = _ic_rows(cells, "momentum", h)
        d = {"ic_change_raw": round(fs.sn_ic(raw) or 0, 4), "n": len(raw),
             "ic_change_orth_vs_qvmom": round(fs.sn_ic(orth) or 0, 4),
             "ic_qv": round(fs.sn_ic(qv) or 0, 4), "ic_mom": round(fs.sn_ic(mom) or 0, 4),
             "ls_sharpe_raw": _winsor_ls_sharpe(cells, "change", h),
             "ls_sharpe_orth": _winsor_ls_sharpe(cells, "change_orth", h), "ci_orth": [None, None]}
        out["by_horizon"][h] = d
    open(progress, "w").write(_summary(out))
    # anchor-block CI on the orthogonal IC @365d + per-regime
    R = _ic_rows(cells, "change_orth", 365)
    if len(R) > 30:
        ci = fs.bootstrap_ci(R, "sn_ic", n_boot=n_boot, block="anchor")
        out["by_horizon"][365]["ci_orth"] = [round(x, 4) if x is not None else None
                                             for x in (ci.get("ci95") or [None, None])]
    out["by_regime_365_orth"] = {}
    from .deep_backbone import REGIMES
    for _lo, _hi, lab in REGIMES:
        Rr = _ic_rows(cells, "change_orth", 365, regime=lab)
        out["by_regime_365_orth"][lab] = {"ic": round(fs.sn_ic(Rr) or 0, 4), "n": len(Rr)}
    open(progress, "w").write(_summary(out))
    return out


def _summary(o):
    L = [f"FUNDAMENTAL-CHANGE (F5 deterministic): anchors={o.get('n_anchors')} avg_names={o.get('avg_names')}"]
    for h, d in (o.get("by_horizon") or {}).items():
        L.append(f"  h={h}d raw_IC={d['ic_change_raw']:+.4f} ORTH_vs_QVmom={d['ic_change_orth_vs_qvmom']:+.4f}"
                 f" ci_orth={d['ci_orth']} | QV_IC={d['ic_qv']:+.4f} MOM_IC={d['ic_mom']:+.4f}"
                 f" | LS_Sharpe raw={d['ls_sharpe_raw']} orth={d['ls_sharpe_orth']}")
    if o.get("by_regime_365_orth"):
        L.append("  orth IC@365 by regime: " + " ".join(f"{k[:4]}={v['ic']:+.3f}" for k, v in o["by_regime_365_orth"].items()))
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
