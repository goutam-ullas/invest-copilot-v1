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
trading days), so cost is one request/symbol.

YFINANCE DEEP PASS (found on the first prod run, 2026-07-02): the current
Polygon subscription serves only ~5 years of daily aggregates, so the
Polygon leg alone cannot reach pre-2021 (127/208 symbols "deepened" but
only 1 crossed 2021). Stooq is dead for programmatic access (JS
proof-of-work wall). yfinance carries full free history and is the
established deep-history path (scripts/backfill_yfinance.py — where
SPY/XLK's 2011+ rows came from), so after the Polygon sync each symbol
still shallower than the target gets a yfinance fetch — inserting ONLY
rows STRICTLY OLDER than the earliest stored date (_upsert_history_rows
overwrites `close` on conflict; never let yfinance clobber Polygon-quality
rows). The pre-IPO ticker-collision guard applies (upsert chokepoint).

ADJUSTMENT BASIS (CRITICAL): Polygon rows are fetched adjusted=True —
SPLIT-adjusted only, dividends NOT backed out. yfinance 'Close' (with
auto_adjust=False) matches that convention; 'Adj Close' additionally backs
out dividends, which for a 7-8% yielder puts the pre-splice leg ~25-30%
below the adjacent Polygon close and silently turns every cross-boundary
return computation (window_return, PIT anchors, multiple-fade base rates,
idio-vol) into a total-return-vs-price-return mismatch. This script uses
'Close' STRICTLY and aborts the symbol if it is absent. --reprice-yfinance
repairs rows the first prod run inserted from 'Adj Close': per symbol, it
re-fetches the window of source='yfinance' rows older than the earliest
Polygon row and overwrites the SAME (symbol, region, ts) rows with 'Close'
values (rows yfinance no longer serves are left in place and logged —
never delete without replacement).
"""
from __future__ import annotations

import argparse
import sys
import time

from sqlalchemy import text

sys.path.insert(0, ".")

from datetime import datetime, timedelta, timezone  # noqa: E402

from app.db import get_engine  # noqa: E402
from app.data.market_data import (  # noqa: E402
    _upsert_history_rows,
    sync_daily_history,
)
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


def _earliest_stored(conn, symbol: str, region: str) -> str | None:
    row = conn.execute(text(
        "SELECT MIN(ts) FROM market_price_daily WHERE symbol = :s AND region = :r"
    ), {"s": symbol, "r": region}).fetchone()
    return str(row[0])[:10] if row and row[0] is not None else None


def _fetch_yf_closes(symbol: str, start: str, end: str) -> list[dict]:
    """Fetch daily rows from yfinance for [start, end) as
    [{"ts": "YYYY-MM-DD", "close": float, "volume": float?}, ...].

    Uses 'Close' STRICTLY (with auto_adjust=False that is split-adjusted
    only — Polygon's convention). 'Adj Close' also backs out dividends and
    must NEVER be spliced under Polygon rows; if 'Close' is absent the
    symbol is aborted (returns []). Never raises."""
    try:
        import yfinance as yf
        df = yf.download(
            symbol,
            start=start,
            end=end,
            progress=False,
            auto_adjust=False,
            actions=False,
        )
        if df is None or df.empty:
            return []
        if hasattr(df.columns, "nlevels") and df.columns.nlevels > 1:
            df.columns = df.columns.get_level_values(0)
        if "Close" not in df.columns:
            print(f"  {symbol}: yfinance frame has no 'Close' column — aborting symbol "
                  "(never substitute 'Adj Close'; it is dividend-adjusted)")
            return []
        out: list[dict] = []
        for idx, row in df.iterrows():
            ts = idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)[:10]
            try:
                close = float(row["Close"])
            except (TypeError, ValueError):
                continue
            if close != close or close <= 0:  # NaN / junk
                continue
            rec: dict = {"ts": ts, "close": close}
            try:
                v = row.get("Volume")
                if v is not None and v == v:
                    rec["volume"] = float(v)
            except Exception:
                pass
            out.append(rec)
        return out
    except Exception as e:
        print(f"  {symbol}: yfinance fetch error {str(e)[:80]}")
        return []


def yfinance_deep_fill(symbol: str, region: str, lookback_days: int) -> int:
    """Fetch yfinance's free full history and insert ONLY rows strictly
    older than the earliest stored date. Returns rows inserted (0 = nothing
    to do or yfinance had no deeper data). Never raises."""
    try:
        with get_engine().connect() as conn:
            earliest = _earliest_stored(conn, symbol, region)
        if earliest is None:
            return 0
        now = datetime.now(timezone.utc)
        target = (now - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
        if earliest <= target:
            return 0  # already deep enough

        rows = _fetch_yf_closes(
            symbol,
            start=(now - timedelta(days=lookback_days)).strftime("%Y-%m-%d"),
            end=earliest,  # only the missing older window
        )
        older = [r for r in rows if r["ts"] < earliest]  # never touch existing (Polygon-quality) rows
        if not older:
            return 0
        _upsert_history_rows(symbol, region, "yfinance", older)
        return len(older)
    except Exception as e:
        print(f"  {symbol}: yfinance deep-fill error {str(e)[:80]}")
        return 0


def reprice_yfinance_rows(symbol: str, region: str) -> dict:
    """Repair the Adj-Close contamination from the first prod deep run.

    Only rows the DEEP BACKFILL wrote qualify: source='yfinance' AND ts
    strictly before the symbol's earliest Polygon row (yfinance rows
    elsewhere in the series came from older ingestion paths — untouched).
    Re-fetches exactly that window with split-adjusted 'Close' and upserts
    over the same (symbol, region, ts) rows. Rows the re-fetch no longer
    covers are LEFT IN PLACE and reported (never delete without
    replacement). Idempotent. Never raises."""
    try:
        with get_engine().connect() as conn:
            poly_min = conn.execute(text(
                "SELECT MIN(ts) FROM market_price_daily "
                "WHERE symbol = :s AND region = :r AND source = 'polygon'"
            ), {"s": symbol, "r": region}).fetchone()
            if not poly_min or poly_min[0] is None:
                return {"rows": 0, "skipped": "no_polygon_rows"}
            cutoff = str(poly_min[0])[:10]
            rows = conn.execute(text(
                "SELECT ts, close FROM market_price_daily "
                "WHERE symbol = :s AND region = :r AND source = 'yfinance' "
                "  AND ts < :cut"
            ), {"s": symbol, "r": region, "cut": cutoff}).fetchall()
        old_by_day: dict[str, float] = {}
        for ts, close in rows:
            try:
                c = float(close)
            except (TypeError, ValueError):
                continue
            if c > 0:
                old_by_day[str(ts)[:10]] = c
        if not old_by_day:
            return {"rows": 0}

        start = min(old_by_day)
        fetched = _fetch_yf_closes(symbol, start=start, end=cutoff)
        recs = [r for r in fetched if r["ts"] in old_by_day]
        if not recs:
            print(f"  {symbol}: yfinance returned nothing for {start}..{cutoff} — "
                  f"leaving {len(old_by_day)} rows as-is")
            return {"rows": 0, "skipped": "yfinance_empty",
                    "unrepaired": len(old_by_day)}

        max_rel = 0.0
        for r in recs:
            old = old_by_day[r["ts"]]
            if old > 0:
                max_rel = max(max_rel, abs(old - r["close"]) / old)
        _upsert_history_rows(symbol, region, "yfinance", recs)
        return {"rows": len(recs), "max_rel_delta": max_rel,
                "unrepaired": len(old_by_day) - len(recs)}
    except Exception as e:
        print(f"  {symbol}: reprice error {str(e)[:100]}")
        return {"rows": 0, "error": str(e)[:100]}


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
    ap.add_argument("--reprice-yfinance", action="store_true",
                    help="repair mode: re-price the deep backfill's "
                         "source='yfinance' rows (older than each symbol's "
                         "earliest Polygon row) from 'Adj Close' to "
                         "split-adjusted 'Close'; no Polygon calls")
    ap.add_argument("--dry-run", action="store_true", help="list the symbols, fetch nothing")
    args = ap.parse_args()
    region = args.region

    if args.reprice_yfinance:
        if args.symbols:
            symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
        else:
            with get_engine().connect() as c:
                rows = c.execute(text(
                    "SELECT DISTINCT symbol FROM market_price_daily "
                    "WHERE region = :r AND source = 'yfinance' ORDER BY symbol"
                ), {"r": region}).fetchall()
            symbols = [r[0] for r in rows if r[0]]
        symbols = sorted(set(symbols))
        if args.start_after:
            symbols = [s for s in symbols if s > args.start_after.strip().upper()]
        if args.limit and args.limit > 0:
            symbols = symbols[: args.limit]
        print(f"Repricing yfinance deep-backfill rows for {len(symbols)} symbols "
              f"(region={region}){' [DRY RUN]' if args.dry_run else ''}")
        if args.dry_run:
            print("  " + ", ".join(symbols[:60]) + (" ..." if len(symbols) > 60 else ""))
            return 0
        repriced = unrepaired = touched_syms = 0
        worst_rel = 0.0
        worst_sym = None
        for i, sym in enumerate(symbols, 1):
            res = reprice_yfinance_rows(sym, region)
            n = int(res.get("rows") or 0)
            if n:
                touched_syms += 1
                repriced += n
                rel = float(res.get("max_rel_delta") or 0.0)
                if rel > worst_rel:
                    worst_rel, worst_sym = rel, sym
                print(f"  {sym}: repriced {n} rows "
                      f"(max |old-new|/old = {rel:.4f}, "
                      f"unrepaired={res.get('unrepaired', 0)})")
            unrepaired += int(res.get("unrepaired") or 0)
            if i % 25 == 0 or i == len(symbols):
                print(f"  [{i}/{len(symbols)}] symbols_repriced={touched_syms} "
                      f"rows={repriced} unrepaired={unrepaired}")
            if args.sleep > 0:
                time.sleep(args.sleep)
        print(f"\nDone: {repriced} rows repriced across {touched_syms} symbols; "
              f"{unrepaired} rows left as-is (no replacement data).")
        if worst_sym:
            print(f"Largest correction: {worst_sym} max |old-new|/old = {worst_rel:.4f}")
        return 0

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

    ok = err = shallow = yf_filled = 0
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
            # Polygon plan caps history (~5y) — yfinance carries the older leg.
            n_old = yfinance_deep_fill(sym, region, args.lookback_days)
            if n_old:
                yf_filled += 1
        except Exception as e:
            err += 1
            print(f"  {sym}: ERROR {str(e)[:100]}")
        if i % 25 == 0 or i == len(symbols):
            print(f"  [{i}/{len(symbols)}] ok={ok} non_polygon={shallow} "
                  f"yf_deep_filled={yf_filled} errors={err}")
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
