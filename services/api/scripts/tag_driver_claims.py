#!/usr/bin/env python3
"""Seam B for a list of names (driver-model plan, Phase 5).

    python -m scripts.tag_driver_claims --symbols=AAPL,MSFT [--model=claude-haiku-4-5] [--max-calls=200]

Rules first, then the cache, then one model call per claim that is left.
Prints the counts and the evidence lean per driver afterwards.
"""
from __future__ import annotations

import json
import sys

from app.integrations.llm_usage import ensure_tracking_for_standalone_run


def main() -> int:
    ensure_tracking_for_standalone_run("driver claim tagging (Seam B)")
    symbols, model, max_calls = [], None, 200
    for a in sys.argv[1:]:
        if a.startswith("--symbols="):
            symbols = [x.strip().upper() for x in a.split("=", 1)[1].split(",") if x.strip()]
        elif a.startswith("--model="):
            model = a.split("=", 1)[1]
        elif a.startswith("--max-calls="):
            max_calls = int(a.split("=", 1)[1])
    if not symbols:
        print("--symbols=A,B required"); return 2
    from app.db import get_engine
    from app.engines.drivers.store import latest_structure
    from app.engines.drivers.tagging import evidence_for_table, tag_claims
    summary = []
    with get_engine().connect() as conn:
        for s in symbols:
            r = tag_claims(s, "us", conn=conn, model=model, run_model=True, max_model_calls=max_calls)
            cts = r.get("counts") or {}
            print(f"\n{s}: ok={r.get('ok')} v{r.get('version')} claims={r.get('n_claims')} counts={json.dumps(cts)}"
                  + (f" error={r.get('error') or r.get('reason')}" if not r.get("ok") else "")
                  + (f"  !! only {cts.get('persisted')} of {cts.get('fresh')} fresh tags reached the cache"
                     if cts.get("fresh") and cts.get("persisted", 0) < cts["fresh"] else ""))
            row = latest_structure(conn, s, "us")
            if row:
                ev = evidence_for_table(s, conn, row["structure"], row["version"], "us")
                for did, e in ev.items():
                    print(f"   {did:44s} lean={str(e.get('lean')):7s} {e.get('basis')}")
            summary.append({"symbol": s, "ok": r.get("ok"), "counts": r.get("counts")})
    print("\nSUMMARY", json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
