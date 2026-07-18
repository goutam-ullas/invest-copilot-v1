# app/evals/easy_games_universe.py
"""F1 — Easy-Games universe filter + expectations-realism re-run in the LESS-EFFICIENT pool.

WHY (see docs/forecasting/analyst-desk-alpha-synthesis-v1.md Part 2, F1):
The expectations-realism alpha thesis was FALSIFIED at n=238 (alpha_phase_a.py) with orthogonal-to-QV IC
= +0.0026 ~ 0. BUT that null was measured inside the MEGA-CAP CHEAP cohort (alpha_phase_a.cohort: top-500 by
marketcap, cheaper half) — the most efficient, over-covered, most-memorized pool, exactly where the academic
evidence (Mauboussin "Looking for Easy Games"; Arbel-Strebel neglected-firm effect) and our OWN spine backtest
(spine-spec-v1.md: QV Sharpe ~1.2-1.3 sub-$2B vs ~0.4 mega-cap) say edge should be WEAKEST. This module tests
whether the null is a POOL ARTIFACT by holding the method fixed and swapping ONLY the pool to the under-covered
mid-cap band where alpha is supposed to persist.

DESIGN (a controlled A/B — one variable changed):
  - Same judge, same docs evidence (raw_evidence = Item 1A risk + MD&A + guidance), same cutoff-clean model
    (GPT-4o), same 3 late-2025 anchors as the n=238 run. ONLY the cohort changes.
  - pool='mega'       -> reproduces alpha_phase_a.cohort (the null pool) as the control.
  - pool='easy_games' -> PIT size band [cap_lo, cap_hi] (default $1B-$15B: tradeable per C1 capacity, excludes
    micro <$1B untradeable and mega >$15B over-covered), optionally sharpened by low analyst coverage and/or
    business-segment complexity (SOTP/conglomerate neglect).
  - The mega null already exists (orth IC +0.0026, n=238); we need the easy_games number. If easy_games orth-IC
    is clearly >0 while mega ~0 -> the null was a pool artifact and F2-F5 are worth standing up. If still ~0 in
    the RIGHT pool -> the honest conclusion strengthens (deployable edge = the deterministic spine).

All inputs PIT (<= anchor). Deterministic filter is free/cutoff-safe; the judge is GATED LLM spend.
"""
from __future__ import annotations

import json
import logging

from sqlalchemy import text

from ..db import get_engine
from . import alpha_phase_a as pa

log = logging.getLogger(__name__)

# Easy-games size band (USD). $1B floor = tradeable (C1: micro Q1 had -80% DD, untradeable).
# $15B ceiling = below the over-covered mega pool. Tunable.
CAP_LO = 1.0e9
CAP_HI = 15.0e9


def _covered(conn, anchor: str, source: str) -> set[str]:
    if source == "docs":
        return {r[0] for r in conn.execute(text(
            "SELECT DISTINCT symbol FROM company_docs WHERE published_at <= :a AND doc_type IN ('10-K','10-Q')"),
            {"a": anchor}).fetchall()}
    return {r[0] for r in conn.execute(text(
        "SELECT DISTINCT symbol FROM earnings_transcript_signals WHERE call_date <= :a"), {"a": anchor}).fetchall()}


def _coverage_count(conn, sym: str, anchor: str) -> int | None:
    """PIT-ish analyst coverage: latest num_analysts with period_end <= anchor. Snapshot-ish table -> secondary
    signal only (coverage is slow-moving/structural)."""
    r = conn.execute(text("SELECT num_analysts FROM consensus_estimates WHERE symbol=:s AND period_end<=:a "
                          "AND num_analysts IS NOT NULL ORDER BY period_end DESC LIMIT 1"),
                     {"s": sym, "a": anchor}).fetchone()
    return int(r[0]) if r and r[0] is not None else None


def _segment_count(conn, sym: str, anchor: str) -> int:
    """PIT complexity proxy: # distinct business segments in the latest period_end <= anchor. 0 if none on file."""
    r = conn.execute(text("""
        SELECT COUNT(DISTINCT segment_name) FROM company_segments
         WHERE symbol=:s AND period_end = (
            SELECT MAX(period_end) FROM company_segments WHERE symbol=:s AND period_end<=:a)"""),
        {"s": sym, "a": anchor}).fetchone()
    return int(r[0]) if r and r[0] else 0


def cohort(conn, anchor: str, *, pool: str = "easy_games", source: str = "docs",
           cap_lo: float = CAP_LO, cap_hi: float = CAP_HI, max_analysts: int | None = None,
           min_segments: int = 0, mega_top_n: int = 500, mega_cheap_frac: float = 0.5,
           max_names: int = 400) -> list[str]:
    """Deterministic, PIT cohort selector. pool='mega' reproduces alpha_phase_a.cohort (the null pool);
    pool='easy_games' returns the under-covered mid-cap band (opt. coverage/complexity-sharpened)."""
    covered = _covered(conn, anchor, source)
    rows = conn.execute(text("""
        SELECT DISTINCT ON (ticker) ticker, marketcap, pe
          FROM sharadar_sf1 WHERE dimension='ART' AND datekey <= :a AND marketcap IS NOT NULL
          ORDER BY ticker, datekey DESC"""), {"a": anchor}).fetchall()
    names = [(str(r[0]), float(r[1]), (float(r[2]) if r[2] else None)) for r in rows if str(r[0]) in covered]

    if pool == "mega":
        names.sort(key=lambda x: x[1], reverse=True)
        mega = names[:mega_top_n]
        mega_pe = [(s, (1.0 / pe) if pe and pe > 0 else -1e9) for s, _, pe in mega]
        mega_pe.sort(key=lambda x: x[1], reverse=True)
        k = int(len(mega_pe) * mega_cheap_frac)
        return [s for s, _ in mega_pe[:k]][:max_names]

    # easy_games: PIT size band, then optional coverage/complexity sharpeners
    band = [(s, cap) for s, cap, _ in names if cap_lo <= cap <= cap_hi]
    band.sort(key=lambda x: x[1], reverse=True)  # bigger (more tradeable) first
    out = []
    for s, _cap in band:
        if max_analysts is not None:
            nc = _coverage_count(conn, s, anchor)
            if nc is not None and nc > max_analysts:
                continue  # too well-covered — not neglected
        if min_segments > 0 and _segment_count(conn, s, anchor) < min_segments:
            continue
        out.append(s)
        if len(out) >= max_names:
            break
    return out


def feasibility(conn, anchor: str, *, pool: str = "easy_games", source: str = "docs",
                max_names: int = 400, **kw) -> dict:
    """FREE probe: how many names survive cohort ∩ invertible ∩ evidence-rich ∩ have-fwd-return at this anchor?
    Gates whether the GATED LLM run is powered. Mirrors alpha_phase_a.run's filter cascade exactly."""
    names = cohort(conn, anchor, pool=pool, source=source, max_names=max_names, **kw)
    n_inv = n_ev = n_ret = 0
    caps = []
    for sym in names:
        imp = pa.implied_for(sym, anchor)
        if imp is None:
            continue
        n_inv += 1
        ev = pa.raw_evidence(conn, sym, anchor, blind=False)
        if pa.evidence_richness(ev) == 0:
            continue
        n_ev += 1
        if pa._fwd_return(conn, sym, anchor, 180) is None:
            continue
        n_ret += 1
    return {"anchor": anchor, "pool": pool, "cohort": len(names),
            "invertible": n_inv, "evidence_rich": n_ev, "usable": n_ret}


def run(*, anchors=("2025-09-02", "2025-12-02", "2026-01-02"), pool: str = "easy_games", h: int = 180,
        max_names: int = 120, source: str = "docs", progress: str = "/tmp/eg.sum", **cohort_kw) -> dict:
    """GATED: expectations-realism judge on the chosen pool. Mirrors alpha_phase_a.run scoring (orthogonal-to-QV
    IC + vs-QV IC + contamination diag) but swaps the cohort selector. Defaults match the n=238 null run
    (docs evidence, late-2025 anchors) so pool is the ONLY changed variable."""
    eng = get_engine()
    rows = []
    ncalls = 0
    diag = []
    with eng.connect() as conn:
        for anchor in anchors:
            if not pa.cutoff_clean(anchor):
                continue
            names = cohort(conn, anchor, pool=pool, source=source, max_names=max_names, **cohort_kw)
            log.info("anchor %s pool=%s cohort=%d", anchor, pool, len(names))
            for sym in names:
                imp = pa.implied_for(sym, anchor)
                if imp is None:
                    continue
                ev = pa.raw_evidence(conn, sym, anchor, blind=False)
                if pa.evidence_richness(ev) == 0:
                    continue
                rr = pa._fwd_return(conn, sym, anchor, h)
                if rr is None:
                    continue
                j = pa.judge(ev, blind=False, sym=sym)
                ncalls += 1
                if not j or "realism_score" not in j:
                    continue
                v, q = pa._qv_raw(conn, sym, anchor)
                rows.append({"sym": sym, "anchor": anchor, "realism": float(j["realism_score"]),
                             "realized": rr, "val": v, "qual": q, "implied": imp.get("implied_5y_cagr")})
                if anchor == anchors[0] and len([d for d in diag if d["anchor"] == anchor]) < 20:
                    evb = pa.raw_evidence(conn, sym, anchor, blind=True)
                    jb = pa.judge(evb, blind=True)
                    ncalls += 1
                    if jb and "realism_score" in jb:
                        diag.append({"sym": sym, "anchor": anchor, "named": float(j["realism_score"]),
                                     "blind": float(jb["realism_score"]), "realized": rr})
            open(progress, "w").write(f"pool={pool} anchors through {anchor}: rows={len(rows)} calls={ncalls}")

    by_a = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    realism_all, orth_all, realized_all, qv_all = [], [], [], []
    import numpy as np
    for a, grp in by_a.items():
        zr = pa._z([g["realism"] for g in grp])
        zv = pa._z([g["val"] for g in grp])
        zq = pa._z([g["qual"] for g in grp])
        zqv = [0.5 * zv[i] + 0.5 * zq[i] for i in range(len(grp))]
        b = float(np.polyfit(zqv, zr, 1)[0]) if (len(grp) >= 6 and np.std(zqv) > 0) else 0.0
        for i, g in enumerate(grp):
            realism_all.append(zr[i])
            qv_all.append(zqv[i])
            realized_all.append(g["realized"])
            orth_all.append(zr[i] - b * zqv[i])
    out = {
        "pool": pool, "n": len(rows), "n_calls": ncalls, "anchors": list(by_a.keys()),
        "ic_realism": round(pa._spearman(realism_all, realized_all) or 0, 4) if realism_all else None,
        "ic_qv": round(pa._spearman(qv_all, realized_all) or 0, 4) if qv_all else None,
        "ic_realism_orthogonal_to_qv": round(pa._spearman(orth_all, realized_all) or 0, 4) if orth_all else None,
        "corr_realism_qv": round(pa._spearman(realism_all, qv_all) or 0, 4) if realism_all else None,
    }
    if diag:
        nm = [d["named"] for d in diag]
        bl = [d["blind"] for d in diag]
        rz = [d["realized"] for d in diag]
        out["diag"] = {"n": len(diag), "corr_named_blind": round(pa._spearman(nm, bl) or 0, 4),
                       "ic_named": round(pa._spearman(nm, rz) or 0, 4), "ic_blind": round(pa._spearman(bl, rz) or 0, 4)}
    return out


def _summary(o: dict) -> str:
    L = [f"EASY-GAMES F1: pool={o.get('pool')} n={o.get('n')} judgments, {o.get('n_calls')} LLM calls, anchors={o.get('anchors')}"]
    L.append(f"  IC realism (named, cutoff-clean) vs realized {o.get('ic_realism')}   IC QV {o.get('ic_qv')}")
    L.append(f"  IC realism ORTHOGONAL to QV: {o.get('ic_realism_orthogonal_to_qv')}   (corr realism~QV {o.get('corr_realism_qv')})")
    if o.get("diag"):
        d = o["diag"]
        L.append(f"  CONTAMINATION DIAG (n={d['n']}): corr(named,blind)={d['corr_named_blind']}  IC_named={d['ic_named']}  IC_blind={d['ic_blind']}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "feasibility"
    eng = get_engine()
    if mode == "feasibility":
        with eng.connect() as conn:
            for a in ("2025-09-02", "2025-12-02", "2026-01-02"):
                for p in ("easy_games", "mega"):
                    print(json.dumps(feasibility(conn, a, pool=p)))
    else:
        res = run(pool=(sys.argv[2] if len(sys.argv) > 2 else "easy_games"))
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
