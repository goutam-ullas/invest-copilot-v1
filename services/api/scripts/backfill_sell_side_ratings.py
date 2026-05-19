"""One-off backfill of historical sell-side ratings + price targets.

Pulls two FMP endpoints per symbol:

    /grades-historical  — monthly 5-bucket rating snapshots (NVDA has 87
                          rows back to 2019). Drives the buy/hold/sell
                          time-series.
    /price-target-news  — individual analyst price-target events.
                          Aggregated by month to derive
                          target_mean / target_low / target_high.

Joins on (symbol, year-month) and INSERTs a row per snapshot into
`sell_side_ratings` with `source='fmp_backfill_v1'`. Dedupes against
existing rows on (UPPER(symbol), region, DATE(run_ts)) so re-runs are
idempotent and don't stomp on live-refresh snapshots.

Default scope:
    - active_coverage tier symbols (Hot)
    - 1 year back (cutoff: today - 365 days)

Flags:
    --tier {active_coverage,watching,all}   coverage tier
    --symbols A,B,C                         explicit list (overrides tier)
    --days N                                lookback window (default 365)
    --dry-run                               print planned inserts; no writes
    --limit N                               cap how many symbols to process
                                            (useful for canary runs)

Rate limit: FMP integration self-throttles via _throttle(). Two calls
per symbol → roughly 1s/symbol, so 500 symbols ≈ 9-10 min wall time.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any

from sqlalchemy import text

# Allow running as `python scripts/backfill_sell_side_ratings.py` from
# either repo root or services/api.
import os
if "PYTHONPATH" not in os.environ:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import get_engine
from app.integrations.fmp import _get as _fmp_get


SOURCE = "fmp_backfill_v1"


def _consensus_rating(strong_buy: int, buy: int, hold: int, sell: int, strong_sell: int) -> float | None:
    """Compute consensus_rating on the 1-5 scale (higher = more bullish).
    Matches the formula in app/engines/consensus_engine.py.
    """
    total = strong_buy + buy + hold + sell + strong_sell
    if total <= 0:
        return None
    return (strong_buy * 5 + buy * 4 + hold * 3 + sell * 2 + strong_sell * 1) / total


def _fetch_grades_historical(symbol: str) -> list[dict[str, Any]]:
    data = _fmp_get("grades-historical", {"symbol": symbol})
    if not isinstance(data, list):
        return []
    return data


def _fetch_price_target_news(symbol: str, limit: int = 100) -> list[dict[str, Any]]:
    data = _fmp_get("price-target-news", {"symbol": symbol, "limit": limit})
    if not isinstance(data, list):
        return []
    return data


def _month_key(date_str: str) -> str | None:
    """'2026-05-01' or '2026-05-18T11:52:08.000Z' → '2026-05'."""
    if not date_str:
        return None
    return date_str[:7] if len(date_str) >= 7 else None


def _aggregate_targets_by_month(pt_news: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Group raw analyst price-target events by year-month and compute
    mean/high/low/median of `priceTarget` (using `adjPriceTarget` when
    present — that's already split/dividend adjusted)."""
    buckets: dict[str, list[float]] = defaultdict(list)
    for row in pt_news:
        published = row.get("publishedDate")
        pt = row.get("adjPriceTarget") or row.get("priceTarget")
        if not published or pt is None:
            continue
        try:
            pt_f = float(pt)
        except (TypeError, ValueError):
            continue
        if pt_f <= 0:
            continue
        mk = _month_key(published)
        if not mk:
            continue
        buckets[mk].append(pt_f)
    out: dict[str, dict[str, float]] = {}
    for mk, vals in buckets.items():
        if not vals:
            continue
        vals_sorted = sorted(vals)
        out[mk] = {
            "mean": sum(vals) / len(vals),
            "high": max(vals),
            "low": min(vals),
            "median": median(vals_sorted),
            "count": len(vals),
        }
    return out


def _existing_dates_for_symbol(conn, sym: str, region: str = "us") -> set[str]:
    """Return YYYY-MM-DD strings already in sell_side_ratings for this
    symbol so we can dedupe re-runs."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    date_expr = "DATE(run_ts)" if not is_sqlite else "DATE(run_ts)"
    rows = conn.execute(
        text(
            f"""
            SELECT DISTINCT {date_expr}::text AS d
            FROM sell_side_ratings
            WHERE UPPER(symbol) = UPPER(:sym)
              AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
            """
        )
        if not is_sqlite
        else text(
            f"""
            SELECT DISTINCT DATE(run_ts) AS d
            FROM sell_side_ratings
            WHERE UPPER(symbol) = UPPER(:sym)
              AND COALESCE(region, 'us') = COALESCE(:reg, 'us')
            """
        ),
        {"sym": sym, "reg": region},
    ).fetchall()
    return {str(r[0]) for r in rows if r[0] is not None}


def _backfill_symbol(
    conn, sym: str, *, region: str = "us", cutoff_dt: datetime, dry_run: bool = False
) -> dict[str, int]:
    """Returns counters: {inserted, skipped_existing, skipped_old, errors}."""
    counters = {"inserted": 0, "skipped_existing": 0, "skipped_old": 0, "errors": 0}
    try:
        grades = _fetch_grades_historical(sym)
        pt_news = _fetch_price_target_news(sym, limit=100)
    except Exception as e:
        print(f"  {sym}: fetch failed: {e}", flush=True)
        counters["errors"] += 1
        return counters

    if not grades:
        return counters

    targets_by_month = _aggregate_targets_by_month(pt_news)
    existing_dates = _existing_dates_for_symbol(conn, sym, region)

    for g in grades:
        date_str = g.get("date")
        if not date_str:
            counters["errors"] += 1
            continue
        # FMP dates come as 'YYYY-MM-DD' (month-start anchored).
        try:
            snap_dt = datetime.strptime(date_str[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            counters["errors"] += 1
            continue
        if snap_dt < cutoff_dt:
            counters["skipped_old"] += 1
            continue
        date_key = snap_dt.strftime("%Y-%m-%d")
        if date_key in existing_dates:
            counters["skipped_existing"] += 1
            continue

        sb = int(g.get("analystRatingsStrongBuy") or 0)
        b = int(g.get("analystRatingsBuy") or 0)
        h = int(g.get("analystRatingsHold") or 0)
        s = int(g.get("analystRatingsSell") or 0)
        ss = int(g.get("analystRatingsStrongSell") or 0)
        cr = _consensus_rating(sb, b, h, s, ss)

        # Match a price-target aggregate from the same year-month, if any.
        tm = th = tl = None
        agg = targets_by_month.get(date_key[:7])
        if agg:
            tm = agg["mean"]
            th = agg["high"]
            tl = agg["low"]

        if dry_run:
            print(f"  {sym} {date_key}: sb={sb} b={b} h={h} s={s} ss={ss} cr={cr} tm={tm}", flush=True)
        else:
            try:
                with conn.begin_nested():
                    conn.execute(
                        text(
                            """
                            INSERT INTO sell_side_ratings
                              (symbol, region, buy_count, hold_count, sell_count,
                               strong_buy_count, strong_sell_count, consensus_rating,
                               target_mean, target_low, target_high, source, run_ts)
                            VALUES (:sym, :reg, :buy, :hold, :sell, :sb, :ss, :cr,
                                    :tm, :tl, :th, :src, :ts)
                            """
                        ),
                        {
                            "sym": sym,
                            "reg": region,
                            "buy": b,
                            "hold": h,
                            "sell": s,
                            "sb": sb,
                            "ss": ss,
                            "cr": cr,
                            "tm": tm,
                            "tl": tl,
                            "th": th,
                            "src": SOURCE,
                            "ts": snap_dt,
                        },
                    )
                counters["inserted"] += 1
            except Exception as e:
                print(f"  {sym} {date_key}: insert failed: {e}", flush=True)
                counters["errors"] += 1
    return counters


def _resolve_symbol_list(args) -> list[str]:
    if args.symbols:
        return [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    # Pull from coverage_universe.
    eng = get_engine()
    with eng.connect() as conn:
        if args.tier == "all":
            rows = conn.execute(text("SELECT DISTINCT symbol FROM coverage_universe ORDER BY symbol")).fetchall()
        else:
            rows = conn.execute(
                text("SELECT DISTINCT symbol FROM coverage_universe WHERE tier = :t ORDER BY symbol"),
                {"t": args.tier},
            ).fetchall()
    syms = [r[0] for r in rows if r and r[0]]
    if args.limit:
        syms = syms[: args.limit]
    return syms


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tier", default="active_coverage", choices=["active_coverage", "watching", "all"])
    p.add_argument("--symbols", default=None, help="comma-separated symbol list (overrides --tier)")
    p.add_argument("--days", type=int, default=365)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--limit", type=int, default=None, help="cap number of symbols to process")
    p.add_argument("--region", default="us")
    args = p.parse_args()

    cutoff_dt = datetime.now(tz=timezone.utc) - timedelta(days=args.days)
    print(f"backfill_sell_side_ratings: cutoff={cutoff_dt.date()}, dry_run={args.dry_run}", flush=True)

    syms = _resolve_symbol_list(args)
    print(f"resolved {len(syms)} symbols", flush=True)
    if not syms:
        print("no symbols, exiting")
        return 0

    totals = {"inserted": 0, "skipped_existing": 0, "skipped_old": 0, "errors": 0, "symbols_processed": 0}
    eng = get_engine()
    t0 = time.time()
    with eng.connect() as conn:
        for i, sym in enumerate(syms, 1):
            try:
                c = _backfill_symbol(conn, sym, region=args.region, cutoff_dt=cutoff_dt, dry_run=args.dry_run)
            except Exception as e:
                print(f"  {sym}: outer exception: {e}", flush=True)
                c = {"inserted": 0, "skipped_existing": 0, "skipped_old": 0, "errors": 1}
            for k, v in c.items():
                totals[k] = totals.get(k, 0) + v
            totals["symbols_processed"] += 1
            elapsed = time.time() - t0
            rate = i / elapsed if elapsed > 0 else 0
            eta = (len(syms) - i) / rate if rate > 0 else 0
            print(
                f"[{i}/{len(syms)}] {sym}: ins={c['inserted']} skip_exist={c['skipped_existing']} "
                f"skip_old={c['skipped_old']} err={c['errors']}  |  "
                f"elapsed={elapsed:.1f}s rate={rate:.2f}/s eta={eta:.0f}s",
                flush=True,
            )
            # Periodic commit so partial progress survives a worker
            # timeout / disconnect (matches the backfill_calendar pattern
            # noted in memory).
            if not args.dry_run and i % 20 == 0:
                conn.commit()
                print(f"  committed @ {i}", flush=True)
        if not args.dry_run:
            conn.commit()
    print(f"DONE: {totals}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
