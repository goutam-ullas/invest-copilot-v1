#!/usr/bin/env python3
"""Deep (pre-2021) Polygon daily-price backfill (Expectations Engine PR-0.5).

market_price_daily only reaches back to ~2021-04 — which caps the PIT
backtest's DCF anchors, blocks multiple-fade base rates, and starves the
idio-vol estimator of regime history. Polygon's paid tier carries 15y+ of
daily aggregates; this script forces a long-lookback re-fetch
(sync_daily_history(..., lookback_days≈5840, force_refresh=True)) whose
upsert COALESCEs onto existing rows — idempotent, additive-only.

Scope (default): the covered universe (hot + warm tiers) + the 11 GICS
sector ETFs + SPY — the symbols the forecast ledger, sector-relative
quintiles, and Phase-2 idio-vol estimator need first. --screener widens to
the browseable universe.

RUNS IN PROD (needs the Polygon key + Neon DB on Fly):

    fly ssh console -a api-morning-silence-6501 -C \
      "sh -c 'cd /app/services/api && python scripts/backfill_price_history_deep.py --limit 25 --dry-run'"

Note: one Polygon aggs request covers the whole range (limit=50000 ≫ ~4,000
trading days), so cost is one request/symbol. Non-polygon fallback sources
(stooq/FMP) carry shallower history — the per-symbol source is reported so
shallow fills are visible.
"""
from __future__ import annotations

import argparse
import sys
import time

from sqlalchemy import text

sys.path.insert(0, ".")

from app.db import get_engine  # noqa: E402
from app.data.market_data import sync_daily_history  # noqa: E402
from app.engines.fund_flow_engine import SECTOR_ETFS  # noqa: E402

# ~16 years — comfortably past 2010, per the Phase-0 plan (5800d ≈ pre-2011).
DEFAULT_LOOKBACK_DAYS = 5840
_BENCHMARKS = ["SPY"]


def _coverage(conn, region: str) -> dict[str, str]:
    """symbol → earliest stored price date."""
    rows = conn.execute(text(
        "SELECT symbol, MIN(ts) FROM market_price_daily "
        "WHERE region = :r GROUP BY symbol"
    ), {"r": region}).fetchall()
    return {str(r[0]): str(r[1])[:10] for r in rows if r[0]}


def _covered_universe(region: str) -> list[str]:
    """Hot + warm tiers + sector ETFs + SPY, de-duped, order-stable."""
    from app.engines.symbol_priority import get_hot_symbols, get_warm_symbols
    seen: dict[str, None] = {}
    for getter in (get_hot_symbols, get_warm_symbols):
        try:
            for s in getter(region=region):
                if s:
                    seen.setdefault(s.strip().upper(), None)
        except Exception as e:
            print(f"  warn: {getter.__name__} failed: {e}")
    for etf in SECTOR_ETFS.values():
        seen.setdefault(etf.upper(), None)
    for b in _BENCHMARKS:
        seen.setdefault(b, None)
    return list(seen.keys())


def main() -> int:
    ap = argparse.ArgumentParser(description="Deep pre-2021 price-history backfill")
    ap.add_argument("--symbols", help="comma-separated explicit symbols")
    ap.add_argument("--screener", action="store_true",
                    help="the user_screener_rankings universe (large)")
    ap.add_argument("--region", default="us")
    ap.add_argument("--lookback-days", type=int, default=DEFAULT_LOOKBACK_DAYS)
    ap.add_argument("--limit", type=int, default=0, help="cap symbols processed (0 = no cap)")
    ap.add_argument("--start-after", default="", help="resume after this symbol")
    ap.add_argument("--sleep", type=float, default=0.35,
                    help="seconds between symbols (Polygon rate courtesy)")
    ap.add_argument("--skip-deep", type=int, default=2016,
                    help="skip symbols whose earliest stored price is already "
                         "on/before Jan 1 of this year (0 = never skip)")
    ap.add_argument("--dry-run", action="store_true", help="list the symbols, fetch nothing")
    args = ap.parse_args()
    region = args.region

    if args.symbols:
        symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    elif args.screener:
        with get_engine().connect() as c:
            rows = c.execute(text(
                "SELECT DISTINCT symbol FROM user_screener_rankings ORDER BY symbol"
            )).fetchall()
        symbols = [r[0] for r in rows if r[0]] + list(SECTOR_ETFS.values()) + _BENCHMARKS
        symbols = list(dict.fromkeys(s.upper() for s in symbols))
    else:
        symbols = _covered_universe(region)

    symbols = sorted(set(symbols))
    if args.start_after:
        symbols = [s for s in symbols if s > args.start_after.strip().upper()]

    with get_engine().connect() as c:
        earliest = _coverage(c, region)
    if args.skip_deep:
        cutoff = f"{args.skip_deep}-01-01"
        skipped = [s for s in symbols if earliest.get(s, "9999") <= cutoff]
        symbols = [s for s in symbols if earliest.get(s, "9999") > cutoff]
        print(f"Skipping {len(skipped)} symbols already deep (earliest <= {cutoff})")

    if args.limit and args.limit > 0:
        symbols = symbols[: args.limit]

    print(f"Backfilling {len(symbols)} symbols (lookback={args.lookback_days}d ≈ "
          f"{args.lookback_days / 365:.1f}y, region={region})"
          f"{' [DRY RUN]' if args.dry_run else ''}")
    if args.dry_run:
        print("  " + ", ".join(symbols[:60]) + (" ..." if len(symbols) > 60 else ""))
        return 0

    ok = err = shallow = 0
    for i, sym in enumerate(symbols, 1):
        try:
            res = sync_daily_history(
                sym, lookback_days=args.lookback_days, region=region,
                force_refresh=True,
            )
            if res.get("ok"):
                ok += 1
                src = res.get("source")
                if src not in ("polygon",):
                    shallow += 1  # stooq/FMP fallback — shallow history upstream
            else:
                err += 1
                print(f"  {sym}: fetch failed ({res.get('reason')})")
        except Exception as e:
            err += 1
            print(f"  {sym}: ERROR {str(e)[:100]}")
        if i % 25 == 0 or i == len(symbols):
            print(f"  [{i}/{len(symbols)}] ok={ok} non_polygon={shallow} errors={err}")
        if args.sleep > 0:
            time.sleep(args.sleep)

    with get_engine().connect() as c:
        after = _coverage(c, region)
    deepened = sum(1 for s in symbols
                   if after.get(s, "9999") < earliest.get(s, "9999"))
    pre_2021 = sum(1 for s in symbols if after.get(s, "9999") < "2021-01-01")
    print(f"\nDone: {ok} fetched ({shallow} via non-polygon fallback), {err} errors.")
    print(f"History deepened for {deepened}/{len(symbols)} symbols; "
          f"{pre_2021} now reach pre-2021.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
