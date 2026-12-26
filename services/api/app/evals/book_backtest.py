# app/evals/book_backtest.py
"""FALSIFICATION backtest of the PORTFOLIO-CONSTRUCTION layer (book_construction) on the historical easy_games
grid. CUTOFF-CLEAN gpt-4o components ONLY (the saved `aa_c2_rows.json.gz` rows + deterministic seat recompute) —
the Claude-Opus/frontier arm is FIREWALLED out of any 2024-25 return backtest (contamination).

WHAT THIS TESTS — read carefully, it is a narrow claim:
  NOT "is the ensemble alpha real" — that is IN-SAMPLE + single-regime (2024-25) and is the FORWARD LEDGER's job
  (the ONLY public arbiter). This backtest answers a construction-engineering question:
    "Does the construction layer TRANSLATE the cross-sectional ensemble score into a deployable book without
     manufacturing phantom Sharpe, and does the alpha survive caps / turnover / capacity / cost — and how does
     it compare, net, to the QV+momentum spine sub-book and to the equal-weight universe (market proxy)?"
  Every number here is IN-SAMPLE and NOT publishable as performance. Anchors are monthly with a 365d hold ->
  HEAVILY OVERLAPPING -> conventional t-stats are inflated; we report anchor-block bootstrap CIs + an MDE so the
  overlap/low-n reality is visible, not hidden.

Reuses: forward_ledger.ensemble_scores / spine_scores (ONE scoring code path), book_construction (the layer under
test), portfolio_metrics._perf (Sharpe/Sortino/maxDD/Calmar/IR/alpha), qv_capacity._adv/_capacity (ADV +
sqrt-impact AUM sweep), det_levers.tornado_span/sellside_momentum + assumption_formation._pit_momentum (the two
seats not in the saved rows), alpha_phase_a._spearman (score IC).

    python -m app.evals.book_backtest                 # full scorecard (needs DB for the seat/ADV/sector recompute)
    python -m app.evals.book_backtest --no-db         # smoke on saved seats only (degraded ensemble; pipeline check)
"""
from __future__ import annotations

import gzip
import json
import logging
import math
import os
import random
from collections import defaultdict

log = logging.getLogger(__name__)

_ROWS_GZ = os.path.join(os.path.dirname(__file__), "results", "aa_c2_rows.json.gz")
_AUG_CACHE = "/tmp/book_bt_aug.json"
# candidate .env locations for the fresh-worktree case (NEON not already in the environment). On any deployed
# env / normal checkout NEON_CONN_STR is set and this is a no-op. Must run BEFORE any import of app.core.config
# (settings caches NEON_CONN_STR at class-definition time).
_ENV_CANDIDATES = ("${PROJECT_ROOT}/services/.env",
                   os.path.expanduser("~/Developer/invest-copilot-v1/services/.env"))
COST_BPS = (0.0, 10.0, 20.0)
AUMS = (5e7, 2.5e8, 1e9, 5e9, 2.5e10)
RETURN_WINSOR = 0.02


def _ensure_env() -> None:
    """Load NEON_CONN_STR (and the API keys) from a repo .env ONLY if not already in the environment. Must be
    called before any app.core.config import. No-op when the env is already populated (deployed / normal run)."""
    if os.getenv("NEON_CONN_STR"):
        return
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    for p in _ENV_CANDIDATES:
        if os.path.exists(p):
            load_dotenv(p)
            if os.getenv("NEON_CONN_STR"):
                return


def _load_saved():
    rows = json.load(gzip.open(_ROWS_GZ))
    return [r for r in rows if r.get("val") is not None and r.get("qual") is not None
            and r.get("realized") is not None]


def _augment(rows, *, use_db: bool) -> dict:
    """Add mom / sig_tornado / sig_sellside / sector to each row (the 3 seats + sector not in the saved rows) and
    return {anchor: {ticker: adv}}. Cached to /tmp so re-runs are instant. use_db=False -> a degraded smoke
    (mom/tornado/sellside=0, sector synthetic) that only exercises the PIPELINE, not the real ensemble."""
    if os.path.exists(_AUG_CACHE):
        cache = json.load(open(_AUG_CACHE))
        aug = {(a["sym"], a["anchor"]): a for a in cache["rows"]}
        for r in rows:
            a = aug.get((r["sym"], r["anchor"]))
            if a:
                r.update({k: a.get(k) for k in ("mom", "sig_tornado", "sig_sellside", "layer_a", "sector")})
        return {a: dict(m) for a, m in cache["adv"].items()}
    if not use_db:
        for i, r in enumerate(rows):
            r["mom"] = 0.0; r["sig_tornado"] = 0.0; r["sig_sellside"] = 0.0; r["layer_a"] = 0.0
            r["sector"] = f"SEC{i % 8}"
        return {}
    _ensure_env()  # NEON_CONN_STR (never printed); no-op if already set
    from sqlalchemy import text
    from ..db import get_engine
    from . import assumption_formation as af
    from . import det_levers as dl
    from . import qv_capacity as qc
    eng = get_engine()
    adv_by_anchor: dict = {}
    sectors: dict = {}
    with eng.connect() as conn:
        anchors = sorted({r["anchor"] for r in rows})
        for a in anchors:
            try:
                adv_by_anchor[a] = qc._adv(conn, a)
            except Exception:
                conn.rollback(); adv_by_anchor[a] = {}
        for sym in sorted({r["sym"] for r in rows}):
            try:
                row = conn.execute(text("SELECT sector FROM sharadar_tickers WHERE ticker=:t AND sector IS NOT NULL "
                                        "LIMIT 1"), {"t": sym}).fetchone()
                sectors[sym] = (row[0] if row else None)
            except Exception:
                conn.rollback(); sectors[sym] = None
        for i, r in enumerate(rows):
            try:
                r["mom"] = af._pit_momentum(conn, r["sym"], r["anchor"])
                r["sig_tornado"] = dl.tornado_span(conn, r["sym"], r["anchor"])
                r["sig_sellside"] = dl.sellside_momentum(conn, r["sym"], r["anchor"])
                r["layer_a"] = af._pit_layer_a(conn, r["sym"], r["anchor"])  # macro overlay (Defensive fund)
            except Exception:
                conn.rollback()
                for k in ("mom", "sig_tornado", "sig_sellside", "layer_a"):
                    r[k] = r.get(k)
            r["sector"] = sectors.get(r["sym"])
            if i % 50 == 0:
                open("/tmp/book_bt.sum", "w").write(f"augment {i}/{len(rows)}")
    json.dump({"rows": [{k: r.get(k) for k in ("sym", "anchor", "mom", "sig_tornado", "sig_sellside",
                                               "layer_a", "sector")} for r in rows],
               "adv": adv_by_anchor}, open(_AUG_CACHE, "w"), default=str)
    return adv_by_anchor


def _ledger_shape(r) -> dict:
    """Map a saved backtest row onto the ledger component shape ensemble_scores/spine_scores expect. Dispersion
    in the saved rows is the scalar `sig_adv_disagree` -> feed it as bull_div with bear_div 0 so the uncertainty
    seat = sig_adv_disagree (identical to how det_levers uses it)."""
    # OUTPUT keys = the renamed ledger-component names (what ensemble_scores/fund_scores read); INPUT r.get(...)
    # keys stay as the frozen saved-row / augment names (aa_c2_rows.json.gz + book_backtest._augment).
    return {"symbol": r["sym"], "value": r.get("val"), "quality": r.get("qual"), "momentum": r.get("mom"),
            "assumption_value_gap": r.get("sig_ev_div"), "beat_logodds": r.get("sig_lp_logit"),
            "bull_case_gap": r.get("sig_adv_disagree"), "bear_case_gap": 0.0,
            "dcf_sensitivity_span": r.get("sig_tornado"), "sellside_revision_momentum": r.get("sig_sellside"),
            "llm_holistic_read": r.get("sig_base"), "macro_regime_tilt": r.get("layer_a")}


def _winsor_realized(grp):
    """Set `_wret` from `realized`. NO LONGER clips by default (F2).

    This used to winsorize the realized cross-section at p2/p98 and describe it as "MANDATORY
    spine discipline — survivorship-free / mid-cap fat tails otherwise flip L/S signs". The
    stated justification is the tell: if trimming the outcome distribution is what keeps the L/S
    sign stable, the sign was being produced by the trim rather than by the signal. The
    percentiles of the FORWARD return cross-section are not knowable at trade time, so no book
    could have earned the trimmed return.

    This is the highest-traffic of the F2 sites — `book_backtest.run`, `event_pod.backtest`, and
    `pod_orthogonality._load_grid` all reach it, so the POD ADMISSION GATE was clipping outcomes
    through this path as well as through `_realized_at_horizon`. Fat tails are a real problem;
    the implementable answers are the per-name cap and vol-scaled sizing that
    `book_construction` already applies, not editing the outcome.

    Keeps the `_wret` key so every downstream reader is unchanged. See app/evals/realized.py."""
    from . import realized as rz
    vals = [g["realized"] for g in grp]
    b = rz.clip_bounds(vals, RETURN_WINSOR)
    for i, g in enumerate(grp):
        g["_wret"] = rz.clip(vals[i], b)


def _books_over_grid(by_anchor, *, which: str, book_type: str, adv_by_anchor, name_cap, sector_cap,
                     turnover_budget, capacity_frac):
    """Construct the book at each anchor (ensemble or spine score), hold to 365d, return per-anchor
    (realized book return, weight map) + the turnover series. Prev book threads through for turnover control."""
    from . import forward_ledger as fl
    from .book_construction import book_weights, _one_way_turnover
    detail = {}
    turns = []
    prev = {}
    for a in sorted(by_anchor):
        grp = by_anchor[a]
        shaped = [_ledger_shape(r) for r in grp]
        scores = fl.ensemble_scores(shaped) if which == "ensemble" else fl.spine_scores(shaped)
        sectors = {r["sym"]: r.get("sector") for r in grp}
        realized = {r["sym"]: r["_wret"] for r in grp}
        w = book_weights(scores, sectors, adv=adv_by_anchor.get(a), prev=prev, book_type=book_type,
                         name_cap=name_cap, sector_cap=sector_cap, turnover_budget=turnover_budget,
                         capacity_frac=capacity_frac)
        if not w:
            continue
        ret = sum(wt * realized.get(s, 0.0) for s, wt in w.items())
        detail[a] = (ret, w)
        turns.append(_one_way_turnover(w, prev))
        prev = w
    return detail, turns


def _series(detail):
    return [detail[a][0] for a in sorted(detail)]


def _net_series(detail, turns, cost_bps):
    cost = cost_bps / 10000.0
    rets = [detail[a][0] for a in sorted(detail)]
    return [r - cost * t for r, t in zip(rets, turns)]


def block_for(horizon_days, anchor_spacing_days: int = 30) -> int:
    """How many consecutive anchors share a return window — the dependence length the CI must
    resample in one piece. Monthly anchors x 365d holds -> 12; monthly x 90d -> 3; a
    non-overlapping design -> 1 (which degenerates the block bootstrap back to iid).

    This is the parameter whose absence made `_anchor_block_ci` an iid bootstrap wearing a
    block bootstrap's name (F5). It has to be supplied by the caller because only the caller
    knows the horizon and the anchor grid."""
    if not horizon_days or horizon_days <= 0:
        return 1
    return max(1, math.ceil(float(horizon_days) / float(anchor_spacing_days or 30)))


def _anchor_block_ci(diffs, n_boot=2000, seed=17, block: int = 1):
    """CIRCULAR BLOCK bootstrap of the mean of a paired per-anchor difference series.

    Returns point/p5/p50/p95 + frac>0 + the MDE (min |mean| detectable at ~80% power,
    two-sided 5%) ~ 2.8*SE, and the `block` it used.

    WHY A BLOCK: with monthly anchors and a 365d hold, adjacent diffs share ~11/12 of their
    return window. Resampling anchors INDEPENDENTLY (what this function used to do) destroys
    that dependence in the resample and reproduces the naive iid SE `sd/sqrt(n)` exactly — so
    the CI corrected nothing while its name and docstring claimed it did, and every
    `clears_mde` admission built on it was anti-conservative by roughly sqrt(block). Sampling
    CONTIGUOUS runs of length `block` preserves the serial dependence, which is what makes the
    spread of the bootstrap means an honest standard error.

    `se` is now the bootstrap SD of the resampled means (the estimator's own dispersion), NOT
    the closed-form iid formula — that is what lets it respond to `block` at all. At block=1
    it degenerates back to ~sd/sqrt(n), which is the check that the correction is a real
    function of the dependence length rather than a constant fudge factor.

    Use `block_for(horizon_days, anchor_spacing_days)` to derive the block; block=1 is only
    correct for a genuinely non-overlapping design."""
    if len(diffs) < 4:
        return None
    n = len(diffs)
    block = max(1, min(int(block or 1), n))
    rnd = random.Random(seed)
    n_blocks = math.ceil(n / block)
    means = []
    for _ in range(n_boot):
        s = []
        for _ in range(n_blocks):
            start = rnd.randrange(n)
            for j in range(block):
                s.append(diffs[(start + j) % n])      # circular: every index equally likely
        s = s[:n]
        means.append(sum(s) / n)
    means.sort()
    point = sum(diffs) / n
    mb = sum(means) / n_boot
    se = (sum((m - mb) ** 2 for m in means) / (n_boot - 1)) ** 0.5
    eff_n = (n / block) if block > 1 else n
    return {"point": round(point, 5), "p5": round(means[int(0.05 * n_boot)], 5),
            "p50": round(means[n_boot // 2], 5), "p95": round(means[int(0.95 * n_boot)], 5),
            "frac_gt_0": round(sum(1 for m in means if m > 0) / n_boot, 3),
            "se": round(se, 5), "mde_80pw": round(2.8 * se, 5), "n_anchors": n,
            "block": block, "effective_n": round(eff_n, 1)}


def run(*, use_db: bool = True, name_cap=None, sector_cap=None, turnover_budget=None, capacity_frac=None) -> dict:
    """Full construction-soundness scorecard. Never raises."""
    if use_db:
        _ensure_env()  # before ANY app.core.config import below (settings caches NEON_CONN_STR at class-def)
    import app.evals.book_construction as bc
    from . import forward_ledger as fl
    from . import portfolio_metrics as pm
    from . import alpha_phase_a as pa
    name_cap = bc.NAME_CAP if name_cap is None else name_cap
    sector_cap = bc.SECTOR_CAP if sector_cap is None else sector_cap
    turnover_budget = bc.TURNOVER_BUDGET if turnover_budget is None else turnover_budget
    capacity_frac = bc.CAPACITY_FRAC if capacity_frac is None else capacity_frac

    rows = _load_saved()
    adv_by_anchor = _augment(rows, use_db=use_db)
    # keep rows with all 3 recomputed seats present (fair combination set, matching det_levers.ensemble)
    keep = [r for r in rows if all(r.get(k) is not None for k in ("mom", "sig_tornado", "sig_sellside"))]
    by_anchor = defaultdict(list)
    for r in keep:
        by_anchor[r["anchor"]].append(r)
    by_anchor = {a: g for a, g in by_anchor.items() if len(g) >= 8}
    for a, g in by_anchor.items():
        _winsor_realized(g)
    ppy = 1.0  # 365d hold -> 1 period/yr (overlapping monthly anchors; ann via ppy=1 is conservative)

    # score-level ICs (context): ensemble vs spine vs the 3 alpha seats, orth-to-QV handled elsewhere
    ens_ic_xs, ens_ic_ys, sp_ic_xs, sp_ic_ys = [], [], [], []
    for a, grp in by_anchor.items():
        shaped = [_ledger_shape(r) for r in grp]
        es = fl.ensemble_scores(shaped); ss = fl.spine_scores(shaped)
        for r in grp:
            ens_ic_xs.append(es[r["sym"]]); ens_ic_ys.append(r["_wret"])
            sp_ic_xs.append(ss[r["sym"]]); sp_ic_ys.append(r["_wret"])
    score_ic = {"ensemble_pooled_ic": round(pa._spearman(ens_ic_xs, ens_ic_ys) or 0, 4),
                "spine_pooled_ic": round(pa._spearman(sp_ic_xs, sp_ic_ys) or 0, 4)}

    out = {"test": "book_backtest", "use_db": use_db, "n_rows_kept": len(keep),
           "n_anchors": len(by_anchor), "avg_names_per_anchor": round(len(keep) / max(1, len(by_anchor)), 1),
           "params": {"name_cap": name_cap, "sector_cap": sector_cap,
                      "turnover_budget": turnover_budget, "capacity_frac": capacity_frac},
           "score_ic": score_ic, "books": {}, "capacity_aum_sweep": {}, "ensemble_minus_spine": {},
           "caveats": ["IN-SAMPLE 2024-25 single-regime; NOT a performance claim (forward ledger is the arbiter).",
                       "Monthly anchors x 365d hold => heavily overlapping => t-stats inflated. The CI/MDE now "
                       "correct for this with a circular BLOCK bootstrap (block=12); before 2026-07-31 they did "
                       "not (F5) and every clears_mde verdict was anti-conservative by ~sqrt(12).",
                       "Market proxy = equal-weight cohort (easy_games), not the literal S&P (ETFs absent from sharadar_sep).",
                       "Sectors are static (current), not PIT — a mild pipeline-wide leak; GICS reassignments are rare."]}

    detail_cache = {}
    for book_type in ("ls", "long_only"):
        for which in ("ensemble", "spine"):
            detail, turns = _books_over_grid(by_anchor, which=which, book_type=book_type,
                                             adv_by_anchor=adv_by_anchor, name_cap=name_cap,
                                             sector_cap=sector_cap, turnover_budget=turnover_budget,
                                             capacity_frac=capacity_frac)
            detail_cache[(book_type, which)] = (detail, turns)
            bench = None
            if book_type == "long_only":
                bench = [sum(g["_wret"] for g in by_anchor[a]) / len(by_anchor[a]) for a in sorted(detail)]
            block = {"n_rebalances": len(detail), "avg_turnover": round(sum(turns) / len(turns), 4) if turns else None}
            for cb in COST_BPS:
                block[f"net_{int(cb)}bps"] = pm._perf(_net_series(detail, turns, cb), ppy, benchmark=bench)
            out["books"][f"{book_type}:{which}"] = block

    # capacity AUM sweep on the L/S ensemble book (sqrt market-impact from real ADV)
    if use_db and adv_by_anchor:
        from . import qv_capacity as qc
        det = detail_cache[("ls", "ensemble")][0]
        for aum in AUMS:
            out["capacity_aum_sweep"][f"${aum:.0e}"] = qc._capacity(det, adv_by_anchor, aum)

    # THE attribution: ensemble book MINUS spine book, per-anchor paired difference (net 10bps) + bootstrap CI + MDE
    for book_type in ("ls", "long_only"):
        det_e, turn_e = detail_cache[(book_type, "ensemble")]
        det_s, turn_s = detail_cache[(book_type, "spine")]
        common = sorted(set(det_e) & set(det_s))
        e_net = {a: det_e[a][0] for a in common}
        s_net = {a: det_s[a][0] for a in common}
        # net-of-10bps per anchor for the paired diff
        te = dict(zip(sorted(det_e), turn_e)); ts = dict(zip(sorted(det_s), turn_s))
        diffs = [(e_net[a] - 0.001 * te.get(a, 0)) - (s_net[a] - 0.001 * ts.get(a, 0)) for a in common]
        # 365d hold on monthly anchors -> 12 consecutive anchors share a return window (F5).
        ci = _anchor_block_ci(diffs, block=block_for(365, 30))
        ep = pm._perf([e_net[a] for a in common], ppy)
        spp = pm._perf([s_net[a] for a in common], ppy)
        out["ensemble_minus_spine"][book_type] = {
            "ensemble_sharpe": (ep or {}).get("sharpe"), "spine_sharpe": (spp or {}).get("sharpe"),
            "per_anchor_return_diff": ci,
            "reading": ("increment over spine clears the MDE" if (ci and ci["mde_80pw"] < abs(ci["point"]))
                        else "increment within noise at this n (expected in-sample; forward ledger arbitrates)")}
    return out


def _summary(o) -> str:
    L = [f"BOOK BACKTEST (use_db={o['use_db']}): anchors={o['n_anchors']} rows={o['n_rows_kept']} "
         f"avg_names/anchor={o['avg_names_per_anchor']}",
         f"  params: {o['params']}",
         f"  score IC (pooled, in-sample): ensemble={o['score_ic']['ensemble_pooled_ic']} spine={o['score_ic']['spine_pooled_ic']}",
         "  book                     net10bps: Sharpe / maxDD / turnover"]
    for k, b in o["books"].items():
        p = b.get("net_10bps") or {}
        L.append(f"    {k:22s} {str(round(p.get('sharpe') or 0,3)):>7} / "
                 f"{str(round(p.get('max_drawdown') or 0,3)):>7} / {b.get('avg_turnover')}")
    if o["capacity_aum_sweep"]:
        L.append("  capacity AUM sweep (L/S ensemble, sqrt-impact): " +
                 ", ".join(f"{k}:Sh={round((v or {}).get('sharpe') or 0,2)}" for k, v in o["capacity_aum_sweep"].items()))
    L.append("  ENSEMBLE - SPINE (the alpha-seat increment, net 10bps):")
    for bt, d in o["ensemble_minus_spine"].items():
        ci = d["per_anchor_return_diff"] or {}
        L.append(f"    {bt:10s} ens Sh={round(d['ensemble_sharpe'] or 0,3)} spine Sh={round(d['spine_sharpe'] or 0,3)} | "
                 f"Δret point={ci.get('point')} CI[{ci.get('p5')},{ci.get('p95')}] frac>0={ci.get('frac_gt_0')} "
                 f"MDE={ci.get('mde_80pw')} -> {d['reading']}")
    L += ["  CAVEATS:"] + [f"    - {c}" for c in o["caveats"]]
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    use_db = "--no-db" not in sys.argv
    res = run(use_db=use_db)
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
