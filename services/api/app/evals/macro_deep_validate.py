# app/evals/macro_deep_validate.py
"""Deep survivorship-free validation of LAYER A (macro-factor tilt) across all regimes (zero-LLM).

Layer A (macro_factor_tilt, LIVE in prod) was validated on a SHORT, recent, survivor-only window with few macro
regimes. Macro-timing needs MANY regimes to be trusted (the S3 "too few episodes" lesson). Sharadar gives us a
survivorship-free deep panel -> re-run the SAME name-level macro-beta walk-forward across dot-com-tail / GFC /
ZIRP / late-cycle / COVID / inflation and ask: is Layer A ROBUST, or a recent-window artefact?

Method (identical to macro_factor_backtest, PIT):
  1. per-name macro betas as-of each anchor = weekly OLS of the name's returns on the deep FRED factor
     innovations (factor_panel), lookback 156w. PIT.
  2. walk-forward ridge of realized H-day return on those betas, fit ONLY on PRIOR resolved anchors.
  3. apply to current betas -> macro tilt; score IC (plain + sector-neutral) vs realized, per REGIME.
  4. momentum (12-1) IC as the baseline (the original Layer A test was "macro tilt vs momentum").

Universe = survivorship-free bounded set (common stock that EVER reached >= $MIN_MCAP, incl. delisted). Prices
weekly from sharadar_sep. Factors available deepen over time (5 from 2005 -> 7 from ~2017); missing factor => 0
beta (as in prod). Anchors 2005+ (156w lookback reaches 2002; walk-forward predictions start after MIN_TRAIN
resolved anchors, ~2008 -> GFC onward).

    python -m app.evals.macro_deep_validate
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
from .deep_backbone import REGIMES, _regime, COMMON_CATEGORIES, _finite


def _ridge_fit(X, y, alpha):
    import numpy as np
    A = np.array(X, dtype=float); yv = np.array(y, dtype=float)
    mu = A.mean(axis=0); sd = A.std(axis=0); sd[sd == 0] = 1.0
    As = (A - mu) / sd; ybar = yv.mean(); yc = yv - ybar; p = As.shape[1]
    coef = np.linalg.solve(As.T @ As + alpha * np.eye(p), As.T @ yc)
    return (mu, sd, ybar, coef)


def _ridge_pred(model, x):
    import numpy as np
    mu, sd, ybar, coef = model
    return float(ybar + ((np.array(x, dtype=float) - mu) / sd) @ coef)

log = logging.getLogger(__name__)

HORIZONS = (180, 365)
LOOKBACK_W = 156
MIN_TRAIN = 6            # resolved prior anchors before predicting
RIDGE_ALPHA = 5.0
MIN_MCAP = 2.0e9        # ever-reached market cap floor (survivorship-free universe bound)
MOM_LOOKBACK, MOM_SKIP = 365, 30


def semiannual_anchors(start="2005-01-03", end="2024-07-02") -> list[str]:
    out, y, m = [], int(start[:4]), int(start[5:7])
    while f"{y}-{m:02d}-02" <= end:
        out.append(f"{y}-{m:02d}-02")
        m += 6
        if m > 12:
            m, y = m - 12, y + 1
    return out


def _universe(conn) -> tuple[list[str], dict[str, str]]:
    rows = conn.execute(text("""
        SELECT t.ticker, t.sector
          FROM sharadar_tickers t
         WHERE t.sector IS NOT NULL AND t.category = ANY(:c)
           AND EXISTS (SELECT 1 FROM sharadar_sf1 f
                        WHERE f.ticker=t.ticker AND f.dimension='ART' AND f.marketcap >= :mc)
    """), {"c": list(COMMON_CATEGORIES), "mc": MIN_MCAP}).fetchall()
    sec = {str(r[0]): r[1] for r in rows}
    return list(sec.keys()), sec


def _weekly_prices(conn, symbols: list[str]) -> dict[str, list]:
    """{SYM: [(datetime, closeadj)]} weekly (Wednesdays) — bounds memory vs daily."""
    out: dict[str, list] = {}
    rows = conn.execute(text("""
        SELECT ticker, date, closeadj FROM sharadar_sep
         WHERE closeadj IS NOT NULL AND closeadj > 0 AND EXTRACT(DOW FROM date)=3
           AND ticker = ANY(:syms)
         ORDER BY ticker, date"""), {"syms": symbols}).fetchall()
    for t, d, c in rows:
        out.setdefault(str(t), []).append((datetime(d.year, d.month, d.day), float(c)))
    return out


def _asof(series, target):
    px = None
    for d, c in series:
        if d <= target:
            px = c
        else:
            break
    return px


def _spearman(pairs):
    if len(pairs) < 8:
        return None
    xs = [p[0] for p in pairs]; ys = [p[1] for p in pairs]
    rx = _ranks(xs); ry = _ranks(ys)
    n = len(pairs)
    mx = sum(rx) / n; my = sum(ry) / n
    sx = math.sqrt(sum((r - mx) ** 2 for r in rx)); sy = math.sqrt(sum((r - my) ** 2 for r in ry))
    if not sx or not sy:
        return None
    return sum((rx[i] - mx) * (ry[i] - my) for i in range(n)) / (sx * sy)


def _ranks(vals):
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    r = [0.0] * len(vals)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1
        for k in range(i, j + 1):
            r[order[k]] = avg
        i = j + 1
    return r


def _ic(rows, sector_neutral=False):
    """plain or sector-neutral rank-IC pooled across anchors (rows: pred, realized, sector, anchor)."""
    if sector_neutral:
        # demean pred + realized within (anchor,sector), then pool
        grp = defaultdict(list)
        for r in rows:
            grp[(r["anchor"], r["sector"])].append(r)
        pairs = []
        for g in grp.values():
            if len(g) < 3:
                continue
            mp = sum(x["pred"] for x in g) / len(g); mr = sum(x["realized"] for x in g) / len(g)
            for x in g:
                pairs.append((x["pred"] - mp, x["realized"] - mr))
        return _spearman(pairs)
    return _spearman([(r["pred"], r["realized"]) for r in rows])


def run(*, anchors=None, universe_cap=2500) -> dict[str, Any]:
    anchors = anchors or semiannual_anchors()
    eng = get_engine()
    with eng.connect() as conn:
        fcache = fp.load_factor_cache(conn, "us")
        syms, sec = _universe(conn)
        syms = sorted(syms)[:universe_cap]
        log.info("universe=%d names", len(syms))
        px = _weekly_prices(conn, syms)
        syms = [s for s in syms if len(px.get(s, [])) >= LOOKBACK_W]
        log.info("with >=%dw history: %d names; loading betas...", LOOKBACK_W, len(syms))

        betas_by_a: dict[str, dict[str, dict[str, float]]] = {}
        realized_by_a: dict[str, dict[str, dict[int, float]]] = {}
        mom_by_a: dict[str, dict[str, float]] = {}
        latest = max((s[-1][0] for s in px.values() if s), default=None)
        for a in anchors:
            ad = datetime.strptime(a, "%Y-%m-%d")
            betas_by_a[a] = mb.betas_for_universe(conn, symbols=syms, as_of=a, lookback_weeks=LOOKBACK_W,
                                                  region="us", price_cache=px, factor_cache=fcache)
            rz = {}; mom = {}
            for s in syms:
                ser = px.get(s)
                if not ser:
                    continue
                spot = _asof(ser, ad)
                if not spot or spot <= 0:
                    continue
                rz[s] = {}
                for h in HORIZONS:
                    fut = _asof(ser, ad + timedelta(days=h))
                    rz[s][h] = (fut / spot - 1.0) if (fut and (latest is None or ad + timedelta(days=h) <= latest)) else None
                b = _asof(ser, ad - timedelta(days=MOM_LOOKBACK)); k = _asof(ser, ad - timedelta(days=MOM_SKIP))
                if b and k and b > 0:
                    mom[s] = k / b - 1.0
            realized_by_a[a] = rz; mom_by_a[a] = mom
            log.info("anchor %s: betas=%d", a, len(betas_by_a[a]))

    factors = list(fp.FACTORS)
    ok = [a for a in anchors if betas_by_a.get(a)]
    out: dict[str, Any] = {"n_anchors": len(ok), "n_names": len(syms),
                           "avg_betas": round(sum(len(betas_by_a[a]) for a in ok) / max(1, len(ok))),
                           "by_horizon": {}}

    for h in HORIZONS:
        # walk-forward ridge: predict at anchor a using ridge fit on prior RESOLVED anchors
        macro_rows = []          # {pred, realized, sector, anchor}
        mom_rows = []
        for i, a in enumerate(ok):
            ad = datetime.strptime(a, "%Y-%m-%d")
            train_X, train_y = [], []
            for a2 in ok[:i]:
                a2d = datetime.strptime(a2, "%Y-%m-%d")
                if a2d + timedelta(days=h) > ad:      # not resolved by time a -> would leak
                    continue
                for s, bvec in betas_by_a[a2].items():
                    r = realized_by_a[a2].get(s, {}).get(h)
                    if r is not None:
                        train_X.append([bvec.get(f, 0.0) for f in factors]); train_y.append(float(r))
            if i < MIN_TRAIN or len(train_y) < 200:
                continue
            try:
                model = _ridge_fit(train_X, train_y, RIDGE_ALPHA)
            except Exception:
                continue
            if model is None:
                continue
            for s, bvec in betas_by_a[a].items():
                rr = realized_by_a[a].get(s, {}).get(h)
                if rr is None:
                    continue
                pred = _ridge_pred(model, [bvec.get(f, 0.0) for f in factors])
                macro_rows.append({"pred": pred, "realized": rr, "sector": sec.get(s, "UNK"), "anchor": a})
                m = mom_by_a[a].get(s)
                if m is not None:
                    mom_rows.append({"pred": m, "realized": rr, "sector": sec.get(s, "UNK"), "anchor": a})

        def _by_regime(rows):
            d = {}
            for lab in [r[2] for r in REGIMES]:
                rr = [x for x in rows if _regime(x["anchor"]) == lab]
                d[lab] = {"ic": round(_ic(rr) or 0, 4), "sn_ic": round(_ic(rr, True) or 0, 4), "n": len(rr)}
            return d

        out["by_horizon"][h] = {
            "macro_ic": round(_ic(macro_rows) or 0, 4), "macro_sn_ic": round(_ic(macro_rows, True) or 0, 4),
            "mom_ic": round(_ic(mom_rows) or 0, 4), "mom_sn_ic": round(_ic(mom_rows, True) or 0, 4),
            "n": len(macro_rows),
            "macro_by_regime": _by_regime(macro_rows), "mom_by_regime": _by_regime(mom_rows),
        }
    return out


def _summary(o):
    L = [f"names={o.get('n_names')} anchors={o.get('n_anchors')} avg_betas/anchor={o.get('avg_betas')}"]
    for h, d in o.get("by_horizon", {}).items():
        L.append(f"[{h}d] MACRO ic={d['macro_ic']} sn_ic={d['macro_sn_ic']}  |  MOM ic={d['mom_ic']} sn_ic={d['mom_sn_ic']}  (n={d['n']})")
        L.append("   regime           macro_ic  macro_snIC  mom_ic   n")
        for lab, rd in d["macro_by_regime"].items():
            md = d["mom_by_regime"][lab]
            L.append(f"   {lab:14s}  {rd['ic']:+.4f}   {rd['sn_ic']:+.4f}   {md['ic']:+.4f}  {rd['n']}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[MACRO-DEEP]\n" + _summary(res))
