#!/usr/bin/env python3
"""Run and persist an analysis-quality baseline over a symbol set.

Default scope is the "See it live" portfolio. The script calls the same
driver consultation path as the UI, so the baseline measures the product users
actually see rather than a separate evaluation path.
"""
from __future__ import annotations

import argparse
import json


DEFAULT_SYMBOLS = ["AAPL", "MSFT", "NVDA", "GOOGL", "META", "AMZN", "AVGO", "UBER"]


def _csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [x.strip().upper() for x in value.split(",") if x.strip()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", help="Comma-separated symbols. Defaults to demo holdings except TSM.")
    ap.add_argument("--include-tsm", action="store_true", help="Include TSM.")
    ap.add_argument("--scope", default="demo_portfolio", help="Baseline scope label.")
    ap.add_argument("--region", default="us")
    ap.add_argument("--no-persist", action="store_true", help="Do not persist consult outputs or baseline.")
    ap.add_argument("--json", action="store_true", help="Print machine-readable JSON only.")
    args = ap.parse_args()

    symbols = _csv(args.symbols) or list(DEFAULT_SYMBOLS)
    if args.include_tsm and "TSM" not in symbols:
        symbols.append("TSM")

    from app.core.local_parity import apply_prod_parity
    apply_prod_parity()

    from app.engines.drivers import forecast_ledger as FL

    baseline = FL.run_quality_baseline(
        symbols,
        region=args.region,
        scope=args.scope,
        include_tsm=args.include_tsm,
        persist=not args.no_persist,
    )

    if args.json:
        print(json.dumps(baseline, indent=2, sort_keys=True))
    else:
        print(f"analysis baseline {baseline.get('run_id') or '(not persisted)'} · {args.scope} · {len(symbols)} symbols")
        for r in (baseline.get("rows") or []):
            print(
                f"{str(r.get('symbol') or ''):>5} gate={r.get('gate')} polish={r.get('polish')} "
                f"high={','.join(r.get('high_flags') or []) or '-'} warnings={','.join(r.get('warnings') or []) or '-'}"
            )
        print(json.dumps({"metrics": baseline["metrics"], "ledger": baseline.get("ledger")}, indent=2, sort_keys=True))
    return 0 if baseline.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
