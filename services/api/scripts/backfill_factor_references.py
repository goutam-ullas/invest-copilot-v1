"""Backfill daily price history for factor-reference symbols.

Phase 7.55-D-prep: ingests the symbols required by:
- factor_attribution.py (rates + credit factor regressions): ^TNX, HYG, LQD
- risk_validation.py reference portfolio (calibration backtest):
  SPY, XLK, XLF, XLY, XLE, XLU
- historical_replay.py overlay targets (counterfactual rebalancing):
  AGG, SHY, TLT, VXUS, GLD, BIL

Calls into the existing `sync_daily_history` engine which handles
vendor failover (Polygon → Finnhub → Stooq → FMP) and upsert
semantics. Stooq has no date limit, so 15 years of history lands
in one pass even on the free tier.

Usage:
    python -m services.api.scripts.backfill_factor_references
    python -m services.api.scripts.backfill_factor_references --symbols ^TNX HYG LQD
    python -m services.api.scripts.backfill_factor_references --lookback-days 3000

Idempotent: re-running upserts existing rows in place.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from sqlalchemy import text  # noqa: E402

from app.data.market_data import sync_daily_history  # noqa: E402
from app.db import get_engine  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)


# Default symbol set: factor proxies + harness reference portfolio +
# overlay targets. Roughly grouped by purpose.
DEFAULT_SYMBOLS = [
    # Factor proxies (rates + credit)
    "^TNX",   # 10y Treasury yield
    "HYG",    # iShares iBoxx HY Corp
    "LQD",    # iShares iBoxx IG Corp
    # Validation harness reference portfolio
    "SPY",
    "XLK", "XLF", "XLY", "XLE", "XLU",
    # Counterfactual overlay targets
    "AGG", "SHY", "TLT", "VXUS", "GLD", "BIL",
]


def _row_count(symbol: str) -> tuple[int, str | None, str | None]:
    """Return (count, first_ts, last_ts) for a symbol's existing data."""
    eng = get_engine()
    with eng.connect() as conn:
        row = conn.execute(text("""
            SELECT COUNT(*), MIN(ts), MAX(ts)
            FROM market_price_daily
            WHERE symbol = :sym
        """), {"sym": symbol}).fetchone()
    return (
        int(row[0]) if row else 0,
        str(row[1]) if row and row[1] else None,
        str(row[2]) if row and row[2] else None,
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--symbols", nargs="+", default=None,
        help=f"Symbols to backfill. Default: {' '.join(DEFAULT_SYMBOLS)}",
    )
    parser.add_argument(
        "--lookback-days", type=int, default=5475,
        help="Days of history to request. Default ~15 years.",
    )
    parser.add_argument(
        "--region", default="us",
        help="Region tag stored in market_price_daily.region",
    )
    args = parser.parse_args()

    symbols = args.symbols or DEFAULT_SYMBOLS

    print(f"Backfilling {len(symbols)} symbols, ~{args.lookback_days} days each:")
    print(f"  {' '.join(symbols)}")
    print()

    successes = 0
    failures: list[str] = []
    for sym in symbols:
        before_count, before_first, before_last = _row_count(sym)
        try:
            log.info("Syncing %s (existing rows: %d)...", sym, before_count)
            result = sync_daily_history(
                sym,
                lookback_days=args.lookback_days,
                region=args.region,
            )
            after_count, after_first, after_last = _row_count(sym)
            added = after_count - before_count
            print(
                f"  {sym:<8} "
                f"rows {before_count:>5} -> {after_count:>5} (+{added:>4}) "
                f"range {after_first or '-'} .. {after_last or '-'} "
                f"vendor={result.get('vendor', '?') if isinstance(result, dict) else '?'}"
            )
            if after_count > before_count or after_count > 0:
                successes += 1
            else:
                failures.append(sym)
        except Exception as e:  # noqa: BLE001
            log.exception("sync failed for %s: %s", sym, e)
            print(f"  {sym:<8} FAILED: {e}")
            failures.append(sym)

    print()
    print(f"Done. Success: {successes}/{len(symbols)}.")
    if failures:
        print(f"Failed: {' '.join(failures)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
