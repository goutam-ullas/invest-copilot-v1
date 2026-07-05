#!/usr/bin/env python3
"""Backfill point-in-time ESTIMATE VINTAGES into earnings_actuals.

FMP /stable/earnings returns, per quarter, epsEstimated + revenueEstimated
FROZEN AT THE REPORT DATE — true consensus vintages, ~32 quarters (~8 years)
deep. This is the leak-proofing substrate for engine PIT backtesting (the
2026-07-05 finding: consensus_estimates has no historical vintage — every
retrospective anchor leaked current consensus, leakage_score 0.64).

Usage (worker):
  PYTHONPATH=/app python -m scripts.backfill_estimate_vintages            # coverage universe
  PYTHONPATH=/app python -m scripts.backfill_estimate_vintages --symbols=NVDA,KO
  PYTHONPATH=/app python -m scripts.backfill_estimate_vintages --all --quarters=40

Idempotent (ON CONFLICT upsert; COALESCE keeps existing frozen vintages).
Never raises; per-symbol failures are counted + skipped.
"""
from __future__ import annotations

import logging
import sys
import time

logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
log = logging.getLogger("backfill_estimate_vintages")

from sqlalchemy import text  # noqa: E402

from app.db import get_engine  # noqa: E402
from app.integrations import fmp as fmp_client  # noqa: E402


def _universe(conn, include_watching: bool) -> list[str]:
    """Coverage universe (+ held symbols) — the names the engine will backtest."""
    syms: set[str] = set()
    for sql in (
        "SELECT DISTINCT UPPER(symbol) FROM coverage_universe "
        "WHERE removed_at IS NULL"
        + ("" if include_watching else " AND tier = 'active_coverage'"),
        "SELECT DISTINCT UPPER(symbol) FROM portfolio_positions",
    ):
        try:
            with conn.begin_nested():
                syms |= {r[0] for r in conn.execute(text(sql)).fetchall() if r[0]}
        except Exception as e:
            log.warning("universe read skip: %s", e)
    return sorted(syms)


def _surprise_dir(actual, estimate) -> str | None:
    if actual is None or estimate is None:
        return None
    if actual > estimate:
        return "beat"
    if actual < estimate:
        return "miss"
    return "met"


def backfill_symbol(conn, sym: str, quarters: int, is_pg: bool) -> tuple[int, int]:
    """Fetch + upsert one symbol's vintage history. Returns (rows, with_revenue)."""
    hist = fmp_client.get_earnings_history(sym, limit=quarters) or []
    n = rv = 0
    for row in hist:
        actual = row.get("epsActual")
        if actual is None:  # future announcement — no vintage yet
            continue
        rd = str(row.get("date") or "").strip()
        if not rd:
            continue
        estimate = row.get("epsEstimated")
        sp = None
        if actual is not None and estimate is not None:
            denom = abs(estimate) if estimate != 0 else 1.0
            sp = (actual - estimate) / denom * 100
        params = {
            "sym": sym, "pe": rd, "ae": actual, "ee": estimate, "sp": sp,
            "sd": _surprise_dir(actual, estimate), "ra": rd, "src": "fmp",
            "rva": row.get("revenueActual"), "rve": row.get("revenueEstimated"),
        }
        sql = ("""
            INSERT INTO earnings_actuals
              (symbol, period_end, actual_eps, estimated_eps, surprise_pct,
               surprise_dir, reported_at, source, revenue_actual, revenue_estimated)
            VALUES (:sym, :pe, :ae, :ee, :sp, :sd, :ra, :src, :rva, :rve)
            ON CONFLICT (symbol, period_end) DO UPDATE SET
              actual_eps = EXCLUDED.actual_eps,
              estimated_eps = COALESCE(EXCLUDED.estimated_eps, earnings_actuals.estimated_eps),
              surprise_pct = COALESCE(EXCLUDED.surprise_pct, earnings_actuals.surprise_pct),
              surprise_dir = COALESCE(EXCLUDED.surprise_dir, earnings_actuals.surprise_dir),
              reported_at = COALESCE(earnings_actuals.reported_at, EXCLUDED.reported_at),
              revenue_actual = COALESCE(EXCLUDED.revenue_actual, earnings_actuals.revenue_actual),
              revenue_estimated = COALESCE(EXCLUDED.revenue_estimated, earnings_actuals.revenue_estimated)
        """ if is_pg else """
            INSERT OR REPLACE INTO earnings_actuals
              (symbol, period_end, actual_eps, estimated_eps, surprise_pct,
               surprise_dir, reported_at, source, revenue_actual, revenue_estimated)
            VALUES (:sym, :pe, :ae, :ee, :sp, :sd, :ra, :src, :rva, :rve)
        """)
        try:
            with conn.begin_nested():
                conn.execute(text(sql), params)
            n += 1
            if row.get("revenueEstimated") is not None:
                rv += 1
        except Exception as e:
            log.debug("upsert skip %s %s: %s", sym, rd, e)
    return n, rv


def main() -> int:
    symbols: list[str] | None = None
    quarters = 32
    include_watching = True
    for arg in sys.argv[1:]:
        if arg.startswith("--symbols="):
            symbols = [s.strip().upper() for s in arg.split("=", 1)[1].split(",") if s.strip()]
        elif arg.startswith("--quarters="):
            quarters = max(4, min(60, int(arg.split("=", 1)[1])))
        elif arg == "--active-only":
            include_watching = False
        elif arg in ("-h", "--help"):
            print(__doc__)
            return 0

    eng = get_engine()
    is_pg = eng.dialect.name != "sqlite"
    with eng.connect() as conn:
        syms = symbols or _universe(conn, include_watching)
        print(f"Backfilling estimate vintages: {len(syms)} symbols × {quarters}q "
              f"(dialect={eng.dialect.name})")
        tot = tot_rv = fails = 0
        t0 = time.time()
        for i, sym in enumerate(syms, 1):
            try:
                n, rv = backfill_symbol(conn, sym, quarters, is_pg)
                tot += n
                tot_rv += rv
                if n == 0:
                    fails += 1
            except Exception as e:
                fails += 1
                log.warning("%s failed: %s", sym, e)
            if i % 25 == 0:
                conn.commit()
                print(f"  {i}/{len(syms)}  rows={tot}  with_revenue_vintage={tot_rv}  "
                      f"empty/fail={fails}  ({time.time()-t0:.0f}s)")
        conn.commit()
        # coverage summary — how deep does the vintage history reach?
        try:
            r = conn.execute(text(
                "SELECT MIN(period_end), MAX(period_end), COUNT(*), "
                "COUNT(revenue_estimated) FROM earnings_actuals"
            )).fetchone()
            print(f"\nDONE rows={tot} with_revenue={tot_rv} empty/fail={fails} "
                  f"in {time.time()-t0:.0f}s")
            print(f"earnings_actuals now: {r[2]} rows, revenue_vintage on {r[3]}, "
                  f"period range {r[0]} .. {r[1]}")
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
