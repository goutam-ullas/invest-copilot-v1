# app/evals/structural_signals.py
"""F2 (time-horizon) + F3 (forced-seller) DETERMINISTIC backbones — survivorship-free, zero-LLM.

Per docs/forecasting/analyst-desk-alpha-synthesis-v1.md Part 2. Before spending any LLM on the judgment
refinements, prove the DETERMINISTIC STRUCTURE at POWER (the program's rule — same as the H3 gate). Both
academically-strongest edges have a clean deterministic core testable on the Sharadar 1998+ panel across
~20-40 annual anchors (far more power than the 3-anchor LLM tests):

  F2 = LONG-TERM REVERSAL (De Bondt-Thaler; the time-horizon-arbitrage backbone). Prior 3yr LOSERS beat prior
       3yr winners over the next 1-2yr — the market over-extrapolates near-term pain; the durable edge is the
       reversal the short-horizon crowd creates. Signal = -(trailing 36mo return, skip last 1mo). Horizon
       365d + 730d.
  F3 = TAX-LOSS / JANUARY REVERSAL (the durable equity forced-seller effect — index-inclusion VANISHED post-2010
       per Greenwood-Sammon, and spin-off event data isn't in the panel). December tax-loss selling depresses
       prior-year losers; they bounce in Jan. Signal = -(trailing 11mo return) at a DECEMBER anchor. Horizon 60d.

TEST (both): is the signal orthogonal-to-(QV+momentum) SN-IC non-zero at power? A raw reversal IC is not enough
— value already captures beaten-down cheap names, so the bar is the MARGINAL edge over the QV+momentum spine.
Winsorize the L/S (survivorship-free fat tails flip signs — the deep_backbone lesson). Anchor-block CI on the
orthogonal IC is the decisive number; gate on it, never a raw point estimate.

    python -m app.evals.structural_signals f2
    python -m app.evals.structural_signals f3
"""
from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

import numpy as np
from sqlalchemy import text

from ..db import get_engine
from . import forecast_significance as fs
from .deep_backbone import _finite, _regime, _z, _sectors, _closeadj_asof
from .factor_library import _sf1_raw_asof, _value_composite, _quality_composite

log = logging.getLogger(__name__)

MOM_LB = 365   # 12-1 momentum lookback
MOM_SK = 30    # skip last month


def _px(conn, d: str, window: int = 7) -> dict[str, float]:
    return _closeadj_asof(conn, d, window=window)


def _build(anchors: list[str], signal: str, horizons: tuple[int, ...],
           cap_min: float | None = None, cap_max: float | None = None) -> dict[str, list[dict]]:
    """Per (anchor): sector, QV components, momentum, the structural signal, forward returns. PIT throughout.
    cap_min/cap_max restrict to a PIT market-cap band (e.g. tax-loss effect is a small-cap phenomenon)."""
    eng = get_engine()
    cells: dict[str, list[dict]] = {}
    with eng.connect() as conn:
        sec = _sectors(conn)
        for a in anchors:
            ad = datetime.strptime(a, "%Y-%m-%d").date()
            p_now = _px(conn, a)
            fwd = {h: _px(conn, (ad + timedelta(days=h)).isoformat(), window=15) for h in horizons}
            sf1 = _sf1_raw_asof(conn, a)
            # momentum 12-1
            p_mb = _px(conn, (ad - timedelta(days=MOM_LB)).isoformat())
            p_sk = _px(conn, (ad - timedelta(days=MOM_SK)).isoformat())
            # structural formation windows
            if signal == "f2":       # long-term reversal: trailing 36mo, skip last 1mo
                p_f0 = _px(conn, (ad - timedelta(days=1095)).isoformat())
                p_f1 = _px(conn, (ad - timedelta(days=MOM_SK)).isoformat())
            else:                    # f3 tax-loss: trailing 11mo (Jan..Nov of the tax year)
                p_f0 = _px(conn, (ad - timedelta(days=330)).isoformat())
                p_f1 = p_now
            rows = []
            for t, c0 in p_now.items():
                s = sec.get(t)
                if not s or not c0 or c0 <= 0:
                    continue
                f = sf1.get(t) or {}
                mc = f.get("marketcap")
                if cap_min is not None and not (mc and mc >= cap_min):
                    continue
                if cap_max is not None and not (mc and mc <= cap_max):
                    continue
                b, k = p_mb.get(t), p_sk.get(t)
                mom = (k / b - 1.0) if (b and k and b > 0) else None
                f0, f1 = p_f0.get(t), p_f1.get(t)
                sig = (-(f1 / f0 - 1.0)) if (f0 and f1 and f0 > 0) else None  # -(formation return) = reversal
                realized = {h: ((fwd[h].get(t) / c0 - 1.0) if fwd[h].get(t) else None) for h in horizons}
                rows.append({"ticker": t, "anchor": a, "sector": s, "realized": realized,
                             "value_c": _value_composite(f), "quality_c": _quality_composite(f),
                             "momentum": mom, "signal": sig})
            cells[a] = rows
            log.info("anchor %s: %d names", a, len(rows))
    return cells


def _score(cells: dict[str, list[dict]]) -> None:
    """Within-(anchor,sector) z for momentum, signal, and the value/quality composites → qv_z."""
    for a, rows in cells.items():
        bysec = defaultdict(list)
        for r in rows:
            bysec[r["sector"]].append(r)
        for s, grp in bysec.items():
            for fac in ("momentum", "signal"):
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
            v, q = r.get("_z_value"), r.get("_z_quality")
            r["_z_qv"] = (0.5 * v + 0.5 * q) if (_finite(v) and _finite(q)) else (v if _finite(v) else q)


def _orthogonalize(cells: dict[str, list[dict]]) -> None:
    """Per anchor, residualize signal_z on [qv_z, momentum_z] (OLS) → _z_signal_orth (marginal-over-spine)."""
    for a, rows in cells.items():
        X, Y, idx = [], [], []
        for i, r in enumerate(rows):
            sg, qv, mo = r.get("_z_signal"), r.get("_z_qv"), r.get("_z_momentum")
            if _finite(sg) and _finite(qv) and _finite(mo):
                X.append([qv, mo, 1.0]); Y.append(sg); idx.append(i)
        for r in rows:
            r["_z_signal_orth"] = None
        if len(idx) < 10:
            for i in idx:
                rows[i]["_z_signal_orth"] = rows[i].get("_z_signal")
            continue
        Xa, Ya = np.array(X), np.array(Y)
        try:
            beta, *_ = np.linalg.lstsq(Xa, Ya, rcond=None)
            resid = Ya - Xa @ beta
        except Exception:
            resid = Ya
        for j, i in enumerate(idx):
            rows[i]["_z_signal_orth"] = float(resid[j])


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


def _winsor_ls_sharpe(cells, fac, h, ann_days=365):
    """Winsorized top-minus-bottom tercile L/S per anchor (survivorship-free fat tails lie — winsorize fwd
    returns within anchor at p2/p98). Returns annualized gross Sharpe of the per-anchor L/S series."""
    per = []
    for a, rows in cells.items():
        pairs = [(r.get(f"_z_{fac}"), r["realized"].get(h)) for r in rows
                 if _finite(r.get(f"_z_{fac}")) and r["realized"].get(h) is not None]
        if len(pairs) < 30:
            continue
        rets = sorted(p[1] for p in pairs)
        lo = rets[max(0, int(0.02 * len(rets)))]
        hi = rets[min(len(rets) - 1, int(0.98 * len(rets)))]
        pw = [(z, min(max(rr, lo), hi)) for z, rr in pairs]
        pw.sort(key=lambda x: x[0])
        k = len(pw) // 3
        if k < 5:
            continue
        bot = sum(rr for _, rr in pw[:k]) / k
        top = sum(rr for _, rr in pw[-k:]) / k
        per.append(top - bot)
    if len(per) < 4:
        return None, len(per)
    mu = sum(per) / len(per)
    sd = (sum((x - mu) ** 2 for x in per) / (len(per) - 1)) ** 0.5 or 1e-9
    periods_per_yr = ann_days / h
    return round((mu / sd) * math.sqrt(periods_per_yr), 3), len(per)


def dec_anchors(start=1999, end=2024) -> list[str]:
    """First trading-ish day of December each year (tax-loss selling window opens)."""
    return [f"{y}-12-01" for y in range(start, end + 1)]


def semiannual_anchors(start=2003, end=2024) -> list[str]:
    out = []
    for y in range(start, end + 1):
        out += [f"{y}-01-03", f"{y}-07-02"]
    return out


def run(signal: str = "f2", *, n_boot: int = 200, progress: str = "/tmp/ss.sum",
        cap_min: float | None = None, cap_max: float | None = None) -> dict[str, Any]:
    if signal == "f2":
        anchors = semiannual_anchors(); horizons = (365, 730); prime_h = 365
    else:
        anchors = dec_anchors(); horizons = (60, 120); prime_h = 60
    cells = _build(anchors, signal, horizons, cap_min=cap_min, cap_max=cap_max)
    _score(cells)
    _orthogonalize(cells)
    out: dict[str, Any] = {"signal": signal, "n_anchors": len(cells),
                           "avg_names": round(sum(len(v) for v in cells.values()) / max(1, len(cells))),
                           "horizons": list(horizons)}
    # POINT estimates first
    per_h = {}
    for h in horizons:
        raw = _ic_rows(cells, "signal", h)
        orth = _ic_rows(cells, "signal_orth", h)
        qv = _ic_rows(cells, "qv", h)
        mom = _ic_rows(cells, "momentum", h)
        sh_raw, nsh = _winsor_ls_sharpe(cells, "signal", h)
        sh_orth, _ = _winsor_ls_sharpe(cells, "signal_orth", h)
        per_h[h] = {
            "ic_signal_raw": round(fs.sn_ic(raw) or 0, 4), "n": len(raw),
            "ic_signal_orth_vs_qvmom": round(fs.sn_ic(orth) or 0, 4),
            "ic_qv": round(fs.sn_ic(qv) or 0, 4), "ic_mom": round(fs.sn_ic(mom) or 0, 4),
            "ls_sharpe_raw": sh_raw, "ls_sharpe_orth": sh_orth, "n_anchors_ls": nsh,
            "ci_orth": [None, None],
        }
    out["by_horizon"] = per_h
    open(progress, "w").write(_summary(out))
    # anchor-block CI on the ORTHOGONAL IC at the primary horizon (the decisive number)
    if n_boot:
        R = _ic_rows(cells, "signal_orth", prime_h)
        if len(R) > 30:
            ci = fs.bootstrap_ci(R, "sn_ic", n_boot=n_boot, block="anchor")
            per_h[prime_h]["ci_orth"] = [round(x, 4) if x is not None else None
                                         for x in (ci.get("ci95") or [None, None])]
        open(progress, "w").write(_summary(out))
    return out


def _summary(o: dict) -> str:
    L = [f"STRUCTURAL {o.get('signal','?').upper()}: anchors={o.get('n_anchors')} avg_names={o.get('avg_names')}"]
    for h, d in (o.get("by_horizon") or {}).items():
        L.append(f"  h={h}d  raw_IC={d['ic_signal_raw']:+.4f}  ORTH_vs_QVmom={d['ic_signal_orth_vs_qvmom']:+.4f}"
                 f"  ci_orth={d['ci_orth']}  | QV_IC={d['ic_qv']:+.4f} MOM_IC={d['ic_mom']:+.4f}"
                 f"  | LS_Sharpe raw={d['ls_sharpe_raw']} orth={d['ls_sharpe_orth']} (n_anch={d['n_anchors_ls']})")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    sig = sys.argv[1] if len(sys.argv) > 1 else "f2"
    res = run(sig)
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
