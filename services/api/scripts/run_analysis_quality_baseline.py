#!/usr/bin/env python3
"""Run and persist an analysis-quality baseline over a symbol set.

Default scope is the "See it live" portfolio. The script calls the same
driver consultation path as the UI, so the baseline measures the product users
actually see rather than a separate evaluation path.
"""
from __future__ import annotations

import argparse
import json
from typing import Any


DEFAULT_SYMBOLS = ["AAPL", "MSFT", "NVDA", "GOOGL", "META", "AMZN", "AVGO", "UBER"]


def _csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [x.strip().upper() for x in value.split(",") if x.strip()]


def _row(read: dict[str, Any]) -> dict[str, Any]:
    audit = read.get("audit") or {}
    gate = audit.get("gate") or {}
    polish = audit.get("polish") or ((audit.get("checks") or {}).get("polish") or {})
    return {
        "symbol": read.get("symbol"),
        "ok": bool(read.get("ok")),
        "version": ((read.get("structure") or {}).get("version")),
        "gate": gate.get("status") or ("missing" if read.get("ok") else "failed"),
        "polish": polish.get("grade") or "unknown",
        "blockers": [b.get("code") for b in (gate.get("blockers") or []) if isinstance(b, dict)],
        "warnings": [w.get("code") for w in (gate.get("warnings") or []) if isinstance(w, dict)],
        "high": [f.get("code") for f in (audit.get("flags") or []) if isinstance(f, dict) and f.get("severity") == "high"],
        "medium": [f.get("code") for f in (audit.get("flags") or []) if isinstance(f, dict) and f.get("severity") == "medium"],
        "coverage": (read.get("coverage") or {}).get("share_with_4_quarterly"),
    }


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

    from app.db import get_engine
    from app.engines.drivers.consultation import consult
    from app.engines.drivers import forecast_ledger as FL

    reads: list[dict[str, Any]] = []
    with get_engine().connect() as conn:
        for sym in symbols:
            try:
                read = consult(sym, args.region, conn=conn, persist=not args.no_persist, _sanitize_audit=False)
                reads.append(read if isinstance(read, dict) else {"symbol": sym, "ok": False})
            except Exception as e:
                reads.append({"symbol": sym, "ok": False, "error": str(e)[:200]})
        baseline = FL.build_quality_baseline(reads, scope=args.scope, region=args.region)
        baseline["ledger"] = FL.ledger_counts(conn, args.region)
        if not args.no_persist:
            baseline["run_id"] = FL.persist_quality_baseline(conn, baseline)

    if args.json:
        print(json.dumps(baseline, indent=2, sort_keys=True))
    else:
        print(f"analysis baseline {baseline.get('run_id') or '(not persisted)'} · {args.scope} · {len(symbols)} symbols")
        for r in [_row(x) for x in reads]:
            print(
                f"{str(r.get('symbol') or ''):>5} gate={r.get('gate')} polish={r.get('polish')} "
                f"high={','.join(r.get('high') or []) or '-'} warnings={','.join(r.get('warnings') or []) or '-'}"
            )
        print(json.dumps({"metrics": baseline["metrics"], "ledger": baseline.get("ledger")}, indent=2, sort_keys=True))
    return 0 if baseline.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
