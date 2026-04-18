"""Phase 6.0a — universe earnings_calendar backfill.

Bypasses the FMP-first wrapper (FMP returns 404 since API change) and
calls Finnhub directly with the proper from/to date range. Idempotent
upsert on (symbol, report_date).

Cost: $0 (Finnhub free tier, ~98 calls).
Runtime: ~2-3 min sequentially.

Usage:
    PYTHONPATH=. python -m scripts.backfill_calendar
    PYTHONPATH=. python -m scripts.backfill_calendar --symbols NVDA,TSLA
    PYTHONPATH=. python -m scripts.backfill_calendar --eligible-only
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import date, timedelta

# Load .env BEFORE app imports (matches backfill_item_7.py pattern).
_env_path = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
if os.path.exists(_env_path):
    with open(_env_path) as f:
        for _line in f:
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(
                _k.strip(),
                _v.strip().strip("'").strip('"').split(" #")[0].strip(),
            )

import requests  # noqa: E402
from sqlalchemy import text  # noqa: E402

log = logging.getLogger("backfill_calendar")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill earnings_calendar via Finnhub.")
    grp = parser.add_mutually_exclusive_group()
    grp.add_argument("--eligible-only", action="store_true",
                     help="Only process analysis-eligible symbols.")
    grp.add_argument("--symbols", type=str, default=None,
                     help="Comma-separated symbol list.")
    parser.add_argument("--days-out", type=int, default=90,
                        help="Forward window (default 90).")
    parser.add_argument("--limit", type=int, default=200,
                        help="Max symbols to process (default 200).")
    args = parser.parse_args(argv)

    from app.db import get_engine

    key = os.environ.get("FINNHUB_API_KEY")
    if not key:
        log.error("FINNHUB_API_KEY not set")
        return 1

    today = date.today()
    end = today + timedelta(days=args.days_out)

    eng = get_engine()
    with eng.connect() as c:
        if args.symbols:
            syms = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
        elif args.eligible_only:
            from app.engines.analysis_eligibility import get_analysis_eligible_symbols
            syms = list(get_analysis_eligible_symbols(region="us"))
        else:
            syms = [r[0] for r in c.execute(text(
                "SELECT DISTINCT symbol FROM screen_results ORDER BY symbol"
            )).fetchall()]
    syms = syms[:args.limit]

    log.info("backfill scope: %d symbols, window=%dd", len(syms), args.days_out)

    t0 = time.time()
    ok = err = no_data = 0
    with eng.connect() as conn:
        for i, sym in enumerate(syms, 1):
            try:
                r = requests.get(
                    "https://finnhub.io/api/v1/calendar/earnings",
                    params={
                        "symbol": sym,
                        "from": today.isoformat(),
                        "to": end.isoformat(),
                        "token": key,
                    },
                    timeout=8,
                )
                if r.status_code != 200:
                    err += 1
                    continue
                rows = (r.json() or {}).get("earningsCalendar") or []
                if not rows:
                    no_data += 1
                    continue
                for row in rows:
                    rd = row.get("date")
                    if not rd:
                        continue
                    pt = str(row.get("quarter") or "")
                    conn.execute(text("""
                        INSERT INTO earnings_calendar
                          (symbol, region, report_date, period_type,
                           is_confirmed, source, updated_at)
                        VALUES (:s, 'us', :d, :pt, false, 'finnhub', now())
                        ON CONFLICT (symbol, report_date) DO UPDATE SET
                          period_type = EXCLUDED.period_type,
                          source      = 'finnhub',
                          updated_at  = now()
                    """), {"s": sym, "d": rd, "pt": pt})
                    ok += 1
            except Exception as e:
                err += 1
                log.debug("[%s] error: %s", sym, e)
            if i % 25 == 0:
                conn.commit()
                log.info("progress: %d/%d processed (%.1fs)", i, len(syms), time.time() - t0)
        conn.commit()

    elapsed = time.time() - t0
    log.info(
        "DONE: rows_written=%d, no_data=%d, errors=%d, elapsed=%.1fs",
        ok, no_data, err, elapsed,
    )

    with eng.connect() as c:
        n_future = c.execute(text(
            "SELECT COUNT(*) FROM earnings_calendar WHERE report_date >= :t"
        ), {"t": today.isoformat()}).fetchone()[0]
        log.info("future calendar rows now: %d", n_future)

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
