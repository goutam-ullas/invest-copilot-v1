# app/evals/regime_descriptive.py
"""REGIME DESCRIPTIVE — does CONTEMPORANEOUS macro state explain WHEN momentum's return flips sign?

The founder's regime question, done honestly. We falsified regime-CONDITIONING that was FITTED per-episode on 5y
(H1/S3 reversed OOS; Sprint-2 trailing-efficacy gate was laggy). But we never refuted that regimes EXIST — our
own data screams they do (2021-22 inverts momentum AND fundamentals). The tradeable version is a RULE on
OBSERVABLE, EXOGENOUS, CONTEMPORANEOUS macro state, not a fitted per-regime weight matrix.

This is the FREE DESCRIPTIVE half: at each monthly anchor, take momentum's realized L/S return and the macro
state THAT MONTH (credit spread, term-structure, VIX — level AND 3-month change), and ask whether macro state
explains the sign/size of momentum's payoff. Distinct from Sprint-2: that gate conditioned on TRAILING FACTOR
EFFICACY (laggy, endogenous — learns momentum broke only after it broke); this conditions on CONTEMPORANEOUS
EXOGENOUS macro, which Layer A already proves carries cross-sectional information.

HONEST LIMIT stated up front: 5y = ~2-3 regime episodes. Enough to SEE a pattern, NOT to validate one. Decision
rule: strong + mechanistically-sensible pattern -> that is the specific justification for buying 30y of history
to validate across 10-15 episodes. No pattern even descriptively -> depth won't rescue it.

    python -m app.evals.regime_descriptive
"""
from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timedelta
from typing import Any

from ..db import get_engine
from . import factor_panel as fp
from . import ff_alpha as fa
from . import pit_survivorship_test as pit

log = logging.getLogger(__name__)

# macro series -> label; we take LEVEL and 3-month CHANGE of each (CHANGE matters, per every prior finding)
MACRO = {"BAA10Y": "credit_spread", "T10Y2Y": "term_spread", "VIXCLS": "vix"}


def _asof(series, dates, t):
    import bisect
    i = bisect.bisect_right(dates, t) - 1
    return series[i][1] if i >= 0 else None


def _corr(xs, ys):
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None
             and math.isfinite(x) and math.isfinite(y)]
    if len(pairs) < 5:
        return None
    n = len(pairs)
    mx = sum(p[0] for p in pairs) / n
    my = sum(p[1] for p in pairs) / n
    sx = math.sqrt(sum((p[0] - mx) ** 2 for p in pairs))
    sy = math.sqrt(sum((p[1] - my) ** 2 for p in pairs))
    if sx == 0 or sy == 0:
        return None
    cov = sum((p[0] - mx) * (p[1] - my) for p in pairs)
    r = cov / (sx * sy)
    # t-stat for correlation
    t = r * math.sqrt((n - 2) / (1 - r ** 2)) if abs(r) < 1 else None
    return {"r": round(r, 3), "t": round(t, 2) if t is not None else None, "n": n}


def run(*, hold_days: int = 30) -> dict[str, Any]:
    anchors = pit.monthly_anchors(start="2022-08-01", end="2026-04-01")
    mom_ret = fa.momentum_monthly_returns(anchors, hold_days=hold_days)   # {anchor: L/S return}

    eng = get_engine()
    with eng.connect() as conn:
        raw = {sid: fp.load_series(conn, sid, "us") for sid in MACRO}
    # normalize series dates to datetime.date (load_series returns datetimes; anchors are dates)
    def _d(x):
        return x.date() if isinstance(x, datetime) else x
    macro = {sid: [(_d(d), v) for d, v in s] for sid, s in raw.items()}
    macro_dates = {sid: [d for d, _ in s] for sid, s in macro.items()}

    rows = []
    for a in sorted(mom_ret):
        ad = datetime.strptime(a, "%Y-%m-%d").date()
        rec = {"anchor": a, "mom_ret": mom_ret[a]}
        for sid, lab in MACRO.items():
            s, ds = macro[sid], macro_dates[sid]
            lvl = _asof(s, ds, ad)
            prev = _asof(s, ds, ad - timedelta(days=90))
            rec[lab + "_level"] = lvl
            rec[lab + "_chg3m"] = (lvl - prev) if (lvl is not None and prev is not None) else None
        rows.append(rec)

    feats = [k for k in rows[0] if k not in ("anchor", "mom_ret")]
    corrs = {f: _corr([r.get(f) for r in rows], [r["mom_ret"] for r in rows]) for f in feats}

    # split: momentum-positive vs momentum-negative months -> compare mean macro state
    pos = [r for r in rows if r["mom_ret"] > 0]
    neg = [r for r in rows if r["mom_ret"] <= 0]
    def _mean(rs, f):
        vs = [r[f] for r in rs if r.get(f) is not None and math.isfinite(r[f])]
        return round(sum(vs) / len(vs), 4) if vs else None
    split = {f: {"mom_up_mean": _mean(pos, f), "mom_down_mean": _mean(neg, f)} for f in feats}

    # simple in-sample OLS: mom_ret ~ the strongest few macro features (descriptive R2 only)
    import numpy as np
    use = ["credit_spread_chg3m", "vix_level", "term_spread_level", "credit_spread_level"]
    ok = [r for r in rows if all(r.get(f) is not None for f in use)]
    ols = None
    if len(ok) > len(use) + 3:
        X = np.array([[1.0] + [r[f] for f in use] for r in ok])
        y = np.array([r["mom_ret"] for r in ok])
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        resid = y - X @ beta
        ss_tot = float(((y - y.mean()) ** 2).sum())
        r2 = 1.0 - float(resid @ resid) / ss_tot if ss_tot > 0 else None
        ols = {"features": use, "r2": round(r2, 3) if r2 is not None else None,
               "beta": {("intercept" if i == 0 else use[i-1]): round(float(beta[i]), 5)
                        for i in range(len(beta))}}

    return {"n_months": len(rows), "n_mom_up": len(pos), "n_mom_down": len(neg),
            "hold_days": hold_days, "correlations": corrs, "up_down_split": split, "ols_descriptive": ols}


def _summary(o):
    lines = [f"months={o['n_months']} (up={o['n_mom_up']} down={o['n_mom_down']})"]
    for f, c in o["correlations"].items():
        if c:
            lines.append(f"corr({f}, mom_ret)={c['r']} t={c['t']}")
    if o.get("ols_descriptive"):
        lines.append(f"OLS R2={o['ols_descriptive']['r2']}")
    return " | ".join(lines)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[REGIME] " + _summary(res))
