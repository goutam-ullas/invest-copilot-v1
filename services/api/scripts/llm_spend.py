#!/usr/bin/env python3
from __future__ import annotations

"""Print the Anthropic spend breakdown from the llm_usage ledger.

Usage:
    PYTHONPATH=. python scripts/llm_spend.py [hours]
"""

import sys

from app.integrations.llm_usage import summarize_spend


def main() -> None:
    hours = int(sys.argv[1]) if len(sys.argv) > 1 else 24
    out = summarize_spend(hours=hours)
    if not out.get("ok"):
        print("ERROR:", out.get("error"))
        return
    print(f"=== LLM spend, last {hours}h ===  total=${out['total_usd']:.2f}")
    print(f"{'feature':<40} {'model':<28} {'calls':>6} {'tokens':>12} {'cost':>9}")
    for r in out["rows"]:
        print(f"{(r['feature'] or '?'):<40} {(r['model'] or '?'):<28} "
              f"{int(r['calls'] or 0):>6} {int(r['tokens'] or 0):>12} "
              f"${float(r['cost'] or 0):>8.3f}")


if __name__ == "__main__":
    main()
