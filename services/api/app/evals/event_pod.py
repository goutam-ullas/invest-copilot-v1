# app/evals/event_pod.py
"""EVENT-DRIVEN pod — post-earnings-announcement drift (PEAD).

A genuinely ORTHOGONAL strategy pod for the multi-strat book: underreaction to earnings surprises is a distinct
inefficiency from value/quality/momentum, empirically incremental to them (PEAD is decayed-but-alive and persists
in under-covered names = our mid-caps). DETERMINISTIC + PIT (from `earnings_actuals.reported_at`) — no LLM
memorization firewall, so a historical backfill IS a clean backtest.

Plugs into the SAME pod harness as the funds: a PIT signal {symbol: score} -> book_construction.book_weights ->
paper_book_positions (book_type='event_pead') -> write-once sealed + forward-ledgered -> aggregated by
combined_book. Adding this pod = this one scorer + register; the plumbing is reused.

SIGNAL: the signed, time-decayed most-recent earnings surprise reported within the drift window before the anchor
(long recent beats, short recent misses; weight fades to 0 over the window). Names with no earnings in the window
carry NO active drift signal (excluded from the book). This is the classic PEAD construction; SUE-standardization
(surprise / trailing surprise-vol) is a noted refinement.

NEVER trades or moves money — target weights + sealed predictions only.

    python -m app.evals.event_pod backtest      # orthogonality-to-ensemble + L/S book (needs DB)
    python -m app.evals.event_pod snapshot       # persist + seal today's event book (free — reads earnings_actuals)
"""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta

from sqlalchemy import text

log = logging.getLogger(__name__)

DRIFT_WINDOW_DAYS = 90
SURPRISE_CAP = 50.0  # percent — winsorize huge small-EPS surprises before the cross-sectional z


def event_score(conn, sym: str, anchor: str, *, drift_window_days: int = DRIFT_WINDOW_DAYS,
                surprise_cap: float = SURPRISE_CAP, standardize: bool = False, n_hist: int = 8) -> float | None:
    """PEAD signal: signed, linearly-decayed most-recent earnings surprise reported in
    [anchor - drift_window, anchor]. PIT via reported_at <= anchor. None when no earnings fell in the window.

    standardize=True -> SUE: divide the surprise by the name's OWN trailing surprise volatility (std of the prior
    `n_hist` quarters' surprises, reported before this one). The documented-robust PEAD form — it normalizes for
    the fact that a 5% surprise means very different things for a stable vs a volatile earner. Falls back to raw
    when <3 prior surprises. Never raises."""
    lo = (date.fromisoformat(anchor) - timedelta(days=drift_window_days)).isoformat()
    try:
        row = conn.execute(text("""
            SELECT surprise_pct, actual_eps, estimated_eps, CAST(reported_at AS text) AS rat, period_end
              FROM earnings_actuals
             WHERE symbol = :s AND reported_at IS NOT NULL
               AND CAST(reported_at AS text) <= :a AND CAST(reported_at AS text) >= :lo
             ORDER BY reported_at DESC LIMIT 1
        """), {"s": sym.upper(), "a": anchor, "lo": lo}).fetchone()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return None
    if not row:
        return None
    sp, ae, ee, rat, pe = row

    def _surprise(sp_, ae_, ee_):
        if sp_ is not None:
            try:
                return float(sp_)
            except (TypeError, ValueError):
                pass
        if ae_ is not None and ee_ is not None:
            try:
                ee_f = float(ee_)
                return (float(ae_) - ee_f) / abs(ee_f) * 100.0 if ee_f != 0 else None
            except (TypeError, ValueError):
                pass
        return None

    s = _surprise(sp, ae, ee)
    if s is None:
        return None
    if standardize:                                    # SUE: normalize by the name's own trailing surprise vol
        try:
            hist = conn.execute(text("""
                SELECT surprise_pct, actual_eps, estimated_eps FROM earnings_actuals
                 WHERE symbol=:s AND period_end < :pe AND reported_at IS NOT NULL
                 ORDER BY period_end DESC LIMIT :n"""),
                {"s": sym.upper(), "pe": pe, "n": n_hist}).fetchall()
        except Exception:
            conn.rollback(); hist = []
        vals = [x for x in (_surprise(h[0], h[1], h[2]) for h in hist) if x is not None]
        if len(vals) >= 3:
            mu = sum(vals) / len(vals)
            sd = (sum((x - mu) ** 2 for x in vals) / len(vals)) ** 0.5
            if sd > 1e-6:
                s = (s - mu) / sd                       # standardized surprise (SUE); leave raw if degenerate
                surprise_cap = 5.0                       # SUE is in std units -> tighter winsor
    s = max(-surprise_cap, min(surprise_cap, s))       # winsorize
    try:
        days = (date.fromisoformat(anchor) - date.fromisoformat(str(rat)[:10])).days
    except Exception:
        days = 0
    decay = max(0.0, 1.0 - days / float(drift_window_days))   # fresh report ~1, edge-of-window ~0
    return s * decay


def announcement_reaction(conn, sym: str, anchor: str, *, drift_window_days: int = DRIFT_WINDOW_DAYS,
                          pre_days: int = 1, post_days: int = 2, cap: float = 0.30) -> float | None:
    """RETURN-based earnings signal: the stock's price REACTION around its most-recent earnings report within the
    drift window — return from close(report - pre_days) to close(report + post_days), decayed. The market's
    reaction to the print is often a stronger drift predictor than the accounting surprise itself.

    STRICT PIT: returns None if the reaction window extends past the anchor (report + post_days > anchor) — using
    post-report prices that don't exist yet at the anchor would be look-ahead. None also when no earnings in the
    window or prices missing. Never raises."""
    from . import alpha_phase_a as pa
    ad = date.fromisoformat(anchor)
    lo = (ad - timedelta(days=drift_window_days)).isoformat()
    try:
        row = conn.execute(text("""
            SELECT CAST(reported_at AS text) AS rat FROM earnings_actuals
             WHERE symbol=:s AND reported_at IS NOT NULL
               AND CAST(reported_at AS text) <= :a AND CAST(reported_at AS text) >= :lo
             ORDER BY reported_at DESC LIMIT 1"""),
            {"s": sym.upper(), "a": anchor, "lo": lo}).fetchone()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return None
    if not row:
        return None
    try:
        rd = date.fromisoformat(str(row[0])[:10])
    except Exception:
        return None
    if (rd + timedelta(days=post_days)) > ad:            # reaction not fully observed at the anchor -> PIT drop
        return None
    p_pre = pa._price_asof(conn, sym, (rd - timedelta(days=pre_days)).isoformat())
    p_post = pa._price_asof(conn, sym, (rd + timedelta(days=post_days)).isoformat())
    if not (p_pre and p_post and p_pre > 0):
        return None
    reaction = max(-cap, min(cap, p_post / p_pre - 1.0))
    decay = max(0.0, 1.0 - (ad - rd).days / float(drift_window_days))
    return reaction * decay


def event_scores(conn, anchor: str, syms, **kw) -> dict:
    """Cross-section {symbol: event_score} for `syms` at `anchor` (drops names with no active drift)."""
    out = {}
    for s in syms:
        v = event_score(conn, s, anchor, **kw)
        if v is not None:
            out[s] = v
    return out


# ---------------------------------------------------------------------------
# Backtest — orthogonality to the ensemble + a standalone L/S event book (cutoff-clean; deterministic signal)
# ---------------------------------------------------------------------------

def backtest(*, use_db: bool = True, name_cap: float = 0.05) -> dict:
    """Score the PEAD pod on the saved easy_games grid: coverage, incremental-IC over the ensemble and over
    QV+momentum (anchor-block bootstrap), the standalone L/S event book (Sharpe/maxDD), and — the pod-relevant
    number — the CORRELATION of the event book's returns to the ensemble book's returns (low/negative = a real
    diversifier). IN-SAMPLE, deterministic; NOT a performance claim. Never raises."""
    from . import book_backtest as bb
    if use_db:
        bb._ensure_env()  # BEFORE importing forward_ledger et al. (they pull app.core.config, which caches NEON)
    from . import forward_ledger as fl
    from . import adversarial_arm as aa
    from . import alpha_phase_a as pa
    from . import portfolio_metrics as pm
    from .book_construction import book_weights
    from ..db import get_engine

    rows = bb._load_saved()
    adv_by_anchor = bb._augment(rows, use_db=use_db)  # gives mom/tornado/sellside/sector for the ensemble compare
    keep = [r for r in rows if all(r.get(k) is not None for k in ("mom", "sig_tornado", "sig_sellside"))]
    by_anchor = {}
    for r in keep:
        by_anchor.setdefault(r["anchor"], []).append(r)
    by_anchor = {a: g for a, g in by_anchor.items() if len(g) >= 8}
    for g in by_anchor.values():
        bb._winsor_realized(g)

    # compute the event score per (sym, anchor) from the DB
    eng = get_engine()
    scored, n_cov, n_tot = [], 0, 0
    with eng.connect() as conn:
        for a, grp in by_anchor.items():
            shaped = [bb._ledger_shape(r) for r in grp]
            ens = fl.ensemble_scores(shaped)
            for i, r in enumerate(grp):
                n_tot += 1
                ev = event_score(conn, r["sym"], a)
                if ev is None:
                    continue
                n_cov += 1
                scored.append({"sym": r["sym"], "anchor": a, "event": ev, "_ensemble": ens[r["sym"]],
                               "val": r.get("val"), "qual": r.get("qual"), "mom": r.get("mom"),
                               "realized": r["_wret"], "ret": r["_wret"]})

    out = {"test": "event_pod_pead", "use_db": use_db, "n_anchors": len(by_anchor),
           "signal_coverage": f"{n_cov}/{n_tot} = {round(100*n_cov/max(1,n_tot))}%",
           "caveats": ["IN-SAMPLE 2024-25 single-regime; deterministic PEAD; NOT a performance claim.",
                       "HORIZON MISMATCH: PEAD's drift resolves in ~60-90d, but this grid only has 365d realized "
                       "returns — so the drift has washed out by settlement; the alpha here is UNDERSTATED. Score "
                       "the forward ledger at ~90d for this pod, not 365d.",
                       "Raw capped surprise is the weakest PEAD form; SUE-standardization (surprise / trailing "
                       "surprise-vol) + older-surprise conditioning are the documented revivers.",
                       "The pod-relevant property is the RETURN CORRELATION to the ensemble (diversification), "
                       "not the standalone Sharpe at the wrong horizon."]}
    if len(scored) < 20:
        out["note"] = "too_few_scored"
        return out

    # incremental IC of PEAD over the ensemble, and over QV+momentum (anchor-block bootstrap)
    out["incremental_over_ensemble"] = aa._incremental_ci(scored, "event", ["_ensemble"], n_boot=800)
    out["incremental_over_qv_mom"] = aa._incremental_ci(scored, "event", ["val", "qual", "mom"], n_boot=800)
    out["standalone_orth_to_qv_ic"] = pa._spearman([r["event"] for r in scored], [r["realized"] for r in scored])

    # standalone L/S event book vs the ensemble L/S book, and the RETURN correlation (pod diversification)
    ev_lookup = {(s["sym"], s["anchor"]): s["event"] for s in scored}
    ev_by_a, en_by_a = {}, {}
    for a in sorted(by_anchor):
        grp = by_anchor[a]
        sectors = {r["sym"]: r.get("sector") for r in grp}
        realized = {r["sym"]: r["_wret"] for r in grp}
        shaped = [bb._ledger_shape(r) for r in grp]
        ens = fl.ensemble_scores(shaped)
        evs = {r["sym"]: ev_lookup[(r["sym"], a)] for r in grp if (r["sym"], a) in ev_lookup}
        ev_w = book_weights(evs, sectors, adv=adv_by_anchor.get(a), book_type="ls", name_cap=name_cap)
        en_w = book_weights(ens, sectors, adv=adv_by_anchor.get(a), book_type="ls", name_cap=name_cap)
        if ev_w:
            ev_by_a[a] = sum(w * realized.get(s, 0.0) for s, w in ev_w.items())
        if en_w:
            en_by_a[a] = sum(w * realized.get(s, 0.0) for s, w in en_w.items())
    common = sorted(set(ev_by_a) & set(en_by_a))
    ev_ret = [ev_by_a[a] for a in common]; en_ret = [en_by_a[a] for a in common]
    from .combined_book import _pearson
    out["event_book"] = pm._perf(ev_ret, 1.0)
    out["event_book_n"] = len(common)
    out["corr_event_vs_ensemble_returns"] = (round(_pearson(ev_ret, en_ret), 3)
                                              if _pearson(ev_ret, en_ret) is not None else None)
    out["reading"] = ("PEAD returns are low/negatively correlated to the ensemble book => a real diversifying pod"
                      if (out["corr_event_vs_ensemble_returns"] is not None
                          and out["corr_event_vs_ensemble_returns"] < 0.5)
                      else "PEAD returns track the ensemble here — weaker diversification at this n")
    return out


# ---------------------------------------------------------------------------
# Live pod — persist + seal the event book (deterministic; free, reads earnings_actuals)
# ---------------------------------------------------------------------------

def persist_event_book(anchor: str | None = None, *, universe: str = "easy_games",
                       model_version: str | None = None, book_type: str = "event_pead", region: str = "us",
                       names=None, **book_kwargs) -> dict:
    """FREE. Build + persist + SEAL the event (PEAD) book at `anchor`. Deterministic (reads earnings_actuals), so
    it does not depend on an LLM arm — but it is stored under a `model_version` so combined_book can aggregate it
    with that arm's funds (default = the v1 arm). `names` overrides the universe (else easy_games cohort). Book is
    L/S market-neutral by default. Sealed write-once like the funds. Never raises."""
    from . import forward_ledger as fl
    from . import book_construction as bc
    from . import qv_capacity as qc
    from . import easy_games_universe as eg
    model_version = model_version or fl.LEDGER_MODEL_VERSION
    anchor = anchor or date.today().isoformat()
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            if names is None:
                try:
                    names = eg.cohort(conn, anchor, pool=universe, source="docs", max_names=400)
                except Exception:
                    conn.rollback(); names = []
            if not names:
                return {"ok": False, "error": "no_universe", "anchor": anchor}
            scores = event_scores(conn, anchor, names)
            if len(scores) < 4:
                return {"ok": False, "error": "too_few_active_drift_names", "n": len(scores), "anchor": anchor}
            sectors = fl._fetch_sectors(conn, list(scores))
            try:
                adv = qc._adv(conn, anchor)
            except Exception:
                conn.rollback(); adv = {}
            prev = fl._prev_book(conn, anchor, model_version, book_type)
            weights = bc.book_weights(scores, sectors, adv=adv, prev=prev,
                                      book_type=book_kwargs.pop("shape", "ls"), **book_kwargs)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            conn.execute(text("DELETE FROM paper_book_positions WHERE anchor_date=:a AND model_version=:mv "
                              "AND book_type=:bt"), {"a": anchor, "mv": model_version, "bt": book_type})
            for sym, w in weights.items():
                conn.execute(text(
                    "INSERT INTO paper_book_positions (anchor_date, model_version, book_type, symbol, region, "
                    "weight, sector) VALUES (:a,:mv,:bt,:s,:reg,:w,:sec)"),
                    {"a": anchor, "mv": model_version, "bt": book_type, "s": sym, "reg": region,
                     "w": float(w), "sec": sectors.get(sym)})
            conn.commit()
            dig = fl._book_anchor_digest(conn, anchor, model_version, book_type)
            commit = fl._record_commitment(conn, fl._COMMIT_LEDGER_BOOK, anchor, model_version, book_type,
                                           dig, len(weights))
            diag = bc.book_diagnostics(weights, sectors)
    except Exception as e:
        log.warning("persist_event_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_active_drift": len(scores), "n_positions": len(weights), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def horizon_probe(horizons=(90, 365), *, winsor_p: float = 0.02) -> dict:
    """FAST standalone probe (no ensemble augmentation): PEAD signal IC + tercile-L/S Sharpe at each horizon, for
    raw AND SUE, on the saved easy_games grid. Recomputes forward returns at each horizon via _fwd_return, so it
    answers 'is PEAD's edge at its NATURAL ~90d horizon, and does SUE help?' directly. IN-SAMPLE; never raises.

    RESULT (2026-07-24/25, easy_games 2024-25, 18 anchors): NULL-to-weak across ALL 8 configs {surprise raw, SUE,
    return-reaction, combo} x {90d, 365d}. 90d gives a modestly better L/S Sharpe for surprise (~0.2 vs ~0.13) but
    all ICs are within +/-0.035; SUE does NOT beat raw; and the RETURN-REACTION (hypothesized to beat accounting
    surprise) is actually WORSE (Sharpe -0.32 @90d, IC -0.028 @365d). The one positive Sharpe (combo @365d +0.31)
    has a NEGATIVE rank-IC -> non-monotonic noise at n=18. FALSIFIED: the event-driven signal shows no clean edge
    on this window/universe in any tested form (2024-25 was a momentum/growth regime where PEAD underreaction is
    weak; 18 anchors underpowered; PEAD is decayed and only attention/ML-conditioned forms survive). The pod is a
    real DIVERSIFIER (corr 0.04 to the ensemble) but ~0 alpha here -> does not lift the combined book. Kept sealed
    + forward-tracked (the live 90d ledger is the arbiter); do NOT keep engineering event variants without a
    deeper panel or the attention/ML form. Reproducible in-code check."""
    import gzip
    import json as _json
    import math
    from . import book_backtest as bb
    bb._ensure_env()  # BEFORE importing alpha_phase_a / db (config caches NEON at class-def)
    from . import alpha_phase_a as pa
    from ..db import get_engine
    try:
        rows = _json.load(gzip.open(bb._ROWS_GZ))
    except Exception as e:
        return {"ok": False, "error": str(e)}
    by_a: dict = {}
    with get_engine().connect() as conn:
        for r in rows:
            r["_e_raw"] = event_score(conn, r["sym"], r["anchor"], standardize=False)
            r["_e_sue"] = event_score(conn, r["sym"], r["anchor"], standardize=True)
            r["_react"] = announcement_reaction(conn, r["sym"], r["anchor"])
            for h in horizons:
                r[f"_r{h}"] = pa._fwd_return(conn, r["sym"], r["anchor"], h)
            by_a.setdefault(r["anchor"], []).append(r)

    def _winsor(vals):
        s = sorted(vals); n = len(s)
        if n < 5:
            return vals
        lo, hi = s[int(winsor_p * n)], s[min(n - 1, int((1 - winsor_p) * n))]
        return [min(hi, max(lo, v)) for v in vals]

    def _score(sig_of, h):
        """sig_of(row) -> signal value or None. Per-anchor z + tercile L/S at horizon h."""
        xs, ys, ls = [], [], []
        for grp in by_a.values():
            ev = [(sig_of(r), r[f"_r{h}"]) for r in grp if sig_of(r) is not None and r.get(f"_r{h}") is not None]
            if len(ev) < 8:
                continue
            rets = _winsor([x[1] for x in ev]); ze = pa._z([x[0] for x in ev])
            xs += ze; ys += rets
            order = sorted(range(len(ze)), key=lambda i: ze[i]); k = max(1, len(ze) // 3)
            ls.append(sum(rets[i] for i in order[-k:]) / k - sum(rets[i] for i in order[:k]) / k)
        ic = pa._spearman(xs, ys)
        sh = None
        if len(ls) >= 3:
            m = sum(ls) / len(ls); sd = (sum((x - m) ** 2 for x in ls) / (len(ls) - 1)) ** 0.5
            ppy = 365.0 / h
            sh = (m * ppy) / (sd * math.sqrt(ppy)) if sd > 0 else 0.0
        return {"ic": round(ic or 0, 4), "ls_sharpe": round(sh or 0, 3), "n_anchors": len(ls)}

    # per-anchor combo = equal-z(surprise, reaction) over names having BOTH (attach as _combo)
    for grp in by_a.values():
        both = [r for r in grp if r.get("_e_raw") is not None and r.get("_react") is not None]
        if len(both) >= 3:
            zs = pa._z([r["_e_raw"] for r in both]); zr = pa._z([r["_react"] for r in both])
            for i, r in enumerate(both):
                r["_combo"] = (zs[i] + zr[i]) / 2.0

    signals = {"surprise_raw": lambda r: r.get("_e_raw"), "surprise_sue": lambda r: r.get("_e_sue"),
               "return_reaction": lambda r: r.get("_react"), "combo_surprise+reaction": lambda r: r.get("_combo")}
    out = {"ok": True, "test": "pead_horizon_probe", "grid": {}}
    for h in horizons:
        out["grid"][f"{h}d"] = {name: _score(fn, h) for name, fn in signals.items()}
    return out


def _summary(o) -> str:
    if o.get("note"):
        return f"EVENT POD: {o['note']} (coverage {o.get('signal_coverage')})"
    ie = o.get("incremental_over_ensemble") or {}
    iq = o.get("incremental_over_qv_mom") or {}
    eb = o.get("event_book") or {}
    return "\n".join([
        f"EVENT POD (PEAD) backtest: anchors={o['n_anchors']} coverage={o['signal_coverage']}",
        f"  incremental IC over ENSEMBLE: point={ie.get('point')} CI[{ie.get('p5')},{ie.get('p95')}] frac>0={ie.get('frac_gt_0')}",
        f"  incremental IC over QV+mom : point={iq.get('point')} CI[{iq.get('p5')},{iq.get('p95')}] frac>0={iq.get('frac_gt_0')}",
        f"  standalone L/S event book: Sharpe={round(eb.get('sharpe') or 0,3)} maxDD={round(eb.get('max_drawdown') or 0,3)} (n={o.get('event_book_n')})",
        f"  corr(event returns, ensemble returns) = {o.get('corr_event_vs_ensemble_returns')} -> {o.get('reading')}",
        "  " + " | ".join(o.get("caveats", [])),
    ])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        mv = sys.argv[2] if len(sys.argv) > 2 else None
        print(json.dumps(persist_event_book(model_version=mv), indent=2, default=str))
    elif mode == "probe":
        print(json.dumps(horizon_probe(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
