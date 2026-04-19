#!/usr/bin/env python3
"""Print the most recent UBER analyst_research row in Phase 7.2 shape."""
from __future__ import annotations
import json
import sys


def main() -> int:
    from app.db import get_engine
    from sqlalchemy import text

    eng = get_engine()
    with eng.connect() as conn:
        row = conn.execute(text("""
            SELECT view, conviction, target_range, upside_pct, checklist_json, run_ts
            FROM analyst_research
            WHERE symbol = :sym
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": "UBER"}).fetchone()

    if not row:
        print("No UBER row found", file=sys.stderr)
        return 2

    view, conv, tr, up, ck, rt = row
    print(f"run_ts     : {rt}")
    print(f"view       : {view}")
    print(f"conviction : {conv}")
    print(f"upside_pct : {up}")
    print(f"target_range:")
    print(json.dumps(tr, indent=2, default=str) if tr else "  (null)")
    if isinstance(ck, dict):
        print(f"\nChecklist keys : {sorted(ck.keys())}")
        print(f"expected_price : {ck.get('expected_price')}")
        print(f"scenario_probs : {ck.get('scenario_probabilities')}")
        print(f"reconciliation_forced : {ck.get('reconciliation_forced')}")
        print(f"finalize_retries      : {ck.get('finalize_retries')}")
        caveats = ck.get("caveats") or []
        print(f"\nCaveats ({len(caveats)}):")
        for c in caveats:
            print(f"  [{c.get('severity')}] {c.get('category')}: {c.get('description')[:120]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
