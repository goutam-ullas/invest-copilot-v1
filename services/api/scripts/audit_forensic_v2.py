#!/usr/bin/env python
"""Read-only forensic v2 audit.

Recomputes the current forensic calculators for a symbol list (or latest
forensic universe) and prints JSON with data gaps, component coverage, and
score deltas versus the latest persisted row. It does not write to the DB.

Usage:
    cd services/api
    PYTHONPATH=. .venv/bin/python scripts/audit_forensic_v2.py --symbols ALAB NVDA TEM
    PYTHONPATH=. .venv/bin/python scripts/audit_forensic_v2.py --limit 500
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from app.db import get_engine
from app.engines.forensic_signals import (
    _extract_facts,
    compute_accruals,
    compute_altman_z_details,
    compute_beneish,
    compute_piotroski,
)


def _jsonable(value: Any) -> Any:
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


def _latest_symbols(conn, limit: int) -> list[str]:
    rows = conn.execute(
        text(
            """
            SELECT DISTINCT symbol
            FROM forensic_signals
            WHERE symbol IS NOT NULL
            ORDER BY symbol
            LIMIT :limit
            """
        ),
        {"limit": int(limit)},
    ).fetchall()
    return [str(r[0]).upper() for r in rows]


def _latest_row(conn, symbol: str) -> dict | None:
    row = conn.execute(
        text(
            """
            SELECT symbol, run_ts, beneish_m, beneish_flag, beneish_inputs,
                   piotroski_f, accruals_ratio, sloan_ratio, altman_z,
                   data_quality, interpretation
            FROM forensic_signals
            WHERE symbol = :symbol
            ORDER BY run_ts DESC
            LIMIT 1
            """
        ),
        {"symbol": symbol},
    ).fetchone()
    return dict(row._mapping) if row else None


def _market_cap(conn, symbol: str, region: str = "us") -> float | None:
    try:
        row = conn.execute(
            text(
                """
                SELECT market_cap
                FROM screen_results
                WHERE symbol = :symbol AND region = :region
                ORDER BY run_ts DESC
                LIMIT 1
                """
            ),
            {"symbol": symbol, "region": region},
        ).fetchone()
        return float(row[0]) if row and row[0] is not None else None
    except Exception:
        return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", nargs="*", help="Symbols to audit")
    parser.add_argument("--limit", type=int, default=500, help="Universe size when --symbols is omitted")
    args = parser.parse_args()

    eng = get_engine()
    rows: list[dict] = []
    gaps: Counter[str] = Counter()
    with eng.connect() as conn:
        symbols = [s.upper() for s in args.symbols] if args.symbols else _latest_symbols(conn, args.limit)
        for symbol in symbols:
            facts = _extract_facts(conn, symbol)
            latest = _latest_row(conn, symbol)
            if not facts:
                rows.append({"symbol": symbol, "status": "insufficient_facts", "latest": _jsonable(latest)})
                gaps["insufficient_facts"] += 1
                continue

            beneish = compute_beneish(facts)
            piotroski = compute_piotroski(facts)
            accruals = compute_accruals(facts)
            altman = compute_altman_z_details(facts, market_cap=_market_cap(conn, symbol))

            for missing in ((beneish or {}).get("coverage") or {}).get("missing", []):
                gaps[f"beneish_missing:{missing}"] += 1
            for missing in ((piotroski or {}).get("coverage") or {}).get("missing", []):
                gaps[f"piotroski_missing:{missing}"] += 1

            rows.append(
                {
                    "symbol": symbol,
                    "latest": _jsonable(latest),
                    "v2": {
                        "beneish": beneish,
                        "piotroski": piotroski,
                        "accruals": accruals,
                        "altman_applicability": altman,
                    },
                    "deltas": {
                        "beneish_m": (
                            round(float(beneish["beneish_m"]) - float(latest["beneish_m"]), 4)
                            if beneish and latest and latest.get("beneish_m") is not None
                            else None
                        ),
                        "piotroski_f": (
                            int(piotroski["piotroski_f"]) - int(latest["piotroski_f"])
                            if piotroski and latest and latest.get("piotroski_f") is not None
                            else None
                        ),
                    },
                }
            )

    print(json.dumps({
        "ok": True,
        "run_ts": datetime.now(timezone.utc).isoformat(),
        "count": len(rows),
        "gaps": dict(gaps),
        "rows": _jsonable(rows),
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
