#!/usr/bin/env python3
"""Run adversarial debate on all portfolio symbols (no Lead Analyst).

Usage (on Fly.io):
    cd /app && PYTHONPATH=/app ANALYST_ADVERSARIAL_DEBATE=1 LEAD_ANALYST_ENABLED=0 \
        DEBATE_ACTIVE_COVERAGE_ONLY=0 python scripts/run_debate_portfolio.py
"""
from __future__ import annotations

import logging
import os
import time

# Force debate ON, Lead Analyst OFF
os.environ["ANALYST_ADVERSARIAL_DEBATE"] = "1"
os.environ["LEAD_ANALYST_ENABLED"] = "0"
os.environ["DEBATE_ACTIVE_COVERAGE_ONLY"] = "0"

logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
log = logging.getLogger("debate_portfolio")

from app.db import get_engine
from sqlalchemy import text


def main():
    eng = get_engine()

    # Parse optional --user=<id> flag
    import sys
    user_filter = None
    for arg in sys.argv[1:]:
        if arg.startswith("--user="):
            user_filter = arg.split("=", 1)[1]

    # Get portfolio symbols with screen data
    with eng.connect() as conn:
        if user_filter:
            rows = conn.execute(text(
                "SELECT DISTINCT pp.symbol "
                "FROM portfolio_positions pp "
                "JOIN screen_results sr ON sr.symbol = pp.symbol "
                "WHERE pp.qty > 0 AND pp.user_id = :uid "
                "AND sr.price IS NOT NULL AND sr.sector IS NOT NULL "
                "ORDER BY pp.symbol"
            ), {"uid": user_filter}).fetchall()
        else:
            rows = conn.execute(text(
                "SELECT DISTINCT pp.symbol "
                "FROM portfolio_positions pp "
                "JOIN screen_results sr ON sr.symbol = pp.symbol "
                "WHERE pp.qty > 0 AND sr.price IS NOT NULL AND sr.sector IS NOT NULL "
                "ORDER BY pp.symbol"
            )).fetchall()
    syms = [r[0] for r in rows]
    print(f"Portfolio symbols with screen data: {len(syms)}{f' (user={user_filter})' if user_filter else ''}")
    print(f"Symbols: {', '.join(syms)}")

    # Run analyst pipeline (debate path, no LA)
    from app.engines.analyst import run_analyst_latest

    t0 = time.time()
    result = run_analyst_latest(
        symbols_override=syms,
        process_limit=120,
        region="us",
    )
    elapsed = time.time() - t0

    print(f"\n{'='*70}")
    print(f"DEBATE AGENT RESULTS ({elapsed:.0f}s)")
    print(f"{'='*70}")
    print(f"OK: {result.get('ok')}")
    print(f"Symbols processed: {result.get('symbols_processed')}")
    print(f"Errors: {result.get('errors')}")

    # Now read back the results from analyst_rankings
    with eng.connect() as conn:
        latest_ts = conn.execute(text(
            "SELECT MAX(run_ts) FROM analyst_rankings"
        )).scalar()

        if latest_ts:
            ranked = conn.execute(text(
                "SELECT symbol, analyst_view, conviction, upside_pct "
                "FROM analyst_rankings "
                "WHERE run_ts = :ts "
                "ORDER BY analyst_view DESC, conviction DESC"
            ), {"ts": latest_ts}).fetchall()

            views = {"POSITIVE": [], "NEUTRAL": [], "NEGATIVE": []}
            for r in ranked:
                sym, view, conv, up = r
                up_str = f"{float(up)*100:+.1f}%" if up else "N/A"
                views.setdefault(view or "NEUTRAL", []).append(
                    f"  {sym:<8} conv={int(conv):3d}  upside={up_str}"
                )

            print(f"\nView Distribution:")
            for v in ("POSITIVE", "NEUTRAL", "NEGATIVE"):
                items = views.get(v, [])
                print(f"\n  {v} ({len(items)}):")
                for item in items[:20]:
                    print(f"    {item}")
                if len(items) > 20:
                    print(f"    ... and {len(items)-20} more")

            total = sum(len(v) for v in views.values())
            pos = len(views.get("POSITIVE", []))
            neu = len(views.get("NEUTRAL", []))
            neg = len(views.get("NEGATIVE", []))
            print(f"\nSUMMARY: {total} symbols")
            print(f"  POSITIVE: {pos} ({pos/total*100:.0f}%)" if total else "")
            print(f"  NEUTRAL:  {neu} ({neu/total*100:.0f}%)" if total else "")
            print(f"  NEGATIVE: {neg} ({neg/total*100:.0f}%)" if total else "")
            convictions = [int(r[2]) for r in ranked if r[2]]
            if convictions:
                print(f"  Avg conviction: {sum(convictions)/len(convictions):.0f}")
                print(f"  Conviction range: {min(convictions)}-{max(convictions)}")


if __name__ == "__main__":
    main()
