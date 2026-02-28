# Task 4A: Earnings Engine

## Objective
Structured pre-earnings preview and post-earnings review for every active_coverage stock.
Before each earnings: what does consensus expect, what does our model expect, what are the
key metrics to watch. After each earnings 8-K: beat/miss vs consensus, guidance delta, thesis
impact assessment, and action recommendation.

## Prerequisites
- Task 1A (consensus_engine) required — preview uses consensus estimates.
- Task 3B (thesis_manager) required — review updates thesis with earnings trigger_event.

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/engines/consensus_engine.py` (Task 1A) — `fetch_consensus_signals()`
3. `services/api/app/engines/thesis_manager.py` (Task 3B) — `update_thesis()` called on review
4. `services/api/app/integrations/finnhub.py` — `finnhub_earnings_surprises()`, look for any
   earnings calendar endpoint
5. `services/api/app/integrations/openai_llm.py` — LLM call pattern for guidance classification

## Migration

**File**: `services/api/app/migrations/versions/v20260228_0032_earnings_engine.py`

```sql
-- Upcoming and past earnings dates for covered symbols
earnings_calendar (
  id            INTEGER PRIMARY KEY,
  symbol        TEXT NOT NULL,
  region        TEXT NOT NULL DEFAULT 'us',
  report_date   TEXT NOT NULL,   -- 'YYYY-MM-DD'
  period_type   TEXT,            -- 'Q1', 'Q2', 'Q3', 'Q4', 'FY'
  period_end    TEXT,            -- quarter/year end date
  is_confirmed  [BOOL/INTEGER] DEFAULT 0,
  source        TEXT DEFAULT 'finnhub',
  updated_at    [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP],
  UNIQUE(symbol, report_date)
)

-- Pre-earnings previews and post-earnings reviews
earnings_events (
  id                   INTEGER PRIMARY KEY,
  symbol               TEXT NOT NULL,
  user_id              TEXT,
  report_date          TEXT NOT NULL,
  period_end           TEXT,
  -- Pre-earnings preview (populated before earnings)
  preview_json         [JSONB/TEXT],
  preview_generated_at [TIMESTAMPTZ/TEXT],
  -- Post-earnings review (populated after 8-K filing)
  actual_json          [JSONB/TEXT],   -- actual EPS, revenue, guidance
  review_json          [JSONB/TEXT],   -- beat/miss analysis, thesis impact
  thesis_impact        TEXT,  -- 'strongly_confirms', 'confirms', 'neutral', 'challenges', 'thesis_broken'
  action_recommendation TEXT, -- 'maintain', 'add', 'trim', 'exit'
  review_generated_at  [TIMESTAMPTZ/TEXT],
  created_at           [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP],
  UNIQUE(symbol, report_date)
)
-- Index: (symbol, report_date DESC)
```

Preview JSON schema:
```json
{
  "consensus_eps": 2.35,
  "consensus_revenue": 124500000000,
  "num_analysts": 28,
  "our_model_eps": 2.41,
  "our_model_revenue": 125200000000,
  "model_vs_consensus": {"eps": "above", "eps_delta_pct": 0.026, "revenue": "above"},
  "beat_streak": 6,
  "beat_rate_8q": 0.875,
  "key_metrics_to_watch": ["iPhone revenue", "Services margin", "Greater China revenue"],
  "monitoring_signals_at_risk": ["Services revenue growth >15%"],
  "price_return_5d_into_earnings": -0.012,
  "price_return_20d_into_earnings": 0.034,
  "options_implied_move": null
}
```

Review JSON schema:
```json
{
  "actual_eps": 2.40,
  "actual_revenue": 125100000000,
  "eps_beat_miss": "beat",
  "eps_surprise_pct": 2.1,
  "revenue_beat_miss": "beat",
  "revenue_surprise_pct": 0.48,
  "guidance_delta": "raised",
  "guidance_details": "FY26 revenue guidance raised to $395-405B vs prior $380-390B",
  "thesis_impact_reasoning": "Revenue beat + guidance raise confirms base case assumption",
  "confirmed_signals": ["Services revenue growth >15%"],
  "challenged_signals": [],
  "breakers_triggered": []
}
```

**Register**: Append `("v20260228_0032", v0032)` to MIGRATIONS in `runner.py`.

## Engine

**File**: `services/api/app/engines/earnings_engine.py`

### Functions to implement:

**`refresh_earnings_calendar(symbols: list[str], region: str = "us") -> dict`**
For each symbol, call Finnhub earnings calendar endpoint.
Check if `finnhub_earnings_calendar(symbol)` exists in `integrations/finnhub.py`.
If it doesn't exist, add a simple wrapper:
```python
# In integrations/finnhub.py (add this function)
def finnhub_earnings_calendar(symbol: str) -> list[dict]:
    url = f"{FINNHUB_BASE}/calendar/earnings?symbol={symbol}"
    # Returns list of {date, epsEstimate, revenueEstimate, quarter}
```
Upsert results to `earnings_calendar`. Return `{"ok": True, "count": N}`.

**`get_upcoming_for_coverage(user_id: str, region: str = "us", days: int = 14) -> list[dict]`**
Query `earnings_calendar` JOIN `coverage_universe` WHERE report_date between today and today+days
AND tier in ('watching', 'active_coverage') AND user_id matches.
Return list of `{symbol, report_date, period_type, is_confirmed}`.

**`generate_preview(symbol: str, user_id: str, report_date: str, conn) -> dict`**
Called 1-3 days before earnings for active_coverage symbols.
Build preview dict:
1. Get consensus from `consensus_estimates` (nearest period to report_date)
2. Get forward model base case from `forward_models` (our model expectation)
3. Get beat_streak from `earnings_actuals` via `consensus_engine.compute_beat_streak()`
4. Get thesis monitoring_signals from `thesis_manager.fetch_thesis()`
5. Get 5-day and 20-day price return leading into report_date from `market_price_daily`
6. Upsert to `earnings_events` (preview_json only, review_json null)
Return preview dict.

**`process_earnings_actuals(symbol: str, user_id: str, report_date: str, actual_json: dict, conn) -> dict`**
Called after earnings 8-K detected (by event_monitor in Phase 5B, or manually triggered).
`actual_json` contains: `{actual_eps, actual_revenue, guidance_text, segment_data (optional)}`

Steps:
1. Get preview from `earnings_events` (need consensus figures for beat/miss)
2. Compute beat/miss: (actual - consensus) / |consensus|
3. Classify guidance: LLM mini-call to classify guidance_text as 'raised'/'maintained'/'lowered'/'withdrawn'
4. Get current thesis from `thesis_manager.fetch_thesis()`
5. Check each monitoring_signal + thesis_breaker against actuals (deterministic where possible, LLM otherwise)
6. Determine thesis_impact (most severe signal wins: thesis_broken > challenges > neutral > confirms > strongly_confirms)
7. Determine action_recommendation based on thesis_impact + beat/miss:
   - thesis_broken + miss → 'exit'
   - thesis_broken + beat → 'trim'
   - challenges + miss → 'trim'
   - confirms + beat → 'add'
   - otherwise → 'maintain'
8. Call `thesis_manager.update_thesis()` with trigger_event='earnings_release'
9. Upsert review_json to `earnings_events`
Return review dict.

**`fetch_latest_earnings_event(symbol: str) -> dict | None`**
Return most recent `earnings_events` row for symbol. Return None if missing.

### Env vars:
```python
EARNINGS_ENGINE_ENABLED: bool = True
EARNINGS_PREVIEW_DAYS_AHEAD: int = 3   # generate preview N days before report
```

## Integration

### workers/scheduler.py — Two New Jobs
```python
def job_earnings_calendar_refresh():
    log.info("scheduler: starting earnings_calendar_refresh")
    try:
        from app.engines.earnings_engine import refresh_earnings_calendar
        from app.engines.coverage_manager import get_all_active_coverage_symbols
        symbols = get_all_active_coverage_symbols(region="us")
        result = refresh_earnings_calendar(symbols=symbols, region="us")
        log.info("scheduler: earnings_calendar done: %s", result)
    except Exception as e:
        log.exception("scheduler: earnings_calendar failed: %s", e)

def job_earnings_preview_generation():
    log.info("scheduler: starting earnings_preview")
    try:
        from datetime import date, timedelta
        from app.engines.earnings_engine import generate_preview, get_upcoming_for_coverage
        from app.db import get_engine
        # Generate previews for all covered symbols reporting in next 3 days
        # Cross all users: use a system user_id for shared previews
        eng = get_engine()
        with eng.connect() as conn:
            upcoming = get_upcoming_for_coverage(
                user_id="__system__", region="us",
                days=int(os.getenv("EARNINGS_PREVIEW_DAYS_AHEAD", "3"))
            )
            for item in upcoming:
                generate_preview(item["symbol"], "__system__",
                                 item["report_date"], conn)
            conn.commit()
        log.info("scheduler: earnings_preview done: %d previews", len(upcoming))
    except Exception as e:
        log.exception("scheduler: earnings_preview failed: %s", e)

# Daily 07:00 UTC
scheduler.add_job(job_earnings_calendar_refresh, "cron", hour=7, minute=0,
                  id="earnings_calendar_refresh", replace_existing=True)
# Daily 08:00 UTC
scheduler.add_job(job_earnings_preview_generation, "cron", hour=8, minute=0,
                  id="earnings_preview_generation", replace_existing=True)
```

### routes/engines.py
```python
@router.get("/engines/earnings/calendar")
async def get_earnings_calendar(
    days: int = 14,
    region: str = "us",
    user=Depends(get_current_user),
):
    from app.engines.earnings_engine import get_upcoming_for_coverage
    return get_upcoming_for_coverage(user["sub"], region=region, days=days)

@router.get("/engines/earnings/{symbol}/preview")
async def get_earnings_preview(symbol: str, user=Depends(get_current_user_optional)):
    from app.engines.earnings_engine import fetch_latest_earnings_event
    event = fetch_latest_earnings_event(symbol.upper())
    if event is None or event.get("preview_json") is None:
        raise HTTPException(404, detail=f"No earnings preview for {symbol}")
    return event

@router.get("/engines/earnings/{symbol}/history")
async def get_earnings_history(symbol: str, user=Depends(get_current_user_optional)):
    from sqlalchemy import text
    from app.db import get_engine
    eng = get_engine()
    with eng.connect() as conn:
        rows = conn.execute(text(
            "SELECT * FROM earnings_events WHERE symbol=:s ORDER BY report_date DESC LIMIT 20"
        ), {"s": symbol.upper()}).fetchall()
    return [dict(r._mapping) for r in rows]
```

## Tests

**File**: `services/api/tests/test_earnings_engine.py`

Tests to write:
1. `test_refresh_earnings_calendar_mock` — mock Finnhub call → calendar rows upserted
2. `test_get_upcoming_for_coverage_empty` — no covered symbols → empty list
3. `test_generate_preview_basic` — seed consensus + coverage → preview dict generated
4. `test_generate_preview_no_consensus` — no consensus data → preview still generates, consensus fields None
5. `test_process_earnings_beat` — actual_eps > consensus_eps → eps_beat_miss='beat', action='maintain' or 'add'
6. `test_process_earnings_miss_challenges` — miss + challenged signal → action='trim'
7. `test_fetch_latest_earnings_event_missing` — no data → None
8. `test_guidance_classification_raised` — mock LLM → 'raised' classification

Mock LLM and Finnhub calls in all tests.

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_earnings_engine.py -v

# Calendar check
PYTHONPATH=. python -c "
from app.engines.earnings_engine import refresh_earnings_calendar, get_upcoming_for_coverage
refresh_earnings_calendar(['AAPL', 'MSFT', 'GOOGL'])
print(get_upcoming_for_coverage('test_user', days=90))
"
```
Expected: upcoming list shows report_date and period_type for well-known stocks.
