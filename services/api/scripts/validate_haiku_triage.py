#!/usr/bin/env python3
"""Stage 1 validation — does the cheap Haiku triage score predict the
expensive Opus verdict?

Pulls every symbol with a latest `lead_analyst:v1` verdict, triages each via
haiku_triage, and reports whether triage_score rank-orders the Opus
view/conviction. If it does, the triage is a valid pre-filter to widen the
deep-analysis funnel cheaply.

Usage (on the worker):  python scripts/validate_haiku_triage.py [limit]
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app.db import get_engine
from app.engines.haiku_triage import run_triage


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 3:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = sum((x - mx) ** 2 for x in xs) ** 0.5
    dy = sum((y - my) ** 2 for y in ys) ** 0.5
    if dx == 0 or dy == 0:
        return None
    return num / (dx * dy)


def main() -> int:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    eng = get_engine()
    with eng.connect() as conn:
        rows = conn.execute(text("""
            SELECT DISTINCT ON (symbol) symbol, view, conviction, valuation_rank
            FROM analyst_research
            WHERE model_version = 'lead_analyst:v1'
              AND view IN ('POSITIVE','NEUTRAL','NEGATIVE')
            ORDER BY symbol, run_ts DESC
            LIMIT :lim
        """), {"lim": limit}).mappings().all()
        verdict = {r["symbol"].upper(): dict(r) for r in rows}
        symbols = sorted(verdict.keys())
        print(f"Triaging {len(symbols)} symbols with an Opus verdict...")
        out = run_triage(symbols, conn)

    scored = [r for r in out["results"] if r.get("ok") and r.get("triage_score") is not None]
    print(f"\n=== Haiku triage validation ===")
    print(f"scored {len(scored)}/{len(symbols)} | total cost ${out['cost_usd']:.4f} "
          f"| ${(out['cost_usd']/max(1,len(scored))):.5f}/symbol")

    view_num = {"NEGATIVE": -1, "NEUTRAL": 0, "POSITIVE": 1}
    by_view: dict[str, list[int]] = {"POSITIVE": [], "NEUTRAL": [], "NEGATIVE": []}
    ts, vn, cv = [], [], []  # triage_score, view_numeric, conviction
    rank_ts, rank_v = [], []
    promote_pos = promote_neg = pos_n = neg_n = 0
    for r in scored:
        sym = r["symbol"]
        v = verdict.get(sym)
        if not v:
            continue
        s = r["triage_score"]
        by_view[v["view"]].append(s)
        ts.append(s); vn.append(view_num[v["view"]])
        if v.get("conviction") is not None:
            cv.append((s, float(v["conviction"])))
        if v.get("valuation_rank") is not None:
            rank_ts.append(s); rank_v.append(float(v["valuation_rank"]))
        if v["view"] == "POSITIVE":
            pos_n += 1; promote_pos += 1 if r.get("promote") else 0
        elif v["view"] == "NEGATIVE":
            neg_n += 1; promote_neg += 1 if r.get("promote") else 0

    print("\n-- mean triage_score by Opus view (want POSITIVE > NEUTRAL > NEGATIVE) --")
    for vw in ("POSITIVE", "NEUTRAL", "NEGATIVE"):
        arr = by_view[vw]
        if arr:
            print(f"  {vw.ljust(9)} n={len(arr):3d}  mean={sum(arr)/len(arr):5.1f}  "
                  f"min={min(arr)} max={max(arr)}")

    print("\n-- correlations --")
    print(f"  corr(triage_score, view[-1/0/1]): {_fmt(_pearson(ts, vn))}")
    if cv:
        print(f"  corr(triage_score, conviction)  : {_fmt(_pearson([a for a, _ in cv], [b for _, b in cv]))}  (n={len(cv)})")
    if rank_ts:
        print(f"  corr(triage_score, valuation_rank): {_fmt(_pearson(rank_ts, rank_v))}  (n={len(rank_ts)})")

    print("\n-- promote gate vs Opus --")
    if pos_n:
        print(f"  recall  (Opus POSITIVE that triage would promote): {promote_pos}/{pos_n} = {100*promote_pos/pos_n:.0f}%")
    if neg_n:
        print(f"  specificity (Opus NEGATIVE that triage would NOT promote): {neg_n-promote_neg}/{neg_n} = {100*(neg_n-promote_neg)/neg_n:.0f}%")

    # tercile confusion
    if ts:
        srt = sorted(ts)
        lo = srt[len(srt)//3]; hi = srt[2*len(srt)//3]
        print(f"\n-- triage tercile x Opus view (cut at {lo}/{hi}) --")
        conf: dict[str, dict[str, int]] = {t: {"POSITIVE": 0, "NEUTRAL": 0, "NEGATIVE": 0} for t in ("HIGH", "MID", "LOW")}
        for r in scored:
            v = verdict.get(r["symbol"])
            if not v:
                continue
            s = r["triage_score"]
            t = "HIGH" if s > hi else "LOW" if s < lo else "MID"
            conf[t][v["view"]] += 1
        print("  tercile  | POS  NEU  NEG")
        for t in ("HIGH", "MID", "LOW"):
            c = conf[t]
            print(f"  {t.ljust(8)} | {c['POSITIVE']:3d}  {c['NEUTRAL']:3d}  {c['NEGATIVE']:3d}")
    return 0


def _fmt(v: float | None) -> str:
    return "n/a" if v is None else f"{v:+.3f}"


if __name__ == "__main__":
    raise SystemExit(main())
