#!/usr/bin/env python3
"""Seed the forecast ledger from verdicts already published.

Every Lead Analyst run since June 2026 emitted per-scenario growth and margin
forecasts into `analyst_research.checklist_json` and nothing kept them. They are
real forecasts made on known dates, so recovering them is not fabrication — and
it is the difference between the ledger producing its first measurement in about
a month (the June cohort clears the 15-month resolve lag soonest) rather than in
fifteen.

Each row is anchored to its OWN run date, so the baseline recorded is the
fundamentals that were filed and visible then. Anchoring to today would credit a
June forecast with a starting point it never saw.

    python -m scripts.backfill_forecast_assumptions [--dry-run] [--limit=N]
"""
from __future__ import annotations

import json
import sys

from sqlalchemy import text

from app.db import get_engine
from app.engines.assumption_ledger import record_forecast_assumptions


def main() -> int:
    dry = "--dry-run" in sys.argv
    limit = 1000
    for a in sys.argv[1:]:
        if a.startswith("--limit="):
            limit = int(a.split("=", 1)[1])

    eng = get_engine()
    seen = written = skipped = 0
    with eng.connect() as conn:
        rows = conn.execute(text("""
            SELECT symbol, region, run_ts, checklist_json
            FROM analyst_research
            WHERE model_version = 'lead_analyst:v1'
            ORDER BY run_ts
            LIMIT :lim
        """), {"lim": limit}).fetchall()

        for symbol, region, run_ts, cj in rows:
            seen += 1
            try:
                d = cj if isinstance(cj, dict) else json.loads(cj or "{}")
            except Exception:
                skipped += 1
                continue
            psa = d.get("per_scenario_assumptions")
            if not isinstance(psa, dict) or not psa:
                skipped += 1
                continue
            anchor = str(run_ts)[:10]
            if dry:
                have = [s for s in ("base", "bull", "bear")
                        if isinstance(psa.get(s), dict)
                        and (psa[s].get("growth_cagr") is not None
                             or psa[s].get("margin_y5") is not None)]
                print(f"  {symbol:6s} {anchor}  scenarios={have}")
                written += len(have)
                continue
            r = record_forecast_assumptions(
                symbol=symbol,
                run_ts=str(run_ts),
                per_scenario_assumptions=psa,
                region=region or "us",
                conn=conn,
                anchor_date=anchor,
            )
            written += int(r.get("written") or 0)

    print(f"\nrows seen={seen}  forecasts {'would be ' if dry else ''}written={written}  "
          f"no-assumptions={skipped}")
    return 0


if __name__ == "__main__":
    from app.integrations.llm_usage import ensure_tracking_for_standalone_run
    ensure_tracking_for_standalone_run("backfill forecast assumptions")
    raise SystemExit(main())
