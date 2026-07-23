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


def ensemble(anchors=None, n_boot=600, progress="/tmp/ens.sum") -> dict:
    """Test the AGGREGATION thesis on real data: take all measured orthogonal levers (af, 1B, logit, dispersion,
    adv_logit_v2 from saved rows + tornado, sellside, momentum recomputed), and report:
      - the cross-lever CORRELATION MATRIX (are they mutually orthogonal, or all the same regime?),
      - each lever's orth-to-QV IC,
      - the COMBINED signal (equal-weight z, and IC-weighted) orth-to-QV IC + bootstrap CI, vs af-alone.
    If aggregation works, combined IC > best single (af ~0.11). If levers collapse onto one regime, it won't."""
    rows = _load_rows(anchors)
    eng = get_engine()
    with eng.connect() as conn:
        for i, r in enumerate(rows):
            r["mom"] = af._pit_momentum(conn, r["sym"], r["anchor"])
            r["sig_tornado"] = tornado_span(conn, r["sym"], r["anchor"])
            r["sig_sellside"] = sellside_momentum(conn, r["sym"], r["anchor"])
            if i % 60 == 0:
                open(progress, "w").write(f"ensemble {i}/{len(rows)}")
    # lever columns present in saved rows + recomputed
    levers = {
        "af": "sig_ev_div", "logit": "sig_lp_logit", "dispersion": "sig_adv_disagree",
        "adv_logit_v2": "sig_adv_logit_v2", "tornado": "sig_tornado", "sellside": "sig_sellside",
        "mom": "mom",
    }
    # keep rows where ALL levers present (fair combination set)
    keep = [r for r in rows if all(r.get(k) is not None for k in levers.values())]

    # per-anchor z each lever
    by_a: dict = {}
    for r in keep:
        by_a.setdefault(r["anchor"], []).append(r)
    for a, grp in by_a.items():
        for name, col in levers.items():
            zs = pa._z([g[col] for g in grp])
            for i, g in enumerate(grp):
                g[f"z_{name}"] = zs[i]

    names = list(levers)
    # correlation matrix (pooled over per-anchor z)
    corr = {}
    for i, n1 in enumerate(names):
        for n2 in names[i + 1:]:
            corr[f"{n1}~{n2}"] = round(pa._spearman([g[f"z_{n1}"] for g in keep],
                                                     [g[f"z_{n2}"] for g in keep]) or 0, 3)
    # standalone orth-to-QV IC per lever (reuse _score with the z col as the signal)
    std_ic = {name: af._score(keep, f"z_{name}")["ic_orth"] for name in names}

    # combined signals: equal-weight z, and IC-weighted (weight by |standalone orth-IC|)
    for g in keep:
        g["sig_ens_eq"] = sum(g[f"z_{n}"] for n in names) / len(names)
        wsum = sum(abs(std_ic[n] or 0) for n in names) or 1.0
        g["sig_ens_icw"] = sum((std_ic[n] or 0) * g[f"z_{n}"] for n in names) / wsum
        # LLM-core ensemble (af+logit+dispersion only — the frontier-facing levers)
        g["sig_ens_llm"] = (g["z_af"] + g["z_logit"] + g["z_dispersion"]) / 3.0

    out = {
        "test": "ensemble", "n": len(keep), "n_levers": len(names), "levers": names,
        "standalone_orth_ic": std_ic,
        "cross_lever_corr": corr,
        "combined": {
            "af_alone": af._score(keep, "z_af"),
            "ensemble_equal": af._score(keep, "sig_ens_eq"),
            "ensemble_ic_weighted": af._score(keep, "sig_ens_icw"),
            "ensemble_llm_core": af._score(keep, "sig_ens_llm"),
        },
        "boot_ci": {
            "af_alone": aa._boot_ic_h([{**g, "ret": g["realized"]} for g in keep], "z_af", "ret", n_boot),
            "ensemble_ic_weighted": aa._boot_ic_h([{**g, "ret": g["realized"]} for g in keep], "sig_ens_icw", "ret", n_boot),
        },
    }
    return out


def principled_ensemble(anchors=None, aug_path="/tmp/ens_aug.json", progress="/tmp/pens.sum") -> dict:
    """First-principles ensemble: collapse redundant levers into INEFFICIENCY SEATS, then compare weighting
    schemes (equal / confidence-tiered / naive-IC) both full-sample AND out-of-sample (fit weights on 2024 ->
    apply to 2025). The claim: confidence-weighting (weight = evidence, NOT in-sample IC) generalizes across the
    split where naive-IC overfits the 2024 regime-suspect leaders. Caches augmented rows to skip recompute."""
    rows = _load_rows(anchors)
    if os.path.exists(aug_path):
        aug = {(r["sym"], r["anchor"]): r for r in json.load(open(aug_path))}
        for r in rows:
            a = aug.get((r["sym"], r["anchor"]))
            if a:
                for k in ("mom", "sig_tornado", "sig_sellside"):
                    r[k] = a.get(k)
    else:
        eng = get_engine()
        with eng.connect() as conn:
            for i, r in enumerate(rows):
                r["mom"] = af._pit_momentum(conn, r["sym"], r["anchor"])
                r["sig_tornado"] = tornado_span(conn, r["sym"], r["anchor"])
                r["sig_sellside"] = sellside_momentum(conn, r["sym"], r["anchor"])
                if i % 60 == 0:
                    open(progress, "w").write(f"aug {i}/{len(rows)}")
        cols = ("sym", "anchor", "realized", "val", "qual", "mom", "sig_ev_div", "sig_lp_logit",
                "sig_adv_disagree", "sig_adv_logit_v2", "sig_tornado", "sig_sellside")
        json.dump([{k: r.get(k) for k in cols} for r in rows], open(aug_path, "w"), default=str)

    need = ["val", "qual", "mom", "sig_ev_div", "sig_lp_logit", "sig_adv_disagree",
            "sig_adv_logit_v2", "sig_tornado", "sig_sellside", "realized"]
    keep = [r for r in rows if all(r.get(k) is not None for k in need)]
    # build collapsed seats (z per anchor)
    by_a: dict = {}
    for r in keep:
        by_a.setdefault(r["anchor"], []).append(r)
    for a, grp in by_a.items():
        z = {c: pa._z([g[c] for g in grp]) for c in
             ("val", "qual", "mom", "sig_ev_div", "sig_lp_logit", "sig_adv_logit_v2",
              "sig_adv_disagree", "sig_tornado", "sig_sellside")}
        for i, g in enumerate(grp):
            g["seat_qv"] = 0.5 * z["val"][i] + 0.5 * z["qual"][i]
            g["seat_mom"] = z["mom"][i]
            g["seat_fwd"] = (z["sig_ev_div"][i] + z["sig_lp_logit"][i] + z["sig_adv_logit_v2"][i]) / 3.0
            g["seat_unc"] = (z["sig_adv_disagree"][i] + z["sig_tornado"][i]) / 2.0
            g["seat_street"] = z["sig_sellside"][i]
    seats = ["seat_qv", "seat_mom", "seat_fwd", "seat_unc", "seat_street"]
    # confidence tiers — PRE-SPECIFIED from the evidence classification, NOT tuned:
    #   QV multi-regime-validated=1.0; forward-analytical single-regime-clean+capability-scaling=0.6;
    #   momentum regime-dependent=0.4; uncertainty fragile/regime-suspect=0.3; street weak=0.3
    conf = {"seat_qv": 1.0, "seat_mom": 0.4, "seat_fwd": 0.6, "seat_unc": 0.3, "seat_street": 0.3}

    def _ic(rws, key):
        return pa._spearman([r[key] for r in rws], [r["realized"] for r in rws]) if len(rws) >= 6 else None

    seat_ic = {s: round(_ic(keep, s) or 0, 4) for s in seats}
    y24 = [r for r in keep if r["anchor"] < "2025-01-01"]
    y25 = [r for r in keep if r["anchor"] >= "2025-01-01"]
    seat_ic_24 = {s: (_ic(y24, s) or 0.0) for s in seats}

    def _apply(rws, w):
        for r in rws:
            r["_c"] = sum(w[s] * r[s] for s in seats)

    schemes = {
        "equal": {s: 1.0 for s in seats},
        "confidence": conf,
        "naive_ic_full": {s: abs(seat_ic[s]) for s in seats},          # fit on FULL sample (in-sample-optimistic)
        "naive_ic_2024": {s: abs(seat_ic_24[s]) for s in seats},        # fit on 2024 only (for OOS test on 2025)
    }
    out = {"test": "principled_ensemble", "n": len(keep), "n_2024": len(y24), "n_2025": len(y25),
           "seat_standalone_ic_full": seat_ic, "confidence_weights": conf, "schemes": {}}
    for name, w in schemes.items():
        _apply(keep, w); full = _ic(keep, "_c")
        _apply(y24, w); ic24 = _ic(y24, "_c")
        _apply(y25, w); ic25 = _ic(y25, "_c")
        _apply(keep, w); orth = af._score(keep, "_c")["ic_orth"]
        out["schemes"][name] = {"full_ic": round(full or 0, 4), "orth_to_qv_ic": orth,
                                "ic_2024": round(ic24 or 0, 4), "ic_2025": round(ic25 or 0, 4)}
    # THE out-of-sample comparison: weights trained on 2024, tested on 2025
    out["oos_2025_ic"] = {
        "equal": out["schemes"]["equal"]["ic_2025"],
        "confidence": out["schemes"]["confidence"]["ic_2025"],
        "naive_ic_fit2024": out["schemes"]["naive_ic_2024"]["ic_2025"],
    }
    return out


def _summary_pens(o):
    L = [f"PRINCIPLED ENSEMBLE: n={o['n']} (2024={o['n_2024']} 2025={o['n_2025']})",
         "  seat standalone IC (full): " + ", ".join(f"{k.replace('seat_','')}={v}" for k, v in o["seat_standalone_ic_full"].items()),
         "  confidence weights: " + ", ".join(f"{k.replace('seat_','')}={v}" for k, v in o["confidence_weights"].items()),
         "  scheme            full_ic  orth-QV  ic2024  ic2025"]
    for k, v in o["schemes"].items():
        L.append(f"    {k:16s} {v['full_ic']:>7} {v['orth_to_qv_ic']:>8} {v['ic_2024']:>7} {v['ic_2025']:>7}")
    o2 = o["oos_2025_ic"]
    L.append(f"  OOS (fit->2025): equal={o2['equal']} confidence={o2['confidence']} naive_ic_fit2024={o2['naive_ic_fit2024']}")
    return "\n".join(L)


def _summary_ens(o):
    L = [f"ENSEMBLE: n={o['n']} levers={o['n_levers']}"]
    L.append("  standalone orth-to-QV IC: " + ", ".join(f"{k}={v}" for k, v in o["standalone_orth_ic"].items()))
    L.append("  cross-lever corr: " + ", ".join(f"{k}={v}" for k, v in o["cross_lever_corr"].items()))
    for k, v in o["combined"].items():
        L.append(f"  [{k:22s}] orth-to-QV IC={v.get('ic_orth')} | L/S={v.get('ls', {}).get('ls_return_mean')}")
    bc = o.get("boot_ci") or {}
    for k, c in bc.items():
        if c:
            L.append(f"  CI[{k:22s}] [{c['p5']},{c['p95']}] p50={c['p50']} frac>0={c['frac_gt_0']}")
    return "\n".join(L)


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
    elif mode == "ensemble":
        res = ensemble()
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary_ens(res))
    elif mode == "principled":
        res = principled_ensemble()
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary_pens(res))
    else:
        res = backtest()
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
