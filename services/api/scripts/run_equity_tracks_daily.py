"""DAILY: seal the equity arbitration tracks (idempotently), mark every book, settle what matured.

WHY THIS IS SEPARATE FROM `run_monthly_forward_book.py`. That script carries GATED LLM SPEND — it
persists ensemble snapshots for the gpt-4o and Claude-Opus arms. Running it daily would be expensive
and wrong. This one is FREE and fully deterministic: no LLM, no external API, three sealed books plus
marks and settlement.

WHY DAILY WHEN THE SEAL IS MONTHLY. The seal is WRITE-ONCE on a `YYYY-MM-02` anchor, so every run
after the first success in a month is a no-op. A daily cadence therefore costs nothing extra and buys
robustness: a missed day, a failed deploy or an outage does not cost a month of the ledger. The marks
genuinely are daily, and settlement needs to notice maturity promptly.

WHAT IT WOULD HAVE COST NOT TO HAVE THIS. The three equity tracks were registered with decision rules
at 12 and 24 matured anchors and then sealed exactly ONCE, because nothing called their persist
functions on a cadence. Every rule in those registrations was unreachable while the ledger looked
like it was gathering evidence.

    python scripts/run_equity_tracks_daily.py
    python scripts/run_equity_tracks_daily.py --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
from datetime import date, timedelta

# Make the package importable regardless of how this is invoked. Locally it runs with `PYTHONPATH=.`;
# inside the Fly image there is no such default, and the first scheduled run died on
# `ModuleNotFoundError: No module named 'app'`. Putting the fix HERE rather than in the scheduler's
# env means the job cannot be silently broken by recreating the machine without the variable.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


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


def grid_anchor(today: date | None = None) -> str:
    """The monthly grid date the backtest measured (`YYYY-MM-02`), never in the future.

    Running on the 1st must NOT seal this month's 2nd — that would date a book to a day that has not
    happened. Fall back to the previous month's anchor, which is already sealed, so the run no-ops."""
    t = today or date.today()
    if t.day >= 2:
        return f"{t.year}-{t.month:02d}-02"
    p = t.replace(day=1) - timedelta(days=1)
    return f"{p.year}-{p.month:02d}-02"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="report the anchor and exit")
    ap.add_argument("--anchor", default=None, help="override the grid anchor (testing)")
    args = ap.parse_args()
    _ensure_env()

    anchor = args.anchor or grid_anchor()
    out: dict = {"anchor": anchor, "utc_date": date.today().isoformat(), "tracks": []}
    if args.dry_run:
        print(json.dumps({**out, "dry_run": True}, default=str))
        return 0

    from app.evals import qv_pod as qp
    from app.evals import forward_ledger as fl
    from app.evals.job_run_log import JobRun

    # EVIDENCE THAT THIS RAN, separate from what it produced. The scheduled machine fired once and
    # exited 0 having written nothing, because the marks for that date already existed — which is
    # correct behaviour that looks identical to never having run. Without a row here, "the daily job
    # is working" is unfalsifiable. Written on the success, no-op AND exception paths.
    with JobRun("equity_tracks_daily") as run:
        rc = _run(anchor, out, qp, fl)
        run.exit_code = rc
        marks = out.get("marks") or {}
        run.record(
            attempted=len(out.get("tracks") or []) + int(marks.get("attempted") or 0),
            written=sum(1 for t in out.get("tracks") or [] if t.get("ok"))
                    + int(marks.get("marked") or 0),
            refused=sum(1 for t in out.get("tracks") or [] if not t.get("ok"))
                    + int(marks.get("refused") or 0),
            payload={"anchor": anchor, "tracks": out.get("tracks"), "marks": marks,
                     "equity_refresh": out.get("equity_refresh"),
                     "price_refresh": out.get("price_refresh"),
                     "settle_book": out.get("settle_book")},
        )
    return rc


def _run(anchor: str, out: dict, qp, fl) -> int:
    """The work itself. Split out so JobRun wraps every exit path including an exception."""
    # ---- the three equity arbitration tracks, all on the SAME anchor ---------------------------
    # They must share a grid or the pairwise comparison has no overlapping anchors to compare.
    for label, fn in (("qv_active_lo", qp.persist_qv_active_book),
                      ("qv_calib_lo", qp.persist_calibrated_active_book),
                      ("qv_excl_lo", qp.persist_exclusion_active_book)):
        try:
            r = fn(anchor)
        except Exception as e:  # noqa: BLE001
            r = {"ok": False, "error": str(e)[:200]}
        out["tracks"].append({
            "track": label, "ok": r.get("ok"), "first_seal": r.get("first_seal"),
            "n_positions": r.get("n_positions"), "error": r.get("error"),
            "benchmark_ok": (r.get("benchmark_seal") or {}).get("ok"),
            "digest": (r.get("commitment_digest") or "")[:16],
        })

    # ---- price refresh: the marks' DEPENDENCY, refreshed before they are taken ------------------
    # `job_price_history_refresh` lives in the scheduler and the prod scheduler is deliberately OFF,
    # so nothing kept these current. Five books drifted unmarkable while the ledger looked healthy.
    # This is the only process that runs daily, so the dependency belongs here or nowhere.
    # Bounded: one dead vendor feed must never cost the whole marking run.
    # EQUITY panel first. `book_price_refresh` deliberately excludes equities because the mark layer
    # prices them from `sharadar_sep`, not `market_price_daily` — correct, and it left a hole:
    # nothing refreshed the equity panel at all. It sat 4 days stale while the three equity
    # arbitration tracks (the flagship books) were anchored BEYOND its last date, so every one of
    # their marks was zero by construction. Needs NASDAQ_DATA_LINK_API_KEY, which is set on Fly.
    try:
        from app.evals.sharadar_ingest import refresh_sep_recent
        out["equity_refresh"] = refresh_sep_recent(days_back=10)
    except Exception as e:  # noqa: BLE001
        out["equity_refresh"] = {"ok": False, "error": str(e)[:200]}

    try:
        from app.evals.book_price_refresh import refresh_book_prices
        out["price_refresh"] = refresh_book_prices(limit=40)
    except Exception as e:  # noqa: BLE001
        out["price_refresh"] = {"ok": False, "error": str(e)[:200]}

    # ---- marks: the control instrument. Monitoring only; never touches a seal. -----------------
    try:
        from app.evals.daily_marks import mark_all
        m = mark_all()
        out["marks"] = {k: v for k, v in m.items() if k != "detail"}
    except Exception as e:  # noqa: BLE001
        out["marks"] = {"error": str(e)[:200]}

    # ---- settlement: notice anchors that have matured -------------------------------------------
    try:
        out["settle_book"] = fl.settle_book(horizon=365)
    except Exception as e:  # noqa: BLE001
        out["settle_book"] = {"error": str(e)[:200]}

    sealed = sum(1 for t in out["tracks"] if t.get("ok"))
    first = sum(1 for t in out["tracks"] if t.get("first_seal"))
    print(json.dumps(out, indent=2, default=str), flush=True)
    print(f"SUMMARY anchor={anchor} tracks_ok={sealed}/3 new_seals={first} "
          f"marked={(out.get('marks') or {}).get('marked')}", flush=True)
    # Non-zero exit if a track failed, so a scheduler surfaces it rather than logging into the void.
    return 0 if sealed == 3 else 1


if __name__ == "__main__":
    sys.exit(main())
