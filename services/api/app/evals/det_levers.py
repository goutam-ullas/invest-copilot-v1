# app/evals/det_levers.py
"""Deterministic LA-lever backtest (Arch-D) — the capability-INDEPENDENT track.

Per the 2026-07-23 PIT data-coverage audit, most LA-tool signal tables (forensic_signals, insider_signals,
comps_analysis, estimate_revisions, consensus_estimates snapshots) have NO history before 2026-03 -> NOT
PIT-backtestable on the 2024-25 grid. The data-VIABLE deterministic levers are:
  - F4 management-quality / promise-vs-deliver  (earnings_actuals: actual vs estimated EPS, reported_at = PIT date)
  - sell-side momentum  (sell_side_ratings: consensus rating / target change, run_ts PIT)
  - tornado span  (deterministic DCF sensitivity, forward_model)

All are NO-LLM -> no firewall constraint -> real return-backtest. Scored orthogonal-to-(QV + momentum + af) on
the SAME saved easy_games rows (reuse `aa_c2_rows.json.gz`: af, 1B, QV, realized already computed) + PIT momentum,
using the assumption_formation scoring machinery. Deterministic-first gate before any frontier spend.

    python -m app.evals.det_levers audit          # per-lever coverage on the saved cohort
    python -m app.evals.det_levers backtest       # score levers vs QV+momentum+af (free)
"""
from __future__ import annotations

import gzip
import json
import logging
import os

from sqlalchemy import text

from ..db import get_engine
from . import adversarial_arm as aa
from . import alpha_phase_a as pa
from . import assumption_formation as af

log = logging.getLogger(__name__)

_ROWS_GZ = os.path.join(os.path.dirname(__file__), "results", "aa_c2_rows.json.gz")


# ---------------------------------------------------------------------------
# Lever signals (all deterministic, PIT-bounded)
# ---------------------------------------------------------------------------

def f4_track_record(conn, sym: str, anchor: str, n_q: int = 8) -> float | None:
    """F4 management execution quality: over the last `n_q` quarters REPORTED on/before the anchor, a blended
    beat score = 0.5*beat_rate + 0.5*z-ish(avg EPS surprise_pct). Higher = management reliably beats. PIT via
    `reported_at <= anchor`. None if <3 quarters on file."""
    try:
        rows = conn.execute(text("""
            SELECT surprise_pct, actual_eps, estimated_eps
              FROM earnings_actuals
             WHERE symbol = :s AND reported_at IS NOT NULL AND CAST(reported_at AS text) <= :a
             ORDER BY period_end DESC LIMIT :n
        """), {"s": sym.upper(), "a": anchor, "n": n_q}).fetchall()
    except Exception:
        conn.rollback()
        return None
    surprises = []
    beats = 0
    n = 0
    for sp, ae, ee in rows:
        s = None
        if sp is not None:
            try:
                s = float(sp)
            except (TypeError, ValueError):
                s = None
        if s is None and ae is not None and ee is not None:
            try:
                ee_f = float(ee)
                if ee_f != 0:
                    s = (float(ae) - ee_f) / abs(ee_f) * 100.0
            except (TypeError, ValueError):
                s = None
        if s is None:
            continue
        s = max(-100.0, min(100.0, s))  # clamp outliers
        surprises.append(s)
        beats += 1 if s > 0 else 0
        n += 1
    if n < 3:
        return None
    beat_rate = beats / n
    avg_surprise = sum(surprises) / n
    # blend: beat_rate centered at 0.5, avg surprise scaled (~10% surprise -> ~1.0)
    return (beat_rate - 0.5) + (avg_surprise / 10.0) * 0.5


def sellside_momentum(conn, sym: str, anchor: str, lookback_days: int = 90) -> float | None:
    """Street revision momentum: change in (buy_count - sell_count) share + target_mean % change over ~90d,
    both bounded `run_ts <= anchor`. PIT via run_ts. None if no prior snapshot in the window."""
    try:
        now = conn.execute(text("""
            SELECT buy_count, hold_count, sell_count, target_mean
              FROM sell_side_ratings WHERE symbol=:s AND run_ts <= :a
             ORDER BY run_ts DESC LIMIT 1"""), {"s": sym.upper(), "a": anchor}).fetchone()
        if not now:
            return None
        prior = conn.execute(text("""
            SELECT buy_count, hold_count, sell_count, target_mean
              FROM sell_side_ratings
             WHERE symbol=:s AND run_ts <= (CAST(:a AS timestamptz) - CAST(:lb AS interval))
             ORDER BY run_ts DESC LIMIT 1"""),
            {"s": sym.upper(), "a": anchor, "lb": f"{lookback_days} days"}).fetchone()
    except Exception:
        conn.rollback()
        return None
    if not prior:
        return None
    def _net(r):
        b, h, s = (r[0] or 0), (r[1] or 0), (r[2] or 0)
        tot = b + h + s
        return ((b - s) / tot) if tot else None
    net_now, net_prior = _net(now), _net(prior)
    rating_delta = (net_now - net_prior) if (net_now is not None and net_prior is not None) else 0.0
    t_now, t_prior = now[3], prior[3]
    target_delta = 0.0
    if t_now and t_prior and float(t_prior) > 0:
        target_delta = float(t_now) / float(t_prior) - 1.0
    return rating_delta + target_delta


def tornado_span(conn, sym: str, anchor: str) -> float | None:
    """Deterministic DCF sensitivity 'span': how much the fair value swings under +/-10% shocks to the key
    driver (growth). A cheap uncertainty proxy (deterministic sibling of the LLM dispersion lever). PIT via
    build_pit_kernel (anchor ctx). Returns the fractional FV span; None if not FCF-invertible."""
    try:
        k = af.build_pit_kernel(sym, conn, anchor)
    except Exception:
        conn.rollback()
        k = None
    if k is None:
        return None
    base_cagr = k.get("implied_5y_cagr")
    if base_cagr is None:
        return None
    spot = k["spot"]
    up = af.reprice_cagr(k, base_cagr + 0.10) / spot - 1.0
    dn = af.reprice_cagr(k, base_cagr - 0.10) / spot - 1.0
    return abs(up - dn)


_LEVERS = {"f4": f4_track_record, "sellside_mom": sellside_momentum, "tornado": tornado_span}


# ---------------------------------------------------------------------------
# Harness — join to saved rows, compute levers + PIT momentum, score orth-to-(QV+mom+af)
# ---------------------------------------------------------------------------

def _load_rows(anchors=None):
    rows = json.load(gzip.open(_ROWS_GZ))
    rows = [r for r in rows if r.get("val") is not None and r.get("qual") is not None
            and r.get("realized") is not None]
    if anchors:
        rows = [r for r in rows if r["anchor"] in set(anchors)]
    return rows


def audit(anchors=None) -> dict:
    """FREE. Per-lever coverage on the saved cohort (how many (sym,anchor) get a non-None lever value)."""
    rows = _load_rows(anchors)
    eng = get_engine()
    cov = {k: 0 for k in _LEVERS}
    with eng.connect() as conn:
        for r in rows:
            for k, fn in _LEVERS.items():
                try:
                    if fn(conn, r["sym"], r["anchor"]) is not None:
                        cov[k] += 1
                except Exception:
                    conn.rollback()
    return {"n_rows": len(rows), "coverage": cov}


def backtest(anchors=None, n_boot=600, progress="/tmp/det.sum") -> dict:
    """FREE (no LLM). Compute each deterministic lever + PIT momentum per saved row; score standalone orth-to-QV
    IC AND incremental-over-{QV,momentum,af} (bootstrap CI); report which add orthogonal signal to the spine+af."""
    rows = _load_rows(anchors)
    eng = get_engine()
    with eng.connect() as conn:
        for i, r in enumerate(rows):
            r["mom"] = af._pit_momentum(conn, r["sym"], r["anchor"])
            for k, fn in _LEVERS.items():
                try:
                    r[f"sig_{k}"] = fn(conn, r["sym"], r["anchor"])
                except Exception:
                    conn.rollback()
                    r[f"sig_{k}"] = None
            if i % 50 == 0:
                open(progress, "w").write(f"det backtest {i}/{len(rows)}")
    out = {"test": "det_levers_backtest", "n_rows": len(rows), "levers": {}}
    for k in _LEVERS:
        sub = [r for r in rows if r.get(f"sig_{k}") is not None]
        if len(sub) < 30:
            out["levers"][k] = {"n": len(sub), "note": "too_few"}
            continue
        # controls: QV(val,qual) is in af._score; add momentum + af to the control set for the incremental
        for r in sub:
            r["_mom"] = r.get("mom") if r.get("mom") is not None else 0.0
        std = af._score(sub, f"sig_{k}")
        inc = aa._incremental_ci(sub, f"sig_{k}", ["val", "qual", "_mom", "sig_ev_div"], n_boot=n_boot)
        out["levers"][k] = {"n": len(sub), "orth_to_qv_ic": std["ic_orth"],
                            "incremental_over_qv_mom_af": inc}
    return out


def _summary(o):
    L = [f"DET LEVERS: n_rows={o.get('n_rows')}"]
    for k, v in (o.get("levers") or {}).items():
        if v.get("note"):
            L.append(f"  [{k:14s}] n={v['n']} {v['note']}")
            continue
        inc = v.get("incremental_over_qv_mom_af") or {}
        L.append(f"  [{k:14s}] n={v['n']} orth-to-QV IC={v.get('orth_to_qv_ic')} | "
                 f"incremental-over-{{QV,mom,af}} point={inc.get('point')} "
                 f"CI[{inc.get('p5')},{inc.get('p95')}] frac>0={inc.get('frac_gt_0')}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "audit"
    if mode == "audit":
        print(json.dumps(audit(), indent=2, default=str))
    else:
        res = backtest()
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
