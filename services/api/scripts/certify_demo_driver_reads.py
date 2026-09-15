#!/usr/bin/env python3
"""Certify the driver reads used by the demo portfolio.

The script runs the same consult path the product serves. With persistence on
(the default), actionable gate failures can trigger the deterministic repair
pass before the final read is scored.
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
    flags = audit.get("flags") or []
    polish = audit.get("polish") or ((audit.get("checks") or {}).get("polish") or {})
    return {
        "symbol": read.get("symbol"),
        "ok": bool(read.get("ok")),
        "version": ((read.get("structure") or {}).get("version")),
        "structure_status": ((read.get("structure") or {}).get("status")),
        "gate": gate.get("status") or "unknown",
        "blockers": [b.get("code") for b in (gate.get("blockers") or []) if isinstance(b, dict)],
        "warnings": [w.get("code") for w in (gate.get("warnings") or []) if isinstance(w, dict)],
        "high_flags": [f.get("code") for f in flags if isinstance(f, dict) and f.get("severity") == "high"],
        "medium_flags": [f.get("code") for f in flags if isinstance(f, dict) and f.get("severity") == "medium"],
        "polish": polish.get("grade") or "unknown",
        "polish_reasons": polish.get("reasons") or [],
        "coverage": (read.get("coverage") or {}).get("share_with_4_quarterly"),
        "repair": ((audit.get("repair") or {}).get("changed") if isinstance(audit.get("repair"), dict) else None),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", help="Comma-separated symbols. Defaults to demo holdings except TSM.")
    ap.add_argument("--include-tsm", action="store_true", help="Include TSM even though the known non-US filing gap may fail.")
    ap.add_argument("--no-persist", action="store_true", help="Do not persist reads or run repair-triggered consult recursion.")
    ap.add_argument("--allow-degraded", action="store_true", help="Print failures but exit zero.")
    ap.add_argument("--level", choices=("pass", "polished", "showcase"), default="showcase",
                    help="Required quality level. Defaults to showcase for the demo portfolio.")
    ap.add_argument("--json", action="store_true", help="Print machine-readable JSON only.")
    args = ap.parse_args()

    symbols = _csv(args.symbols) or list(DEFAULT_SYMBOLS)
    if args.include_tsm and "TSM" not in symbols:
        symbols.append("TSM")

    from app.db import get_engine
    from app.engines.drivers.consultation import consult

    rows: list[dict[str, Any]] = []
    with get_engine().connect() as conn:
        for sym in symbols:
            try:
                read = consult(sym, "us", conn=conn, persist=not args.no_persist, _sanitize_audit=False)
                rows.append(_row(read if isinstance(read, dict) else {"symbol": sym, "ok": False}))
            except Exception as e:
                rows.append({"symbol": sym, "ok": False, "gate": "error", "blockers": ["exception"], "warnings": [],
                             "high_flags": ["exception"], "medium_flags": [], "error": str(e)[:200]})

    levels = {"pass": 0, "polished": 1, "showcase": 2}
    failed = []
    for r in rows:
        quality = r.get("polish") if r.get("polish") in levels else ("pass" if r.get("gate") == "pass" and not r.get("high_flags") else "blocked")
        if not r.get("ok") or r.get("gate") != "pass" or r.get("high_flags") or levels.get(str(quality), -1) < levels[args.level]:
            failed.append(r)
    payload = {"ok": not failed, "symbols": rows, "failed": [r.get("symbol") for r in failed]}
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        for r in rows:
            print(
                f"{r.get('symbol'):>5} gate={r.get('gate')} high={','.join(r.get('high_flags') or []) or '-'} "
                f"warn={','.join(r.get('warnings') or []) or '-'} coverage={r.get('coverage')} "
                f"polish={r.get('polish')} v{r.get('version')} {r.get('structure_status')}"
            )
        print("PASS" if not failed else "FAIL " + ",".join(str(r.get("symbol")) for r in failed))
    return 0 if (not failed or args.allow_degraded) else 1


if __name__ == "__main__":
    raise SystemExit(main())
