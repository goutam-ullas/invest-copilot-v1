#!/usr/bin/env python3
"""Backfill 13F institutional ownership into `institutional_ownership`.

Reverses SEC EDGAR: parses the latest 13F-HR information table of each
curated large filer (Vanguard/BlackRock/State Street/…) and matches holdings
to coverage symbols by CUSIP. Free, accurate alternative to FMP's paywalled
institutional-holder endpoint.

Usage (from services/api, with venv active):
    PYTHONPATH=. .venv/bin/python scripts/backfill_institutional.py            # AAPL/NVDA + active coverage
    PYTHONPATH=. .venv/bin/python scripts/backfill_institutional.py AAPL NVDA  # specific symbols
    PYTHONPATH=. .venv/bin/python scripts/backfill_institutional.py --all      # every CUSIP-mapped symbol
"""
from __future__ import annotations

import sys

from app.engines.institutional_engine import (
    SYMBOL_CUSIP,
    fetch_institutional_signal,
    run_institutional_refresh,
)


def _resolve_symbols(argv: list[str]) -> list[str]:
    args = [a for a in argv if not a.startswith("-")]
    if "--all" in argv:
        return sorted(SYMBOL_CUSIP.keys())
    if args:
        return [a.upper() for a in args]
    # Default: AAPL/NVDA (the verification pair) + active coverage.
    symbols = {"AAPL", "NVDA"}
    try:
        from app.engines.coverage_manager import get_all_active_coverage_symbols
        symbols.update(get_all_active_coverage_symbols(region="us") or [])
    except Exception:
        pass
    return sorted(symbols)


def main() -> None:
    symbols = _resolve_symbols(sys.argv[1:])
    mapped = [s for s in symbols if s in SYMBOL_CUSIP]
    unmapped = [s for s in symbols if s not in SYMBOL_CUSIP]

    print(f"Requested {len(symbols)} symbols; {len(mapped)} have a CUSIP mapping.")
    if unmapped:
        print(f"  (skipping {len(unmapped)} unmapped: {', '.join(unmapped[:20])}"
              f"{'…' if len(unmapped) > 20 else ''})")
    if not mapped:
        print("Nothing to do — no CUSIP-mapped symbols. Add them to SYMBOL_CUSIP.")
        return

    print(f"\nRunning 13F refresh across {len(mapped)} symbols "
          f"(loops over curated filers; this takes a few minutes)…\n")
    result = run_institutional_refresh(symbols=mapped, region="us")
    print(f"Refresh result: {result}\n")

    # Verification readback for the marquee pair (and any explicitly requested).
    check = [s for s in ("AAPL", "NVDA") if s in mapped]
    check += [s for s in mapped if s not in check][:3]
    for sym in check:
        sig = fetch_institutional_signal(sym)
        if not sig:
            print(f"{sym}: NO DATA")
            continue
        print(f"{sym}: as_of={sig['as_of']} holders={sig['holder_count']} "
              f"total_shares={sig['total_shares']:,.0f} "
              f"net_flow={sig.get('net_change_shares')}")
        for h in sig["top_holders"][:5]:
            shares = h.get("shares")
            print(f"    {h['institution_name']}: "
                  f"{shares:,.0f} sh" if shares is not None else f"    {h['institution_name']}: n/a")


if __name__ == "__main__":
    main()
