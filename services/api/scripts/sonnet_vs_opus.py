#!/usr/bin/env python3
"""Sonnet-vs-Opus A/B on symbols already analysed by Opus.

Runs the FULL Lead Analyst pipeline on Sonnet (model_override, NO persist —
so it never touches analyst_research / verdict_outcomes / the funnel) using
the SAME rich briefing the batch-Opus run used, then diffs against the
persisted Opus verdict. Tells us: (a) does the pipeline complete on Sonnet,
(b) real per-symbol cost, (c) do Sonnet verdicts agree with Opus.

Usage:  python scripts/sonnet_vs_opus.py [SYM1,SYM2,...]
"""
from __future__ import annotations

import json
import sys
import time

from sqlalchemy import text

from app.db import get_engine
from app.engines.lead_analyst import run_lead_analyst

try:
    from scripts.run_lead_analyst_batch import _build_rich_briefing
except Exception:  # pragma: no cover - namespace import fallback
    import importlib.util, os
    _p = os.path.join(os.path.dirname(__file__), "run_lead_analyst_batch.py")
    _spec = importlib.util.spec_from_file_location("_rlab", _p)
    _m = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_m)
    _build_rich_briefing = _m._build_rich_briefing

SONNET = "claude-sonnet-4-6"


def main() -> int:
    syms = (sys.argv[1].split(",") if len(sys.argv) > 1
            else ["NVDA", "JNJ", "GE", "TSLA", "PLTR"])
    eng = get_engine()
    out = []
    for sym in syms:
        sym = sym.upper()
        with eng.connect() as conn:
            sr = conn.execute(text(
                "SELECT sector, price, market_cap FROM screen_results "
                "WHERE symbol=:s ORDER BY run_ts DESC LIMIT 1"), {"s": sym}).fetchone()
            sector = sr[0] if sr else None
            price = float(sr[1]) if sr and sr[1] else None
            mcap = float(sr[2]) if sr and sr[2] else None
            briefing = _build_rich_briefing(sym, sector, price, mcap, conn)
            upc = trk = None
            try:
                from app.engines.quant_briefing import (
                    get_upcoming_catalysts as _u, get_guidance_track_record as _t)
                upc = _u(sym, conn, limit=4)
                trk = _t(sym, conn, lookback_quarters=8)
            except Exception:
                pass
            ov = conn.execute(text(
                "SELECT view, conviction, valuation_rank, target_range, run_ts "
                "FROM analyst_research WHERE symbol=:s AND model_version='lead_analyst:v1' "
                "ORDER BY run_ts DESC LIMIT 1"), {"s": sym}).mappings().fetchone()
        t0 = time.time()
        v = run_lead_analyst(
            symbol=sym, quant_briefing_text=briefing,
            evidence_context="No filing evidence available.",
            sector=sector, price=price, market_cap=mcap,
            upcoming_catalysts=upc, guidance_track_record=trk,
            model_override=SONNET,
        )
        dt = time.time() - t0
        usage = v.get("_llm_usage") or {}
        otr = (ov.get("target_range") if ov else None) or {}
        if isinstance(otr, str):
            try: otr = json.loads(otr)
            except Exception: otr = {}
        out.append({
            "sym": sym, "dt": round(dt, 0),
            "sv": v.get("view"), "sc": v.get("conviction_score"),
            "stb": v.get("target_base"), "scost": usage.get("estimated_cost_usd"),
            "sret": v.get("_finalize_retries", 0), "serr": v.get("error"),
            "ov": ov.get("view") if ov else None,
            "oc": ov.get("conviction") if ov else None,
            "otb": otr.get("target_base"),
            "ots": str(ov.get("run_ts"))[:10] if ov else None,
        })

    print("\n=== Sonnet vs Opus (full LA, same rich briefing) ===")
    print("SYM   | SONNET view/conv/target ($cost, retries) | OPUS view/conv/target (date) | agree")
    agree_n = 0
    tot_cost = 0.0
    for r in out:
        ag = "AGREE" if r["sv"] == r["ov"] else "DIFFER"
        if r["sv"] == r["ov"]:
            agree_n += 1
        tot_cost += float(r["scost"] or 0)
        err = " [ERR]" if r["serr"] else ""
        print("%s | S: %s/%s/%s ($%s, r%s)%s | O: %s/%s/%s (%s) | %s" % (
            r["sym"].ljust(5), r["sv"], r["sc"], r["stb"], r["scost"], r["sret"], err,
            r["ov"], r["oc"], r["otb"], r["ots"], ag))
    print("\nagreement: %d/%d | total Sonnet cost $%.2f | avg $%.3f/symbol | avg %.0fs" % (
        agree_n, len(out), tot_cost, tot_cost / max(1, len(out)),
        sum(r["dt"] for r in out) / max(1, len(out))))
    return 0


if __name__ == "__main__":
    # Standalone entry point: install the llm_usage ledger, which is
    # otherwise only applied by main.py's startup patch — without it this
    # script spends real money invisibly.
    from app.integrations.llm_usage import ensure_tracking_for_standalone_run
    ensure_tracking_for_standalone_run('sonnet vs opus')

    raise SystemExit(main())
