#!/usr/bin/env python3
"""Run the unified expectations pipeline over a symbol set.

    python -m scripts.run_symbol_expectations AAPL MSFT
    python -m scripts.run_symbol_expectations --demo            # the See-it-live 8
    python -m scripts.run_symbol_expectations --demo --no-llm   # deterministic, free

`--no-llm` runs inversion, the three frontier positions and the falsifier
triggers only. That leg is deterministic and costs nothing, so it is safe over
any universe. Without it the run also types claims and narrates, both cached by
card_id -- a symbol whose price, kernel and cohort have not moved costs nothing
on a re-run.

This does NOT run the Lead Analyst, deliberately (architecture v1.3).
"""
from __future__ import annotations

import logging
import sys

logging.basicConfig(level=logging.ERROR, format="%(name)s: %(message)s")

from app.core.local_parity import apply_prod_parity  # noqa: E402
apply_prod_parity()

# A standalone entry point that can make paid calls must install the usage
# ledger, or its spend reads $0 in llm_usage no matter what it costs.
from app.integrations.llm_usage import ensure_tracking_for_standalone_run  # noqa: E402

from app.engines.expectations.unified_pipeline import run_symbol_expectations  # noqa: E402

# The "See it live" surface: /demo seeds demo_seeder.TEMPLATES["tech_heavy"].
DEMO = ["AAPL", "MSFT", "NVDA", "GOOGL", "META", "AMZN", "TSM", "AVGO"]


def main() -> int:
    argv = sys.argv[1:]
    with_llm = "--no-llm" not in argv
    syms = [a.upper() for a in argv if not a.startswith("--")]
    if "--demo" in argv or not syms:
        syms = DEMO
    ensure_tracking_for_standalone_run("unified expectations pipeline")

    print(f"  {len(syms)} symbols · with_llm={with_llm}\n")
    ok = abstain = failed = 0
    for s in syms:
        r = run_symbol_expectations(s, with_llm=with_llm)
        if not r.get("ok"):
            print(f"  {s:6s} FAILED {r.get('reason') or r.get('error')}")
            failed += 1
        elif not r.get("invertible"):
            print(f"  {s:6s} abstains ({r.get('reason')})")
            abstain += 1
        else:
            pct = r.get("required_growth_pctile")
            sc = r.get("scenarios") or []
            rng = (f"{min(x['required_5y_cagr'] for x in sc)*100:.1f}"
                   f"-{max(x['required_5y_cagr'] for x in sc)*100:.1f}%") if sc else "—"
            print(f"  {s:6s} required {rng}"
                  f"  p{round((pct or 0)*100):<3d}"
                  f"  triggers={r.get('triggers_written')}"
                  f"  claims={r.get('claims', '-')}"
                  f"  narration={r.get('narration', '-')}")
            ok += 1
    print(f"\n  ok {ok} · abstained {abstain} · failed {failed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
