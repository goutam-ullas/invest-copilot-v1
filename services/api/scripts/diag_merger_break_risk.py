"""DIAGNOSTIC: is merger break risk predictable from features available WITHOUT a new crawl?

The scout established that small-cap deals earn the widest spread in the dataset AND break far more
often, so the naive "hold anything above a minimum spread" rule cannot use them. The obvious next
question is whether the breaks are PREDICTABLE — if they are, the harvestable object is
`spread - predicted break loss`, and the scout's own numbers say that spread is the largest available.

THIS IS A FALSIFICATION TEST, NOT A BOOK. It costs minutes and can kill the lead before any book is
built. If break risk is unpredictable out-of-sample (AUC ~ 0.5), there is nothing to harvest and the
revival dies here.

WHAT IT DOES NOT USE. Filing TEXT is not available: only 77 of 3,597 deal targets have any
`company_docs` row, so the LLM-extraction version of this idea (financing certainty, regulatory
exposure, hostile-vs-friendly) needs a crawl and is out of scope for this diagnostic. Everything here
comes from the deal record and prices already held.

THE SHARPER QUESTION, and why the spread is both a feature and the thing being tested. A wide spread
IS the market's own break-probability estimate. So:

  * if predicted break risk adds NOTHING beyond the spread, the market prices breaks efficiently and
    there is no edge — the correct conclusion, and the likeliest one;
  * if it adds signal BEYOND the spread, some deals are cheap for reasons the spread does not capture.

Hence two models are fitted and compared: spread-only, and spread-plus-structure. The second must beat
the first out-of-sample or the lead is dead. Logistic regression by Newton-Raphson in numpy —
sklearn is not installed and this needs no more than that.

    python scripts/diag_merger_break_risk.py
"""
from __future__ import annotations

import json
import math
import os
import pathlib
import sys
from datetime import datetime

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


def _ensure_env() -> None:
    if os.getenv("NEON_CONN_STR"):
        return
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    for p in ("${PROJECT_ROOT}/services/.env",
              os.path.expanduser("~/Developer/invest-copilot-v1/services/.env")):
        if os.path.exists(p):
            load_dotenv(p)
            if os.getenv("NEON_CONN_STR"):
                return


def _fit_logistic(X: np.ndarray, y: np.ndarray, iters: int = 60, ridge: float = 1e-3):
    """Newton-Raphson logistic fit. Ridge-regularised so a separable column cannot blow up."""
    n, k = X.shape
    w = np.zeros(k)
    for _ in range(iters):
        z = np.clip(X @ w, -30, 30)
        p = 1.0 / (1.0 + np.exp(-z))
        g = X.T @ (y - p) - ridge * w
        s = np.clip(p * (1 - p), 1e-9, None)
        H = (X * s[:, None]).T @ X + ridge * np.eye(k)
        try:
            step = np.linalg.solve(H, g)
        except np.linalg.LinAlgError:
            break
        w = w + step
        if np.abs(step).max() < 1e-9:
            break
    return w


def _auc(y: np.ndarray, s: np.ndarray) -> float:
    """Rank AUC. 0.5 = the feature set carries no information about the outcome."""
    pos, neg = s[y == 1], s[y == 0]
    if len(pos) == 0 or len(neg) == 0:
        return float("nan")
    order = np.argsort(np.concatenate([pos, neg]))
    ranks = np.empty(len(order), dtype=float)
    ranks[order] = np.arange(1, len(order) + 1)
    r_pos = ranks[:len(pos)].sum()
    return float((r_pos - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def main() -> int:
    _ensure_env()
    from sqlalchemy import text
    from app.db import get_engine
    from app.evals import merger_pod as mp

    eng = get_engine()
    with eng.connect() as c:
        rows = [dict(r._mapping) for r in c.execute(text("""
            SELECT target_symbol, announce_date, offer_price, status, source_form,
                   close_or_break_date, acquirer
            FROM merger_arb_deals
            WHERE deal_type='cash' AND region='us' AND status IN ('completed','withdrawn')
              AND offer_price IS NOT NULL AND offer_price > 0 AND announce_date IS NOT NULL
            ORDER BY announce_date""")).fetchall()]
        size = {}
        for s, a, mc in c.execute(text("""
            SELECT d.target_symbol, CAST(d.announce_date AS text) ad,
              (SELECT f.marketcap FROM sharadar_sf1 f WHERE f.ticker=d.target_symbol
                AND CAST(f.datekey AS text) <= CAST(d.announce_date AS text)
                AND f.marketcap IS NOT NULL AND f.dimension='ARQ'
                ORDER BY f.datekey DESC LIMIT 1) mc
            FROM merger_arb_deals d WHERE d.deal_type='cash' AND d.region='us'""")).fetchall():
            if mc is not None:
                size[(str(s).upper(), str(a)[:10])] = float(mc)

        # price at announce -> the SPREAD, which is the market's own break-probability estimate
        recs = []
        for d in rows:
            sym = str(d["target_symbol"]).upper()
            ad = str(d["announce_date"])[:10]
            px = mp._batch_close(c, [sym], ad, col="closeunadj").get(sym)
            if not px or px <= 0:
                continue
            spread = float(d["offer_price"]) / float(px) - 1.0
            if not (-0.5 < spread < 3.0):          # degenerate/stale price
                continue
            mc = size.get((sym, ad))
            recs.append({
                "sym": sym, "ad": ad, "spread": spread,
                "logmc": math.log(mc) if mc and mc > 0 else None,
                "tender": 1.0 if "TO" in str(d["source_form"] or "").upper()
                          or "14D9" in str(d["source_form"] or "").upper() else 0.0,
                "has_acq": 1.0 if d["acquirer"] else 0.0,
                "broke": 1.0 if str(d["status"]) == "withdrawn" else 0.0,
            })

    recs = [r for r in recs if r["logmc"] is not None]
    recs.sort(key=lambda r: r["ad"])
    n = len(recs)
    br = sum(r["broke"] for r in recs) / n
    print(f"deals usable: {n}   break rate: {br:.3%}", flush=True)

    # WALK-FORWARD: fit on deals announced strictly BEFORE the test deal's announce date.
    # Expanding window, refit yearly; every prediction is out-of-sample by construction.
    years = sorted({r["ad"][:4] for r in recs})
    split = years[len(years) // 3]                     # first third trains, rest is tested
    print(f"train on announce_date < {split}-01-01, test after", flush=True)

    def design(rs, cols):
        X = np.column_stack([np.ones(len(rs))] + [[r[c] for r in rs] for c in cols])
        y = np.array([r["broke"] for r in rs])
        return X, y

    out = {"n": n, "break_rate": round(br, 5), "split_year": split, "models": {}}
    SPEC = {"spread_only": ["spread"],
            "spread_plus_structure": ["spread", "logmc", "tender", "has_acq"]}
    for name, cols in SPEC.items():
        oos_s, oos_y = [], []
        for yr in years:
            if yr < split:
                continue
            tr = [r for r in recs if r["ad"][:4] < yr]
            te = [r for r in recs if r["ad"][:4] == yr]
            if len(tr) < 200 or not te or len({r["broke"] for r in tr}) < 2:
                continue
            Xtr, ytr = design(tr, cols)
            mu, sd = Xtr[:, 1:].mean(0), Xtr[:, 1:].std(0) + 1e-9
            Xtr = np.column_stack([np.ones(len(tr)), (Xtr[:, 1:] - mu) / sd])
            w = _fit_logistic(Xtr, ytr)
            Xte, yte = design(te, cols)
            Xte = np.column_stack([np.ones(len(te)), (Xte[:, 1:] - mu) / sd])
            oos_s += list(Xte @ w)
            oos_y += list(yte)
        y_, s_ = np.array(oos_y), np.array(oos_s)
        out["models"][name] = {"n_oos": int(len(y_)),
                               "n_breaks_oos": int(y_.sum()),
                               "oos_auc": round(_auc(y_, s_), 4)}
        print(f"  {name:24s} OOS AUC={out['models'][name]['oos_auc']}  "
              f"n={len(y_)} breaks={int(y_.sum())}", flush=True)

    a1 = out["models"]["spread_only"]["oos_auc"]
    a2 = out["models"]["spread_plus_structure"]["oos_auc"]
    out["structure_adds_over_spread"] = round(a2 - a1, 4)
    out["VERDICT"] = (
        "DEAD — break risk is not predictable out-of-sample (AUC ~ 0.5)" if a2 < 0.55 else
        "DEAD — structure adds nothing beyond the spread; the market prices breaks efficiently"
        if (a2 - a1) < 0.02 else
        "ALIVE — structure adds signal beyond the spread; worth building the book")
    print("\n" + json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
