"""Generate the L4 case for named symbols. The only script here that spends.

One call per symbol per card_id, cached, so re-running is free until the price,
the kernel or the cohort moves. Defaults to a dry run: it reports what it WOULD
spend and touches no provider until `--generate` is passed.

    python scripts/run_case_layer.py --symbols=NVDA,AAPL           # dry
    python scripts/run_case_layer.py --symbols=NVDA,AAPL --generate
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", required=True)
    ap.add_argument("--region", default="us")
    ap.add_argument("--generate", action="store_true",
                    help="actually call the model (costs money)")
    ap.add_argument("--model", default=None)
    args = ap.parse_args()

    from app.db import get_engine
    from app.engines.expectations import case_layer as CL

    syms = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    if args.generate and not CL.CASE_LAYER_ENABLED:
        print("XE_CASE_LAYER_ENABLED is off — nothing would be generated.")
        return 1

    hits, misses, made, failed = 0, 0, 0, 0
    with get_engine().connect() as conn:
        for s in syms:
            res = CL.case_for_symbol(s, region=args.region, conn=conn,
                                     allow_generate=args.generate,
                                     model=args.model)
            if res.get("cached"):
                hits += 1
                print(f"{s:6s} cached      card={res.get('card_id','')[:12]}")
            elif res.get("ok"):
                made += 1
                drv = res.get("drivers") or []
                print(f"{s:6s} GENERATED   card={res.get('card_id','')[:12]} "
                      f"drivers={len(drv)} priceable={res.get('n_priceable_drivers')} "
                      f"dropped={list((res.get('dropped_fields') or {}).keys())}")
            elif res.get("reason") == "not_generated_for_this_card":
                misses += 1
                print(f"{s:6s} would generate (card={res.get('card_id','')[:12]})")
            else:
                failed += 1
                print(f"{s:6s} FAILED      {res.get('reason')} {res.get('error','')}")

    print(f"\ncached={hits} would_generate={misses} generated={made} failed={failed}")
    if not args.generate and misses:
        print("dry run — pass --generate to spend")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
