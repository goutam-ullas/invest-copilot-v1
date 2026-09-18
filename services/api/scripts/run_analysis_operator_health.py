#!/usr/bin/env python3
"""Print owner-only analysis integrity health."""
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
    ap.add_argument("--scope", default="demo_portfolio")
    ap.add_argument("--symbols", help="Optional comma-separated symbol subset.")
    ap.add_argument("--min-sample", type=int, default=5)
    args = ap.parse_args()

    from app.core.local_parity import apply_prod_parity
    apply_prod_parity()

    from app.db import get_engine
    from app.engines.drivers import forecast_ledger as FL

    with get_engine().connect() as conn:
        result = FL.operator_health_report(
            conn,
            region=args.region,
            scope=args.scope,
            symbols=_csv(args.symbols),
            min_sample=args.min_sample,
        )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
