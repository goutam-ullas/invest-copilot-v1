# Task 2A: Coverage Universe

## Objective
Implement the coverage universe — the architectural shift from broad/shallow to deep/narrow.
Users curate 30-75 stocks into three tiers (discovery, watching, active_coverage). Only
active_coverage stocks receive deep analysis (forward model, thesis, earnings review, comps).
Everything else continues on the existing shallow path.

## Prerequisites
None structurally. Logically, this should be done before Phase 3 tasks.

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/engines/analyst.py` — find `run_analyst_latest()` entry point.
   Understand how symbols are selected for analysis (top-N from screener).
3. `services/api/app/core/user_scope.py` — how user_id is normalized and scoped
4. `services/api/app/routes/engines.py` first 150 lines — router setup and auth dependency pattern
5. `services/api/app/migrations/versions/v20260227_0024_watchlist_items.py` — migration format
   (note: this is a watchlist table, similar pattern to coverage_universe)

## Migration

**File**: `services/api/app/migrations/versions/v20260228_0028_coverage_universe.py`

```sql
coverage_universe (
  id            INTEGER PRIMARY KEY,
  user_id       TEXT NOT NULL,
  symbol        TEXT NOT NULL,
  region        TEXT NOT NULL DEFAULT 'us',
  tier          TEXT NOT NULL DEFAULT 'discovery',
                -- values: 'discovery', 'watching', 'active_coverage'
  added_at      [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP],
  added_by      TEXT DEFAULT 'user',   -- 'user', 'auto_screener', 'system'
  coverage_notes TEXT,
  removed_at    [TIMESTAMPTZ/TEXT]     -- NULL = active, non-NULL = removed
)
-- Unique active coverage: (user_id, symbol, region) WHERE removed_at IS NULL
-- Index: (user_id, region, tier) WHERE removed_at IS NULL
-- Index: (symbol, region) for cross-user lookups (scheduler)
```

**Register**: Append `("v20260228_0028", v0028)` to MIGRATIONS in `runner.py`.

## Engine

**File**: `services/api/app/engines/coverage_manager.py`

### Functions to implement:

**`get_coverage(user_id: str, region: str = "us", tier: str | None = None) -> list[dict]`**
Query `coverage_universe` where removed_at IS NULL, filtered by user_id + region.
Optional tier filter. Return list of `{symbol, tier, added_at, coverage_notes}` dicts.

**`get_symbols(user_id: str, region: str = "us", tier: str | None = None) -> list[str]`**
Same as above but return just symbol strings.

**`add_to_coverage(user_id: str, symbol: str, region: str = "us", tier: str = "discovery", notes: str | None = None, added_by: str = "user") -> dict`**
Upsert: if symbol already active (removed_at IS NULL) → update tier and notes.
If symbol was removed (removed_at IS NOT NULL) → re-add as new row with current timestamp.
Validate tier is one of: 'discovery', 'watching', 'active_coverage'.
Validate active_coverage tier count ≤ 75 (MAX_ACTIVE_COVERAGE env var, default 75).
Return `{"ok": True, "action": "added"|"updated", "tier": tier}`.

**`set_tier(user_id: str, symbol: str, region: str = "us", new_tier: str) -> dict`**
Update tier for active coverage entry. Validate tier. Validate 75-stock cap if promoting to active_coverage.
Return `{"ok": True, "previous_tier": str, "new_tier": str}`.

**`remove_from_coverage(user_id: str, symbol: str, region: str = "us") -> dict`**
Set removed_at = now() for the active entry. Return `{"ok": True}` or `{"ok": False, "error": ...}`.

**`auto_promote_from_screener(user_id: str, region: str = "us", top_n: int = 20) -> dict`**
Query top_n symbols from `screen_results` by rank. For each not already in coverage:
add as 'discovery' tier with `added_by='auto_screener'`. Return `{"ok": True, "added": N}`.

**`get_all_active_coverage_symbols(region: str = "us") -> list[str]`**
Cross-user query: all DISTINCT symbols where tier='active_coverage' AND removed_at IS NULL.
Used by scheduler to know which symbols need deep analysis across all users.

**`is_active_coverage(user_id: str, symbol: str, region: str = "us") -> bool`**
Return True if symbol is in active_coverage tier for user. Fast path for analyst.py.

**`get_coverage_tier(user_id: str, symbol: str, region: str = "us") -> str | None`**
Return tier string or None if symbol not in coverage.

### Env vars:
```python
MAX_ACTIVE_COVERAGE: int = 75       # max stocks per user in active_coverage tier
COVERAGE_AUTO_PROMOTE_N: int = 20   # auto-promote top N from screener
```

## Integration

### engines/analyst.py — Coverage-Aware Routing
This is the most important integration. In `run_analyst_latest()`, after fetching the symbol list
from screener, add tier-awareness:

```python
from .coverage_manager import get_coverage_tier

ANALYST_COVERAGE_AWARE = os.getenv("ANALYST_COVERAGE_AWARE", "1").lower() in ("1","true","yes")

# Inside the per-symbol processing loop:
if ANALYST_COVERAGE_AWARE and user_id:
    coverage_tier = get_coverage_tier(user_id, symbol)
else:
    coverage_tier = None

# Pass coverage_tier into the symbol analysis context
# Downstream functions (forward_model, thesis_manager, etc.) check this tier
# For now: just attach to context dict for future phases to use
context["coverage_tier"] = coverage_tier
```

Note: Actual tier-based routing (e.g., skipping forward model for non-active_coverage) is
implemented in Tasks 3A, 3B, 4A as those engines are built. This task just establishes the
tier lookup plumbing.

### workers/scheduler.py
Modify `job_analyst()` to also deep-analyze `active_coverage` symbols:
```python
def job_analyst():
    log.info("scheduler: starting analyst")
    try:
        from app.engines.analyst import run_analyst_latest
        from app.engines.coverage_manager import get_all_active_coverage_symbols
        # Get active coverage symbols across all users
        active_symbols = get_all_active_coverage_symbols(region="us")
        # Existing analyst run (top-N from screener) — unchanged
        result = run_analyst_latest(region="us")
        log.info("scheduler: analyst done: %s", result)
        # If active_coverage symbols not already covered by screener top-N,
        # run analyst for them too (future: pass symbol list override)
        log.info("scheduler: active_coverage symbols: %d", len(active_symbols))
    except Exception as e:
        log.exception("scheduler: analyst failed: %s", e)
```

### routes/engines.py — Coverage CRUD Endpoints
Add after existing routes:
```python
@router.get("/engines/coverage")
async def get_coverage_list(
    region: str = "us",
    tier: str | None = None,
    user=Depends(get_current_user),  # requires auth
):
    from app.engines.coverage_manager import get_coverage
    user_id = user["sub"] if user else "default"
    return get_coverage(user_id=user_id, region=region, tier=tier)

@router.post("/engines/coverage")
async def add_coverage(
    payload: dict,  # {symbol, tier, notes}
    region: str = "us",
    user=Depends(get_current_user),
):
    from app.engines.coverage_manager import add_to_coverage
    return add_to_coverage(
        user_id=user["sub"],
        symbol=payload["symbol"].upper(),
        region=region,
        tier=payload.get("tier", "discovery"),
        notes=payload.get("notes"),
    )

@router.patch("/engines/coverage/{symbol}")
async def update_coverage_tier(
    symbol: str,
    payload: dict,  # {tier}
    region: str = "us",
    user=Depends(get_current_user),
):
    from app.engines.coverage_manager import set_tier
    return set_tier(user_id=user["sub"], symbol=symbol.upper(),
                    region=region, new_tier=payload["tier"])

@router.delete("/engines/coverage/{symbol}")
async def remove_coverage(
    symbol: str,
    region: str = "us",
    user=Depends(get_current_user),
):
    from app.engines.coverage_manager import remove_from_coverage
    return remove_from_coverage(user_id=user["sub"], symbol=symbol.upper(), region=region)

@router.post("/engines/coverage/auto-promote")
async def auto_promote_coverage(
    region: str = "us",
    top_n: int = 20,
    user=Depends(get_current_user),
):
    from app.engines.coverage_manager import auto_promote_from_screener
    return auto_promote_from_screener(user_id=user["sub"], region=region, top_n=top_n)
```

Note: `get_current_user` (not optional) requires auth. Check existing auth dependency in routes.
If auth is disabled (`ENABLE_AUTH=false`), fall back to a default user_id.

## Tests

**File**: `services/api/tests/test_coverage_manager.py`

Tests to write:
1. `test_add_to_coverage_new` — add AAPL as 'discovery' → ok=True, action='added'
2. `test_add_to_coverage_update_tier` — add AAPL again with 'watching' → ok=True, action='updated'
3. `test_set_tier_promotes` — set AAPL to 'active_coverage' → is_active_coverage returns True
4. `test_set_tier_cap_enforced` — add 75 symbols as active_coverage → adding 76th raises or returns error
5. `test_remove_from_coverage` — add then remove AAPL → is_active_coverage returns False
6. `test_auto_promote_from_screener` — seed screen_results with 5 symbols → auto_promote adds them as discovery
7. `test_get_all_active_coverage_symbols` — cross-user: add AAPL for user1, MSFT for user2 → both returned
8. `test_get_coverage_tier` — unknown symbol → None; known symbol → correct tier

Seed `screen_results` in fixture for auto_promote tests.

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_coverage_manager.py -v

# Manual test
PYTHONPATH=. python -c "
from app.engines.coverage_manager import add_to_coverage, get_symbols, is_active_coverage
add_to_coverage('test_user', 'AAPL', tier='active_coverage')
print('symbols:', get_symbols('test_user'))
print('is active:', is_active_coverage('test_user', 'AAPL'))
"
```
