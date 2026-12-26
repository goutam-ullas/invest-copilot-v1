"""Backfill volatility instruments for the VRP / short-vol pod (`app/evals/vrp_pod.py`) into market_price_daily.

  - VIXY: ProShares VIX Short-Term Futures (1x LONG vol, no leverage-change break) — the TRADEABLE (short VIXY =
    short-vol carry). Clean 2011+.
  - ^VIX -> stored as symbol "VIX": the VIX spot index (deep 1990+) — the SIGNAL + crisis GUARD (not tradeable).
  - SVXY: inverse short-vol ETF — stored for reference only (has a -1x->-0.5x structural break Feb-2018, so it is
    NOT used as the clean backtest instrument).

yfinance deep path, single-source split-adjusted closes (same convention as backfill_asset_class_etfs.py). NEVER
trades or moves money — price cache only.

    python scripts/backfill_vol_instruments.py
"""
from __future__ import annotations

import os

# (yfinance ticker, storage symbol)
#  VXZ / VIXM = MID-TERM (4-7mo) VIX futures ETNs/ETFs — FAR lower contango roll-bleed than front-month VIXY,
#  while still rising (less, but positively) in crashes → the tail-hedge instrument (E7-3) that front-month VIXY
#  can't express. VXZ 2009+, VIXM 2011+.
VOL_INSTRUMENTS = [("VIXY", "VIXY"), ("SVXY", "SVXY"), ("^VIX", "VIX"), ("VXZ", "VXZ"), ("VIXM", "VIXM")]
START = "2004-01-01"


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
    from scripts.backfill_price_history_deep import _fetch_yf_closes

    today = date.today().isoformat()
    for yf_sym, store_sym in VOL_INSTRUMENTS:
        try:
            rows = _fetch_yf_closes(yf_sym, START, today)
            n = _upsert_history_rows(store_sym, "us", "yfinance", rows) if rows else 0
            print(f"SYNC {yf_sym} -> {store_sym}: fetched={len(rows)} upserted={n}", flush=True)
        except Exception as e:
            print(f"SYNC {yf_sym}: ERR {str(e)[:120]}", flush=True)

    print("\nCOVERAGE:", flush=True)
    with get_engine().connect() as conn:
        for _, s in VOL_INSTRUMENTS:
            r = conn.execute(text("SELECT COUNT(*), MIN(ts), MAX(ts) FROM market_price_daily "
                                  "WHERE symbol=:s AND region='us'"), {"s": s}).fetchone()
            print(f"  {s:6s} rows={r[0]} {str(r[1])[:10] if r[1] else '-'}..{str(r[2])[:10] if r[2] else '-'}",
                  flush=True)


if __name__ == "__main__":
    main()
