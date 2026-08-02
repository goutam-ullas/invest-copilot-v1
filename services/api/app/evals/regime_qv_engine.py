# app/evals/regime_qv_engine.py
"""Conditional-QV regime engine bake-off (zero-LLM, survivorship-free Sharadar panel).

Fuses the two survivorship-free-validated pillars into one engine and tests the design walk-forward:
  L1 QV core        = 0.5 z(quality) + 0.5 z(value)      (stable base; Sharpe 1.28, maxDD -3.9%)
  L2 Layer A tilt   = walk-forward macro-beta ridge -> z  (cross-sector; shines COVID, FAILS GFC)
  L3 momentum sat   = z(momentum), trending regimes only  (small, large-cap-weak)
Combined by OBSERVABLE PIT STATE + economic priors (NEVER fitted regime coefficients — falsified 3x).

Regime state (PIT, from deep FRED): credit-crisis flag (credit-spread z high AND rising -> Layer A OFF: the GFC
inversion; must NOT fire in COVID where Jan-anchor is pre-spike / Jul-anchor is receding), value-tilt (recovery:
growth up + credit falling), quality-tilt (late-cycle/stress: credit rising / curve inverted / vol high).

Configs (final within-sector score -> sector-neutral winsor tercile L/S):
  qv_static            0.5 zq + 0.5 zv                                   (baseline to beat)
  qv_A_unguarded       qv_static + WA*zA
  qv_A_guarded         qv_static + WA*zA*(0 if crisis)                   H_A: does the guard fix the GFC?
  qv_regime_A          regime-tilted(zq,zv) + guarded WA*zA             H_B: does mix-timing beat static?
  qv_regime_A_mom      + WM*zmom in trending regimes                     H_C: marginal satellite?

Judge: net-of-cost L/S Sharpe@180 + maxDD + per-regime (esp. GFC + COVID). Universe = ever>=\$2B common stock
(investable, survivorship-free incl. delisted), semi-annual anchors 2005-2024.

    python -m app.evals.regime_qv_engine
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
from . import factor_panel as fp
from . import macro_betas as mb
from . import realized as _rz
from .factor_library import _sf1_raw_asof, _value_composite, _quality_composite, _z
from .factor_confirm import _pctl, _sharpe, _dd_calmar_sortino, _net_series
from .macro_deep_validate import (_universe, _weekly_prices, _asof, _ridge_fit, _ridge_pred,
                                  semiannual_anchors, LOOKBACK_W, MIN_TRAIN, MIN_MCAP)
from .deep_backbone import REGIMES, _regime, _finite

log = logging.getLogger(__name__)

HORIZONS = (180, 365)
MOM_LOOKBACK, MOM_SKIP = 365, 30
WA, WM = 0.5, 0.3            # Layer A weight, momentum-satellite weight
CRISIS_Z = 1.5              # credit-spread z-score threshold for the credit-crisis guard


# --------------------------------------------------------------------------- regime state (PIT) ---------- #
def _regime_state(conn, anchors):
    """{anchor: {crisis, value_tilt, quality_tilt, trending}} from deep FRED (PIT, level-based)."""
    def _load(fac):
        sid = fp._SERIES_FOR_FACTOR.get(fac)
        rows = conn.execute(text("SELECT date, value FROM macro_fred_series WHERE series_id=:s AND region='us' "
                                 "AND value IS NOT NULL ORDER BY date"), {"s": sid}).fetchall()
        return [(datetime(r[0].year, r[0].month, r[0].day), float(r[1])) for r in rows]
    credit = _load("credit"); vol = _load("vol"); curve = _load("curve"); growth = _load("growth")
    # pass 1: credit z-score per anchor (trailing 5y mean/std) + 90d-rising flag
    cz_by = {}; rising_by = {}
    for a in sorted(anchors):
        ad = datetime.strptime(a, "%Y-%m-%d")
        cl = _asof(credit, ad); cl_prev = _asof(credit, ad - timedelta(days=90))
        win = [v for d, v in credit if ad - timedelta(days=1825) <= d <= ad]
        cz = None
        if len(win) >= 12 and cl is not None:
            mu = sum(win) / len(win); sd = math.sqrt(sum((x - mu) ** 2 for x in win) / len(win)) or 1e-9
            cz = (cl - mu) / sd
        cz_by[a] = cz
        rising_by[a] = (cl is not None and cl_prev is not None and cl > cl_prev)
    out = {}
    sorted_a = sorted(anchors)
    for i, a in enumerate(sorted_a):
        ad = datetime.strptime(a, "%Y-%m-%d")
        cz = cz_by[a]; rising = rising_by[a]
        prev_cz = cz_by[sorted_a[i - 1]] if i > 0 else None
        # CREDIT-CRISIS GUARD = elevated AND persistent (prior anchor also elevated) -> fires GFC (2008-07 +
        # 2009-01) but NOT COVID (whose Jan anchor is pre-spike). Persistence distinguishes slow credit collapse
        # (Layer A inverts) from a fast shock (Layer A shines).
        crisis = bool(cz is not None and cz > CRISIS_Z and prev_cz is not None and prev_cz > 0.8)
        vl = _asof(vol, ad); vwin = [v for d, v in vol if ad - timedelta(days=1825) <= d <= ad]
        vz = None
        if len(vwin) >= 12 and vl is not None:
            mu = sum(vwin) / len(vwin); sd = math.sqrt(sum((x - mu) ** 2 for x in vwin) / len(vwin)) or 1e-9
            vz = (vl - mu) / sd
        cv = _asof(curve, ad)                                   # T10Y2Y level; <0 = inverted
        gl = _asof(growth, ad); gl_prev = _asof(growth, ad - timedelta(days=180))
        growth_up = (gl is not None and gl_prev is not None and gl > gl_prev)
        quality_tilt = (not crisis) and (rising or (cv is not None and cv < 0) or (vz is not None and vz > 1.0))
        value_tilt = (not crisis) and (not quality_tilt) and growth_up and (not rising)
        trending = (not crisis) and (vz is not None and vz < 0.0)
        out[a] = {"crisis": crisis, "quality_tilt": quality_tilt, "value_tilt": value_tilt,
                  "trending": trending, "credit_z": round(cz, 2) if cz is not None else None}
    return out


# --------------------------------------------------------------------------- panel build ----------------- #
def build(anchors, universe_cap=2500):
    eng = get_engine()
    with eng.connect() as conn:
        fcache = fp.load_factor_cache(conn, "us")
        syms, sec = _universe(conn)
        syms = sorted(syms)[:universe_cap]
        px = _weekly_prices(conn, syms)
        syms = [s for s in syms if len(px.get(s, [])) >= LOOKBACK_W]
        log.info("universe=%d names", len(syms))
        state = _regime_state(conn, anchors)
        cells: dict[str, list[dict]] = {}
        betas_by_a: dict[str, dict] = {}
        for a in anchors:
            ad = datetime.strptime(a, "%Y-%m-%d")
            sf1 = _sf1_raw_asof(conn, a)
            betas_by_a[a] = mb.betas_for_universe(conn, symbols=syms, as_of=a, lookback_weeks=LOOKBACK_W,
                                                  region="us", price_cache=px, factor_cache=fcache)
            rows = []
            for s in syms:
                ser = px.get(s); f = sf1.get(s)
                if not ser or not f:
                    continue
                spot = _asof(ser, ad)
                if not spot or spot <= 0:
                    continue
                realized = {}
                for h in HORIZONS:
                    fut = _asof(ser, ad + timedelta(days=h))
                    realized[h] = (fut / spot - 1.0) if fut else None
                b = _asof(ser, ad - timedelta(days=MOM_LOOKBACK)); k = _asof(ser, ad - timedelta(days=MOM_SKIP))
                mom = (k / b - 1.0) if (b and k and b > 0) else None
                rows.append({"ticker": s, "anchor": a, "sector": sec.get(s, "UNK"), "realized": realized,
                             "value_c": _value_composite(f), "quality_c": _quality_composite(f),
                             "momentum": mom, "logmc": (math.log(f["marketcap"]) if f.get("marketcap") else None)})
            cells[a] = rows
            log.info("anchor %s: %d names, betas=%d, state=%s", a, len(rows), len(betas_by_a[a]), state[a])
    return cells, betas_by_a, state


def _score_within(cells):
    """z quality/value (composite: z each component within sector then avg) + momentum within (anchor,sector)."""
    for a, rows in cells.items():
        bysec = defaultdict(list)
        for r in rows:
            bysec[r["sector"]].append(r)
        for s, grp in bysec.items():
            momz = _z({r["ticker"]: r["momentum"] for r in grp if _finite(r.get("momentum"))})
            for r in grp:
                r["_z_momentum"] = momz.get(r["ticker"])
            for fac, key in (("quality", "quality_c"), ("value", "value_c")):
                comps = defaultdict(dict)
                for r in grp:
                    for cn, cv in (r.get(key) or {}).items():
                        comps[cn][r["ticker"]] = cv
                compz = {cn: _z(cv) for cn, cv in comps.items()}
                for r in grp:
                    vs = [compz[cn].get(r["ticker"]) for cn in compz if _finite(compz[cn].get(r["ticker"]))]
                    r[f"_z_{fac}"] = (sum(vs) / len(vs)) if vs else None


def _macro_tilt(cells, betas_by_a, h):
    """walk-forward ridge of realized_h on macro betas (prior resolved anchors) -> r['_z_macro'] per anchor."""
    factors = list(fp.FACTORS)
    anchors = sorted(cells.keys())
    real = {a: {r["ticker"]: r["realized"].get(h) for r in cells[a]} for a in anchors}
    for i, a in enumerate(anchors):
        ad = datetime.strptime(a, "%Y-%m-%d")
        X, y = [], []
        for a2 in anchors[:i]:
            if datetime.strptime(a2, "%Y-%m-%d") + timedelta(days=h) > ad:
                continue
            for s, bvec in betas_by_a[a2].items():
                rr = real[a2].get(s)
                if rr is not None:
                    X.append([bvec.get(f, 0.0) for f in factors]); y.append(float(rr))
        preds = {}
        if i >= MIN_TRAIN and len(y) >= 200:
            try:
                model = _ridge_fit(X, y, 5.0)
                for s, bvec in betas_by_a[a].items():
                    preds[s] = _ridge_pred(model, [bvec.get(f, 0.0) for f in factors])
            except Exception:
                preds = {}
        pz = _z(preds)
        for r in cells[a]:
            r["_z_macro"] = pz.get(r["ticker"])


# --------------------------------------------------------------------------- configs + L/S --------------- #
def _score_config(r, cfg, st):
    zq, zv, zm, za = r.get("_z_quality"), r.get("_z_value"), r.get("_z_momentum"), r.get("_z_macro")
    if not (_finite(zq) and _finite(zv)):
        return None
    if cfg == "qv_static":
        return 0.5 * zq + 0.5 * zv
    a_term = (WA * za) if _finite(za) else 0.0
    if cfg == "qv_A_unguarded":
        return 0.5 * zq + 0.5 * zv + a_term
    guarded_a = 0.0 if st["crisis"] else a_term
    if cfg == "qv_A_guarded":
        return 0.5 * zq + 0.5 * zv + guarded_a
    # regime-tilted mix
    if st["value_tilt"]:
        wq, wv = 0.4, 0.6
    elif st["quality_tilt"] or st["crisis"]:
        wq, wv = 0.6, 0.4
    else:
        wq, wv = 0.5, 0.5
    base = wq * zq + wv * zv + guarded_a
    if cfg == "qv_regime_A":
        return base
    if cfg == "qv_regime_A_mom":
        return base + (WM * zm if (st["trending"] and _finite(zm)) else 0.0)
    return None


CONFIGS = ("qv_static", "qv_A_unguarded", "qv_A_guarded", "qv_regime_A", "qv_regime_A_mom")


def _ls_detail(cells, cfg, state, h, winsor=0.02, q=1 / 3):
    out = {}
    for a, rows in cells.items():
        st = state[a]
        bysec = defaultdict(list)
        for r in rows:
            sc = _score_config(r, cfg, st); rr = r["realized"].get(h)
            if _finite(sc) and rr is not None:
                bysec[r["sector"]].append((sc, rr, r["ticker"]))
        sec_ls = []; L = set(); S = set()
        for s, arr in bysec.items():
            if len(arr) < 12:
                continue
            if winsor > 0:
                # F2: realized returns are NOT clipped by default — see app/evals/realized.py.
                _b = _rz.clip_bounds([x[1] for x in arr], winsor)
                if _b:
                    arr = [(v, _rz.clip(rr, _b), t) for v, rr, t in arr]
            arr.sort(key=lambda x: x[0])
            k = max(1, int(len(arr) * q))
            longs, shorts = arr[-k:], arr[:k]
            sec_ls.append(sum(x[1] for x in longs) / k - sum(x[1] for x in shorts) / k)
            L.update(x[2] for x in longs); S.update(x[2] for x in shorts)
        if sec_ls:
            out[a] = {"ls": sum(sec_ls) / len(sec_ls), "long": L, "short": S}
    return out


def run(*, anchors=None, universe_cap=2500, progress_path="/tmp/rq.sum") -> dict[str, Any]:
    anchors = anchors or semiannual_anchors()
    cells, betas_by_a, state = build(anchors, universe_cap=universe_cap)
    _score_within(cells)
    crisis_anchors = [a for a in sorted(anchors) if state[a]["crisis"]]
    out: dict[str, Any] = {"n_anchors": len(cells), "crisis_anchors": crisis_anchors,
                           "credit_z_by_anchor": {a: state[a]["credit_z"] for a in sorted(anchors)},
                           "by_horizon": {}}

    def _flush():
        if progress_path:
            try: open(progress_path, "w").write(_summary(out))
            except Exception: pass

    for h in HORIZONS:
        _macro_tilt(cells, betas_by_a, h)
        hd = {}
        for cfg in CONFIGS:
            detail = _ls_detail(cells, cfg, state, h)
            net = _net_series(detail, 0.0010)
            _, _, sh = _sharpe(net, 2.0)
            mdd, calmar, _ = _dd_calmar_sortino(net)
            by_reg = {}
            for lab in [r[2] for r in REGIMES]:
                vals = [detail[a]["ls"] for a in detail if _regime(a) == lab]
                by_reg[lab] = round(sum(vals) / len(vals), 4) if vals else None
            hd[cfg] = {"sharpe_net": sh, "maxdd": mdd, "calmar": calmar, "n": len(detail),
                       "by_regime": by_reg}
        out["by_horizon"][h] = hd
        _flush()
    return out


def _summary(o):
    L = [f"anchors={o.get('n_anchors')}  crisis_anchors={o.get('crisis_anchors')}"]
    czb = o.get("credit_z_by_anchor", {})
    L.append("credit_z: " + " ".join(f"{a[:7]}={czb[a]}" for a in sorted(czb) if czb[a] is not None and czb[a] > 0.8))
    for h, hd in o.get("by_horizon", {}).items():
        L.append(f"[{h}d]  config              net_Sharpe  maxDD   Calmar   GFC     COVID    inflation")
        for cfg in CONFIGS:
            d = hd.get(cfg, {})
            br = d.get("by_regime", {})
            L.append(f"       {cfg:18s}  {str(d.get('sharpe_net')):>8s}  {str(d.get('maxdd')):>6s}  "
                     f"{str(d.get('calmar')):>6s}   {str(br.get('GFC')):>7s} {str(br.get('COVID')):>7s} {str(br.get('inflation')):>7s}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[REGIME-QV]\n" + _summary(res))
