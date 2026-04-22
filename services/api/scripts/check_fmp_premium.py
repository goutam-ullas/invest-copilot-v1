#!/usr/bin/env python3
"""
Phase 7.27/I1 — FMP Premium tier feasibility spike.

Tests whether `/price-target` (the per-analyst endpoint) returns usable
data on a given FMP API key. Run with a test Premium key BEFORE any
engineering work on Track I2 / I4 to confirm the vendor change is
worth the cost.

Usage:
    FMP_API_KEY=<test-premium-key> python -m scripts.check_fmp_premium

Output:
    For each of {NVDA, AAPL, MSFT, JPM}, prints:
      - HTTP status of /price-target call
      - Number of individual targets returned
      - Sample first 3 entries (truncated)
      - Fields present in the payload

Decision criteria (documented in plan Phase 7.27/I1):
    - All four symbols return ≥5 individual targets → GO
    - Fields include analystCompany / analystName, priceTarget, publishedDate → GO
    - Cost verified at ≤ $40/mo on FMP dashboard → GO
    - Otherwise: stop at Phase 7.27/I3 (bucket distribution), skip I2/I4.
"""

from __future__ import annotations

import json
import os
import sys
from pprint import pprint

import requests

_SYMBOLS = ["NVDA", "AAPL", "MSFT", "JPM"]
_BASE = "https://financialmodelingprep.com/stable"


def check_symbol(sym: str, key: str) -> dict:
    """Hit /price-target for one symbol. Returns a summary dict."""
    url = f"{_BASE}/price-target?symbol={sym}&limit=20&apikey={key}"
    try:
        r = requests.get(url, timeout=10)
        status = r.status_code
        if status == 200:
            try:
                data = r.json()
            except Exception:
                data = None
        else:
            data = None
    except requests.RequestException as e:
        return {"symbol": sym, "error": str(e)}

    if not isinstance(data, list):
        return {"symbol": sym, "status": status, "items": 0, "raw": str(data)[:200]}

    fields_seen: set[str] = set()
    for it in data[:10]:
        if isinstance(it, dict):
            fields_seen.update(it.keys())

    sample = []
    for it in data[:3]:
        if isinstance(it, dict):
            sample.append({
                "analystCompany": it.get("analystCompany"),
                "analystName": it.get("analystName"),
                "priceTarget": it.get("priceTarget"),
                "publishedDate": it.get("publishedDate"),
                "newsURL": it.get("newsURL"),
            })

    return {
        "symbol": sym,
        "status": status,
        "items": len(data),
        "fields": sorted(fields_seen),
        "sample": sample,
    }


def main() -> int:
    key = os.getenv("FMP_API_KEY") or os.getenv("FINANCIALMODELINGPREP_API_KEY")
    if not key:
        print("ERROR: set FMP_API_KEY env var to the test premium key", file=sys.stderr)
        return 2

    print(f"Testing {len(_SYMBOLS)} symbols against FMP /stable/price-target")
    print("Key suffix:", key[-4:])
    print("---")

    results: list[dict] = []
    for sym in _SYMBOLS:
        r = check_symbol(sym, key)
        results.append(r)
        print(f"\n{sym}:")
        print(f"  status: {r.get('status')}")
        print(f"  items:  {r.get('items', 0)}")
        if r.get("fields"):
            print(f"  fields: {r['fields']}")
        if r.get("sample"):
            print(f"  sample[0]: {json.dumps(r['sample'][0], default=str)}")
        if r.get("error"):
            print(f"  error: {r['error']}")

    # Pass/fail summary.
    print("\n---")
    all_ok = all(r.get("status") == 200 and r.get("items", 0) >= 5 for r in results)
    required_fields = {"analystCompany", "priceTarget", "publishedDate"}
    has_required = all(
        required_fields.issubset(set(r.get("fields", [])))
        for r in results
        if r.get("status") == 200
    )

    if all_ok and has_required:
        print("✓ GO — all symbols returned ≥5 targets with required fields")
        print("  Proceed with Phase 7.27/I2 (schema) + I4 (modal)")
        return 0

    print("✗ NO-GO")
    if not all_ok:
        print("  Some symbols returned <5 targets or non-200 status")
    if not has_required:
        print(f"  Missing one of: {required_fields}")
    print("  Stop at Phase 7.27/I3 (bucket distribution) — skip I2/I4.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
