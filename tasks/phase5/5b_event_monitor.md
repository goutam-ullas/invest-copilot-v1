# Task 5B: Event Monitor Worker

## Objective
Poll SEC EDGAR EFTS every 15 minutes for new filings on covered stocks. Route earnings 8-Ks to
the earnings engine, other material 8-Ks to targeted analyst refresh. Also monitor for intraday
price moves >5% on covered stocks. Moves the system from daily batch to event-triggered for
covered stocks.

## Prerequisites
- Task 4A (earnings_engine) required — earnings 8-K events trigger `process_earnings_actuals()`
- Task 2A (coverage_universe) required — only monitors covered stocks

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/workers/durable_jobs.py` — job queue mechanics. Read fully.
   Understand how jobs are submitted, leased, and executed.
3. `services/api/app/workers/scheduler.py` — how to add a polling job
4. `services/api/app/integrations/sec_gov.py` — SEC session setup, User-Agent, rate limiting

## Migration

**File**: `services/api/app/migrations/versions/v20260228_0034_market_events.py`

```sql
market_events (
  id                 INTEGER PRIMARY KEY,
  symbol             TEXT NOT NULL,
  region             TEXT NOT NULL DEFAULT 'us',
  event_type         TEXT NOT NULL,
  -- event_type values: '8k_earnings', '8k_material', 'price_move_5pct',
  --   'earnings_review_triggered', 'analyst_refresh_triggered'
  event_date         [TIMESTAMPTZ/TEXT],
  event_data         [JSONB/TEXT],    -- {accession_number, form_type, items, filing_date} or {price_change_pct}
  processing_status  TEXT DEFAULT 'pending',  -- 'pending', 'processing', 'completed', 'failed'
  processing_run_id  TEXT,           -- durable_jobs run_id if submitted
  error_text         TEXT,
  created_at         [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP],
  updated_at         [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP]
)
-- Index: (symbol, event_date DESC)
-- Index: (processing_status, created_at)

-- Track which SEC accession numbers have already been processed (idempotency)
sec_filing_processed (
  accession_number TEXT PRIMARY KEY,
  symbol           TEXT,
  processed_at     [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP]
)
```

**Register**: Append `("v20260228_0034", v0034)` to MIGRATIONS in `runner.py`.

## Worker

**File**: `services/api/app/workers/event_monitor.py`

### SEC EDGAR EFTS API
Full-text search endpoint (free, no key required):
`https://efts.sec.gov/LATEST/search-index?q=&forms=8-K&dateRange=custom&startdt={ISO_datetime}`
Returns JSON with `hits.hits[]` each containing `_source.period_of_report`, `_source.entity_name`,
`_source.file_date`, `_source.period_of_report`, `_source.accession_no`, `_source.form_type`,
`_source.biz_location.stateOrCountry`

Alternative: Use `https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&dateb=&owner=include&count=40&output=atom`
to get a feed of recent 8-K filings.

### Functions to implement:

**`_get_covered_ciks(region: str = "us") -> dict[str, str]`**
Query `coverage_universe` JOIN with CIK lookup.
Return dict: `{cik: symbol}` for all active_coverage symbols.
Use `integrations.sec_gov.get_cik(symbol)` for CIK lookup (cache results in memory for session).

**`poll_sec_efts(since_dt: datetime, covered_ciks: dict) -> list[dict]`**
Call SEC EDGAR EFTS search for 8-K filings since `since_dt`.
Filter: only filings where the CIK is in `covered_ciks`.
Check `sec_filing_processed` table — skip accession numbers already seen.
Return list of new filing events: `{symbol, cik, accession_number, form_type, items, filed_at}`.
Rate limit: respect SEC request pacing (0.25s min between requests).

**`_parse_8k_items(filing_url: str) -> list[str]`**
Fetch the 8-K filing index from SEC EDGAR, parse the item numbers from the filing.
Items are in the form "Item 1.01", "Item 2.02", etc.
Return list of item strings.

**`classify_8k(items: list[str]) -> str`**
```python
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
```

**`handle_new_filing(event: dict, conn) -> str`**
`event` has symbol, accession_number, form_type, event_type, filed_at.
1. Mark as processed in `sec_filing_processed`
2. Insert into `market_events`
3. Submit job to durable queue based on event_type:
   - '8k_earnings' → submit `earnings_review_job` with symbol + accession_number
   - others → submit `targeted_analyst_refresh` with symbol
4. Update `market_events.processing_run_id` and `processing_status='processing'`
Return run_id.

**`check_price_moves(covered_symbols: list[str], threshold_pct: float = 0.05, conn) -> list[dict]`**
Query `market_price_daily` for covered symbols — find any symbol where today's close vs
yesterday's close changes by > threshold_pct.
For each: insert into `market_events` with event_type='price_move_5pct'.
Return list of triggered symbols.

**`run_event_monitor_cycle() -> dict`**
Full cycle:
1. Get covered CIKs
2. Compute `since_dt` = last run time (store in a simple state key in ops_control or env)
3. Poll SEC EFTS for new 8-Ks
4. Handle each new filing
5. Check price moves (run during market hours only: 13:30-22:00 UTC)
6. Return `{"ok": True, "filings_found": N, "price_moves": M}`

### Durable Job Types to Add in durable_jobs.py
Search for where existing job types are defined/routed. Add:

```python
# In the job execution routing (where job_name is matched to function):
"targeted_analyst_refresh": lambda payload: _run_targeted_analyst(payload),
"earnings_review_job": lambda payload: _run_earnings_review(payload),

def _run_targeted_analyst(payload: dict) -> dict:
    """Run analyst on a single symbol, triggered by an event."""
    symbol = payload.get("symbol")
    region = payload.get("region", "us")
    if not symbol:
        return {"ok": False, "error": "symbol required"}
    from app.engines.analyst import run_analyst_latest
    # Run analyst with symbol_filter override if supported
    # If analyst doesn't support single-symbol override, run full batch
    # TODO: add symbol_filter param to run_analyst_latest in future
    return {"ok": True, "symbol": symbol, "note": "full_batch_run"}

def _run_earnings_review(payload: dict) -> dict:
    """Triggered when an earnings 8-K is detected."""
    symbol = payload.get("symbol")
    report_date = payload.get("report_date")
    if not symbol:
        return {"ok": False, "error": "symbol required"}
    # actual_json must be extracted from the filing
    # For now, log the trigger and mark for manual review
    log.info("earnings_review triggered for %s on %s", symbol, report_date)
    # TODO: auto-parse actual EPS/revenue from earnings press release
    return {"ok": True, "symbol": symbol, "status": "review_queued"}
```

### Env vars:
```python
EVENT_MONITOR_ENABLED: bool = False   # disabled by default; enable explicitly
EVENT_MONITOR_INTERVAL_MINUTES: int = 15
PRICE_MOVE_THRESHOLD_PCT: float = 0.05
```

## Integration

### workers/scheduler.py
```python
def job_event_monitor():
    if not os.getenv("EVENT_MONITOR_ENABLED", "0").lower() in ("1", "true", "yes"):
        return
    log.info("scheduler: starting event_monitor")
    try:
        from app.workers.event_monitor import run_event_monitor_cycle
        result = run_event_monitor_cycle()
        log.info("scheduler: event_monitor done: %s", result)
    except Exception as e:
        log.exception("scheduler: event_monitor failed: %s", e)

# Every 15 minutes
scheduler.add_job(job_event_monitor, "interval", minutes=15,
                  id="event_monitor", replace_existing=True)
```

### routes/engines.py
```python
@router.get("/engines/events/recent")
async def get_recent_events(
    limit: int = 20,
    region: str = "us",
    user=Depends(get_current_user_optional),
):
    from sqlalchemy import text
    from app.db import get_engine
    eng = get_engine()
    with eng.connect() as conn:
        rows = conn.execute(text(
            "SELECT * FROM market_events ORDER BY created_at DESC LIMIT :n"
        ), {"n": limit}).fetchall()
    return [dict(r._mapping) for r in rows]
```

## Tests

**File**: `services/api/tests/test_event_monitor.py`

Tests to write:
1. `test_classify_8k_earnings` — items containing "2.02" → '8k_earnings'
2. `test_classify_8k_other` — items "1.01" → '8k_material_agreement'
3. `test_handle_new_filing_inserts_event` — filing event → market_events row created
4. `test_handle_new_filing_idempotent` — same accession_number twice → only one row in sec_filing_processed
5. `test_check_price_moves_no_data` — no market_price_daily rows → empty list
6. `test_run_cycle_disabled` — EVENT_MONITOR_ENABLED=False → returns early
7. `test_poll_sec_efts_filtered` — mock HTTP response → only returns filings for covered CIKs

Mock all HTTP calls. Do not make real SEC EDGAR requests in tests.

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_event_monitor.py -v

# Test one cycle manually (enable monitoring first)
EVENT_MONITOR_ENABLED=1 PYTHONPATH=. python -c "
from app.workers.event_monitor import run_event_monitor_cycle
result = run_event_monitor_cycle()
print('cycle result:', result)
"
```
Expected: `filings_found` >= 0, no exceptions.
