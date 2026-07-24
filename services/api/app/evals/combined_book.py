# app/evals/combined_book.py
"""The multi-strat CAPSTONE — treat the funds as PODS and aggregate them into one combined book.

Elite multi-strat performance is IR = IC·√breadth: many DECORRELATED books + leverage + risk allocation, not a
better single sleeve. This module is the smallest honest version of that structure: allocate risk across the fund
pods (inverse-vol / risk-parity), report the DECORRELATION benefit, and (optionally) lever the combined stream to
a target vol (Sharpe-invariant — it scales return, it does not create alpha).

HONEST CEILING (stated, not hidden): on ONE universe/horizon the funds share the SAME underlying signals, so the
long-only pods are ~redundant with each other (corr ~0.97 in-sample). The real diversifier is the MARKET-NEUTRAL
pod (low/negative market correlation). Genuine breadth needs orthogonal STRATEGY TYPES (options-flow, event,
macro) — each a separate build + forward ledger. This module makes the structure real now and measures its (small)
current benefit honestly.

NEVER trades or moves money — target weights + analysis only.

    python -m app.evals.combined_book            # analysis (runs fund_backtest, reports decorrelation)
    python -m app.evals.combined_book --no-db     # degraded pipeline smoke
"""
from __future__ import annotations

import json
import logging
import math

log = logging.getLogger(__name__)

DEFAULT_PODS = ("neutral_ls", "balanced_lo")  # the honest low-correlation combo: MN diversifier + long core
VOL_TARGET = 0.10


def _std(xs):
    n = len(xs)
    if n < 2:
        return 0.0
    m = sum(xs) / n
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))


def _pearson(a, b):
    n = len(a)
    if n < 3:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
    da = math.sqrt(sum((x - ma) ** 2 for x in a)); db = math.sqrt(sum((x - mb) ** 2 for x in b))
    return (num / (da * db)) if (da > 0 and db > 0) else None


def analyze(fund_return_series: dict, pods=None, *, vol_target: float = VOL_TARGET) -> dict:
    """Pure. `fund_return_series` = {fund_label: {anchor: return}} (from fund_backtest.run). Inverse-vol combine
    the chosen pods over their common anchors; report pod vols, the full pod correlation matrix, the combined
    Sharpe/vol/maxDD, the DECORRELATION ratio (combined vol / weighted-avg standalone vol; < 1 = diversification
    working), and the vol-target leverage factor. Never raises."""
    from . import portfolio_metrics as pm
    pods = [p for p in (pods or list(fund_return_series)) if p in fund_return_series]
    if len(pods) < 2:
        return {"ok": False, "error": "need_>=2_pods", "pods": pods}
    common = sorted(set.intersection(*[set(fund_return_series[p]) for p in pods]))
    if len(common) < 3:
        return {"ok": False, "error": "too_few_common_anchors", "n": len(common)}
    series = {p: [fund_return_series[p][a] for a in common] for p in pods}
    vols = {p: _std(series[p]) for p in pods}
    inv = {p: (1.0 / vols[p] if vols[p] > 0 else 0.0) for p in pods}
    tot = sum(inv.values()) or 1.0
    w = {p: inv[p] / tot for p in pods}                             # inverse-vol (risk-parity) capital weights
    combined = [sum(w[p] * series[p][i] for p in pods) for i in range(len(common))]
    corr = {}
    for i, a in enumerate(pods):
        for b in pods[i + 1:]:
            corr[f"{a}~{b}"] = (round(_pearson(series[a], series[b]), 3)
                                if _pearson(series[a], series[b]) is not None else None)
    combined_vol = _std(combined)
    wavg_vol = sum(w[p] * vols[p] for p in pods)                    # what vol would be with perfect correlation
    perf = pm._perf(combined, 1.0)
    return {
        "ok": True, "pods": pods, "n_anchors": len(common),
        "capital_weights_inverse_vol": {p: round(w[p], 3) for p in pods},
        "pod_vol": {p: round(vols[p], 4) for p in pods},
        "pod_corr_matrix": corr,
        "combined": {"sharpe": round((perf or {}).get("sharpe") or 0, 3),
                     "ann_vol": round(combined_vol, 4),
                     "max_drawdown": round((perf or {}).get("max_drawdown") or 0, 3),
                     "ann_return": round((perf or {}).get("ann_return") or 0, 4)},
        "decorrelation_ratio": (round(combined_vol / wavg_vol, 3) if wavg_vol > 0 else None),
        "decorrelation_note": ("combined vol < weighted-avg pod vol => diversification is adding value"
                               if (wavg_vol > 0 and combined_vol < wavg_vol)
                               else "pods too correlated on this universe/horizon — need orthogonal strategy TYPES"),
        "vol_target": vol_target,
        "vol_target_leverage": (round(vol_target / combined_vol, 2) if combined_vol > 0 else None),
        "leverage_note": "Sharpe-invariant — leverage scales return to the target vol, it does not add alpha.",
    }


def persist_combined_book(anchor: str | None = None, *, model_version=None, pods=DEFAULT_PODS,
                          region: str = "us", label: str = "combined") -> dict:
    """FREE. Build the LIVE combined book = equal-CAPITAL sum of the pod books' name weights (read from
    paper_book_positions; persist the pods first). Equal capital (no fitted/backtest weights) keeps it
    Goodhart-clean for the live track. Persisted under book_type=`label`; settle_book/book_public_record handle
    it generically. Merging a dollar-neutral pod with a long-only pod yields a 'core + market-neutral overlay'
    book (net between 0 and 1). Never raises."""
    from . import forward_ledger as fl
    from sqlalchemy import text
    from ..db import get_engine
    model_version = model_version or fl.LEDGER_MODEL_VERSION
    try:
        eng = get_engine()
        with eng.connect() as conn:
            fl._ensure_book_table(conn)
            if anchor is None:
                anchor = conn.execute(text(
                    "SELECT MAX(anchor_date) FROM paper_book_positions WHERE model_version=:mv AND book_type=:bt"),
                    {"mv": model_version, "bt": pods[0]}).scalar()
            if not anchor:
                return {"ok": False, "error": "no_pod_books_yet", "hint": "persist the fund pods first"}
            a_cap = 1.0 / len(pods)
            merged: dict = {}
            sectors: dict = {}
            for p in pods:
                rows = conn.execute(text(
                    "SELECT symbol, weight, sector FROM paper_book_positions "
                    "WHERE model_version=:mv AND book_type=:bt AND anchor_date=:a"),
                    {"mv": model_version, "bt": p, "a": anchor}).fetchall()
                if not rows:
                    return {"ok": False, "error": f"pod_{p}_missing_at_anchor", "anchor": anchor}
                for sym, wt, sec in rows:
                    merged[sym] = merged.get(sym, 0.0) + a_cap * float(wt)
                    sectors[sym] = sec
            merged = {s: w for s, w in merged.items() if abs(w) > 1e-9}
            conn.execute(text("DELETE FROM paper_book_positions WHERE anchor_date=:a AND model_version=:mv "
                              "AND book_type=:bt"), {"a": anchor, "mv": model_version, "bt": label})
            for sym, w in merged.items():
                conn.execute(text(
                    "INSERT INTO paper_book_positions (anchor_date, model_version, book_type, symbol, region, "
                    "weight, sector) VALUES (:a,:mv,:bt,:s,:reg,:w,:sec)"),
                    {"a": anchor, "mv": model_version, "bt": label, "s": sym, "reg": region,
                     "w": float(w), "sec": sectors.get(sym)})
            conn.commit()
            from . import book_construction as bc
            diag = bc.book_diagnostics(merged, sectors)
    except Exception as e:
        log.warning("persist_combined_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "label": label,
            "pods": list(pods), "capital_each": round(1.0 / len(pods), 3),
            "n_positions": len(merged), "diagnostics": diag}


def run(*, use_db: bool = True, pods=None) -> dict:
    """Run fund_backtest, then analyze the pod aggregation. Never raises."""
    from . import fund_backtest as fbt
    bt = fbt.run(use_db=use_db)
    frs = bt.get("fund_return_series", {})
    all_pods = analyze(frs, pods=list(frs))                    # all funds (shows the redundancy)
    diversified = analyze(frs, pods=list(pods or DEFAULT_PODS))  # the honest MN + core combo
    return {"test": "combined_book", "use_db": use_db, "n_anchors": bt.get("n_anchors"),
            "all_pods": all_pods, "diversified_pair": diversified,
            "caveats": bt.get("caveats", [])}


def _summary(o) -> str:
    L = [f"COMBINED BOOK / POD AGGREGATION (use_db={o['use_db']}): anchors={o['n_anchors']}"]
    for key in ("all_pods", "diversified_pair"):
        d = o.get(key) or {}
        if not d.get("ok"):
            L.append(f"  [{key}] {d.get('error')}"); continue
        c = d["combined"]
        L.append(f"  [{key}] pods={d['pods']}")
        L.append(f"      capital(inv-vol)={d['capital_weights_inverse_vol']} pod_vol={d['pod_vol']}")
        L.append(f"      corr={d['pod_corr_matrix']}")
        L.append(f"      COMBINED Sharpe={c['sharpe']} vol={c['ann_vol']} maxDD={c['max_drawdown']} | "
                 f"decorr_ratio={d['decorrelation_ratio']} ({d['decorrelation_note']})")
        L.append(f"      vol-target {d['vol_target']} -> leverage x{d['vol_target_leverage']} ({d['leverage_note']})")
    for c in o.get("caveats", []):
        L.append(f"    - {c}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    res = run(use_db="--no-db" not in sys.argv)
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
