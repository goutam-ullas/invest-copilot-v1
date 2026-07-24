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
    n = len(pods)
    inv = {p: (1.0 / vols[p] if vols[p] > 0 else 0.0) for p in pods}
    tot = sum(inv.values()) or 1.0
    weight_schemes = {
        # THE LIVE SEALED book uses EQUAL-CAPITAL (1/N) — Goodhart-clean, no fitted/backtest-derived weights.
        "equal_capital": {p: 1.0 / n for p in pods},
        # inverse-vol (risk-parity) is an ILLUSTRATIVE analysis only — it uses in-sample vols, so it is NOT
        # sealed or forward-tracked (that would bake a backtest-fitted weighting into the live book).
        "inverse_vol": {p: inv[p] / tot for p in pods},
    }
    corr = {}
    for i, a in enumerate(pods):
        for b in pods[i + 1:]:
            corr[f"{a}~{b}"] = (round(_pearson(series[a], series[b]), 3)
                                if _pearson(series[a], series[b]) is not None else None)

    def _combine(w):
        combined = [sum(w[p] * series[p][i] for p in pods) for i in range(len(common))]
        cvol = _std(combined)
        wavg = sum(w[p] * vols[p] for p in pods)                   # vol if pods were perfectly correlated
        perf = pm._perf(combined, 1.0)
        return {"capital_weights": {p: round(w[p], 3) for p in pods},
                "sharpe": round((perf or {}).get("sharpe") or 0, 3),
                "ann_vol": round(cvol, 4),
                "max_drawdown": round((perf or {}).get("max_drawdown") or 0, 3),
                "ann_return": round((perf or {}).get("ann_return") or 0, 4),
                "decorrelation_ratio": (round(cvol / wavg, 3) if wavg > 0 else None),
                "vol_target_leverage": (round(vol_target / cvol, 2) if cvol > 0 else None)}

    schemes = {name: _combine(w) for name, w in weight_schemes.items()}
    sealed_ratio = schemes["equal_capital"]["decorrelation_ratio"]
    return {
        "ok": True, "pods": pods, "n_anchors": len(common),
        "pod_vol": {p: round(vols[p], 4) for p in pods},
        "pod_corr_matrix": corr,
        "sealed_scheme": "equal_capital",
        "schemes": schemes,
        "vol_target": vol_target,
        "decorrelation_note": ("combined vol < weighted-avg pod vol => diversification is adding value"
                               if (sealed_ratio is not None and sealed_ratio < 1.0)
                               else "pods too correlated on this universe/horizon — need orthogonal strategy TYPES"),
        "note": "The LIVE SEALED combined book uses EQUAL-CAPITAL (1/N — Goodhart-clean, no fitted weights). "
                "'inverse_vol' is an illustrative risk-parity analysis only, NOT what is sealed/forward-tracked. "
                "Leverage-to-vol is Sharpe-invariant (scales return to the target vol, adds no alpha).",
    }


def pod_admission(*, corr_to_book: float | None, standalone_sharpe: float | None,
                  crisis_hedge: bool = False, corr_max: float = 0.30, min_sharpe: float = 0.20) -> dict:
    """Principled gate for admitting a pod into the combined book (the review flagged that this was decided by
    eyeball). Diversification only pays with LOW correlation to the book AND (positive standalone alpha OR a
    crisis hedge). A zero-alpha, zero-correlation pod is REJECTED — it just dilutes the combined Sharpe. Returns
    {admit, reason}.

    Examples: sector-rotation pod (corr ~-0.16, crisis-hedge) -> ADMIT; event/PEAD pod (corr ~0.04 but ~zero
    alpha, not a hedge) -> REJECT."""
    if corr_to_book is not None and abs(corr_to_book) > corr_max:
        return {"admit": False, "reason": f"corr {corr_to_book} to the book > {corr_max} — not a diversifier"}
    has_edge = (standalone_sharpe is not None and standalone_sharpe > min_sharpe) or crisis_hedge
    if not has_edge:
        return {"admit": False,
                "reason": "low correlation but ~zero standalone alpha and not a crisis hedge -> dilutes, no lift"}
    return {"admit": True,
            "reason": "crisis-hedge diversifier" if crisis_hedge else "additive low-correlation alpha"}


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
            # Shared persist+seal tail (WRITE-ONCE commitment) — the same code path as the funds/pods.
            diag, commit = fl._persist_book(conn, anchor, model_version, label, merged, sectors, region)
    except Exception as e:
        log.warning("persist_combined_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "label": label,
            "pods": list(pods), "capital_each": round(1.0 / len(pods), 3), "alloc": "equal_capital",
            "n_positions": len(merged), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "commitment_verified": (commit or {}).get("verified"),
            "first_seal": (commit or {}).get("first_seal")}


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
        L.append(f"  [{key}] pods={d['pods']} pod_vol={d['pod_vol']}")
        L.append(f"      corr={d['pod_corr_matrix']}")
        for name, s in d["schemes"].items():
            tag = "  [SEALED LIVE]" if name == d["sealed_scheme"] else "  [illustrative]"
            L.append(f"      {name:14s}{tag} Sharpe={s['sharpe']} vol={s['ann_vol']} maxDD={s['max_drawdown']} "
                     f"decorr={s['decorrelation_ratio']} lev@{d['vol_target']}=x{s['vol_target_leverage']}")
        L.append(f"      -> {d['decorrelation_note']}")
    L.append("  NOTE: the sealed/forward-tracked combined book is EQUAL-CAPITAL (Goodhart-clean); inverse-vol is "
             "analysis only.")
    for c in o.get("caveats", []):
        L.append(f"    - {c}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    res = run(use_db="--no-db" not in sys.argv)
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
