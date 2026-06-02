"""One-off backfill of `earnings_actuals.reported_at` (actual report date).

WHY
---
`earnings_actuals.reported_at` is NULL for 100% of historical rows. As a
result, `symbol_events._earnings_events` falls back to `period_end` (the
fiscal **quarter-end**) for every earnings marker — typically ~3-6 weeks
before the company actually reported. A 2026-06-02 fix flags those rows as
`_date_estimated` and `chart_narrative.py` now *bars* date-estimated earnings
from explaining chart moves. Populating the real report date fixes the marker
position AND naturally turns the `_date_estimated` suppression off per row
(symbol_events sets `_date_estimated = (reported_at IS NULL)`).

SOURCE
------
FMP `/stable/earnings` (via `app.integrations.fmp.get_earnings_history`).
That endpoint returns one row per quarter keyed by the announcement **`date`**
(the report date — NOT a fiscal period end; FMP's stable tier does not expose
`fiscalDateEnding`, and `/earnings-surprises` + `/earnings-calendar` return
empty on this key). Each row also carries `epsActual`, which we use to
cross-validate matches.

MATCHING
--------
`earnings_actuals.period_end` has two different semantics depending on the
row's `source`:
  * finnhub / fmp+finnhub rows → period_end is a true fiscal **quarter-end**
    (e.g. 2025-12-31). The matching report date lands ~20-40 days later.
  * fmp rows                   → period_end already holds the FMP report
    **date** (the old ingestion stored `date` as period_end). Match delta ≈ 0.

A single rule handles both: among FMP report dates inside
[period_end - WINDOW_BACK, period_end + WINDOW_FORWARD], pick the one CLOSEST
to period_end. Earnings always report after the true fiscal quarter-end, so
the correct report is nearer the label than the prior or next quarter's report
(~90 days away), which the window also excludes.
  * Quarter-end rows: this quarter's report (~+30d) beats prior (~-60d) / next
    (~+120d, out of window).
  * Report-date rows: the FMP date equals period_end (delta 0) and wins.
  * Non-calendar fiscal years (e.g. NVDA): the calendar-rounded period_end can
    sit ~6 weeks off the report (e.g. -42d); the wider back-window admits it
    while still excluding the ~-90d prior quarter.
EPS agreement (when `actual_eps` is present on both sides) only breaks genuine
near-ties and sets the reported flag — it does NOT filter candidates, so a
GAAP-vs-adjusted basis difference on the correct report can't divert the match
to a same-EPS adjacent quarter.

Idempotent / additive / never raises:
  * Only touches rows where `reported_at IS NULL`.
  * Re-runs are no-ops once populated.
  * Per-symbol failures are logged and skipped; the row is left untouched.

Usage (from services/api, venv active):
    PYTHONPATH=. python -m scripts.backfill_earnings_reported_at --symbols RDDT --dry-run
    PYTHONPATH=. python -m scripts.backfill_earnings_reported_at --symbols RDDT,AAPL,ABBV
    PYTHONPATH=. python -m scripts.backfill_earnings_reported_at --tier active_coverage --limit 20
    PYTHONPATH=. python -m scripts.backfill_earnings_reported_at            # all NULL symbols

NOTE: needs DB (NEON_CONN_STR) + FMP_API_KEY. Run on the Fly machine for the
universe-wide pass. Do NOT mass-backfill without the user's authorization.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import date, datetime, timezone

# Load .env BEFORE app imports (force-override empty values — see
# backfill_transcripts.py for the rationale on why setdefault is wrong here).
_env_path = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
if os.path.exists(_env_path):
    with open(_env_path) as f:
        for _line in f:
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            _key = _k.strip()
            _val = _v.strip().strip("'").strip('"').split(" #")[0].strip()
            if not os.environ.get(_key):
                os.environ[_key] = _val

# Allow `python scripts/backfill_earnings_reported_at.py` from services/api too.
if "PYTHONPATH" not in os.environ:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text  # noqa: E402

log = logging.getLogger("backfill_earnings_reported_at")
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")

# Matching window tunables (days relative to the stored period_end).
# A real earnings report always lands AFTER the true fiscal quarter-end, so
# the correct report is the FMP date closest to period_end; the prior quarter's
# report sits ~90 days earlier and the next quarter's ~90 days later. The
# asymmetric window keeps the correct match (including non-calendar fiscal
# years like NVDA, whose calendar-rounded period_end can be ~6 weeks off the
# report) while excluding the adjacent quarters:
#   * back 75d  — admits fiscal-offset labels (~-42d for NVDA) but drops the
#                 prior quarter's report (~-90d).
#   * forward 100d — admits late filers but drops the next quarter's report
#                    (~+120d from a quarter-end label).
WINDOW_BACK_DAYS = int(os.getenv("EARNINGS_REPORTED_AT_WINDOW_BACK_DAYS", "75"))
WINDOW_FORWARD_DAYS = int(os.getenv("EARNINGS_REPORTED_AT_WINDOW_FORWARD_DAYS", "100"))


def _parse_date(s) -> date | None:
    """'2025-12-31' or '2025-12-31T..' → date. None on anything unparseable."""
    if not s:
        return None
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def _eps_close(a, b) -> bool:
    """Lenient EPS agreement (GAAP vs adjusted / rounding differ a little)."""
    try:
        a = float(a)
        b = float(b)
    except (TypeError, ValueError):
        return False
    return abs(a - b) <= max(0.03, 0.05 * abs(b))


def _match_report_date(
    period_end: date,
    fmp_rows: list[tuple[date, object]],
    stored_eps,
) -> tuple[date | None, bool | None]:
    """Return (report_date, eps_agrees) for a stored earnings_actuals row.

    eps_agrees: True if the chosen row's EPS agrees with the stored EPS,
    False if it disagreed (a benign GAAP-vs-adjusted basis difference — still
    applied, because the date is the goal and the window already isolates the
    right quarter), None when EPS couldn't be compared on either side.

    Strategy: among FMP rows inside [period_end - WINDOW_BACK,
    period_end + WINDOW_FORWARD], pick the one CLOSEST to period_end. Earnings
    always report after the true quarter-end, so the correct report is nearer
    the label than the prior/next quarter's report (~90 days away), which the
    window also excludes. EPS agreement only breaks genuine near-ties and sets
    the returned flag — it is NOT used to filter, so a basis difference on the
    correct report can't divert the match to a same-EPS adjacent quarter.
    """
    cands = [
        (d, eps, (d - period_end).days)
        for d, eps in fmp_rows
        if -WINDOW_BACK_DAYS <= (d - period_end).days <= WINDOW_FORWARD_DAYS
    ]
    if not cands:
        return None, None

    def _sort_key(c):
        d, eps, delta = c
        eps_match = (
            stored_eps is not None and eps is not None and _eps_close(eps, stored_eps)
        )
        # closest to period_end; then prefer EPS-agreement; then earlier date.
        return (abs(delta), 0 if eps_match else 1, delta)

    cands.sort(key=_sort_key)
    best_date, best_eps, _ = cands[0]
    eps_agrees: bool | None
    if stored_eps is None or best_eps is None:
        eps_agrees = None
    else:
        eps_agrees = _eps_close(best_eps, stored_eps)
    return best_date, eps_agrees


def _resolve_symbols(conn, args) -> list[str]:
    """Symbol universe to backfill.
      --symbols A,B,C        explicit (overrides tier)
      --tier active_coverage|watching  coverage_universe ∩ rows-needing-backfill
      --tier all (default)   every symbol with a NULL reported_at row
    """
    if args.symbols:
        return [s.strip().upper() for s in args.symbols.split(",") if s.strip()]

    if args.tier in ("active_coverage", "watching"):
        rows = conn.execute(
            text("SELECT DISTINCT symbol FROM coverage_universe WHERE tier = :t ORDER BY symbol"),
            {"t": args.tier},
        ).fetchall()
        syms = [str(r[0]).upper() for r in rows if r[0]]
    else:
        rows = conn.execute(text(
            "SELECT DISTINCT symbol FROM earnings_actuals "
            "WHERE reported_at IS NULL AND symbol IS NOT NULL ORDER BY symbol"
        )).fetchall()
        syms = [str(r[0]).upper() for r in rows if r[0]]

    if args.limit:
        syms = syms[: args.limit]
    return syms


def _backfill_symbol(conn, sym: str, *, dry_run: bool) -> dict[str, int]:
    counters = {"updated": 0, "no_match": 0, "eps_mismatch": 0, "skipped_existing": 0, "errors": 0}

    # Rows still needing a report date.
    try:
        rows = conn.execute(text(
            "SELECT period_end, actual_eps FROM earnings_actuals "
            "WHERE symbol = :s AND reported_at IS NULL"
        ), {"s": sym}).fetchall()
    except Exception as e:
        log.warning("[%s] read failed: %s", sym, e)
        counters["errors"] += 1
        return counters
    if not rows:
        return counters

    # FMP history (report date + epsActual), one fetch per symbol.
    try:
        from app.integrations.fmp import get_earnings_history
        hist = get_earnings_history(sym, limit=40) or []
    except Exception as e:
        log.warning("[%s] FMP fetch failed: %s", sym, e)
        counters["errors"] += 1
        return counters

    fmp_rows: list[tuple[date, object]] = []
    for r in hist:
        d = _parse_date(r.get("date"))
        if d:
            fmp_rows.append((d, r.get("epsActual")))
    if not fmp_rows:
        counters["no_match"] += len(rows)
        return counters

    for period_end_raw, stored_eps in rows:
        pe = _parse_date(period_end_raw)
        if pe is None:
            counters["errors"] += 1
            continue
        report_date, eps_agrees = _match_report_date(pe, fmp_rows, stored_eps)
        if report_date is None:
            counters["no_match"] += 1
            continue
        if eps_agrees is False:
            counters["eps_mismatch"] += 1  # still applied — window is the gate; flag for review

        if dry_run:
            tag = "" if eps_agrees is None else (" eps_ok" if eps_agrees else " EPS_MISMATCH")
            log.info("[%s] %s -> reported_at=%s (delta=%+dd)%s",
                     sym, period_end_raw, report_date, (report_date - pe).days, tag)
            counters["updated"] += 1
            continue

        try:
            with conn.begin_nested():
                res = conn.execute(text(
                    "UPDATE earnings_actuals SET reported_at = :rd "
                    "WHERE symbol = :s AND period_end = :pe AND reported_at IS NULL"
                ), {
                    # store UTC midnight so the TIMESTAMPTZ column round-trips
                    # to the right calendar date; SQLite stores the ISO string.
                    "rd": datetime(report_date.year, report_date.month, report_date.day, tzinfo=timezone.utc),
                    "s": sym,
                    "pe": period_end_raw,
                })
            if res.rowcount and res.rowcount > 0:
                counters["updated"] += res.rowcount
            else:
                counters["skipped_existing"] += 1
        except Exception as e:
            log.warning("[%s] update failed for %s: %s", sym, period_end_raw, e)
            counters["errors"] += 1

    return counters


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tier", default="all", choices=["active_coverage", "watching", "all"],
                   help="Symbol universe (default 'all' = every symbol with a NULL reported_at row).")
    p.add_argument("--symbols", default=None, help="Comma-separated symbol list (overrides --tier).")
    p.add_argument("--limit", type=int, default=None, help="Cap number of symbols (canary runs).")
    p.add_argument("--dry-run", action="store_true", help="Print planned updates; no writes.")
    args = p.parse_args(argv)

    from app.db import get_engine
    eng = get_engine()

    with eng.connect() as conn:
        syms = _resolve_symbols(conn, args)
    log.info("backfill scope: %d symbols, dry_run=%s, window=[-%dd,+%dd]",
             len(syms), args.dry_run, WINDOW_BACK_DAYS, WINDOW_FORWARD_DAYS)
    if not syms:
        log.info("no symbols to process")
        return 0

    totals = {"updated": 0, "no_match": 0, "eps_mismatch": 0, "skipped_existing": 0,
              "errors": 0, "symbols_processed": 0}
    t0 = time.time()
    with eng.connect() as conn:
        for i, sym in enumerate(syms, 1):
            try:
                c = _backfill_symbol(conn, sym, dry_run=args.dry_run)
            except Exception as e:
                log.exception("[%s] symbol-level failure: %s", sym, e)
                c = {"updated": 0, "no_match": 0, "eps_mismatch": 0,
                     "skipped_existing": 0, "errors": 1}
            for k, v in c.items():
                totals[k] += v
            totals["symbols_processed"] += 1
            elapsed = time.time() - t0
            rate = i / elapsed if elapsed > 0 else 0
            eta = (len(syms) - i) / rate if rate > 0 else 0
            log.info("[%d/%d] %s: upd=%d no_match=%d eps_mismatch=%d err=%d | %.0fs eta=%.0fs",
                     i, len(syms), sym, c["updated"], c["no_match"],
                     c["eps_mismatch"], c["errors"], elapsed, eta)
            # Periodic commit so partial progress survives a disconnect.
            if not args.dry_run and i % 20 == 0:
                conn.commit()
                log.info("  committed @ %d", i)
        if not args.dry_run:
            conn.commit()

    log.info("BACKFILL COMPLETE: %s", totals)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
