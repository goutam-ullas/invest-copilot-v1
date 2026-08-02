# app/evals/pod_orthogonality.py
"""EQUITY-POD ORTHOGONALITY — the two measurements that decide whether an equity-selection signal belongs as a
POD (its own decorrelated book) or as a SEAT (inside the 5-seat ensemble), or neither.

The mature multi-strat benched 4 equity-selection pods (rating_drift, forensic, insider, assumption) using
corr-to-SPY — which is ~0 by construction for ANY market-neutral equity book, so it never tested independence
from the equity ENSEMBLE. This module measures the RIGHT things, generalizing the logic already in
`event_pod.backtest`:

  A) corr-to-ENSEMBLE (the POD gate): correlation of the pod's L/S BOOK returns to the ensemble BOOK returns on
     the same easy_games grid. LOW corr + book alpha -> a real diversifier -> admit as a pod.
  B) incremental IC over the ensemble (the SEAT gate, part 1): does the pod SIGNAL add rank-predictive power
     BEYOND the 5-seat ensemble (residualized, anchor-block bootstrap)? If yes -> candidate seat (part 2, the
     6-seat-vs-5-seat MDE test, lives in pod_seat_test.py / this module's seat helpers).

HORIZON: the saved grid carries only 365d realized. For a horizon-faithful read we recompute BOTH books' forward
returns at the pod's NATURAL horizon (90d/252d/365d) via `alpha_phase_a._batch_fwd_returns`. This is a
same-horizon PROXY for the actual mixed-horizon combination + n~19 anchors is underpowered — pair with the deep
per-pod evidence; the forward ledger is the arbiter. FIREWALL: deterministic pods are clean on the easy_games
2024-25 grid; the LLM `assumption` pod is handled on its own cutoff-clean path (not here). NEVER trades.

    python -m app.evals.pod_orthogonality           # decision matrix for rating_drift + forensic (+ event guard)
"""
from __future__ import annotations

import json
import logging

log = logging.getLogger(__name__)

NAME_CAP = 0.05


def _load_grid(use_db: bool = True):
    """(by_anchor, adv_by_anchor) — the saved cutoff-clean easy_games grid, exactly as event_pod.backtest sets up."""
    from . import book_backtest as bb
    rows = bb._load_saved()
    adv_by_anchor = bb._augment(rows, use_db=use_db)
    keep = [r for r in rows if all(r.get(k) is not None for k in ("mom", "sig_tornado", "sig_sellside"))]
    by_anchor: dict = {}
    for r in keep:
        by_anchor.setdefault(r["anchor"], []).append(r)
    by_anchor = {a: g for a, g in by_anchor.items() if len(g) >= 8}
    for g in by_anchor.values():
        bb._winsor_realized(g)
    return by_anchor, adv_by_anchor


def _realized_at_horizon(conn, grp, anchor: str, horizon):
    """{sym: realized return}. horizon=None -> the saved 365d `_wret` (reproduces event_pod exactly).
    Else recompute the forward return at `horizon` days (batched).

    F2: the recomputed cross-section is NO LONGER winsorized at p2/p98. This function feeds the
    POD ADMISSION GATE, so clipping outcomes here did not merely inflate a reported number — it
    decided which pods got seats, systematically under-crediting any pod whose edge lives in the
    tail. See app/evals/realized.py for the full argument and the A/B flag."""
    if horizon is None:
        return {r["sym"]: r["_wret"] for r in grp}
    from . import alpha_phase_a as pa
    from . import realized as rz
    rr = pa._batch_fwd_returns(conn, [r["sym"] for r in grp], anchor, horizon)
    b = rz.clip_bounds(list(rr.values()))
    if b:
        rr = {k: rz.clip(v, b) for k, v in rr.items()}
    return rr


def analyze_pod(pod_key: str, pod_scores_fn, *, horizon_days=None, use_db: bool = True,
                name_cap: float = NAME_CAP, n_boot: int = 800, beta_neutral: bool = False, betas_fn=None) -> dict:
    """Run BOTH measurements for one equity pod. `pod_scores_fn(conn, anchor, syms) -> {sym: signal}`. Returns
    corr-to-ensemble (A), incremental IC over the ensemble + over QV+mom (B1), the pod book's standalone perf,
    the pod_admission verdict (using the REAL corr-to-ensemble), and the per-row `_scored` list (for the 6-seat
    test). If `beta_neutral=True` and `betas_fn(conn, anchor, syms) -> {sym: β}` is given, the pod BOOK is
    additionally residualized on [1, β] (the ensemble book is left as-is) — measures corr-to-ensemble for the
    market-neutral construction. Never raises."""
    from . import book_backtest as bb
    if use_db:
        bb._ensure_env()
    from . import forward_ledger as fl
    from . import adversarial_arm as aa
    from . import portfolio_metrics as pm
    from .book_construction import book_weights
    from .combined_book import _pearson, pod_admission
    from ..db import get_engine

    by_anchor, adv_by_anchor = _load_grid(use_db)
    scored: list = []
    pod_by_a, ens_by_a = {}, {}
    try:
        with get_engine().connect() as conn:
            for a in sorted(by_anchor):
                grp = by_anchor[a]
                syms = [r["sym"] for r in grp]
                shaped = [bb._ledger_shape(r) for r in grp]
                ens = fl.ensemble_scores(shaped)                       # {sym: 5-seat ensemble score}
                realized = _realized_at_horizon(conn, grp, a, horizon_days)
                try:
                    podsc = pod_scores_fn(conn, a, syms) or {}
                except Exception as e:
                    log.warning("pod_scores_fn(%s @ %s) failed: %s", pod_key, a, e)
                    podsc = {}
                sectors = {r["sym"]: r.get("sector") for r in grp}
                for r in grp:
                    s = r["sym"]
                    if s not in podsc or s not in realized:
                        continue
                    scored.append({"sym": s, "anchor": a, "_podsig": podsc[s], "_ensemble": ens.get(s),
                                   "val": r.get("val"), "qual": r.get("qual"), "mom": r.get("mom"),
                                   "realized": realized[s]})
                betas = None
                if beta_neutral and betas_fn is not None:
                    try:
                        betas = betas_fn(conn, a, syms) or None
                    except Exception:
                        betas = None
                pod_w = book_weights({s: podsc[s] for s in podsc if s in realized}, sectors,
                                     adv=adv_by_anchor.get(a), book_type="ls", name_cap=name_cap,
                                     betas=betas, beta_neutral=bool(beta_neutral and betas))
                ens_w = book_weights({s: ens[s] for s in ens if s in realized}, sectors,
                                     adv=adv_by_anchor.get(a), book_type="ls", name_cap=name_cap)
                if pod_w:
                    pod_by_a[a] = sum(w * realized.get(s, 0.0) for s, w in pod_w.items())
                if ens_w:
                    ens_by_a[a] = sum(w * realized.get(s, 0.0) for s, w in ens_w.items())
    except Exception as e:
        log.warning("analyze_pod(%s) failed: %s", pod_key, e)
        return {"pod": pod_key, "ok": False, "error": str(e)}

    inc_ens = aa._incremental_ci([r for r in scored if r.get("_ensemble") is not None],
                                 "_podsig", ["_ensemble"], n_boot=n_boot)
    inc_qvm = aa._incremental_ci([r for r in scored if all(r.get(k) is not None for k in ("val", "qual", "mom"))],
                                 "_podsig", ["val", "qual", "mom"], n_boot=n_boot)
    common = sorted(set(pod_by_a) & set(ens_by_a))
    pod_ret = [pod_by_a[a] for a in common]; ens_ret = [ens_by_a[a] for a in common]
    corr = _pearson(pod_ret, ens_ret) if len(common) >= 3 else None
    pod_perf = pm._perf(pod_ret, 1.0) if len(pod_ret) >= 3 else {}
    adm = pod_admission(corr_to_book=corr, standalone_sharpe=(pod_perf or {}).get("sharpe"))
    return {"pod": pod_key, "ok": True, "horizon_days": horizon_days, "n_scored": len(scored),
            "n_anchors": len(common),
            "corr_to_ensemble": (round(corr, 3) if corr is not None else None),
            "pod_book_sharpe": round((pod_perf or {}).get("sharpe") or 0, 3),
            "incremental_over_ensemble": inc_ens, "incremental_over_qv_mom": inc_qvm,
            "admission": adm, "_scored": scored}


def seat_test(pod_key: str, pod_scores_fn, *, horizon_days=None, use_db: bool = True,
              name_cap: float = NAME_CAP) -> dict:
    """The SEAT gate, part 2: does a 6-seat 1/N ensemble (5 seats + this pod signal) BEAT the 5-seat ensemble?
    Per anchor, build the 5-seat book AND the 6-seat book (`ensemble_scores_plus`) on the SAME shaped rows, take
    the paired per-anchor return difference (6-seat − 5-seat), and run the MDE-bearing CIRCULAR BLOCK bootstrap
    (`book_backtest._anchor_block_ci`, block from the pod's own horizon). Add as a seat ONLY if the mean diff is
    positive AND clears the MDE.

    F5 NOTE (2026-07-31): the bootstrap this gate depends on used to resample anchors INDEPENDENTLY while calling
    itself a block bootstrap, so on the easy_games grid (roughly monthly anchors) a 365d-horizon seat test carried
    an SE ~sqrt(12) too small. Every seat/pod admission decided before this date was made against an
    anti-conservative bar and must be re-run — see docs/forecasting/adversarial-review-quant-stack-v1.md F5.
    Never raises."""
    from . import book_backtest as bb
    if use_db:
        bb._ensure_env()
    from . import forward_ledger as fl
    from .book_construction import book_weights
    from ..db import get_engine

    by_anchor, adv_by_anchor = _load_grid(use_db)
    diffs, n5, n6 = [], 0, 0
    try:
        with get_engine().connect() as conn:
            for a in sorted(by_anchor):
                grp = by_anchor[a]
                syms = [r["sym"] for r in grp]
                shaped = [bb._ledger_shape(r) for r in grp]
                realized = _realized_at_horizon(conn, grp, a, horizon_days)
                try:
                    podsc = pod_scores_fn(conn, a, syms) or {}
                except Exception:
                    podsc = {}
                for g in shaped:
                    g["_podsig"] = podsc.get(g.get("symbol"))          # None where the pod has no data
                sectors = {r["sym"]: r.get("sector") for r in grp}
                ens5 = fl.ensemble_scores(shaped, annotate=True)
                ens6 = fl.ensemble_scores_plus(shaped, "_podsig")
                w5 = book_weights({s: ens5[s] for s in ens5 if s in realized}, sectors,
                                  adv=adv_by_anchor.get(a), book_type="ls", name_cap=name_cap)
                w6 = book_weights({s: ens6[s] for s in ens6 if s in realized}, sectors,
                                  adv=adv_by_anchor.get(a), book_type="ls", name_cap=name_cap)
                if not (w5 and w6):
                    continue
                r5 = sum(w * realized.get(s, 0.0) for s, w in w5.items()); n5 += 1
                r6 = sum(w * realized.get(s, 0.0) for s, w in w6.items()); n6 += 1
                diffs.append(r6 - r5)
    except Exception as e:
        log.warning("seat_test(%s) failed: %s", pod_key, e)
        return {"pod": pod_key, "ok": False, "error": str(e)}
    # horizon_days=None means the saved 365d realized; the easy_games grid is ~monthly.
    blk = bb.block_for(horizon_days or 365, 30)
    ci = bb._anchor_block_ci(diffs, block=blk) if len(diffs) >= 4 else None
    clears = bool(ci and ci["point"] > 0 and ci["point"] > ci["mde_80pw"])
    return {"pod": pod_key, "ok": True, "horizon_days": horizon_days, "n_anchors": len(diffs),
            "six_minus_five": ci, "clears_mde": clears,
            "verdict": ("ADD_SEAT" if clears else "no — 6-seat does not beat 5-seat above the MDE")}


# ---------------------------------------------------------------------------
# Pod scorer adapters -> the uniform (conn, anchor, syms) -> {sym: score} shape
# ---------------------------------------------------------------------------

def _forensic_scorer():
    from . import forensic_pod as fp
    return lambda conn, anchor, syms: fp.forensic_scores(conn, anchor, syms)


def _insider_scorer():
    from . import insider_pod as ip
    return lambda conn, anchor, syms: ip.insider_scores(conn, anchor, syms)


def _rating_drift_scorer(conn):
    """Pre-loads the rating panel once (it's a full-table read); scores buy_share drift for the anchor's month."""
    from . import revision_pod as rv
    panel = rv._load_rating_panel(conn)
    def _score(_conn, anchor, syms):
        ym = str(anchor)[:7]
        out = {}
        for s in syms:
            v = rv.revision_score(panel.get(s, {}), ym)
            if v is not None:
                out[s] = v
        return out
    return _score


def _event_scorer():
    """The PEAD scorer — used only as the DIVERGENCE GUARD (reproduce event_pod.backtest's own numbers)."""
    from . import event_pod as ep
    return lambda conn, anchor, syms: ep.event_scores(conn, anchor, syms)


EQUITY_PODS = {
    # pod_key: (scorer_factory, horizon_days)
    "rating_drift": ("rating", 90),
    "forensic": ("forensic", 252),
    "insider": ("insider", 90),
}


def run(*, use_db: bool = True, pods=("rating_drift", "forensic"), guard: bool = True) -> dict:
    """Decision-matrix driver. Runs the two measurements for the requested equity pods on the easy_games grid.
    (assumption is firewall-limited -> its own cutoff path; insider is gated on the Fly crawl.) Never raises."""
    from . import book_backtest as bb
    if use_db:
        bb._ensure_env()
    from ..db import get_engine
    out: dict = {"test": "pod_orthogonality", "pods": {}}
    # build the rating-drift scorer once (needs a conn for the panel preload)
    scorers = {}
    with get_engine().connect() as conn:
        if "rating_drift" in pods:
            scorers["rating_drift"] = _rating_drift_scorer(conn)
    if "forensic" in pods:
        scorers["forensic"] = _forensic_scorer()
    if "insider" in pods:
        scorers["insider"] = _insider_scorer()
    if guard:
        scorers["_event_guard"] = _event_scorer()

    horizons = {"rating_drift": 90, "forensic": 252, "insider": 90, "_event_guard": None}
    for key, fn in scorers.items():
        res = analyze_pod(key, fn, horizon_days=horizons.get(key), use_db=use_db)
        res.pop("_scored", None)     # keep the summary compact for the top-level report
        out["pods"][key] = res
        log.info("pod_orthogonality %s: %s", key, json.dumps({k: res.get(k) for k in
                 ("corr_to_ensemble", "pod_book_sharpe", "incremental_over_ensemble", "admission")}, default=str))
    return out


def _summary(o) -> str:
    L = ["POD ORTHOGONALITY (corr-to-ensemble = the POD gate; incremental IC = the SEAT gate):"]
    for key, r in o["pods"].items():
        if not r.get("ok"):
            L.append(f"  {key:14s} ERROR {r.get('error')}"); continue
        inc = r.get("incremental_over_ensemble") or {}
        adm = r.get("admission") or {}
        L.append(f"  {key:14s} n_anch={r['n_anchors']:2d} corr_to_ens={r['corr_to_ensemble']} "
                 f"pod_sharpe={r['pod_book_sharpe']} | incrIC_over_ens point={inc.get('point')} "
                 f"CI[{inc.get('p5')},{inc.get('p95')}] frac>0={inc.get('frac_gt_0')} | admit={adm.get('admit')}")
    L.append("  READ: admit as POD if corr_to_ens LOW (<0.30) + pod alpha; candidate SEAT if incrIC_over_ens "
             "CI clears 0. The _event_guard row should match event_pod.backtest's own numbers.")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    res = run(use_db="--no-db" not in sys.argv)
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
