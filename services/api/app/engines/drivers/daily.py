"""The daily driver refresh (register item 1, option A, 2026-09-12).

One job, for the covered names, on its own timer inside the worker process,
with the rest of the scheduler still off. Per name it runs the existing
refresh (close, beta, statements, new prints, watch series, tags, ledger
scoring) and then one consult with persistence on, which writes the day's
values and the day's read-ledger row ("what the price needed"). Nothing else:
no Lead Analyst, no Opus (a held name with no structure is skipped, not
authored), no emails.

Names: every active structure, plus every name a non-demo user holds. Time:
22:30 UTC on weekdays, after the US close. Idempotent per name and day: a
name whose ledger already carries today's row is skipped unless forced.

Kill switch: DRIVER_DAILY_REFRESH_ENABLED (default off; set to 1 on Fly).
Manual run: `python -m app.engines.drivers.daily --now [--names NVDA,MSFT] [--dry-run] [--force]`.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

ENABLED = os.getenv("DRIVER_DAILY_REFRESH_ENABLED", "0").lower() in ("1", "true", "yes")
RUN_AT_UTC = os.getenv("DRIVER_DAILY_REFRESH_AT", "22:30")           # HH:MM, UTC
MAX_NAMES = int(os.getenv("DRIVER_DAILY_REFRESH_MAX_NAMES", "40") or "40")
_thread: threading.Thread | None = None
_stop: threading.Event | None = None


# ---------------------------------------------------------------------------
# Which names
# ---------------------------------------------------------------------------
def names_to_refresh(conn, region: str = "us") -> list[str]:
    """Active structures, then the names non-demo users hold; deduplicated, capped."""
    from ...core.demo_users import not_demo_subquery
    names: list[str] = []
    try:
        rows = conn.execute(text(
            "SELECT DISTINCT symbol FROM company_driver_models WHERE region = :r AND status = 'active' ORDER BY symbol"),
            {"r": region}).fetchall()
        names += [str(r[0]).upper() for r in rows if r[0]]
    except Exception as e:
        log.warning("daily refresh: active structures query failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass
    try:
        rows = conn.execute(text(
            "SELECT DISTINCT symbol FROM portfolio_positions p WHERE symbol IS NOT NULL AND COALESCE(qty, 0) > 0 "
            f"AND user_id IS NOT NULL AND {not_demo_subquery('p.user_id')} ORDER BY symbol")).fetchall()
        names += [str(r[0]).upper() for r in rows if r[0]]
    except Exception as e:
        log.warning("daily refresh: held names query failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass
    # The demo's own names: what "See it live" shows must not drift while the
    # rest of the book refreshes. Demo users are excluded above by design; the
    # template's symbols are added here explicitly (2026-09-13).
    try:
        from ..demo_seeder import TEMPLATES
        names += [str(h["symbol"]).upper() for h in TEMPLATES.get("tech_heavy", []) if h.get("symbol")]
    except Exception as e:
        log.warning("daily refresh: demo template unavailable: %s", e)
    out: list[str] = []
    for n in names:
        n = n.strip()
        if n and n not in out and n.replace(".", "").replace("-", "").isalnum():
            out.append(n)
    return out[:MAX_NAMES]


def _has_todays_row(conn, symbol: str, region: str, day: str) -> bool:
    try:
        return bool(conn.execute(text(
            "SELECT 1 FROM driver_read_ledger WHERE symbol = :s AND region = :r AND read_at = :d LIMIT 1"),
            {"s": symbol, "r": region, "d": day}).fetchone())
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return False


# ---------------------------------------------------------------------------
# One run
# ---------------------------------------------------------------------------
def run_daily(region: str = "us", *, names: list[str] | None = None, force: bool = False,
              dry_run: bool = False, today: date | None = None, weekend_ok: bool = False) -> dict[str, Any]:
    """Refresh and re-read every covered name once. Never raises.
    `force` re-reads names already read today (and allows a weekend run);
    `weekend_ok` allows a weekend run without re-reading."""
    from .refresh import refresh_for_event
    from .consultation import consult
    from ...db import get_engine
    day = (today or datetime.now(timezone.utc).date())
    if day.weekday() >= 5 and not (force or weekend_ok):
        return {"ok": True, "skipped": True, "reason": "weekend", "day": day.isoformat()}
    t0 = time.time()
    per: dict[str, Any] = {}
    try:
        with get_engine().connect() as conn:
            todo = [n.upper() for n in names] if names else names_to_refresh(conn, region)
            from .store import latest_structure
            for sym in todo:
                # The daily job never authors: a held name with no structure yet
                # gets one when its holder first opens the read (on-demand, under
                # the Opus cap), not from a timer.
                try:
                    has_structure = latest_structure(conn, sym, region) is not None
                except Exception:
                    has_structure = False
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                if not has_structure:
                    per[sym] = {"skipped": "no structure yet; authored on first open in the app"}
                    continue
                if not force and _has_todays_row(conn, sym, region, day.isoformat()):
                    per[sym] = {"skipped": "already read today"}
                    continue
                if dry_run:
                    per[sym] = {"dry_run": True}
                    continue
                entry: dict[str, Any] = {}
                try:
                    r = refresh_for_event(sym, region) or {}
                    entry["refresh"] = {k: r.get(k) for k in ("ok", "price", "beta", "tags") if k in r}
                    entry["reads_scored"] = ((r.get("kpis") or {}).get("reads_scored") if isinstance(r.get("kpis"), dict) else None)
                except Exception as e:
                    entry["refresh"] = {"ok": False, "error": str(e)[:120]}
                try:
                    c = consult(sym, region, persist=True, user_id=None) or {}
                    entry["read"] = {"ok": bool(c.get("ok")), "spot": (c.get("price") or {}).get("spot"),
                                     "bar": ((c.get("expectations") or {}).get("sentence") or {}).get("parts", {}).get("bar")
                                     if c.get("ok") else c.get("reason") or c.get("error")}
                except Exception as e:
                    entry["read"] = {"ok": False, "error": str(e)[:120]}
                per[sym] = entry
        n_read = sum(1 for v in per.values() if (v.get("read") or {}).get("ok"))
        out = {"ok": True, "day": day.isoformat(), "region": region, "names": len(per), "read": n_read,
               "seconds": round(time.time() - t0, 1), "per_name": per}
        log.info("daily driver refresh: %s names, %s read, %.0fs", len(per), n_read, out["seconds"])
        return out
    except Exception as e:
        log.exception("daily driver refresh failed: %s", e)
        return {"ok": False, "error": str(e)[:200], "per_name": per}


# ---------------------------------------------------------------------------
# The timer
# ---------------------------------------------------------------------------
def seconds_until_next_run(now: datetime | None = None, at: str = RUN_AT_UTC) -> float:
    """Seconds to the next weekday RUN_AT_UTC, from `now` (UTC)."""
    now = now or datetime.now(timezone.utc)
    hh, mm = (int(x) for x in at.split(":"))
    nxt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if nxt <= now:
        nxt += timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return max(1.0, (nxt - now).total_seconds())


def _say(msg: str) -> None:
    """The worker's logger may not be configured at INFO; Fly captures stdout, so say it there too."""
    log.info(msg)
    try:
        print(f"[daily driver refresh] {msg}", flush=True)
    except Exception:
        pass


def _loop(stop: threading.Event) -> None:
    _say(f"armed for {RUN_AT_UTC} UTC on weekdays; next run in {seconds_until_next_run() / 3600:.1f} h")
    while not stop.is_set():
        wait = seconds_until_next_run()
        if stop.wait(timeout=wait):
            break
        try:
            res = run_daily()
            _say(f"ran: {res.get('names')} names, {res.get('read')} read, {res.get('seconds')}s" if res.get("ok") and not res.get("skipped")
                 else f"skipped: {res.get('reason') or res.get('error')}")
        except Exception as e:                      # run_daily never raises; belt and braces
            log.warning("daily driver refresh: %s", e)
        stop.wait(timeout=120)                      # never fire twice inside one minute


def start_daily_thread() -> bool:
    """Start the timer thread once, if enabled. Returns whether it is running."""
    global _thread, _stop
    if not ENABLED:
        _say("disabled (DRIVER_DAILY_REFRESH_ENABLED unset)")
        return False
    if _thread is not None and _thread.is_alive():
        return True
    _stop = threading.Event()
    _thread = threading.Thread(target=_loop, args=(_stop,), daemon=True, name="daily-driver-refresh")
    _thread.start()
    return True


def stop_daily_thread() -> None:
    global _thread, _stop
    if _stop is not None:
        _stop.set()
    _thread, _stop = None, None


if __name__ == "__main__":
    import argparse
    import json
    ap = argparse.ArgumentParser(description="The daily driver refresh")
    ap.add_argument("--now", action="store_true", help="run once, now")
    ap.add_argument("--names", default="", help="comma-separated symbols (default: the covered names)")
    ap.add_argument("--force", action="store_true", help="run on a weekend and re-read names already read today")
    ap.add_argument("--dry-run", action="store_true", help="list what would run")
    ap.add_argument("--region", default="us")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if a.now or a.dry_run:
        res = run_daily(a.region, names=[s for s in a.names.split(",") if s.strip()] or None, force=a.force, dry_run=a.dry_run)
        print(json.dumps(res, indent=1, default=str))
    else:
        print(f"next run in {seconds_until_next_run() / 3600:.1f} h (at {RUN_AT_UTC} UTC, weekdays); use --now to run once")
