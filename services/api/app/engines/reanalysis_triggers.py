"""
Event-driven re-analysis trigger detection.

Checks 6 trigger conditions against each symbol's last debate timestamp
to determine which symbols need re-analysis. Pure SQL queries against
existing tables — no new data fetching or API calls.

Triggers:
  1. Earnings reported since last analysis
  2. Price moved >10% since last analysis
  3. New SEC filing since last analysis
  4. Consensus estimate revised >5% since last analysis
  5. Sell-side rating changed since last analysis
  6. Material news event (severe, throttled high, or aggregated medium)
     classified since last analysis. Reads news_events JOIN
     news_event_symbol_link so direct/adjacent/sector_wide impact tiers
     all count. Separately gated by TRIGGER_NEWS_EVENTS_ENABLED.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)


def _interval(conn, days: int) -> str:
    """Return SQL fragment for 'N days ago' compatible with both PostgreSQL and SQLite."""
    if conn.engine.dialect.name == "sqlite":
        return f"datetime('now', '-{days} days')"
    return f"(now() - interval '{days} days')"

# Tunables — all from env vars with safe defaults
TRIGGER_PRICE_MOVE_PCT = float(os.getenv("TRIGGER_PRICE_MOVE_PCT", "0.10"))  # 10%
TRIGGER_ESTIMATE_REVISION_PCT = float(os.getenv("TRIGGER_ESTIMATE_REVISION_PCT", "5.0"))  # 5%
TRIGGER_MAX_CANDIDATES = int(os.getenv("TRIGGER_MAX_CANDIDATES", "50"))  # cost cap per run
TRIGGER_ENABLED = os.getenv("TRIGGER_REANALYSIS_ENABLED", "1").lower() in ("1", "true", "yes")

# News-event trigger tunables (Phase C). Separate enable flag so the news
# trigger can be killed without affecting the other 5.
TRIGGER_NEWS_EVENTS_ENABLED = os.getenv("TRIGGER_NEWS_EVENTS_ENABLED", "false").lower() in ("1", "true", "yes")
TRIGGER_MAX_NEWS_CANDIDATES = int(os.getenv("TRIGGER_MAX_NEWS_CANDIDATES", "20"))
TRIGGER_NEWS_HIGH_DEDUP_HOURS = int(os.getenv("TRIGGER_NEWS_HIGH_DEDUP_HOURS", "48"))
TRIGGER_NEWS_MEDIUM_AGGREGATE_COUNT = int(os.getenv("TRIGGER_NEWS_MEDIUM_AGGREGATE_COUNT", "3"))
TRIGGER_NEWS_MEDIUM_LOOKBACK_DAYS = int(os.getenv("TRIGGER_NEWS_MEDIUM_LOOKBACK_DAYS", "7"))


def detect_reanalysis_candidates(region: str = "us") -> dict:
    """
    Detect symbols that need re-analysis due to material events.

    Returns {"ok": bool, "candidates": list[str], "triggers": dict[str, list[str]]}.
    Never raises.
    """
    if not TRIGGER_ENABLED:
        return {"ok": True, "candidates": [], "skipped": True, "reason": "disabled"}

    try:
        eng = get_engine()
        triggers: dict[str, list[str]] = {
            "earnings": [],
            "price_move": [],
            "new_filing": [],
            "estimate_revision": [],
            "rating_change": [],
            "news_event": [],
        }

        with eng.connect() as conn:
            # Load last-debate timestamps for all tracked symbols
            freshness = _load_debate_freshness(conn, region)
            if not freshness:
                log.info("No symbols tracked in data_freshness for analyst_debate — "
                         "run the initial batch first")
                return {"ok": True, "candidates": [], "triggers": triggers}

            # Run each trigger check — each in its own savepoint so one
            # failure doesn't abort the connection for the rest
            for name, fn in [
                ("earnings", _check_earnings),
                ("price_move", _check_price_moves),
                ("new_filing", _check_new_filings),
                ("estimate_revision", _check_estimate_revisions),
                ("rating_change", _check_rating_changes),
                ("news_event", _check_news_events),
            ]:
                try:
                    with conn.begin_nested():
                        triggers[name] = fn(conn, freshness, region)
                except Exception as e:
                    log.warning("Trigger check %s failed (savepoint rolled back): %s", name, e)
                    triggers[name] = []

        # Deduplicate across all triggers
        all_triggered = set()
        for syms in triggers.values():
            all_triggered.update(syms)

        # Filter to relevant symbols (Pro holdings + universe top 500).
        # Coerce to set for intersection — `_get_relevant_symbols` may return a list.
        relevant = _get_relevant_symbols(eng, region)
        relevant_set = set(relevant) if relevant else set()
        candidates = sorted(all_triggered & relevant_set) if relevant_set else sorted(all_triggered)

        # IPO symbols are handled by the dedicated IPO analyst, not the standard
        # Lead Analyst (which mis-reads a freshly-listed name as a momentum spike
        # and mean-reverts it to a nonsensical floor). Exclude any active IPO
        # from standard reanalysis — a post-IPO price move would otherwise keep
        # re-triggering a wrong standard verdict.
        try:
            from .analysis_eligibility import _is_ipo_symbol
            candidates = [s for s in candidates if not _is_ipo_symbol(s, region)]
        except Exception as e:
            log.debug("reanalysis: IPO filter skipped: %s", e)

        # Cap for cost control
        candidates = candidates[:TRIGGER_MAX_CANDIDATES]

        log.info("Trigger results: %d candidates from %d triggered (%s)",
                 len(candidates), len(all_triggered),
                 {k: len(v) for k, v in triggers.items() if v})

        return {"ok": True, "candidates": candidates, "triggers": triggers}

    except Exception as e:
        log.exception("detect_reanalysis_candidates failed: %s", e)
        return {"ok": False, "candidates": [], "error": str(e)}


def _load_debate_freshness(conn, region: str) -> dict[str, datetime]:
    """Load {symbol: last_analyzed_ts} from data_freshness for analyst_debate OR lead_analyst."""
    rows = conn.execute(text(
        "SELECT symbol, MAX(last_refreshed) FROM data_freshness "
        "WHERE source IN ('analyst_debate', 'lead_analyst') AND region = :region "
        "GROUP BY symbol"
    ), {"region": region}).fetchall()
    result = {}
    for r in rows:
        sym = r[0]
        ts = r[1]
        if isinstance(ts, str):
            try:
                ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            except Exception:
                continue
        if ts and not ts.tzinfo:
            ts = ts.replace(tzinfo=timezone.utc)
        result[sym] = ts
    return result


def _check_earnings(conn, freshness: dict[str, datetime], region: str) -> list[str]:
    """Symbols that reported earnings since their last analysis."""
    try:
        ago_14d = _interval(conn, 14)
        is_pg = conn.engine.dialect.name != "sqlite"
        # report_date is TEXT — cast for PostgreSQL comparison with DATE
        date_cast = "ec.report_date::date" if is_pg else "ec.report_date"
        symbols_with_dates = conn.execute(text(f"""
            SELECT ec.symbol, ec.report_date
            FROM earnings_calendar ec
            WHERE ec.region = :region
              AND {date_cast} <= CURRENT_DATE
              AND {date_cast} >= {ago_14d}
        """), {"region": region}).fetchall()
        triggered = []
        for sym, report_date in symbols_with_dates:
            if sym in freshness:
                last_ts = freshness[sym]
                if hasattr(report_date, 'isoformat'):
                    report_dt = datetime.combine(report_date, datetime.min.time(),
                                                  tzinfo=timezone.utc)
                else:
                    try:
                        report_dt = datetime.fromisoformat(str(report_date)).replace(
                            tzinfo=timezone.utc)
                    except Exception:
                        continue
                if report_dt > last_ts:
                    triggered.append(sym)
        return list(set(triggered))
    except Exception as e:
        log.warning("_check_earnings failed: %s", e)
        return []


def _check_price_moves(conn, freshness: dict[str, datetime], region: str) -> list[str]:
    """Symbols whose price moved >TRIGGER_PRICE_MOVE_PCT since last analysis."""
    try:
        # Get current price and price at last analysis date for each tracked symbol
        syms = list(freshness.keys())
        if not syms:
            return []

        triggered = []
        # Batch in chunks to avoid huge IN clauses
        CHUNK = 100
        for i in range(0, len(syms), CHUNK):
            chunk = syms[i:i + CHUNK]
            placeholders = ", ".join(f":s{j}" for j in range(len(chunk)))
            params = {f"s{j}": s for j, s in enumerate(chunk)}
            params["region"] = region

            # Get latest close for each symbol (SQLite + PostgreSQL compatible)
            if conn.engine.dialect.name == "sqlite":
                current_rows = conn.execute(text(f"""
                    SELECT symbol, close, ts FROM market_price_daily
                    WHERE region = :region AND symbol IN ({placeholders})
                    GROUP BY symbol HAVING ts = MAX(ts)
                """), params).fetchall()
            else:
                current_rows = conn.execute(text(f"""
                    SELECT DISTINCT ON (symbol) symbol, close, ts
                    FROM market_price_daily
                    WHERE region = :region AND symbol IN ({placeholders})
                    ORDER BY symbol, ts DESC
                """), params).fetchall()
            current_prices = {r[0]: (float(r[1]), r[2]) for r in current_rows if r[1]}

            for sym in chunk:
                if sym not in current_prices or sym not in freshness:
                    continue
                current_close, _ = current_prices[sym]
                last_ts = freshness[sym]

                # Get price closest to last analysis date
                old_row = conn.execute(text("""
                    SELECT close FROM market_price_daily
                    WHERE symbol = :sym AND region = :region AND ts <= :ts
                    ORDER BY ts DESC LIMIT 1
                """), {"sym": sym, "region": region,
                       "ts": last_ts.isoformat() if hasattr(last_ts, 'isoformat') else str(last_ts)
                       }).fetchone()

                if old_row and old_row[0] and float(old_row[0]) > 0:
                    old_close = float(old_row[0])
                    pct_change = abs(current_close - old_close) / old_close
                    if pct_change >= TRIGGER_PRICE_MOVE_PCT:
                        triggered.append(sym)

        return triggered
    except Exception as e:
        log.warning("_check_price_moves failed: %s", e)
        return []


def _check_new_filings(conn, freshness: dict[str, datetime], region: str) -> list[str]:
    """Symbols with new SEC filings since last analysis."""
    try:
        # company_docs has published_at — check for new docs since last analysis
        ago_30d = _interval(conn, 30)
        rows = conn.execute(text(f"""
            SELECT DISTINCT cd.symbol
            FROM company_docs cd
            WHERE cd.published_at IS NOT NULL
              AND cd.published_at >= {ago_30d}
              AND cd.doc_type IN ('10-K', '10-Q', '8-K')
        """)).fetchall()
        triggered = []
        for r in rows:
            sym = r[0]
            if sym in freshness:
                # Check if any filing is newer than last analysis
                filing_row = conn.execute(text("""
                    SELECT MAX(published_at) FROM company_docs
                    WHERE symbol = :sym AND doc_type IN ('10-K', '10-Q', '8-K')
                """), {"sym": sym}).fetchone()
                if filing_row and filing_row[0]:
                    pub_ts = filing_row[0]
                    if isinstance(pub_ts, str):
                        try:
                            pub_ts = datetime.fromisoformat(pub_ts.replace("Z", "+00:00"))
                        except Exception:
                            continue
                    if pub_ts and not getattr(pub_ts, 'tzinfo', None):
                        pub_ts = pub_ts.replace(tzinfo=timezone.utc)
                    if pub_ts and pub_ts > freshness[sym]:
                        triggered.append(sym)
        return triggered
    except Exception as e:
        log.warning("_check_new_filings failed: %s", e)
        return []


def _check_estimate_revisions(conn, freshness: dict[str, datetime], region: str) -> list[str]:
    """Symbols with significant EPS estimate revisions since last analysis."""
    try:
        ago_30d = _interval(conn, 30)
        is_pg = conn.engine.dialect.name != "sqlite"
        rev_date_cast = "revision_date::date" if is_pg else "revision_date"
        rows = conn.execute(text(f"""
            SELECT DISTINCT symbol
            FROM estimate_revisions
            WHERE abs(revision_pct) > :threshold
              AND {rev_date_cast} >= {ago_30d}
        """), {"threshold": TRIGGER_ESTIMATE_REVISION_PCT}).fetchall()
        triggered = []
        for r in rows:
            sym = r[0]
            if sym in freshness:
                # Check if revision is after last analysis
                rev_row = conn.execute(text("""
                    SELECT MAX(revision_date) FROM estimate_revisions
                    WHERE symbol = :sym AND abs(revision_pct) > :threshold
                """), {"sym": sym, "threshold": TRIGGER_ESTIMATE_REVISION_PCT}).fetchone()
                if rev_row and rev_row[0]:
                    rev_date = rev_row[0]
                    if hasattr(rev_date, 'isoformat'):
                        rev_dt = datetime.combine(rev_date, datetime.min.time(),
                                                   tzinfo=timezone.utc)
                    else:
                        try:
                            rev_dt = datetime.fromisoformat(str(rev_date)).replace(
                                tzinfo=timezone.utc)
                        except Exception:
                            continue
                    if rev_dt > freshness[sym]:
                        triggered.append(sym)
        return triggered
    except Exception as e:
        log.warning("_check_estimate_revisions failed: %s", e)
        return []


def _check_rating_changes(conn, freshness: dict[str, datetime], region: str) -> list[str]:
    """Symbols where sell-side consensus rating changed since last analysis."""
    try:
        # For each tracked symbol, compare latest vs previous sell_side_ratings snapshot
        ago_30d = _interval(conn, 30)
        rows = conn.execute(text(f"""
            SELECT symbol, consensus_rating, run_ts,
                   LAG(consensus_rating) OVER (PARTITION BY symbol ORDER BY run_ts) as prev_rating
            FROM sell_side_ratings
            WHERE region = :region
              AND run_ts >= {ago_30d}
            ORDER BY symbol, run_ts DESC
        """), {"region": region}).fetchall()

        triggered = []
        seen = set()
        for r in rows:
            sym, rating, run_ts, prev_rating = r[0], r[1], r[2], r[3]
            if sym in seen or sym not in freshness:
                continue
            if prev_rating is not None and rating != prev_rating:
                # Rating changed — check if it's after last analysis
                if isinstance(run_ts, str):
                    try:
                        run_ts = datetime.fromisoformat(run_ts.replace("Z", "+00:00"))
                    except Exception:
                        continue
                if run_ts and not getattr(run_ts, 'tzinfo', None):
                    run_ts = run_ts.replace(tzinfo=timezone.utc)
                if run_ts and run_ts > freshness[sym]:
                    triggered.append(sym)
            seen.add(sym)
        return triggered
    except Exception as e:
        log.warning("_check_rating_changes failed: %s", e)
        return []


def _check_news_events(conn, freshness: dict[str, datetime], region: str) -> list[str]:
    """
    Symbols touched by a material news event since their last analysis.

    Three sub-queries (each in its own savepoint):
      1. SEVERE event classified after the symbol's last LA run.
      2. HIGH event classified after the symbol's last LA run AND no LA run
         within the last TRIGGER_NEWS_HIGH_DEDUP_HOURS (so an ongoing story
         doesn't refire on every cron tick).
      3. >= TRIGGER_NEWS_MEDIUM_AGGREGATE_COUNT distinct MEDIUM events in
         the last TRIGGER_NEWS_MEDIUM_LOOKBACK_DAYS days.

    All three JOIN news_event_symbol_link so any of direct/adjacent/sector_wide
    relevance counts. LOW severity is always ignored. The de-duplicated union
    of the three is capped at TRIGGER_MAX_NEWS_CANDIDATES.
    """
    if not TRIGGER_NEWS_EVENTS_ENABLED:
        return []
    if not freshness:
        return []

    triggered: set[str] = set()

    # ---- Sub-query 1: SEVERE events
    try:
        with conn.begin_nested():
            for sym in _severe_or_high_candidates(conn, severity="severe"):
                if sym in triggered:
                    continue
                last_ts = _max_event_ts_for_symbol(conn, sym, severity="severe")
                if last_ts and last_ts > freshness.get(sym, _NEVER):
                    triggered.add(sym)
    except Exception as e:
        log.warning("_check_news_events severe sub-query failed: %s", e)

    # ---- Sub-query 2: HIGH events (with dedup against recent LA runs)
    try:
        with conn.begin_nested():
            for sym in _severe_or_high_candidates(conn, severity="high"):
                if sym in triggered:
                    continue
                last_ts = _max_event_ts_for_symbol(conn, sym, severity="high")
                if not last_ts:
                    continue
                if last_ts <= freshness.get(sym, _NEVER):
                    continue
                # Throttle: skip if any analyst_research row exists within the
                # dedup window for this symbol.
                if _has_recent_analysis(conn, sym, hours=TRIGGER_NEWS_HIGH_DEDUP_HOURS):
                    continue
                triggered.add(sym)
    except Exception as e:
        log.warning("_check_news_events high sub-query failed: %s", e)

    # ---- Sub-query 3: MEDIUM aggregate (>= N events in last K days)
    try:
        with conn.begin_nested():
            ago_window = _interval(conn, TRIGGER_NEWS_MEDIUM_LOOKBACK_DAYS)
            rows = conn.execute(text(f"""
                SELECT link.symbol, COUNT(DISTINCT ne.article_id) AS cnt
                FROM news_events ne
                JOIN news_event_symbol_link link
                  ON link.article_id = ne.article_id
                WHERE LOWER(ne.severity) = 'medium'
                  AND ne.classified_at >= {ago_window}
                GROUP BY link.symbol
                HAVING COUNT(DISTINCT ne.article_id) >= :min_count
            """), {"min_count": TRIGGER_NEWS_MEDIUM_AGGREGATE_COUNT}).fetchall()
            for r in rows:
                sym = r[0]
                if sym:
                    triggered.add(sym)
    except Exception as e:
        log.warning("_check_news_events medium sub-query failed: %s", e)

    # De-duplicated cap. Sort for deterministic ordering when capping.
    out = sorted(triggered)
    return out[:TRIGGER_MAX_NEWS_CANDIDATES]


# Sentinel — earlier than any plausible classified_at, so symbols with no
# freshness entry still pass the "after last analysis" comparison.
_NEVER = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _severe_or_high_candidates(conn, severity: str) -> list[str]:
    """Distinct symbols touched by any event of the given severity (any
    relevance tier). Lookback is bounded by the medium aggregate window
    plus a margin so old severe stories don't refire forever — we still
    apply the per-symbol freshness check above."""
    ago_window = _interval(conn, max(TRIGGER_NEWS_MEDIUM_LOOKBACK_DAYS * 2, 30))
    rows = conn.execute(text(f"""
        SELECT DISTINCT link.symbol
        FROM news_events ne
        JOIN news_event_symbol_link link
          ON link.article_id = ne.article_id
        WHERE LOWER(ne.severity) = :sev
          AND ne.classified_at >= {ago_window}
    """), {"sev": severity.lower()}).fetchall()
    return [r[0] for r in rows if r[0]]


def _max_event_ts_for_symbol(conn, symbol: str, severity: str):
    """Most recent classified_at for any event of the given severity touching
    this symbol (any relevance tier). Returns timezone-aware datetime or None."""
    row = conn.execute(text("""
        SELECT MAX(ne.classified_at)
        FROM news_events ne
        JOIN news_event_symbol_link link
          ON link.article_id = ne.article_id
        WHERE link.symbol = :sym
          AND LOWER(ne.severity) = :sev
    """), {"sym": symbol, "sev": severity.lower()}).fetchone()
    if not row or not row[0]:
        return None
    ts = row[0]
    if isinstance(ts, str):
        try:
            ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except Exception:
            return None
    if ts and not getattr(ts, "tzinfo", None):
        ts = ts.replace(tzinfo=timezone.utc)
    return ts


def _has_recent_analysis(conn, symbol: str, hours: int) -> bool:
    """True if analyst_research has a row for this symbol within the last
    `hours`. Used to throttle HIGH-event-driven refreshes so an ongoing
    story doesn't repeatedly refire."""
    if conn.engine.dialect.name == "sqlite":
        cutoff_expr = f"datetime('now', '-{hours} hours')"
    else:
        cutoff_expr = f"(now() - interval '{hours} hours')"
    row = conn.execute(text(f"""
        SELECT 1 FROM analyst_research
        WHERE symbol = :sym
          AND run_ts >= {cutoff_expr}
        LIMIT 1
    """), {"sym": symbol}).fetchone()
    return bool(row)


def _get_relevant_symbols(eng, region: str) -> set[str]:
    """Get symbols we care about: delegates to analysis_eligibility module."""
    try:
        from .analysis_eligibility import get_analysis_eligible_symbols
        return get_analysis_eligible_symbols(region=region)
    except Exception as e:
        log.warning("_get_relevant_symbols failed: %s — returning empty (no filter)", e)
        return set()
