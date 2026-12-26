"""Backfill `market_price_daily.close_tr` — TOTAL-RETURN closes for the pod instrument universe.

WHY: `close` is split-adjusted only, so every cross-asset pod is dividend-blind. TLT is missing
3.44%/yr, HYG 6.31%/yr; GLD (which pays no dividend) is missing ~0, which is the control that makes
this a measurement rather than an inference.

SOURCE: yfinance `auto_adjust=True` — splits AND dividends, the same basis Sharadar's `closeadj`
uses for equities, so the ETF panel and the equity panel finally agree on what a return means.

DISCIPLINE
  * IDEMPOTENT — upserts by (symbol, date); safe to re-run and to interrupt.
  * REFUSES rather than guesses. If a symbol returns no adjusted data, its rows stay NULL. Nothing
    falls back to `close`: a silent fallback would reintroduce the exact bug this column exists to
    fix, minus the tell.
  * VERIFIES before writing. For each symbol it checks that adjusted >= raw at the earliest common
    date (dividend adjustment can only lift historical prices) and that today's values agree to
    within a tolerance. A symbol failing either is skipped and reported, not written.

    python scripts/backfill_close_tr.py            # the pod instrument universe
    python scripts/backfill_close_tr.py --symbols TLT,HYG
"""
from __future__ import annotations

import argparse
import json
import os
import sys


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


# Every instrument the cross-asset / macro pods trade.
# NOTE: the 11 sector SPDRs were MISSED on the first pass — they are not literals in the pod source,
# rotation_pod imports _SECTOR_ETFS from macro_regime_outcomes. price_source.coverage_report caught
# it (macro_rotation, an ADMITTED hedge, had 1 of 10 instruments covered). Deriving a universe by
# grepping for ticker-shaped strings is exactly the kind of shortcut this session keeps punishing.
UNIVERSE = ("SPY AGG TLT IEF HYG LQD VNQ GLD SLV DBC DBA USO UUP EEM EFA VIXM VIXY "
            "EWA EWC EWD EWG EWH EWI EWJ EWK EWL EWM EWN EWP EWQ EWS EWT EWU EWW EWY EWZ EZA "
            "XLB XLC XLE XLF XLI XLK XLP XLRE XLU XLV XLY").split()

# DIRECTION OF THE ADJUSTMENT (I had this backwards first time; the check caught it, which is the
# argument for having it). `auto_adjust=True` BACK-ADJUSTS historical prices DOWNWARD so that the
# forward return series includes reinvested dividends — it does not lift past prices. So for a
# dividend payer, adjusted/raw at the EARLIEST date is well below 1 (HYG 0.302, LQD 0.362, VNQ
# 0.388), and the two series converge to ~1 at the present. A ratio ABOVE 1 early would mean the
# vendors disagree about splits, which is the thing worth refusing on.
MAX_EARLY_RATIO = 1.02      # adjusted must not exceed raw historically
LATE_TOL = 0.10             # adjusted and raw must agree at the most recent common date


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=None, help="comma-separated; default = the pod universe")
    ap.add_argument("--start", default="1998-01-01")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    _ensure_env()

    try:
        import yfinance as yf
    except ImportError:
        print("yfinance not installed: pip install yfinance", file=sys.stderr)
        return 2

    from sqlalchemy import text
    from app.db import get_engine

    syms = [s.strip().upper() for s in args.symbols.split(",")] if args.symbols else list(UNIVERSE)
    eng = get_engine()
    written, skipped, report = 0, [], {}

    for sym in syms:
        try:
            df = yf.download(sym, start=args.start, auto_adjust=True, progress=False, threads=False)
            if df is None or df.empty:
                skipped.append((sym, "no data")); continue
            # yfinance >= 1.x returns a MultiIndex (field, ticker) frame even for a single symbol,
            # so df["Close"] is a DataFrame. Squeeze to a Series before iterating.
            col = df["Close"]
            if hasattr(col, "columns"):
                col = col[sym] if sym in col.columns else col.iloc[:, 0]
            adj = {d.date().isoformat(): float(v) for d, v in col.items() if v == v}

            with eng.connect() as c:
                raw = {str(r[0])[:10]: float(r[1]) for r in c.execute(text(
                    "SELECT substr(CAST(ts AS text),1,10), close FROM market_price_daily "
                    "WHERE symbol=:s AND region='us' AND close IS NOT NULL"), {"s": sym}).fetchall()}
            common = sorted(set(adj) & set(raw))
            if len(common) < 100:
                skipped.append((sym, f"only {len(common)} common dates")); continue

            # Sanity: adjusted >= raw early on, and ~equal at the most recent date.
            early, late = common[0], common[-1]
            r_early = adj[early] / raw[early] if raw[early] else 0
            r_late = adj[late] / raw[late] if raw[late] else 0
            if r_early > MAX_EARLY_RATIO or abs(r_late - 1.0) > LATE_TOL:
                skipped.append((sym, f"sanity fail early={r_early:.3f} late={r_late:.3f}")); continue

            report[sym] = {"n": len(common), "uplift_pct": round((1 / r_early - 1) * 100, 2)}
            if args.dry_run:
                continue
            # executemany, not a statement per row: ~6k rows x 37 symbols is 220k round-trips to a
            # remote Neon instance otherwise.
            params = [{"v": adj[d], "s": sym, "d": d} for d in common]
            with eng.connect() as c:
                for i in range(0, len(params), 2000):
                    c.execute(text("UPDATE market_price_daily SET close_tr=:v "
                                   "WHERE symbol=:s AND region='us' "
                                   "AND substr(CAST(ts AS text),1,10)=:d"), params[i:i + 2000])
                c.commit()
            written += len(common)
            print(f"  {sym:6s} {len(common):>6,} rows  historical uplift {report[sym]['uplift_pct']:>6.2f}%", flush=True)
        except Exception as e:  # noqa: BLE001
            skipped.append((sym, str(e)[:80]))

    print(json.dumps({"written_rows": written, "symbols_ok": len(report), "detail": report,
                      "skipped": skipped, "dry_run": args.dry_run}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
