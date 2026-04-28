"""Pre-flight check: which historical_replay scenarios have SPY price
coverage in market_price_daily?

Run after every backfill of historical SPY closes. Prints a per-scenario
table with row counts and the first/last observed dates within each
event window. Any row with `coverage = 0` is unusable for replay until
SPY data is backfilled for that window.

Usage:
    python -m services.api.scripts.check_replay_coverage

This is a read-only diagnostic — does not write any data.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from sqlalchemy import text  # noqa: E402

from app.db import get_engine  # noqa: E402
from app.engines.historical_replay import SCENARIOS, SPY_BENCHMARK_SYMBOL  # noqa: E402


def main() -> int:
    eng = get_engine()
    print(f"{'scenario':<28} {'rows':>6}  {'first':>12}  {'last':>12}  status")
    print("-" * 80)
    bad_count = 0
    with eng.connect() as conn:
        for sid, sc in SCENARIOS.items():
            row = conn.execute(text("""
                SELECT COUNT(*), MIN(ts), MAX(ts)
                FROM market_price_daily
                WHERE symbol = :sym
                  AND ts >= :start AND ts <= :end
            """), {
                "sym": SPY_BENCHMARK_SYMBOL,
                "start": sc["start"],
                "end": sc["end"],
            }).fetchone()
            count, first_ts, last_ts = row[0], row[1], row[2]
            status = "OK" if count > 5 else "MISSING"
            if status != "OK":
                bad_count += 1
            print(
                f"{sid:<28} {count:>6}  "
                f"{str(first_ts or '-'): >12}  {str(last_ts or '-'): >12}  "
                f"{status}"
            )
    if bad_count:
        print(
            f"\n{bad_count} of {len(SCENARIOS)} scenarios are missing SPY "
            f"coverage. Run market-data backfill before relying on replay."
        )
        return 1
    print(f"\nAll {len(SCENARIOS)} scenarios have SPY coverage.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
