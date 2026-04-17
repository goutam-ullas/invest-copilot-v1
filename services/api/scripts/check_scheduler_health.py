"""Scheduler + pipeline health check.

Reports the freshness and completeness of every production pipeline the
scheduler is responsible for. Exit code reflects worst status:

  0 = all checks OK
  1 = at least one WARN  (investigate when convenient)
  2 = at least one CRIT  (user-visible degradation in progress)

Run locally:   PYTHONPATH=. python -m scripts.check_scheduler_health
On Fly:        fly ssh console -a api-morning-silence-6501 \\
                  -C 'cd /app && python -m scripts.check_scheduler_health'

The checks cover:
  - Upstream data: screener → universe_scores (daily chain)
  - Analysis outputs: analyst_research (daily + incremental)
  - Real-time layer: market_price_intraday + market_events
  - Calibration stack: L1 symbol_assumptions, L4 bias_corrections
  - Retention guards: oldest rows within retention windows
  - Market data: market_price_daily, consensus_estimates
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import text

from app.db import get_engine


# ─── Output helpers ─────────────────────────────────────────────────────────

OK = "OK"
WARN = "WARN"
CRIT = "CRIT"

_STATUS_SYMBOL = {OK: "✓", WARN: "⚠", CRIT: "✗"}
_STATUS_COLOR = {
    OK:   "\033[92m",   # green
    WARN: "\033[93m",   # yellow
    CRIT: "\033[91m",   # red
}
_RESET = "\033[0m"
_BOLD = "\033[1m"


@dataclass
class Check:
    name: str
    status: str
    detail: str
    extras: dict[str, Any] = field(default_factory=dict)


def _fmt_age(ts: datetime | None) -> str:
    if ts is None:
        return "never"
    now = datetime.now(timezone.utc)
    delta = now - ts
    total = delta.total_seconds()
    if total < 60:
        return f"{int(total)}s ago"
    if total < 3600:
        return f"{int(total/60)}m ago"
    if total < 86400:
        return f"{total/3600:.1f}h ago"
    return f"{total/86400:.1f}d ago"


def _as_aware(ts: Any) -> datetime | None:
    """Coerce a DB datetime (which may be naive) into an aware UTC datetime."""
    if ts is None:
        return None
    if isinstance(ts, str):
        try:
            ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(ts, datetime):
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts


# ─── Individual checks ──────────────────────────────────────────────────────


def check_screener(conn) -> Check:
    """Daily screener: screen_results row count + freshness."""
    try:
        ts = _as_aware(conn.execute(text(
            "SELECT MAX(run_ts) FROM screen_results"
        )).scalar())
        row = conn.execute(text(
            "SELECT COUNT(*) FROM screen_results WHERE run_ts = (SELECT MAX(run_ts) FROM screen_results)"
        )).fetchone()
        latest_rows = int(row[0]) if row else 0
    except Exception as e:
        return Check("screener", CRIT, f"query failed: {e}")

    if ts is None:
        return Check("screener", CRIT, "no screen_results rows ever")

    age = _fmt_age(ts)
    if datetime.now(timezone.utc) - ts > timedelta(days=2):
        return Check("screener", CRIT, f"stale ({age}, {latest_rows} rows in latest run)",
                     {"ts": ts.isoformat(), "rows": latest_rows})
    if datetime.now(timezone.utc) - ts > timedelta(hours=27):
        return Check("screener", WARN, f"stale ({age}, {latest_rows} rows)",
                     {"ts": ts.isoformat(), "rows": latest_rows})
    if latest_rows < 1000:
        return Check("screener", WARN, f"fresh but small run ({latest_rows} rows, expected ≥2000)",
                     {"ts": ts.isoformat(), "rows": latest_rows})
    return Check("screener", OK, f"{latest_rows} rows, {age}",
                 {"ts": ts.isoformat(), "rows": latest_rows})


def check_universe_scores(conn) -> Check:
    """universe_scorer: daily composite score table, feeds analyst eligibility."""
    try:
        ts = _as_aware(conn.execute(text(
            "SELECT MAX(run_ts) FROM universe_scores WHERE region='us'"
        )).scalar())
        row = conn.execute(text(
            "SELECT COUNT(*) FROM universe_scores "
            "WHERE region='us' AND run_ts = (SELECT MAX(run_ts) FROM universe_scores WHERE region='us')"
        )).fetchone()
        latest_rows = int(row[0]) if row else 0
    except Exception as e:
        return Check("universe_scores", CRIT, f"query failed: {e}")

    if ts is None:
        return Check("universe_scores", CRIT, "no universe_scores rows ever")

    age = _fmt_age(ts)
    if datetime.now(timezone.utc) - ts > timedelta(days=2):
        return Check("universe_scores", CRIT, f"stale ({age}, {latest_rows} rows)")
    if datetime.now(timezone.utc) - ts > timedelta(hours=27):
        return Check("universe_scores", WARN, f"stale ({age}, {latest_rows} rows)")
    if latest_rows < 400:
        return Check("universe_scores", WARN, f"fresh but small run ({latest_rows} rows, expected ≥500)")
    return Check("universe_scores", OK, f"{latest_rows} rows, {age}")


def check_analyst_research(conn) -> Check:
    """Lead Analyst output freshness + volume in last 24h."""
    try:
        ts = _as_aware(conn.execute(text(
            "SELECT MAX(run_ts) FROM analyst_research WHERE model_version LIKE 'lead_analyst%'"
        )).scalar())
        row = conn.execute(text(
            "SELECT COUNT(*) FROM analyst_research "
            "WHERE model_version LIKE 'lead_analyst%' "
            "  AND run_ts >= now() - interval '24 hours'"
        )).fetchone()
        count_24h = int(row[0]) if row else 0
    except Exception as e:
        return Check("analyst_research", CRIT, f"query failed: {e}")

    if ts is None:
        return Check("analyst_research", CRIT, "no lead_analyst rows ever")

    age = _fmt_age(ts)
    if datetime.now(timezone.utc) - ts > timedelta(days=2):
        return Check("analyst_research", CRIT, f"latest {age}, {count_24h} runs in last 24h")
    if datetime.now(timezone.utc) - ts > timedelta(hours=27):
        return Check("analyst_research", WARN, f"latest {age}, {count_24h} runs in last 24h")
    return Check("analyst_research", OK, f"latest {age}, {count_24h} runs in last 24h")


def check_market_price_intraday(conn) -> Check:
    """Intraday price polling: should have ~97 rows during market hours,
    older data cleaned up by 7-day retention."""
    try:
        row = conn.execute(text(
            "SELECT MAX(ts), COUNT(DISTINCT symbol) "
            "FROM market_price_intraday "
            "WHERE ts >= now() - interval '1 hour'"
        )).fetchone()
        latest_ts = _as_aware(row[0]) if row else None
        symbols_last_hr = int(row[1]) if row and row[1] is not None else 0

        oldest_row = conn.execute(text(
            "SELECT MIN(ts) FROM market_price_intraday"
        )).fetchone()
        oldest_ts = _as_aware(oldest_row[0]) if oldest_row else None
    except Exception as e:
        return Check("market_price_intraday", WARN, f"query failed (new table?): {e}")

    # Market-hours check: if now is within 13:30-21:00 UTC on a weekday,
    # we should see ~97 symbols in the last hour.
    now = datetime.now(timezone.utc)
    hour_utc = now.hour + now.minute / 60.0
    is_market_hours = now.weekday() < 5 and 13.5 <= hour_utc <= 21.0

    retention_age = _fmt_age(oldest_ts) if oldest_ts else "no rows"

    if is_market_hours:
        if latest_ts is None:
            return Check("market_price_intraday", CRIT,
                         f"market hours but no rows in last hour. Oldest row: {retention_age}")
        age = _fmt_age(latest_ts)
        if symbols_last_hr < 50:
            return Check("market_price_intraday", WARN,
                         f"only {symbols_last_hr} symbols in last hour (expected ~97), latest {age}")
        return Check("market_price_intraday", OK,
                     f"{symbols_last_hr} symbols in last hour, latest {age}, retention {retention_age}")
    else:
        # Off-hours: fine to have no recent rows; check retention
        if oldest_ts and now - oldest_ts > timedelta(days=10):
            return Check("market_price_intraday", WARN,
                         f"off-hours; oldest row {retention_age} exceeds 7d retention")
        return Check("market_price_intraday", OK,
                     f"off-hours, retention {retention_age}")


def check_market_events(conn) -> Check:
    """Recent event detection output — how many triggers in last 24h."""
    try:
        row = conn.execute(text(
            "SELECT COUNT(*), MAX(event_date) FROM market_events "
            "WHERE event_type LIKE 'price_move%' "
            "  AND event_date >= now() - interval '24 hours'"
        )).fetchone()
        count_24h = int(row[0]) if row and row[0] is not None else 0
        latest = _as_aware(row[1]) if row else None
    except Exception as e:
        return Check("market_events", WARN, f"query failed: {e}")

    # Informational only — zero events is normal on calm days
    age = _fmt_age(latest) if latest else "no events"
    return Check("market_events", OK, f"{count_24h} price_move events in last 24h, latest {age}")


def check_l1_calibration(conn) -> Check:
    """L1 symbol_assumptions freshness."""
    try:
        ts = _as_aware(conn.execute(text(
            "SELECT MAX(updated_at) FROM symbol_assumptions"
        )).scalar())
        row = conn.execute(text(
            "SELECT COUNT(*) FROM symbol_assumptions "
            "WHERE region = 'us'"
        )).fetchone()
        total = int(row[0]) if row else 0
    except Exception as e:
        return Check("l1_calibration", WARN, f"query failed: {e}")

    if ts is None:
        return Check("l1_calibration", WARN, "no symbol_assumptions yet")

    age = _fmt_age(ts)
    # L1 runs weekly (Sunday); warn if >10 days stale
    if datetime.now(timezone.utc) - ts > timedelta(days=10):
        return Check("l1_calibration", WARN, f"{total} rows, latest {age} (weekly job)")
    return Check("l1_calibration", OK, f"{total} rows, latest {age}")


def check_l4_calibration(conn) -> Check:
    """L4 assumption_bias_corrections — quarterly feedback loop."""
    try:
        row = conn.execute(text(
            "SELECT COUNT(*), MAX(last_updated) FROM assumption_bias_corrections"
        )).fetchone()
        count = int(row[0]) if row and row[0] is not None else 0
        latest = _as_aware(row[1]) if row else None
    except Exception as e:
        return Check("l4_calibration", WARN, f"query failed: {e}")

    # L4 is quarterly; running for the first time = 0 rows is expected
    if count == 0:
        return Check("l4_calibration", OK, "no bias corrections yet (quarterly; normal until Q2)")
    age = _fmt_age(latest)
    # Stale if >100 days (quarterly = ~90d)
    if latest and datetime.now(timezone.utc) - latest > timedelta(days=100):
        return Check("l4_calibration", WARN, f"{count} rows, latest {age} (quarterly job)")
    return Check("l4_calibration", OK, f"{count} rows, latest {age}")


def check_consensus_estimates(conn) -> Check:
    """consensus_estimates refreshed daily (job_consensus_refresh 06:00 UTC)."""
    try:
        row = conn.execute(text(
            "SELECT MAX(fetched_at), COUNT(DISTINCT symbol) FROM consensus_estimates"
        )).fetchone()
        latest = _as_aware(row[0]) if row else None
        coverage = int(row[1]) if row and row[1] is not None else 0
    except Exception as e:
        return Check("consensus_estimates", WARN, f"query failed: {e}")

    if latest is None:
        return Check("consensus_estimates", WARN, "no consensus_estimates rows")

    age = _fmt_age(latest)
    if datetime.now(timezone.utc) - latest > timedelta(days=2):
        return Check("consensus_estimates", WARN, f"{coverage} symbols, latest {age}")
    return Check("consensus_estimates", OK, f"{coverage} symbols, latest {age}")


def check_analyst_research_retention(conn) -> Check:
    """analyst_research cleanup — oldest row should be within 30d + buffer."""
    try:
        ts = _as_aware(conn.execute(text(
            "SELECT MIN(run_ts) FROM analyst_research"
        )).scalar())
        total = int(conn.execute(text(
            "SELECT COUNT(*) FROM analyst_research"
        )).scalar() or 0)
    except Exception as e:
        return Check("analyst_research_retention", WARN, f"query failed: {e}")

    if ts is None:
        return Check("analyst_research_retention", OK, "table empty")

    age_days = (datetime.now(timezone.utc) - ts).days
    if age_days > 35:
        return Check("analyst_research_retention", WARN,
                     f"oldest row {age_days}d old (retention is 30d); cleanup may be failing. Total: {total:,}")
    return Check("analyst_research_retention", OK,
                 f"oldest {age_days}d, total {total:,} rows")


def check_la_coverage(conn) -> Check:
    """Fresh `lead_analyst:v1` verdict count vs eligible-symbol count.

    Healthy production keeps coverage >= 80%; below that means the
    nightly scheduler is falling behind on the 97-symbol eligible set
    or an upstream pipeline (screener, universe_scorer) is degraded.
    """
    try:
        from app.engines.analysis_eligibility import get_analysis_eligible_symbols
        eligible = list(set(get_analysis_eligible_symbols(region="us")))
    except Exception as e:
        return Check("la_coverage", WARN, f"eligibility lookup failed: {e}")
    if not eligible:
        return Check("la_coverage", WARN, "no eligible symbols")

    try:
        row = conn.execute(text(
            "SELECT COUNT(DISTINCT symbol) FROM analyst_research "
            "WHERE model_version = 'lead_analyst:v1' "
            "  AND run_ts >= now() - interval '7 days' "
            "  AND symbol = ANY(:syms)"
        ), {"syms": eligible}).fetchone()
        fresh = int(row[0]) if row and row[0] is not None else 0
    except Exception as e:
        return Check("la_coverage", WARN, f"query failed: {e}")

    pct = (fresh / len(eligible) * 100) if eligible else 0
    if pct < 50:
        return Check("la_coverage", CRIT,
                     f"only {fresh}/{len(eligible)} eligible symbols have fresh LA ({pct:.0f}%)")
    if pct < 80:
        return Check("la_coverage", WARN,
                     f"{fresh}/{len(eligible)} eligible covered ({pct:.0f}%) — scheduler may be behind")
    return Check("la_coverage", OK, f"{fresh}/{len(eligible)} eligible covered ({pct:.0f}%)")


def check_legacy_analyst_rows(conn) -> Check:
    """Warn if any new non-`lead_analyst:v1` rows appear in analyst_research
    in the last 24h. Old legacy rows from before the 2026-04-17 retire-legacy
    cutover are tolerated (will age out via 30-day cleanup); fresh non-LA
    writes indicate a write site we missed."""
    try:
        row = conn.execute(text(
            "SELECT COUNT(*), STRING_AGG(DISTINCT model_version, ', ') "
            "FROM analyst_research "
            "WHERE (model_version IS NULL OR model_version != 'lead_analyst:v1') "
            "  AND run_ts >= now() - interval '24 hours'"
        )).fetchone()
        new_count = int(row[0]) if row and row[0] is not None else 0
        versions = row[1] if row and row[1] is not None else None
    except Exception as e:
        return Check("legacy_analyst_rows", WARN, f"query failed: {e}")
    if new_count > 0:
        return Check("legacy_analyst_rows", WARN,
                     f"{new_count} non-LA rows in last 24h (versions: {versions})")
    return Check("legacy_analyst_rows", OK, "no new non-LA writes in last 24h")


def check_eligible_set(conn) -> Check:
    """get_analysis_eligible_symbols returns a sensible count."""
    try:
        from app.engines.analysis_eligibility import get_analysis_eligible_symbols
        symbols = get_analysis_eligible_symbols(region="us")
    except Exception as e:
        return Check("eligible_set", CRIT, f"import/call failed: {e}")

    n = len(symbols)
    if n == 0:
        return Check("eligible_set", CRIT, "eligible set is empty — scheduler will no-op")
    if n < 20:
        return Check("eligible_set", WARN, f"only {n} eligible (low)")
    if n > 300:
        return Check("eligible_set", WARN, f"{n} eligible (higher than expected ~97)")
    return Check("eligible_set", OK, f"{n} eligible (Pro holdings ∪ top-50 opportunities)")


# ─── Runner ─────────────────────────────────────────────────────────────────


CHECKS: list[Callable[[Any], Check]] = [
    check_screener,
    check_universe_scores,
    check_analyst_research,
    check_market_price_intraday,
    check_market_events,
    check_l1_calibration,
    check_l4_calibration,
    check_consensus_estimates,
    check_analyst_research_retention,
    check_legacy_analyst_rows,
    check_la_coverage,
    check_eligible_set,
]


def _exit_code(results: list[Check]) -> int:
    if any(r.status == CRIT for r in results):
        return 2
    if any(r.status == WARN for r in results):
        return 1
    return 0


def main() -> int:
    eng = get_engine()
    results: list[Check] = []

    # Each check opens its own connection to avoid cross-check transaction
    # poisoning (one missing table shouldn't break every subsequent query).
    for fn in CHECKS:
        try:
            with eng.connect() as conn:
                results.append(fn(conn))
        except Exception as e:
            results.append(Check(fn.__name__.replace("check_", ""), CRIT,
                                 f"check itself raised: {e}"))

    # Render
    print(f"\n{_BOLD}Scheduler health check{_RESET}  "
          f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n")
    name_w = max(len(r.name) for r in results) + 2
    for r in results:
        color = _STATUS_COLOR.get(r.status, "")
        sym = _STATUS_SYMBOL[r.status]
        print(f"  {color}{sym} {r.status:<4}{_RESET}  "
              f"{r.name:<{name_w}}  {r.detail}")

    counts = {OK: 0, WARN: 0, CRIT: 0}
    for r in results:
        counts[r.status] += 1
    print(f"\n  Summary: {counts[OK]} OK, {counts[WARN]} WARN, {counts[CRIT]} CRIT\n")

    return _exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
