# Task 5A: Catalyst Engine

## Objective
Extract upcoming company-specific events from SEC filing text (10-K MD&A, risk factors) and
build a unified catalyst calendar per covered stock. Assign thesis relevance to each catalyst
so users know which upcoming events most directly affect their investment thesis.

## Prerequisites
- Task 3B (thesis_manager) required — thesis_relevance assessed against thesis monitoring_signals.
- Task 2A (coverage_universe) required — only runs for active_coverage symbols.

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/engines/analyst_modules/evidence.py` — how company_docs are fetched and
   chunked for LLM consumption. Reuse this pattern (don't re-fetch from SEC).
3. `services/api/app/engines/thesis_manager.py` (Task 3B) — `fetch_thesis()` for relevance check
4. `services/api/app/integrations/openai_llm.py` — LLM structured extraction pattern

## Migration

**File**: `services/api/app/migrations/versions/v20260228_0033_catalyst_engine.py`

```sql
catalyst_calendar (
  id               INTEGER PRIMARY KEY,
  symbol           TEXT NOT NULL,
  user_id          TEXT,
  region           TEXT NOT NULL DEFAULT 'us',
  event_type       TEXT NOT NULL,
  -- event_type values: 'product_launch', 'regulatory_decision', 'contract_renewal',
  --   'capacity_addition', 'management_transition', 'capital_raise',
  --   'strategic_review', 'litigation_resolution', 'earnings', 'analyst_day'
  expected_date    TEXT,          -- 'YYYY-MM-DD' if known, 'YYYY-Q2' if approximate
  date_confidence  TEXT DEFAULT 'estimated',  -- 'confirmed', 'estimated', 'tentative'
  description      TEXT NOT NULL,
  thesis_relevance TEXT DEFAULT 'medium',  -- 'high', 'medium', 'low', 'unrelated'
  relevance_reason TEXT,                   -- why it is/isn't relevant to thesis
  source           TEXT DEFAULT 'filing_extraction',
  status           TEXT DEFAULT 'upcoming',  -- 'upcoming', 'triggered', 'passed', 'cancelled'
  outcome          TEXT,
  created_at       [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP],
  updated_at       [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP]
)
-- Index: (symbol, user_id, status, expected_date)
```

**Register**: Append `("v20260228_0033", v0033)` to MIGRATIONS in `runner.py`.

## Engine

**File**: `services/api/app/engines/catalyst_engine.py`

### LLM Prompt for Catalyst Extraction
System: "You are an equity research analyst. Extract upcoming company-specific events from
the provided filing text. Focus on events with specific dates or timeframes that could
materially affect the company's financial results or stock price."

User: Filing excerpts from MD&A and Risk Factors sections (up to 15,000 chars).

Required JSON output:
```json
[
  {
    "event_type": "product_launch",
    "expected_date": "2026-Q3",
    "date_confidence": "estimated",
    "description": "Launch of next-generation iPhone with AI features",
    "thesis_relevance": "high"
  }
]
```

### Functions to implement:

**`_fetch_filing_excerpts(symbol: str, conn, max_chars: int = 15000) -> str`**
Query `company_docs` for the most recent 10-K or 10-Q for symbol.
Extract the MD&A and Risk Factors sections (search for these section headers in content).
Truncate to max_chars. Return combined text string.
If no filing found, return empty string.

**`extract_catalysts_from_filing(symbol: str, filing_text: str) -> list[dict]`**
LLM call with structured prompt above.
Parse JSON response → list of catalyst dicts.
Validate each dict has event_type, description.
Default date_confidence to 'estimated' if missing.
Return empty list on LLM failure (graceful).

**`assess_thesis_relevance(catalyst_desc: str, thesis_json: dict | None) -> tuple[str, str]`**
If no thesis: return ('medium', 'no_thesis_available').
Check if catalyst description overlaps with thesis monitoring_signals (string similarity).
If high overlap: ('high', 'directly relates to monitoring signal: X').
If mentions product/segment in thesis: ('medium', 'affects key business segment').
Otherwise: ('low', 'no direct thesis connection identified').
Use simple keyword matching first; only use LLM mini-call if ambiguous.
Return (thesis_relevance, relevance_reason).

**`run_catalyst_extraction(symbols: list[str], user_id: str | None = None, region: str = "us") -> dict`**
For each symbol in symbols:
1. Fetch filing excerpts from `company_docs`
2. Extract catalysts via LLM
3. For each catalyst: assess thesis relevance
4. Upsert to `catalyst_calendar` (mark old upcoming events as 'passed' if expected_date < today)
Return `{"ok": True, "count": N, "catalysts_extracted": M}`.

**`get_upcoming_catalysts(symbol: str | None = None, user_id: str | None = None,
                          days: int = 90, region: str = "us") -> list[dict]`**
Query `catalyst_calendar` WHERE status='upcoming' AND expected_date <= today+days.
Filter by symbol if provided. Filter by user_id if provided.
Order by: thesis_relevance DESC (high first), then expected_date ASC.
Return list of catalyst dicts.

**`mark_catalyst_outcome(catalyst_id: int, outcome_text: str, conn) -> dict`**
Update: status='triggered', outcome=outcome_text, updated_at=now().
Return `{"ok": True}`.

### Env vars:
```python
CATALYST_ENGINE_ENABLED: bool = True
CATALYST_EXTRACTION_MAX_CHARS: int = 15000
```

## Integration

### engines/analyst.py — Catalyst Extraction for Active Coverage
After evidence assembly (filing text already loaded), trigger catalyst extraction.
Pass the already-loaded filing text to avoid re-fetching:

```python
from .catalyst_engine import extract_catalysts_from_filing, assess_thesis_relevance, run_catalyst_extraction

ANALYST_CATALYST_ENABLED = os.getenv("ANALYST_CATALYST_ENABLED", "1").lower() in ("1","true","yes")

# After evidence assembly, for active_coverage symbols:
if ANALYST_CATALYST_ENABLED and context.get("coverage_tier") == "active_coverage":
    try:
        filing_text = extra_context.get("filing_text_excerpt", "")
        if filing_text:
            catalysts = extract_catalysts_from_filing(symbol, filing_text)
            if catalysts:
                # Persist to catalyst_calendar
                run_catalyst_extraction([symbol], user_id=user_id, region=region)
                extra_context["catalysts"] = catalysts[:5]  # top 5 for LLM context
    except Exception as e:
        log.warning("catalyst extraction failed for %s: %s", symbol, e)
```

Note: `run_catalyst_extraction` will re-fetch from company_docs (small overhead, acceptable for
batch jobs). For inline analyst runs, pass filing_text directly to `extract_catalysts_from_filing`.

### workers/scheduler.py
```python
def job_catalyst_extraction():
    log.info("scheduler: starting catalyst_extraction")
    try:
        from app.engines.catalyst_engine import run_catalyst_extraction
        from app.engines.coverage_manager import get_all_active_coverage_symbols
        symbols = get_all_active_coverage_symbols(region="us")
        result = run_catalyst_extraction(symbols=symbols, region="us")
        log.info("scheduler: catalyst_extraction done: %s", result)
    except Exception as e:
        log.exception("scheduler: catalyst_extraction failed: %s", e)

# Weekly Sunday 07:00 UTC (after doc loader, filings fresh)
scheduler.add_job(job_catalyst_extraction, "cron", day_of_week="sun", hour=7,
                  id="catalyst_extraction", replace_existing=True)
```

### routes/engines.py
```python
@router.get("/engines/catalysts/{symbol}")
async def get_catalysts(
    symbol: str,
    region: str = "us",
    days: int = 180,
    user=Depends(get_current_user_optional),
):
    from app.engines.catalyst_engine import get_upcoming_catalysts
    return get_upcoming_catalysts(symbol=symbol.upper(), days=days, region=region)

@router.get("/engines/catalysts/calendar")
async def get_catalyst_calendar(
    region: str = "us",
    days: int = 90,
    user=Depends(get_current_user_optional),
):
    from app.engines.catalyst_engine import get_upcoming_catalysts
    return get_upcoming_catalysts(days=days, region=region)
```

## Tests

**File**: `services/api/tests/test_catalyst_engine.py`

Tests to write:
1. `test_extract_catalysts_mock_llm` — mock LLM returns valid JSON → catalyst list returned
2. `test_extract_catalysts_llm_failure` — LLM returns malformed JSON → empty list, no crash
3. `test_assess_thesis_relevance_no_thesis` — None thesis → ('medium', ...)
4. `test_assess_thesis_relevance_keyword_match` — catalyst overlaps monitoring signal → 'high'
5. `test_run_extraction_no_filing` — no company_docs for symbol → ok=True, catalysts_extracted=0
6. `test_get_upcoming_catalysts_empty` — no data → empty list
7. `test_mark_catalyst_outcome` — seed catalyst → mark as triggered → status='triggered'

Mock LLM in all tests.

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_catalyst_engine.py -v

PYTHONPATH=. python -c "
from app.engines.catalyst_engine import run_catalyst_extraction, get_upcoming_catalysts
run_catalyst_extraction(['AAPL', 'MSFT'], region='us')
print(get_upcoming_catalysts(symbol='AAPL', days=365))
"
```
Expected: list of catalyst dicts with event_type, description, thesis_relevance populated.
