from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone

import requests
from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

EVENT_MONITOR_ENABLED = os.getenv("EVENT_MONITOR_ENABLED", "0").lower() in ("1", "true", "yes")
EVENT_MONITOR_INTERVAL_MINUTES = int(os.getenv("EVENT_MONITOR_INTERVAL_MINUTES", "15"))
PRICE_MOVE_THRESHOLD_PCT = float(os.getenv("PRICE_MOVE_THRESHOLD_PCT", "0.05"))
# S2 — hard daily cap on the number of Opus LA re-runs we'll trigger via
# event_monitor. Each enqueued targeted_analyst_refresh costs ~$2.50 on
# Opus. The cap protects against the worst-case where a market-wide
# selloff or rumor cluster fires many price_move / 8-K triggers in a
# single session. Counted against `market_events` rows with
# processing_status IN ('processing', 'completed') for the calendar day
# in UTC. Set to 0 to disable the cap.
EVENT_MONITOR_MAX_DAILY_TRIGGERS = int(
    os.getenv("EVENT_MONITOR_MAX_DAILY_TRIGGERS", "30")
)

EFTS_URL = (
    "https://efts.sec.gov/LATEST/search-index"
    "?q=&forms=8-K&dateRange=custom&startdt={startdt}"
)

SEC_HEADERS = {
    "User-Agent": "InvestCopilot/0.1 (contact@example.com)",
    "Accept-Encoding": "gzip, deflate",
}

# In-process CIK cache for the session lifetime
_CIK_CACHE: dict[str, str] = {}

# Track last run time in memory (falls back to 15-min window on cold start)
_LAST_RUN_TS: datetime | None = None


def _get_covered_ciks(region: str = "us") -> dict[str, str]:
    """
    Return {cik: symbol} for all non-removed coverage universe symbols.
    Uses in-memory CIK cache; calls sec_gov.ticker_to_cik for misses.
    """
    try:
        from ..integrations.sec_gov import ticker_to_cik
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT DISTINCT symbol FROM coverage_universe "
                "WHERE removed_at IS NULL AND region = :r"
            ), {"r": region}).fetchall()
        symbols = [str(r[0]) for r in rows if r[0]]
    except Exception as e:
        log.warning("_get_covered_ciks: coverage_universe query failed: %s", e)
        return {}

    result: dict[str, str] = {}
    for sym in symbols:
        cik = _CIK_CACHE.get(sym)
        if cik is None:
            try:
                time.sleep(0.25)
                cik = ticker_to_cik(sym)
                if cik:
                    _CIK_CACHE[sym] = cik
            except Exception as e:
                log.warning("ticker_to_cik(%s) failed: %s", sym, e)
        if cik:
            result[cik] = sym
    return result


def poll_sec_efts(since_dt: datetime, covered_ciks: dict[str, str]) -> list[dict]:
    """
    Query SEC EDGAR EFTS for new 8-K filings since since_dt.
    Filters to covered CIKs and skips already-processed accession numbers.
    Returns list of new filing dicts.
    """
    if not covered_ciks:
        return []

    startdt = since_dt.strftime("%Y-%m-%dT%H:%M:%S")
    url = EFTS_URL.format(startdt=startdt)

    try:
        time.sleep(0.25)
        resp = requests.get(url, headers=SEC_HEADERS, timeout=30)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        log.warning("poll_sec_efts: EFTS request failed: %s", e)
        return []

    hits = data.get("hits", {}).get("hits", [])
    if not hits:
        return []

    # Collect accession numbers already processed
    seen_accessions: set[str] = set()
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT accession_number FROM sec_filing_processed"
            )).fetchall()
        seen_accessions = {str(r[0]) for r in rows if r[0]}
    except Exception as e:
        log.warning("poll_sec_efts: could not load processed accessions: %s", e)

    new_filings: list[dict] = []
    for hit in hits:
        src = hit.get("_source", {})
        entity_cik = str(src.get("entity_id") or src.get("cik") or "").zfill(10)
        accession_no = str(src.get("accession_no") or "").replace("-", "")
        form_type = str(src.get("form_type") or "8-K")
        file_date = str(src.get("file_date") or src.get("period_of_report") or "")

        if entity_cik not in covered_ciks:
            continue
        if not accession_no:
            continue
        # Normalise accession for dedup (strip dashes already done above)
        if accession_no in seen_accessions:
            continue

        symbol = covered_ciks[entity_cik]
        new_filings.append({
            "symbol": symbol,
            "cik": entity_cik,
            "accession_number": accession_no,
            "form_type": form_type,
            "filed_at": file_date,
            "items": [],  # populated later by _parse_8k_items
        })

    return new_filings


def _parse_8k_items(accession_number: str, cik: str) -> list[str]:
    """
    Fetch the 8-K filing index from SEC EDGAR and parse item numbers.
    Returns list of item strings like ['Item 1.01', 'Item 2.02'].
    """
    cik_int = str(int(cik))
    acc_fmt = accession_number.replace("-", "")
    index_url = (
        f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_fmt}/{accession_number}-index.htm"
    )
    # Alternate index URL format
    acc_dashed = f"{accession_number[:10]}-{accession_number[10:12]}-{accession_number[12:]}"
    index_url2 = (
        f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_fmt}/{acc_dashed}-index.htm"
    )

    for url in (index_url, index_url2):
        try:
            time.sleep(0.25)
            resp = requests.get(url, headers=SEC_HEADERS, timeout=20)
            if resp.status_code == 200:
                text_content = resp.text
                import re
                # Look for "Item X.XX" patterns in the filing index HTML
                items = re.findall(r"Item\s+\d+\.\d+", text_content)
                return list(dict.fromkeys(items))  # deduplicate preserving order
        except Exception:
            pass
    return []


def classify_8k(items: list[str]) -> str:
    """Classify 8-K event type based on item numbers."""
    if any("2.02" in i or "4.02" in i for i in items):
        return "8k_earnings"
    elif any("1.01" in i for i in items):
        return "8k_material_agreement"
    elif any("2.01" in i for i in items):
        return "8k_acquisition"
    elif any("5.02" in i for i in items):
        return "8k_management_change"
    else:
        return "8k_material"


def handle_new_filing(event: dict, conn) -> str:
    """
    Process a new 8-K filing event:
    1. Mark as processed in sec_filing_processed (idempotency)
    2. Insert into market_events
    3. Submit job to durable queue
    4. Update market_events.processing_run_id
    Returns run_id string.
    """
    symbol = event.get("symbol", "")
    # Normalize accession: strip dashes for consistent idempotency key
    accession_number = event.get("accession_number", "").replace("-", "")
    cik = event.get("cik", "")
    filed_at = event.get("filed_at", "")
    items = event.get("items", [])
    event_type = event.get("event_type") or classify_8k(items)

    now_iso = datetime.now(timezone.utc).isoformat()

    # Step 1: idempotency guard
    try:
        conn.execute(text(
            "INSERT OR IGNORE INTO sec_filing_processed(accession_number, symbol, processed_at) "
            "VALUES (:acc, :sym, :ts)"
        ), {"acc": accession_number, "sym": symbol, "ts": now_iso})
    except Exception:
        # PostgreSQL fallback
        try:
            conn.execute(text(
                "INSERT INTO sec_filing_processed(accession_number, symbol, processed_at) "
                "VALUES (:acc, :sym, :ts) ON CONFLICT DO NOTHING"
            ), {"acc": accession_number, "sym": symbol, "ts": now_iso})
        except Exception as e:
            log.warning("handle_new_filing: idempotency insert failed: %s", e)

    # Step 2: insert market_events row
    event_data_json = json.dumps({
        "accession_number": accession_number,
        "form_type": event.get("form_type", "8-K"),
        "items": items,
        "filing_date": filed_at,
    }, ensure_ascii=True)

    try:
        conn.execute(text(
            "INSERT INTO market_events"
            "(symbol, region, event_type, event_date, event_data, processing_status, created_at, updated_at) "
            "VALUES (:sym, :reg, :et, :ed, :edata, 'pending', :now, :now)"
        ), {
            "sym": symbol,
            "reg": "us",
            "et": event_type,
            "ed": filed_at or now_iso,
            "edata": event_data_json,
            "now": now_iso,
        })
    except Exception as e:
        log.warning("handle_new_filing: market_events insert failed: %s", e)
        return ""

    # Step 3: submit to durable queue (subject to S2 daily cap AND the
    # global REANALYSIS_MANUAL_GATE — the user's standing rule is that no
    # Opus/Sonnet LA run fires without explicit dashboard approval).
    run_id = ""
    try:
        # When the manual gate is on (default in prod), route Opus-bound
        # triggers to the reanalysis_queue (where the founder dashboard
        # surfaces them for approve/dismiss) instead of enqueueing the
        # durable Opus job directly. earnings_review_job is gate-free
        # because it doesn't invoke an LLM in v1.
        manual_gate_on = os.getenv("REANALYSIS_MANUAL_GATE", "1").lower() in (
            "1", "true", "yes"
        )
        if event_type != "8k_earnings" and manual_gate_on:
            try:
                from ..engines.reanalysis_queue import enqueue_candidates
                enqueue_candidates(
                    [symbol],
                    {f"event_monitor:{event_type}": [symbol]},
                    source="event_monitor",
                    region="us",
                )
                # Mark the market_events row for traceability.
                conn.execute(text(
                    "UPDATE market_events SET processing_status = 'pending_dashboard_approval', "
                    "updated_at = :now WHERE symbol = :sym AND event_type = :et "
                    "AND event_date = :ed"
                ), {"now": now_iso, "sym": symbol, "et": event_type, "ed": filed_at or now_iso})
                log.info(
                    "event_monitor: %s/%s routed to reanalysis_queue "
                    "(manual gate on)", symbol, event_type,
                )
            except Exception as e:
                log.warning("event_monitor: enqueue to reanalysis_queue failed: %s", e)
            return ""
        # S2 — check the daily cap BEFORE enqueueing a costly Opus run.
        # earnings_review is cheap (no LLM yet — line 1018 in durable_jobs)
        # so we only gate targeted_analyst_refresh.
        if event_type != "8k_earnings" and EVENT_MONITOR_MAX_DAILY_TRIGGERS > 0:
            day_start = datetime.now(timezone.utc).replace(
                hour=0, minute=0, second=0, microsecond=0
            ).isoformat()
            try:
                cnt_row = conn.execute(text(
                    "SELECT COUNT(*) FROM market_events "
                    "WHERE event_type NOT LIKE '8k_earnings%' "
                    "  AND processing_run_id IS NOT NULL "
                    "  AND created_at >= :day_start"
                ), {"day_start": day_start}).fetchone()
                count_today = int(cnt_row[0] or 0) if cnt_row else 0
            except Exception:
                count_today = 0
            if count_today >= EVENT_MONITOR_MAX_DAILY_TRIGGERS:
                log.warning(
                    "event_monitor: daily LA-trigger cap reached "
                    "(%d/%d); deferring %s/%s",
                    count_today, EVENT_MONITOR_MAX_DAILY_TRIGGERS,
                    symbol, event_type,
                )
                # Mark the market_events row as deferred so we can audit
                # later. The next day's cycle will NOT re-attempt — these
                # are designed to be one-shot triggers (the news/filing is
                # already captured in market_events for downstream review).
                try:
                    conn.execute(text(
                        "UPDATE market_events SET processing_status = 'deferred_daily_cap', "
                        "updated_at = :now WHERE symbol = :sym AND event_type = :et "
                        "AND event_date = :ed"
                    ), {"now": now_iso, "sym": symbol, "et": event_type, "ed": filed_at or now_iso})
                except Exception:
                    pass
                return ""
        from ..workers.durable_jobs import queue
        if event_type == "8k_earnings":
            state = queue.enqueue(
                job_name="earnings_review_job",
                payload={"symbol": symbol, "accession_number": accession_number, "report_date": filed_at},
                max_attempts=1,
            )
        else:
            state = queue.enqueue(
                job_name="targeted_analyst_refresh",
                payload={"symbol": symbol, "region": "us"},
                max_attempts=1,
            )
        run_id = state.run_id
    except Exception as e:
        log.warning("handle_new_filing: durable queue submit failed: %s", e)

    # Step 4: update processing_run_id and status
    if run_id:
        try:
            conn.execute(text(
                "UPDATE market_events SET processing_run_id = :rid, processing_status = 'processing', "
                "updated_at = :now "
                "WHERE symbol = :sym AND event_type = :et AND event_date = :ed"
            ), {"rid": run_id, "now": now_iso, "sym": symbol, "et": event_type, "ed": filed_at or now_iso})
        except Exception as e:
            log.warning("handle_new_filing: status update failed: %s", e)

    return run_id


def check_price_moves(
    covered_symbols: list[str],
    threshold_pct: float = PRICE_MOVE_THRESHOLD_PCT,
    conn=None,
) -> list[dict]:
    """Detect ≥ threshold_pct price moves by comparing the latest intraday
    quote against yesterday's EOD close.

    Sources:
      - Current price: most recent row in `market_price_intraday`
        (populated every 15 min by `job_intraday_price_poll` during
        US market hours).
      - Reference price: most recent row in `market_price_daily`
        (yesterday's close, populated by `job_price_history_refresh`
        at 22:00 UTC daily).

    Inserts a `market_events` row for each triggered symbol, with a
    dedup guard preventing duplicate events for the same symbol
    within the last 4 hours (a 10% drop still showing at 14:00
    shouldn't spam the queue with the same event at 14:15, 14:30, ...).

    Returns list of triggered symbol dicts.

    Pre-2026-04-17: compared two rows in market_price_daily (both EOD)
    which meant intraday moves weren't detected until ~9 hours after
    market open. Now: detected within ~15 min of a big move.
    """
    triggered: list[dict] = []
    if not covered_symbols or conn is None:
        return triggered

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    dedup_cutoff = (now - timedelta(hours=4)).isoformat()

    # S2 — daily cap. Pre-compute today's count of trigger-inducing
    # market_events so we stop inserting when we'd push past the cap.
    cap = EVENT_MONITOR_MAX_DAILY_TRIGGERS
    if cap > 0:
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        try:
            cnt_row = conn.execute(text(
                "SELECT COUNT(*) FROM market_events "
                "WHERE event_type NOT LIKE '8k_earnings%' "
                "  AND processing_run_id IS NOT NULL "
                "  AND created_at >= :day_start"
            ), {"day_start": day_start}).fetchone()
            count_today = int(cnt_row[0] or 0) if cnt_row else 0
        except Exception:
            count_today = 0
    else:
        count_today = 0

    for sym in covered_symbols:
        try:
            intraday_row = conn.execute(text(
                "SELECT price FROM market_price_intraday "
                "WHERE symbol = :s AND region = 'us' "
                "ORDER BY ts DESC LIMIT 1"
            ), {"s": sym}).fetchone()
            eod_row = conn.execute(text(
                "SELECT close FROM market_price_daily "
                "WHERE symbol = :s AND region = 'us' "
                "ORDER BY ts DESC LIMIT 1"
            ), {"s": sym}).fetchone()

            if not intraday_row or not eod_row:
                # Pre-market hours (no intraday poll yet today) or no
                # historical close — can't compute a move.
                continue

            current = float(intraday_row[0] or 0)
            reference = float(eod_row[0] or 0)
            if reference <= 0:
                continue
            pct_change = (current - reference) / reference
            if abs(pct_change) < threshold_pct:
                continue

            # Dedup: don't re-queue the same ongoing move every 15 min.
            recent = conn.execute(text(
                "SELECT 1 FROM market_events "
                "WHERE symbol = :s AND event_type LIKE 'price_move%' "
                "  AND event_date > :cutoff LIMIT 1"
            ), {"s": sym, "cutoff": dedup_cutoff}).fetchone()
            if recent:
                log.debug("check_price_moves(%s): dedup hit, skipping", sym)
                continue

            # S2 — daily-cap guard. Once we'd push past the cap with one
            # more enqueue, mark the event as deferred instead of pending
            # so the durable-jobs worker doesn't pick it up.
            status = "pending"
            if cap > 0 and count_today >= cap:
                status = "deferred_daily_cap"
                log.warning(
                    "event_monitor: daily LA-trigger cap reached "
                    "(%d/%d); price_move on %s persisted but not queued",
                    count_today, cap, sym,
                )
            else:
                count_today += 1
            # Manual-gate route: when REANALYSIS_MANUAL_GATE is on (default
            # in prod), route the trigger to the reanalysis_queue dashboard
            # instead of enqueueing the Opus job directly.
            _gate_on = os.getenv("REANALYSIS_MANUAL_GATE", "1").lower() in (
                "1", "true", "yes"
            )
            if status == "pending" and _gate_on:
                status = "pending_dashboard_approval"
                try:
                    from ..engines.reanalysis_queue import enqueue_candidates
                    enqueue_candidates(
                        [sym],
                        {"event_monitor:price_move_5pct": [sym]},
                        source="event_monitor",
                        region="us",
                    )
                    log.info(
                        "event_monitor: %s price_move routed to "
                        "reanalysis_queue (manual gate on)", sym,
                    )
                except Exception as e:
                    log.warning("event_monitor: queue enqueue failed for %s: %s", sym, e)
            event_data_json = json.dumps(
                {"price_change_pct": round(pct_change, 4),
                 "current": round(current, 4),
                 "reference_close": round(reference, 4)},
                ensure_ascii=True,
            )
            conn.execute(text(
                "INSERT INTO market_events"
                "(symbol, region, event_type, event_date, event_data, processing_status, created_at, updated_at) "
                "VALUES (:sym, 'us', 'price_move_5pct', :now, :edata, :status, :now, :now)"
            ), {"sym": sym, "now": now_iso, "edata": event_data_json, "status": status})
            triggered.append({"symbol": sym, "price_change_pct": pct_change, "status": status})
        except Exception as e:
            log.warning("check_price_moves(%s): %s", sym, e)

    return triggered


def run_event_monitor_cycle() -> dict:
    """
    Full event monitor cycle:
    1. Get covered CIKs
    2. Compute since_dt from last run (or 15-min window)
    3. Poll SEC EFTS for new 8-Ks
    4. Handle each new filing
    5. Check price moves (market hours only: 13:30-22:00 UTC)
    6. Return summary dict
    """
    global _LAST_RUN_TS

    if not EVENT_MONITOR_ENABLED:
        return {"ok": True, "skipped": True, "reason": "event_monitor_disabled"}

    now_utc = datetime.now(timezone.utc)
    since_dt = _LAST_RUN_TS or (now_utc - timedelta(minutes=EVENT_MONITOR_INTERVAL_MINUTES))

    try:
        covered_ciks = _get_covered_ciks(region="us")
        covered_symbols = list(covered_ciks.values())

        # Poll SEC EFTS
        new_filings = poll_sec_efts(since_dt=since_dt, covered_ciks=covered_ciks)

        # Enrich filings with item numbers and classify
        for filing in new_filings:
            try:
                items = _parse_8k_items(filing["accession_number"], filing["cik"])
                filing["items"] = items
                filing["event_type"] = classify_8k(items)
            except Exception as e:
                log.warning("_parse_8k_items failed for %s: %s", filing.get("accession_number"), e)
                filing["items"] = []
                filing["event_type"] = "8k_material"

        # Handle each filing
        eng = get_engine()
        with eng.connect() as conn:
            for filing in new_filings:
                try:
                    handle_new_filing(filing, conn)
                except Exception as e:
                    log.warning("handle_new_filing failed for %s: %s", filing.get("symbol"), e)

            # Price move check — only during US market hours (13:30-22:00 UTC)
            price_moves: list[dict] = []
            hour_utc = now_utc.hour + now_utc.minute / 60.0
            if 13.5 <= hour_utc <= 22.0:
                price_moves = check_price_moves(
                    covered_symbols=covered_symbols,
                    threshold_pct=PRICE_MOVE_THRESHOLD_PCT,
                    conn=conn,
                )

            conn.commit()

        _LAST_RUN_TS = now_utc
        return {
            "ok": True,
            "filings_found": len(new_filings),
            "price_moves": len(price_moves),
            "covered_symbols": len(covered_symbols),
        }

    except Exception as e:
        log.exception("run_event_monitor_cycle failed: %s", e)
        return {"ok": False, "error": str(e)}
