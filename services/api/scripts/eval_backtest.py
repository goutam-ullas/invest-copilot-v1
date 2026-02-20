from __future__ import annotations

import argparse
import csv
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from app.db import get_engine


def _parse_ts(ts: Any) -> datetime | None:
    if isinstance(ts, datetime):
        return ts
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except Exception:
        return None


def _get_price_on_or_after(symbol: str, ts: datetime) -> float | None:
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT price
                FROM market_prices
                WHERE symbol = :sym
                  AND asof_ts >= :ts
                ORDER BY asof_ts ASC
                LIMIT 1
                """
            ),
            {"sym": symbol, "ts": ts},
        ).first()
    return float(row[0]) if row and row[0] is not None else None


def _forward_return(symbol: str, base_ts: datetime, days: int) -> float | None:
    base_px = _get_price_on_or_after(symbol, base_ts)
    if base_px is None or base_px == 0:
        return None
    target_ts = base_ts + timedelta(days=days)
    fwd_px = _get_price_on_or_after(symbol, target_ts)
    if fwd_px is None:
        return None
    return (fwd_px / base_px) - 1.0


def _latest_runs(limit: int, region: str | None) -> list[datetime]:
    params: dict[str, Any] = {"lim": int(limit)}
    sql = "SELECT DISTINCT run_ts FROM analyst_rankings"
    if region:
        sql += " WHERE region = :region"
        params["region"] = region
    sql += " ORDER BY run_ts DESC LIMIT :lim"
    with get_engine().connect() as conn:
        rows = conn.execute(text(sql), params).mappings().all()
    out: list[datetime] = []
    for r in rows:
        dt = _parse_ts(r.get("run_ts"))
        if dt:
            out.append(dt)
    return out


def _top_picks(run_ts: datetime, limit: int, region: str | None) -> list[str]:
    params: dict[str, Any] = {"rt": run_ts, "lim": int(limit)}
    sql = """
        SELECT symbol
        FROM analyst_rankings
        WHERE run_ts = :rt
    """
    if region:
        sql += " AND region = :region"
        params["region"] = region
    sql += " ORDER BY rank ASC LIMIT :lim"
    with get_engine().connect() as conn:
        rows = conn.execute(text(sql), params).mappings().all()
    return [r["symbol"] for r in rows if r.get("symbol")]


def run_backtest(
    *,
    region: str | None,
    limit_runs: int,
    picks_per_run: int,
    benchmark: str,
    sector_benchmark: str | None,
    out_path: str,
) -> None:
    runs = _latest_runs(limit_runs, region)
    if not runs:
        print("No analyst runs found.")
        return

    rows: list[dict[str, Any]] = []
    for rt in runs:
        picks = _top_picks(rt, picks_per_run, region)
        if not picks:
            continue
        for sym in picks:
            r1w = _forward_return(sym, rt, 7)
            r4w = _forward_return(sym, rt, 28)
            r12w = _forward_return(sym, rt, 84)
            b1w = _forward_return(benchmark, rt, 7)
            b4w = _forward_return(benchmark, rt, 28)
            b12w = _forward_return(benchmark, rt, 84)
            sb1w = _forward_return(sector_benchmark, rt, 7) if sector_benchmark else None
            sb4w = _forward_return(sector_benchmark, rt, 28) if sector_benchmark else None
            sb12w = _forward_return(sector_benchmark, rt, 84) if sector_benchmark else None
            rows.append(
                {
                    "run_ts": rt.isoformat(),
                    "symbol": sym,
                    "ret_1w": r1w,
                    "ret_4w": r4w,
                    "ret_12w": r12w,
                    "bench_1w": b1w,
                    "bench_4w": b4w,
                    "bench_12w": b12w,
                    "sector_1w": sb1w,
                    "sector_4w": sb4w,
                    "sector_12w": sb12w,
                }
            )

    if not rows:
        print("No returns computed; ensure market_prices has data.")
        return

    with open(out_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote backtest results to {out_path}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", default=None)
    parser.add_argument("--limit-runs", type=int, default=20)
    parser.add_argument("--picks-per-run", type=int, default=10)
    parser.add_argument("--benchmark", default="SPY")
    parser.add_argument("--sector-benchmark", default=None)
    parser.add_argument("--out", default="services/api/scripts/backtest_results.csv")
    args = parser.parse_args()

    run_backtest(
        region=args.region,
        limit_runs=args.limit_runs,
        picks_per_run=args.picks_per_run,
        benchmark=args.benchmark,
        sector_benchmark=args.sector_benchmark,
        out_path=args.out,
    )


if __name__ == "__main__":
    main()
