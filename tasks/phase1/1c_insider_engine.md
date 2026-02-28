# Task 1C: Insider Engine

## Objective
Fetch SEC Form 4 insider transactions and 13F institutional ownership filings from SEC EDGAR.
Compute net insider buy/sell signal and smart money entry/exit signals. Feed into analyst pipeline.

## Prerequisites
None. SEC EDGAR is free and `integrations/sec_gov.py` is already wired.

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/integrations/sec_gov.py` — full file. Understand the session setup,
   User-Agent headers, CIK lookup, and rate limiting pattern.
3. `services/api/app/engines/docloader.py` — specifically the SEC rate limiting / sleep pattern
   (search for `SEC_SLEEP_SECONDS` or `time.sleep`). Follow the same pacing approach.
4. `services/api/app/migrations/versions/v20260227_0024_watchlist_items.py` — migration format.
5. `services/api/tests/test_phase1_sources.py` — test pattern for external data tests.

## Migration

**File**: `services/api/app/migrations/versions/v20260228_0027_insider_engine.py`

```sql
-- SEC Form 4 insider transactions
insider_transactions (
  id               INTEGER PRIMARY KEY,
  symbol           TEXT NOT NULL,
  cik              TEXT,            -- company CIK
  filer_name       TEXT,
  filer_role       TEXT,            -- 'officer', 'director', '10pct_owner'
  transaction_date TEXT,
  transaction_type TEXT,            -- 'P' (purchase), 'S' (sale), 'A' (award), 'D' (disposition)
  shares           REAL,
  price_per_share  REAL,
  value_usd        REAL,            -- shares * price_per_share
  form_type        TEXT DEFAULT '4',
  filed_at         TEXT,
  accession_number TEXT,
  UNIQUE(symbol, accession_number, filer_name, transaction_date)
)

-- Quarterly 13F institutional ownership
institutional_ownership (
  id               INTEGER PRIMARY KEY,
  symbol           TEXT NOT NULL,
  period_date      TEXT NOT NULL,   -- e.g. '2025-12-31'
  institution_name TEXT,
  institution_cik  TEXT,
  shares           REAL,
  pct_outstanding  REAL,
  change_shares    REAL,            -- shares this period - shares last period
  change_pct       REAL,
  filing_date      TEXT,
  UNIQUE(symbol, period_date, institution_cik)
)

-- Aggregated insider signals (computed from above)
insider_signals (
  id                  INTEGER PRIMARY KEY,
  symbol              TEXT NOT NULL,
  region              TEXT NOT NULL DEFAULT 'us',
  run_ts              [TIMESTAMPTZ/TEXT],
  net_buy_90d_usd     REAL,     -- net value (buys - sells) past 90 days
  net_buy_180d_usd    REAL,
  exec_buy_count      INTEGER,  -- executive purchases past 90 days
  exec_sell_count     INTEGER,  -- executive sales past 90 days
  director_buy_count  INTEGER,
  major_holder_entry  [BOOL/INTEGER] DEFAULT 0,  -- new >5% holder appeared
  major_holder_exit   [BOOL/INTEGER] DEFAULT 0,  -- >5% holder exited
  signals_json        [JSONB/TEXT],
  UNIQUE(symbol, run_ts)
)
```

**Register**: Append `("v20260228_0027", v0027)` to MIGRATIONS in `runner.py`.

## Engine

**File**: `services/api/app/engines/insider_engine.py`

### SEC API Details
- SEC EDGAR submissions API: `https://data.sec.gov/submissions/CIK{cik_padded}.json`
  (CIK must be zero-padded to 10 digits)
- Returns JSON with `filings.recent` → arrays of `form`, `filingDate`, `accessionNumber`
- Filter for `form == "4"` → get accession numbers for Form 4 filings
- Form 4 XML: `https://www.sec.gov/Archives/edgar/data/{cik}/{accession_nodash}/{primary_doc}`
  or use `https://data.sec.gov/submissions/CIK{cik_padded}.json` filings index
- Respect SEC rate limiting: 0.25s minimum between requests (see docloader.py)
- Required User-Agent header: use existing pattern from `sec_gov.py`

### Functions to implement:

**`_get_cik(symbol: str) -> str | None`**
Call existing `get_cik(symbol)` from `integrations.sec_gov`. Return None if not found.

**`fetch_form4_filings(symbol: str, cik: str, lookback_days: int = 180) -> list[dict]`**
1. GET `https://data.sec.gov/submissions/CIK{cik_padded}.json`
2. Extract `filings.recent` arrays (form, filingDate, accessionNumber)
3. Filter: form == "4" AND filingDate >= (today - lookback_days)
4. For each accession: fetch the Form 4 XML and parse:
   - `issuerName`, `reportingOwnerName`, `reportingOwnerRelationship` (officer/director/10pct)
   - `nonDerivativeTransaction`: transactionDate, transactionShares, transactionPricePerShare,
     transactionAcquiredDisposedCode (A or D)
5. Return list of transaction dicts matching `insider_transactions` schema
6. Pace requests: sleep 0.25s between each SEC call

**`_parse_form4_xml(xml_content: str) -> list[dict]`**
Pure function. Parse Form 4 XML:
- Use Python's `xml.etree.ElementTree` (stdlib, no new deps)
- Extract all `nonDerivativeTransaction` elements
- Return list of transaction dicts

**`fetch_13f_holders(symbol: str, cik: str) -> list[dict]`**
SEC EDGAR does not have a direct "who holds this stock" API. Use a practical approach:
- Query `https://efts.sec.gov/LATEST/search-index?q={symbol}&forms=13F-HR&dateRange=custom&startdt={90d_ago}`
- Parse results to find 13F filers mentioning the symbol
- This is approximate; implement best-effort and note limitation in docstring
- Return list of `{institution_name, institution_cik, shares, period_date}` dicts
- If this approach yields no results, return [] (not an error — 13F is supplementary)

**`compute_insider_signal(symbol: str, conn) -> dict`**
Aggregate from `insider_transactions` table:
```python
{
  "net_buy_90d_usd": sum(value_usd where transaction_type='P') - sum(value_usd where type='S') [90d],
  "net_buy_180d_usd": same for 180d,
  "exec_buy_count": count(where filer_role='officer' AND type='P') [90d],
  "exec_sell_count": count(where filer_role='officer' AND type='S') [90d],
  "director_buy_count": count(where filer_role='director' AND type='P') [90d],
  "major_holder_entry": False,  # set True only if 13F shows new >5% holder
  "major_holder_exit": False,
}
```

**`run_insider_refresh(symbols: list[str], region: str = "us") -> dict`**
For each symbol:
1. Look up CIK
2. Fetch Form 4 filings → upsert to `insider_transactions`
3. Compute signals → upsert to `insider_signals`
Return `{"ok": True, "count": N, "errors": M}`

**`fetch_insider_signals(symbol: str) -> dict | None`**
Return latest `insider_signals` row for symbol. Return None if missing.

### Env vars:
```python
INSIDER_ENGINE_ENABLED: bool = True
INSIDER_LOOKBACK_DAYS: int = 180
```

## Integration

### engines/analyst.py — Evidence Assembly
```python
from .insider_engine import fetch_insider_signals

ANALYST_INSIDER_ENABLED = os.getenv("ANALYST_INSIDER_ENABLED", "1").lower() in ("1","true","yes")

# In evidence assembly:
if ANALYST_INSIDER_ENABLED:
    try:
        insider = fetch_insider_signals(symbol)
        if insider:
            signals_merged["insider_net_buy_90d"] = insider.get("net_buy_90d_usd")
            signals_merged["exec_buy_count"] = insider.get("exec_buy_count")
            extra_context["insider"] = insider
            if (insider.get("exec_buy_count") or 0) >= 2:
                extra_context.setdefault("positive_signals", []).append(
                    f"Executive insider buying: {insider['exec_buy_count']} purchases in 90 days"
                )
            if (insider.get("exec_sell_count") or 0) >= 3:
                extra_context.setdefault("risk_flags", []).append(
                    f"Executive insider selling: {insider['exec_sell_count']} sales in 90 days"
                )
    except Exception as e:
        log.warning("insider fetch failed for %s: %s", symbol, e)
```

### workers/scheduler.py
```python
def job_insider_refresh():
    log.info("scheduler: starting insider_refresh")
    try:
        from app.engines.insider_engine import run_insider_refresh
        # Use top 100 from screener (coverage_manager not yet available in Phase 1)
        from sqlalchemy import text
        from app.db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT DISTINCT symbol FROM screen_results ORDER BY rank LIMIT 100"
            )).fetchall()
        symbols = [r[0] for r in rows]
        result = run_insider_refresh(symbols=symbols, region="us")
        log.info("scheduler: insider_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: insider_refresh failed: %s", e)

# Weekly Sunday 01:00 UTC
scheduler.add_job(job_insider_refresh, "cron", day_of_week="sun", hour=1,
                  id="insider_refresh", replace_existing=True)
```

### routes/engines.py
```python
@router.get("/engines/insider/{symbol}")
async def get_insider(symbol: str, user=Depends(get_current_user_optional)):
    from app.engines.insider_engine import fetch_insider_signals
    result = fetch_insider_signals(symbol.upper())
    if result is None:
        raise HTTPException(404, detail=f"No insider data for {symbol}")
    return result
```

## Tests

**File**: `services/api/tests/test_insider_engine.py`

Tests to write (mock SEC HTTP calls with monkeypatch):
1. `test_parse_form4_xml_basic` — parse a sample Form 4 XML string → correct transaction dict
2. `test_compute_insider_signal_net_buy` — seed insider_transactions with buys > sells → positive net_buy_90d_usd
3. `test_compute_insider_signal_exec_sell` — exec sells → exec_sell_count > 0
4. `test_fetch_insider_signals_missing` — no data → None
5. `test_run_insider_refresh_no_cik` — symbol with no CIK → graceful skip, no crash
6. `test_insider_disabled_skips` — INSIDER_ENGINE_ENABLED=False → skipped=True

For tests 1-4: do NOT make real SEC calls. Mock `_fetch_submission_json` and `_fetch_form4_xml`.

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_insider_engine.py -v

# Live smoke test (makes real SEC calls, slow)
PYTHONPATH=. python -c "
from app.engines.insider_engine import run_insider_refresh, fetch_insider_signals
# Use one well-known symbol
result = run_insider_refresh(['AAPL'], region='us')
print('refresh:', result)
print('signals:', fetch_insider_signals('AAPL'))
"
```
Expected: `exec_buy_count` or `exec_sell_count` > 0 for major companies with recent activity.
