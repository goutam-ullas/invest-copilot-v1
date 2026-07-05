#!/usr/bin/env python3
"""COLLECT-ONCE feature cache for the conditioned-convergence test.

The conditioned-convergence analysis (`app/evals/conditioned_convergence.py`)
tests whether conditioning the fair-value→return convergence on FORWARD SIGNALS
recovers predictive power the RAW gap lacks. Running the engine PIT replay
(`run_engine_pit`, ~2s each) for a full universe × anchor grid on every analysis
iteration is prohibitively slow, so this script runs the SLOW step ONCE and
caches a compact feature row per usable (symbol, anchor):

    gap               = p50/spot - 1               (the fair-value gap, engine)
    price_mom         = trailing 12m price return   (PIT-clean momentum)
    earn_surprise_mom = a PIT-CLEAN earnings-surprise-momentum score in [-1,1]
    realized_365d     = the realized 365d forward return

The analysis reads this cache; it never re-runs the engine.

ENGINE UNTOUCHED: this is harness/analysis only. It CALLS run_engine_pit
(read-only replay) and _trailing_12m_return but modifies no engine path.

The cache table `xe_backtest_features` is created with CREATE TABLE IF NOT EXISTS
(dialect-guarded, SQLite + Postgres portable) so no migration is required. The
upsert is idempotent on PK (symbol, anchor, region) — reruns refresh in place.

Usage (from services/api, on the worker so it can read prod):
    PYTHONPATH=. python scripts/collect_backtest_features.py
    PYTHONPATH=. python scripts/collect_backtest_features.py --symbols=AAPL,MSFT
    PYTHONPATH=. python scripts/collect_backtest_features.py --anchors=2015-01-02,2015-07-01
"""
from __future__ import annotations

import argparse
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
log = logging.getLogger("collect_backtest_features")

from app.db import get_engine
from app.evals.pit_backtest import run_engine_pit
from app.evals.walk_forward import _trailing_12m_return


# ~120-name S&P100-ish large-cap universe that lives deep in market_price_daily
# history (2010+) so the PIT anchors have entry + 365d-forward prices.
DEFAULT_UNIVERSE = [
    "AAPL", "MSFT", "GOOGL", "GOOG", "AMZN", "META", "NVDA", "TSLA", "BRK.B",
    "JPM", "JNJ", "V", "MA", "PG", "HD", "KO", "PEP", "DIS", "CSCO", "INTC",
    "WMT", "XOM", "CVX", "MRK", "PFE", "ABBV", "ABT", "TMO", "T", "VZ", "CMCSA",
    "MCD", "NKE", "ORCL", "IBM", "CAT", "GS", "MS", "UNH", "CVS", "LLY", "BMY",
    "AMGN", "GILD", "COST", "TGT", "LOW", "SBUX", "BKNG", "QCOM", "TXN", "AMD",
    "AVGO", "ADBE", "CRM", "NFLX", "PYPL", "INTU", "AMAT", "MU", "LRCX", "NOW",
    "GE", "HON", "UNP", "UPS", "RTX", "LMT", "BA", "MMM", "DE", "EMR", "BAC",
    "WFC", "C", "USB", "PNC", "AXP", "BLK", "SCHW", "SPGI", "CB", "MMC", "PLD",
    "AMT", "CCI", "EQIX", "PSA", "O", "DUK", "SO", "NEE", "D", "AEP", "EXC",
    "SLB", "COP", "EOG", "PSX", "MPC", "VLO", "KMI", "WMB", "OXY", "DOW", "DD",
    "LIN", "APD", "SHW", "ECL", "FCX", "NEM", "CL", "KMB", "GIS", "MO", "PM",
    "MDLZ", "SYK", "BDX", "ISRG", "ZTS", "CI", "HUM", "ANTM", "F", "GM",
]

# Semiannual anchors 2013–2024: two per year (Jan + Jul, first trading-ish day),
# so a 365d horizon has fully elapsed for the last anchor (2024-07 + 365d < now).
def _default_anchors() -> list[str]:
    out: list[str] = []
    for yr in range(2013, 2025):
        out.append(f"{yr}-01-02")
        out.append(f"{yr}-07-01")
    return out


DEFAULT_ANCHORS = _default_anchors()


# ---------------------------------------------------------------------------
# PIT-CLEAN earnings-surprise-momentum score
# ---------------------------------------------------------------------------
_EARN_SURPRISE_K = 4  # look back at most this many most-recent quarters


def _earnings_surprise_momentum(conn, symbol: str, anchor_date: str,
                                k: int = _EARN_SURPRISE_K) -> float | None:
    """PIT-CLEAN earnings-surprise-momentum score in [-1, 1].

    LEAKAGE GUARD: only earnings rows whose report DATE (`reported_at`) is on or
    before the anchor are read — a row with reported_at > anchor did not exist as
    knowledge at the anchor, so it is NEVER included. `reported_at` is the frozen
    report timestamp (not a mutable estimate), so this is point-in-time honest.

    Take the most recent K quarters (by reported_at) available at the anchor and
    score = (#beat - #miss) / (actual # quarters observed, >=2), with `met` /
    `in_line` / `unknown` counting 0. Returns None when fewer than 2 usable
    quarters exist at the anchor.
    """
    try:
        rows = conn.execute(text("""
            SELECT surprise_dir
            FROM earnings_actuals
            WHERE UPPER(symbol) = :sym
              AND reported_at IS NOT NULL
              AND reported_at <= :anchor
            ORDER BY reported_at DESC
            LIMIT :k
        """), {"sym": symbol.upper(), "anchor": anchor_date, "k": int(k)}).fetchall()
    except Exception as e:
        log.debug("_earnings_surprise_momentum(%s @ %s) query failed: %s",
                  symbol, anchor_date, e)
        return None

    dirs = [(r[0] or "").strip().lower() for r in rows if r and r[0] is not None]
    if len(dirs) < 2:
        return None

    beats = sum(1 for d in dirs if d == "beat")
    misses = sum(1 for d in dirs if d == "miss")
    # denominator is the actual # of quarters observed (<=k), never fewer than 2.
    denom = len(dirs)
    score = (beats - misses) / float(denom)
    # clamp defensively into [-1, 1]
    return max(-1.0, min(1.0, score))


# ---------------------------------------------------------------------------
# Cache table DDL + upsert (dialect-guarded, no migration required)
# ---------------------------------------------------------------------------
def ensure_cache_table(conn) -> None:
    """CREATE TABLE IF NOT EXISTS xe_backtest_features. SQLite + Postgres
    portable. Never raises (best-effort DDL)."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    try:
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS xe_backtest_features (
              symbol            TEXT NOT NULL,
              anchor            TEXT NOT NULL,
              region            TEXT NOT NULL DEFAULT 'us',
              gap               REAL,
              price_mom         REAL,
              earn_surprise_mom REAL,
              realized_365d     REAL,
              collected_at      {ts_type},
              PRIMARY KEY (symbol, anchor, region)
            )
        """))
        conn.commit()
    except Exception as e:
        log.warning("ensure_cache_table failed: %s", e)


def _upsert_feature(conn, row: dict) -> None:
    """Idempotent upsert on PK (symbol, anchor, region). Never raises."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    params = {
        "sym": row["symbol"], "anc": row["anchor"], "reg": row["region"],
        "gap": row.get("gap"), "pm": row.get("price_mom"),
        "esm": row.get("earn_surprise_mom"), "r365": row.get("realized_365d"),
        "ca": datetime.now(timezone.utc).isoformat(),
    }
    try:
        if is_sqlite:
            conn.execute(text("""
                INSERT INTO xe_backtest_features
                  (symbol, anchor, region, gap, price_mom, earn_surprise_mom,
                   realized_365d, collected_at)
                VALUES (:sym, :anc, :reg, :gap, :pm, :esm, :r365, :ca)
                ON CONFLICT(symbol, anchor, region) DO UPDATE SET
                  gap=excluded.gap, price_mom=excluded.price_mom,
                  earn_surprise_mom=excluded.earn_surprise_mom,
                  realized_365d=excluded.realized_365d,
                  collected_at=excluded.collected_at
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO xe_backtest_features
                  (symbol, anchor, region, gap, price_mom, earn_surprise_mom,
                   realized_365d, collected_at)
                VALUES (:sym, :anc, :reg, :gap, :pm, :esm, :r365, :ca)
                ON CONFLICT (symbol, anchor, region) DO UPDATE SET
                  gap=EXCLUDED.gap, price_mom=EXCLUDED.price_mom,
                  earn_surprise_mom=EXCLUDED.earn_surprise_mom,
                  realized_365d=EXCLUDED.realized_365d,
                  collected_at=EXCLUDED.collected_at
            """), params)
        conn.commit()
    except Exception as e:
        log.warning("_upsert_feature(%s @ %s) failed: %s",
                    row.get("symbol"), row.get("anchor"), e)


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
def collect(universe: list[str], anchors: list[str], region: str = "us",
            conn=None) -> dict:
    """Run run_engine_pit ONCE per (symbol, anchor); on a usable replay extract
    the feature row and upsert it. Skips + counts unusable records. Never raises
    per record. Returns a coverage summary dict."""
    owns = conn is None
    if owns:
        conn = get_engine().connect()

    stats: dict[str, Any] = {
        "attempted": 0, "written": 0, "skipped": 0,
        "skip_reasons": {}, "n_with_price_mom": 0, "n_with_earn_mom": 0,
    }

    def _skip(reason: str) -> None:
        stats["skipped"] += 1
        stats["skip_reasons"][reason] = stats["skip_reasons"].get(reason, 0) + 1

    try:
        ensure_cache_table(conn)
        for symbol in universe:
            sym = (symbol or "").strip().upper()
            if not sym:
                continue
            for anchor in anchors:
                stats["attempted"] += 1
                try:
                    fc = run_engine_pit(sym, anchor, region=region, conn=conn,
                                        run_llm=False)
                except Exception as e:
                    log.debug("run_engine_pit(%s @ %s) raised: %s", sym, anchor, e)
                    _skip("engine_raised")
                    continue

                if not fc or not fc.get("ok"):
                    _skip("engine_not_ok")
                    continue
                if not fc.get("invertible"):
                    _skip("not_invertible")
                    continue
                if fc.get("abstained"):
                    _skip("abstained")
                    continue

                realized = fc.get("realized_365d_return")
                if realized is None:
                    _skip("no_realized")
                    continue

                spot = fc.get("spot_at_anchor")
                if spot is None or spot <= 0:
                    _skip("no_spot")
                    continue

                fv = fc.get("fair_value") or {}
                p50 = fv.get("p50")
                if p50 is None or p50 <= 0:
                    _skip("no_p50")
                    continue

                gap = float(p50) / float(spot) - 1.0

                # PIT-clean forward-signal features (each None-safe, vintage-gated)
                price_mom = _trailing_12m_return(conn, sym, anchor, region)
                earn_mom = _earnings_surprise_momentum(conn, sym, anchor)

                if price_mom is not None:
                    stats["n_with_price_mom"] += 1
                if earn_mom is not None:
                    stats["n_with_earn_mom"] += 1

                _upsert_feature(conn, {
                    "symbol": sym, "anchor": anchor, "region": region,
                    "gap": gap, "price_mom": price_mom,
                    "earn_surprise_mom": earn_mom,
                    "realized_365d": float(realized),
                })
                stats["written"] += 1
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    return stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symbols", default=None,
                    help="comma-separated tickers (default: ~120 large caps)")
    ap.add_argument("--anchors", default=None,
                    help="comma-separated YYYY-MM-DD anchors "
                         "(default: semiannual 2013–2024)")
    ap.add_argument("--region", default="us")
    args = ap.parse_args()

    universe = ([s.strip().upper() for s in args.symbols.split(",") if s.strip()]
                if args.symbols else DEFAULT_UNIVERSE)
    anchors = ([a.strip() for a in args.anchors.split(",") if a.strip()]
               if args.anchors else DEFAULT_ANCHORS)

    print(f"collect_backtest_features: {len(universe)} symbols × "
          f"{len(anchors)} anchors = {len(universe) * len(anchors)} PIT replays "
          f"(region={args.region})")
    print("  (this is the SLOW step, ~2s/replay — run once on the worker)\n")

    stats = collect(universe, anchors, region=args.region)

    print("\n=== COVERAGE ===")
    print(f"  attempted : {stats['attempted']}")
    print(f"  written   : {stats['written']}")
    print(f"  skipped   : {stats['skipped']}")
    print(f"  with price_mom       : {stats['n_with_price_mom']}")
    print(f"  with earn_surprise_mom: {stats['n_with_earn_mom']}")
    if stats["skip_reasons"]:
        print("  skip reasons:")
        for k, v in sorted(stats["skip_reasons"].items(),
                           key=lambda kv: -kv[1]):
            print(f"    {k:28s}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
