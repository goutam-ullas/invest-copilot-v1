#!/usr/bin/env python3
"""Run historical driver replay/backfill for analysis calibration."""
from __future__ import annotations

import argparse
import json


def _csv(value: str | None) -> list[str] | None:
    if not value:
        return None
    return [x.strip().upper() for x in value.split(",") if x.strip()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="us")
    ap.add_argument("--symbols", help="Optional comma-separated symbol subset.")
    ap.add_argument("--from-date", help="Only replay actual prints on/after this YYYY-MM-DD date.")
    ap.add_argument("--to-date", help="Only replay actual prints on/before this YYYY-MM-DD date.")
    ap.add_argument("--min-prior", type=int, default=4)
    ap.add_argument("--max-rows", type=int, default=5000)
    ap.add_argument("--persist", action="store_true", help="Write replay rows to analysis_forecast_ledger.")
    ap.add_argument("--json", action="store_true", help="Print machine-readable JSON only.")
    args = ap.parse_args()

    from app.core.local_parity import apply_prod_parity
    apply_prod_parity()

    from app.db import get_engine
    from app.engines.drivers import forecast_ledger as FL

    with get_engine().connect() as conn:
        result = FL.run_historical_replay(
            conn,
            region=args.region,
            symbols=_csv(args.symbols),
            min_prior=args.min_prior,
            from_date=args.from_date,
            to_date=args.to_date,
            max_rows=args.max_rows,
            persist=args.persist,
        )
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(
            "analysis replay "
            f"generated={result.get('generated')} inserted={result.get('inserted')} "
            f"persisted={result.get('persisted')}"
        )
        print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
