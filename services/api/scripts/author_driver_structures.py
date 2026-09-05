#!/usr/bin/env python3
"""Seam A for a list of names (driver-model plan, Phase 1).

    python -m scripts.author_driver_structures --symbols=AAPL,MSFT [--force] [--model=claude-opus-5]

One model call per name. Prints status, archetype, drivers and the identity
result; the fallback exists for every name afterwards whatever happens.
"""
from __future__ import annotations

import json
import sys

from app.integrations.llm_usage import ensure_tracking_for_standalone_run


def main() -> int:
    ensure_tracking_for_standalone_run("driver structure authoring (Seam A)")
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
    from app.engines.drivers.structure_author import author_structure
    summary = []
    for s in symbols:
        r = author_structure(s, "us", force=force, model=model)
        ident = r.get("identity") or {}
        print(f"\n{s}: status={r.get('status')} v{r.get('version')} archetype={r.get('archetype')}"
              f"  identity ok={ident.get('ok')} max_err={ident.get('max_error')} years={ident.get('years_checked')}")
        print("  drivers:", r.get("drivers"))
        for d in ident.get("decomposition") or []:
            print("  decomposition:", d)
        if r.get("reasons"):
            print("  reasons:", r["reasons"])
        summary.append({"symbol": s, "status": r.get("status"), "ok": r.get("ok"), "reasons": r.get("reasons")})
    print("\nSUMMARY", json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
