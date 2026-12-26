"""Backfill deep daily price history for the cross-asset ETF set the trend/managed-futures pod
(`app/evals/trend_pod.py`) trades. One-time data step — populates `market_price_daily`.

Uses the established DEEP-history path: yfinance 'Close' (auto_adjust=False → SPLIT-adjusted only, div NOT
backed out — the same convention as the Polygon rows and `scripts/backfill_price_history_deep.py`). We fetch the
FULL history per symbol from ONE source and upsert it, so the trend pod reads a single-basis series with no
source-boundary return artifact (FMP caps at ~600 rows and stooq is dead for programmatic access, so neither
reaches inception). These are large, liquid, distinct US tickers — no FB→META-style collision. NEVER trades or
moves money — price cache only.

    python scripts/backfill_asset_class_etfs.py          # backfill + print per-symbol coverage
"""
from __future__ import annotations

import os

# Cross-asset sleeve set: broad equity (benchmark), Treasurys, aggregate/credit bonds, gold/silver, broad + ag +
# energy commodities, USD, REITs, developed + EM intl equity. SPY is fetched for the benchmark/corr leg; the
# tradeable trend universe (excluding SPY) is defined in trend_pod.TREND_ETFS.
ASSET_CLASS_ETFS = [
    "SPY", "TLT", "IEF", "AGG", "GLD", "SLV", "DBC", "USO", "DBA", "UUP", "HYG", "LQD", "VNQ", "EEM", "EFA",
]
START = "1998-01-01"


def _ensure_env() -> None:
    if os.getenv("NEON_CONN_STR"):
        return
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    for p in ("${PROJECT_ROOT}/services/.env",
              os.path.expanduser("~/Developer/invest-copilot-v1/services/.env")):
        if os.path.exists(p):
            load_dotenv(p)
            if os.getenv("NEON_CONN_STR"):
                return


def main() -> None:
    _ensure_env()
    from datetime import date
    from app.data.market_data import _upsert_history_rows
    from app.db import get_engine
    from sqlalchemy import text
    # reuse the vetted deep-history yfinance fetcher (strict 'Close', never 'Adj Close')
    from scripts.backfill_price_history_deep import _fetch_yf_closes

    today = date.today().isoformat()
    for sym in ASSET_CLASS_ETFS:
        try:
            rows = _fetch_yf_closes(sym, START, today)
            n = _upsert_history_rows(sym, "us", "yfinance", rows) if rows else 0
            print(f"SYNC {sym}: fetched={len(rows)} upserted={n}", flush=True)
        except Exception as e:
            print(f"SYNC {sym}: ERR {str(e)[:120]}", flush=True)

    # Coverage readout — what the trend backtest will actually see.
    print("\nCOVERAGE (symbol | rows | earliest | latest):", flush=True)
    with get_engine().connect() as conn:
        for sym in ASSET_CLASS_ETFS:
            row = conn.execute(text(
                "SELECT COUNT(*), MIN(ts), MAX(ts) FROM market_price_daily WHERE symbol=:s AND region='us'"),
                {"s": sym}).fetchone()
            n = row[0] if row else 0
            print(f"  {sym:5s} | {n:6d} | {str(row[1])[:10] if row and row[1] else '-':10s} | "
                  f"{str(row[2])[:10] if row and row[2] else '-':10s}", flush=True)


if __name__ == "__main__":
    main()
