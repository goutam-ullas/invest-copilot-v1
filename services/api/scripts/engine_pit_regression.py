#!/usr/bin/env python3
"""Run the Expectations Engine anchored blind-PIT REGRESSION SUITE (PR-5.2).

Replays the engine as-of a historical anchor over the known failure cases (JPM →
abstain, PFE → not-euphoric, NVDA → bounded + reproducible, KO → published) and
asserts the structural properties the redesign must hold, recording each replay's
leakage_score.

  --anchor=2026-04-05   anchor date (default: 90 days ago)
  --llm                 run the LLM grader seats too (records llm_cutoff_ok;
                        default OFF = the PIT-clean deterministic-seat replay)
  --persist             write pit_engine_runs rows (else read-only unless
                        XE_PIT_ENGINE_ENABLED)
  --region=us

Exit code 0 = all regression cases pass, 1 = a case failed / setup error.
"""
from __future__ import annotations

import json
import logging
import sys

logging.basicConfig(level=logging.ERROR, format="%(name)s: %(message)s")

from app.evals.engine_pit_regression import run_regression  # noqa: E402


def main() -> int:
    anchor = None
    region = "us"
    run_llm = False
    persist = None
    for arg in sys.argv[1:]:
        if arg.startswith("--anchor="):
            anchor = arg.split("=", 1)[1].strip()
        elif arg == "--llm":
            run_llm = True
        elif arg == "--persist":
            persist = True
        elif arg.startswith("--region="):
            region = arg.split("=", 1)[1].strip()
        elif arg in ("-h", "--help"):
            print(__doc__)
            return 0

    res = run_regression(anchor, region, run_llm=run_llm, persist=persist)
    if not res.get("ok"):
        print(f"REGRESSION SETUP FAILED: {res.get('error')}")
        return 1

    print(f"ANCHORED BLIND-PIT REGRESSION @ {res['anchor_date']} "
          f"(run_llm={res['run_llm']})\n")
    for r in res.get("results", []):
        mark = "PASS ✅" if r["pass"] else "FAIL ❌"
        print(f"  {r['symbol']:6} [{r['kind']:22}] {mark}")
        print(f"         {r['detail']}")
        print(f"         leakage={r.get('leakage_score')} "
              f"llm_cutoff_ok={r.get('llm_cutoff_ok')} | {r['why']}")
    leak = res.get("leakage") or {}
    print(f"\nleakage: mean={leak.get('mean')} max={leak.get('max')}")
    if leak.get("note"):
        print(f"   ({leak['note']})")
    print(f"\nPASSED {res['passed']}/{res['passed'] + res['failed']} → "
          f"{'ALL PASS ✅' if res.get('all_pass') else 'FAIL ❌'}")
    return 0 if res.get("all_pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
