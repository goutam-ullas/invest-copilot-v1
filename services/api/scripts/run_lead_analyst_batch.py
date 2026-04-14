#!/usr/bin/env python3
"""Run Lead Analyst for all active_coverage symbols."""
from __future__ import annotations

import json
import logging
import sys
import time

logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
logging.getLogger("openai_llm.agentic").setLevel(logging.INFO)
logging.getLogger("app.engines.lead_analyst").setLevel(logging.INFO)

from app.db import get_engine
from app.engines.lead_analyst import run_lead_analyst
from sqlalchemy import text


def main():
    eng = get_engine()

    # Get all active_coverage symbols (deduplicated)
    with eng.connect() as conn:
        rows = conn.execute(text(
            "SELECT DISTINCT ON (cu.symbol) cu.symbol, sr.sector, sr.price, sr.market_cap "
            "FROM coverage_universe cu "
            "LEFT JOIN screen_results sr ON sr.symbol = cu.symbol "
            "WHERE cu.tier = :tier AND cu.removed_at IS NULL "
            "ORDER BY cu.symbol, sr.run_ts DESC NULLS LAST"
        ), {"tier": "active_coverage"}).fetchall()

    print(f"Found {len(rows)} active_coverage symbols (deduplicated)")

    results = []
    for i, r in enumerate(rows):
        sym, sector, price, mcap = r[0], r[1], r[2], r[3]
        print(f"\n[{i+1}/{len(rows)}] {sym} (sector={sector})")

        # Build briefing from available data
        with eng.connect() as conn:
            briefing = f"Symbol: {sym}\nSector: {sector or 'Unknown'}\n"
            if price:
                briefing += f"Price: ${float(price):,.2f}\n"
            if mcap:
                briefing += f"Market Cap: ${float(mcap)/1e9:,.1f}B\n"

            # Forward model data
            fm = conn.execute(text(
                "SELECT scenario_json, intrinsic_value_json "
                "FROM forward_models WHERE symbol = :sym "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"sym": sym}).fetchone()
            if fm and fm[1]:
                try:
                    ivs = json.loads(fm[1])
                    briefing += f"\nIntrinsic Values: {json.dumps(ivs)[:300]}\n"
                except Exception:
                    pass

            # Forensic signals
            fs = conn.execute(text(
                "SELECT beneish_m, piotroski_f, accruals_ratio "
                "FROM forensic_signals WHERE symbol = :sym "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"sym": sym}).fetchone()
            if fs:
                briefing += (
                    f"\nForensic: Beneish M={fs[0]}, "
                    f"Piotroski F={fs[1]}, Accruals={fs[2]}\n"
                )

            # Insider signals
            ins = conn.execute(text(
                "SELECT net_buy_90d_usd, exec_buy_count "
                "FROM insider_signals WHERE symbol = :sym "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"sym": sym}).fetchone()
            if ins:
                briefing += (
                    f"Insider: net_buy_90d=${ins[0] or 0:,.0f}, "
                    f"exec_buys={ins[1] or 0}\n"
                )

        t0 = time.time()
        result = run_lead_analyst(
            symbol=sym,
            quant_briefing_text=briefing,
            evidence_context="No filing evidence available.",
            sector=sector,
            price=float(price) if price else None,
            market_cap=float(mcap) if mcap else None,
        )
        elapsed = time.time() - t0

        view = result.get("view", "?")
        conv = result.get("conviction_score", 0)
        methods = result.get("methodology_used", [])
        thesis = str(result.get("thesis", ""))[:200]
        err = result.get("error")

        status = "OK" if not err else f"ERR: {err}"
        print(f"  {elapsed:.1f}s | {view} | conv={conv} | methods={methods}")
        print(f"  Thesis: {thesis}")
        if err:
            print(f"  ERROR: {err}")

        results.append({
            "symbol": sym,
            "view": view,
            "conviction": conv,
            "methods": methods,
            "elapsed": round(elapsed, 1),
            "error": err,
        })

    # Summary
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    ok = [r for r in results if not r["error"]]
    fail = [r for r in results if r["error"]]
    print(f"Total: {len(results)} | OK: {len(ok)} | Failed: {len(fail)}")
    for r in results:
        tag = "OK" if not r["error"] else "FAIL"
        print(
            f"  {tag:4s} {r['symbol']:6s} {r['view']:4s} "
            f"conv={r['conviction']:3d} {r['elapsed']:5.1f}s {r['methods']}"
        )
    if fail:
        print("\nFailed symbols:")
        for r in fail:
            print(f"  {r['symbol']}: {r['error']}")


if __name__ == "__main__":
    main()
