"""yfinance fallback backfill for symbols / windows the primary vendor
chain doesn't cover (e.g. ^TNX index, deep history beyond FMP's free
tier 2-year cap).

Phase 7.55-D-prep complement to `backfill_factor_references.py`.
yfinance is already in requirements.txt; this script just calls it
directly and writes to `market_price_daily` via the same upsert path
the production engine uses.

Usage:
    python -m services.api.scripts.backfill_yfinance ^TNX --years 15
    python -m services.api.scripts.backfill_yfinance SPY XLK --years 20
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import yfinance as yf  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import get_engine  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)


def _upsert_rows(symbol: str, region: str, rows: list[tuple[str, float, float | None]]) -> int:
    """Bulk-upsert (ts, close, volume) rows for one symbol. Returns row count."""
    if not rows:
        return 0
    eng = get_engine()
    with eng.connect() as conn:
        # Use raw upsert (postgres-compatible). market_price_daily PK
        # is (symbol, region, ts). ON CONFLICT DO UPDATE keeps the
        # script idempotent.
        conn.execute(text("""
            INSERT INTO market_price_daily
              (symbol, region, ts, close, volume, source, updated_at)
            VALUES
              (:sym, :region, :ts, :close, :volume, 'yfinance', now())
            ON CONFLICT (symbol, region, ts) DO UPDATE
              SET close = EXCLUDED.close,
                  volume = COALESCE(EXCLUDED.volume, market_price_daily.volume),
                  source = EXCLUDED.source,
                  updated_at = now()
        """).execution_options(autocommit=True), [
            {"sym": symbol, "region": region, "ts": ts, "close": close, "volume": volume}
            for ts, close, volume in rows
        ])
        conn.commit()
    return len(rows)


def _fetch_yfinance(symbol: str, years: int) -> list[tuple[str, float, float | None]]:
    """Pull daily history from yfinance and shape into rows."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=years * 365 + 7)
    log.info("yfinance fetch %s from %s to %s", symbol, start.date(), end.date())
    df = yf.download(
        symbol,
        start=start.strftime("%Y-%m-%d"),
        end=end.strftime("%Y-%m-%d"),
        progress=False,
        auto_adjust=False,
        actions=False,
    )
    if df is None or df.empty:
        return []
    rows: list[tuple[str, float, float | None]] = []
    # yfinance returns multi-index columns with new versions; collapse if needed.
    if hasattr(df.columns, "nlevels") and df.columns.nlevels > 1:
        df.columns = df.columns.get_level_values(0)
    close_col = "Adj Close" if "Adj Close" in df.columns else "Close"
    if close_col not in df.columns:
        log.warning("yfinance returned no close column for %s; columns=%s",
                    symbol, list(df.columns))
        return []
    for idx, row in df.iterrows():
        ts = idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)
        try:
            close = float(row[close_col])
        except (TypeError, ValueError):
            continue
        if not (close == close):  # NaN check
            continue
        volume_val: float | None = None
        if "Volume" in df.columns:
            try:
                v = row["Volume"]
                volume_val = float(v) if v == v else None
            except (TypeError, ValueError):
                volume_val = None
        rows.append((ts, close, volume_val))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("symbols", nargs="+", help="Symbols to fetch (e.g. ^TNX SPY XLK)")
    parser.add_argument("--years", type=int, default=15, help="Years of history (default 15)")
    parser.add_argument("--region", default="us", help="Region tag")
    args = parser.parse_args()

    print(f"Backfilling {len(args.symbols)} symbol(s) via yfinance, {args.years}y each:")
    successes = 0
    for sym in args.symbols:
        try:
            rows = _fetch_yfinance(sym, args.years)
            n = _upsert_rows(sym, args.region, rows)
            print(f"  {sym:<8} upserted {n:>5} rows  "
                  f"({rows[0][0] if rows else '-'} .. {rows[-1][0] if rows else '-'})")
            if n > 0:
                successes += 1
        except Exception as e:  # noqa: BLE001
            log.exception("yfinance backfill failed for %s: %s", sym, e)
            print(f"  {sym:<8} FAILED: {e}")
    print()
    print(f"Done. Success: {successes}/{len(args.symbols)}.")
    return 0 if successes == len(args.symbols) else 1


if __name__ == "__main__":
    raise SystemExit(main())
