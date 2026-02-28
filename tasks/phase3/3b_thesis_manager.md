# Task 3B: Thesis Manager

## Objective
Transform the system from a snapshot generator to a research tracker. Every active_coverage stock
gets a living investment thesis with explicit bull/base/bear cases, thesis-breaking conditions, and
monitoring signals. On each subsequent analyst run, the system checks what confirmed or challenged
the thesis and records the update. Version history is preserved.

## Prerequisites
- Task 3A (forward_model) required — thesis creation uses forward model output for scenarios.
- Task 2A (coverage_universe) required — thesis only created for active_coverage.

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/engines/analyst.py` — end of symbol processing loop (after analyst_rankings
   is written). This is where thesis_manager hooks in.
3. `services/api/app/integrations/openai_llm.py` — LLM call pattern. Read fully.
4. `services/api/app/engines/forward_model.py` (Task 3A) — ForwardModelResult structure
5. `services/api/app/engines/coverage_manager.py` (Task 2A) — `is_active_coverage()`

## Migration

**File**: `services/api/app/migrations/versions/v20260228_0031_thesis_manager.py`

```sql
-- One row per version of the thesis for a (user, symbol)
thesis_versions (
  id                    INTEGER PRIMARY KEY,
  symbol                TEXT NOT NULL,
  user_id               TEXT NOT NULL,
  region                TEXT NOT NULL DEFAULT 'us',
  version_number        INTEGER NOT NULL DEFAULT 1,
  view                  TEXT,        -- 'BUY', 'HOLD', 'SELL'
  conviction            INTEGER,     -- 0-100
  entry_price           REAL,
  thesis_json           [JSONB/TEXT],  -- full thesis structure (see schema below)
  status                TEXT DEFAULT 'active',  -- 'active', 'under_review', 'archived'
  created_at            [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP],
  superseded_at         [TIMESTAMPTZ/TEXT],
  superseded_by_version INTEGER
)
-- Index: (symbol, user_id, status)
-- Index: (user_id, region, status)

-- One row per update event on a thesis
thesis_updates (
  id                  INTEGER PRIMARY KEY,
  thesis_id           INTEGER NOT NULL,  -- FK to thesis_versions.id
  symbol              TEXT NOT NULL,
  user_id             TEXT NOT NULL,
  trigger_event       TEXT,  -- 'analyst_run', 'earnings_release', 'price_move', '8k_filing'
  update_type         TEXT,  -- 'confirm', 'challenge', 'thesis_broken', 'version_updated', 'no_change'
  confirmed_signals   [JSONB/TEXT],  -- list of confirmed assumption strings
  challenged_signals  [JSONB/TEXT],  -- list of challenged assumption strings
  details             TEXT,
  created_at          [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP]
)
-- Index: (thesis_id, created_at DESC)
-- Index: (symbol, user_id, created_at DESC)
```

Thesis JSON schema (stored in `thesis_json` column):
```json
{
  "thesis_statement": "One paragraph summary of the investment case",
  "bull_case": {
    "narrative": "...",
    "key_assumptions": ["Revenue accelerates to 15%+ in FY26", "Margin expands 200bps"],
    "probability": 0.30
  },
  "base_case": {
    "narrative": "...",
    "key_assumptions": ["Revenue sustains 10% growth", "Margins flat"],
    "probability": 0.55
  },
  "bear_case": {
    "narrative": "...",
    "key_assumptions": ["Revenue decelerates to <5%", "Margin compression from competition"],
    "probability": 0.15
  },
  "thesis_breakers": [
    "Revenue growth decelerates below 8% for 2 consecutive quarters",
    "Gross margin drops below 35%",
    "Management withdraws annual guidance"
  ],
  "monitoring_signals": [
    "Cloud segment revenue growth >25%",
    "Gross margin trending upward sequentially"
  ],
  "key_risks": ["Competition from X", "Regulatory risk in EU"]
}
```

**Register**: Append `("v20260228_0031", v0031)` to MIGRATIONS in `runner.py`.

## Engine

**File**: `services/api/app/engines/thesis_manager.py`

### LLM Prompt for Thesis Creation
System: "You are a buy-side equity analyst. Write a structured investment thesis."
User: (structured context including analyst view, conviction, forward model scenarios, key facts)

Required JSON output:
```json
{
  "thesis_statement": "string",
  "bull_case": {"narrative": "...", "key_assumptions": ["...", "..."], "probability": 0.30},
  "base_case": {"narrative": "...", "key_assumptions": ["...", "..."], "probability": 0.55},
  "bear_case": {"narrative": "...", "key_assumptions": ["...", "..."], "probability": 0.15},
  "thesis_breakers": ["...", "...", "..."],
  "monitoring_signals": ["...", "..."],
  "key_risks": ["...", "..."]
}
```

### Functions to implement:

**`get_current_thesis(symbol: str, user_id: str, conn) -> dict | None`**
Query `thesis_versions` for latest active (status='active') row for (symbol, user_id).
Return as dict or None.

**`create_thesis(symbol: str, user_id: str, analyst_output: dict, forward_model_output: dict | None, conn) -> dict`**
Build LLM context from:
- analyst_output: view, conviction, upside_pct, why_now, key_risks, target_range
- forward_model_output: scenarios (bull/base/bear IVs, assumptions)
- current price

Call LLM (use `openai_llm.py` pattern). Parse JSON response.
Validate: probabilities sum to 1.0 (±0.05), all required keys present.
Store as version 1 in `thesis_versions`. Return stored thesis dict.

**`_check_assumptions_against_data(assumptions: list[str], new_analyst_output: dict) -> tuple[list, list]`**
Deterministic where possible, LLM for ambiguous cases.
For each assumption string:
- Look for numeric thresholds (e.g., "Revenue growth >8%") → check against analyst signals
- If revenue_trend in signals: compare
- Otherwise: pass to LLM mini-call: "Does this new data confirm or challenge this assumption?"
Return (confirmed_list, challenged_list).

**`_check_thesis_breakers(breakers: list[str], new_analyst_output: dict) -> list[str]`**
Check each breaker. Return list of triggered breakers (empty if none triggered).
Use same deterministic-first approach as above.

**`update_thesis(symbol: str, user_id: str, new_analyst_output: dict, trigger_event: str, conn) -> dict`**
1. Get current thesis (return early if none — should not happen in normal flow)
2. Check assumptions → (confirmed, challenged)
3. Check thesis_breakers → triggered
4. Determine update_type:
   - If breakers triggered: 'thesis_broken', set status='under_review'
   - If view or conviction changed by > 15 points: 'version_updated', supersede and create new version
   - If any confirmed or challenged signals: 'confirm' or 'challenge'
   - Otherwise: 'no_change'
5. Create `thesis_updates` record
6. If 'version_updated': create new `thesis_versions` row, set old superseded_at + superseded_by_version
7. Return update dict with update_type and signal lists

**`fetch_thesis(symbol: str, user_id: str) -> dict | None`**
Return current active thesis for (symbol, user_id) or None.

**`get_thesis_history(symbol: str, user_id: str) -> list[dict]`**
Return all thesis_versions + their updates, ordered by created_at DESC.

### Env vars:
```python
THESIS_MANAGER_ENABLED: bool = True
THESIS_LLM_MODEL: str = ""   # defaults to settings.CHAT_MODEL or analyst model
```

## Integration

### engines/analyst.py — End of Symbol Processing
Find where `analyst_persistence.save()` or the final analyst_rankings upsert happens.
After it, add thesis management for active_coverage symbols:

```python
from .thesis_manager import get_current_thesis, create_thesis, update_thesis
from .coverage_manager import is_active_coverage

ANALYST_THESIS_ENABLED = os.getenv("ANALYST_THESIS_ENABLED", "1").lower() in ("1","true","yes")

# After analyst_rankings upsert, inside symbol processing:
if ANALYST_THESIS_ENABLED and user_id and is_active_coverage(user_id, symbol):
    try:
        fwd = fetch_forward_model(symbol)  # already imported from Task 3A
        with eng.connect() as thesis_conn:
            existing = get_current_thesis(symbol, user_id, thesis_conn)
            if existing is None:
                create_thesis(symbol, user_id, analyst_result, fwd, thesis_conn)
                log.info("thesis: created for %s", symbol)
            else:
                update = update_thesis(symbol, user_id, analyst_result,
                                       trigger_event="analyst_run", conn=thesis_conn)
                log.info("thesis: updated for %s, type=%s", symbol, update.get("update_type"))
    except Exception as e:
        log.warning("thesis update failed for %s: %s", symbol, e)
```

### routes/engines.py
```python
@router.get("/engines/thesis/{symbol}")
async def get_thesis(symbol: str, region: str = "us", user=Depends(get_current_user)):
    from app.engines.thesis_manager import fetch_thesis
    user_id = user["sub"] if user else "default"
    result = fetch_thesis(symbol.upper(), user_id)
    if result is None:
        raise HTTPException(404, detail=f"No thesis for {symbol}")
    return result

@router.get("/engines/thesis/{symbol}/history")
async def get_thesis_history(symbol: str, user=Depends(get_current_user)):
    from app.engines.thesis_manager import get_thesis_history
    user_id = user["sub"] if user else "default"
    return get_thesis_history(symbol.upper(), user_id)
```

## Tests

**File**: `services/api/tests/test_thesis_manager.py`

Tests to write:
1. `test_create_thesis_basic` — mock LLM call → thesis created with all required keys
2. `test_create_thesis_invalid_llm_response` — malformed JSON from LLM → graceful error, no crash
3. `test_update_thesis_no_change` — no signals triggered → update_type='no_change'
4. `test_update_thesis_confirm` — analyst output matches monitoring signal → update_type='confirm'
5. `test_update_thesis_thesis_broken` — breaker condition met → status='under_review'
6. `test_update_thesis_new_version` — conviction changes by >15 → new version created
7. `test_get_current_thesis_none` — no thesis exists → None
8. `test_get_thesis_history_ordered` — multiple updates → returned in reverse chronological order

Mock the LLM call in all tests — do not make real API calls.

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_thesis_manager.py -v

# E2E test (requires LLM configured)
PYTHONPATH=. python -c "
from app.engines.coverage_manager import add_to_coverage
from app.engines.thesis_manager import create_thesis, fetch_thesis, get_thesis_history

add_to_coverage('test_user', 'MSFT', tier='active_coverage')

# Simulate analyst output
analyst_out = {'view': 'BUY', 'conviction': 72, 'upside_pct': 0.18,
               'why_now': 'Cloud growth accelerating', 'key_risks': ['Competition']}
fwd_model = None  # optional

import contextlib
from app.db import get_engine
eng = get_engine()
with eng.connect() as conn:
    result = create_thesis('MSFT', 'test_user', analyst_out, fwd_model, conn)
    conn.commit()

print('thesis:', fetch_thesis('MSFT', 'test_user'))
"
```
Expected: thesis JSON with bull/base/bear cases, thesis_breakers, monitoring_signals all populated.
