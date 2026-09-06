#!/usr/bin/env python3
"""Seam C v2 for a list of names (driver-model plan, Phase 6).

    python -m scripts.driver_case --symbols=AAPL,MSFT [--force] [--model=claude-opus-5]

One Opus call per name on a cache miss (--force regenerates). Prints the
guard log and the case text.
"""
from __future__ import annotations

import json
import sys

from app.integrations.llm_usage import ensure_tracking_for_standalone_run


def main() -> int:
    ensure_tracking_for_standalone_run("driver case v2 (Seam C)")
    symbols, force, model = [], False, None
    for a in sys.argv[1:]:
        if a.startswith("--symbols="):
            symbols = [x.strip().upper() for x in a.split("=", 1)[1].split(",") if x.strip()]
        elif a == "--force":
            force = True
        elif a.startswith("--model="):
            model = a.split("=", 1)[1]
    if not symbols:
        print("--symbols=A,B required"); return 2
    from app.engines.drivers.case import generate_for_symbol, render_text
    summary = []
    for s in symbols:
        r = generate_for_symbol(s, "us", model=model, force=force)
        print(f"\n{s}: ok={r.get('ok')} cached={r.get('cached')} stale={r.get('stale')} leaks={r.get('leaks_caught')} "
              f"model={r.get('model')}" + (f" reason={r.get('reason')} {r.get('error') or ''}" if not r.get("ok") else ""))
        for g in r.get("guard_log") or []:
            print("   guard:", g)
        print(render_text(r))
        summary.append({"symbol": s, "ok": r.get("ok"), "leaks": r.get("leaks_caught")})
    print("\nSUMMARY", json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
