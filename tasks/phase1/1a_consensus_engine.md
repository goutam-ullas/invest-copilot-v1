# Task 1A: Consensus Engine

## Objective
Wire up Finnhub's EPS estimates, earnings surprises, analyst recommendations, price targets,
and upgrade/downgrade history — all already integrated in `integrations/finnhub.py` but never
consumed by any engine. Compute revision momentum and beat streak signals and feed them into
the analyst pipeline.

## Prerequisites
None. This is a Phase 1 task. The Finnhub integration already exists.

## Context Files — Read These First (in order)
1. `CLAUDE.md` (always first)
2. `services/api/app/integrations/finnhub.py` — read fully. The functions `finnhub_eps_estimates`,
   `finnhub_earnings_surprises`, `finnhub_recommendation`, `finnhub_price_target`,
   `finnhub_upgrade_downgrade` all exist here. Understand their return shapes.
3. `services/api/app/data/market_data.py` — find `fetch_sell_side_consensus()`. It exists as a
   stub, currently disabled. You will expand it.
4. `services/api/app/migrations/versions/v20260227_0024_watchlist_items.py` — migration format reference.
5. `services/api/app/engines/analyst_modules/evidence.py` — understand how signals are assembled
   into the analyst context before the LLM call.
6. `services/api/tests/test_analyst_eligibility.py` — test pattern reference.

## Migration

**File**: `services/api/app/migrations/versions/v20260228_0025_consensus_estimates.py`

Tables to create:

```sql
-- Sell-side consensus estimates (forward EPS and revenue)
consensus_estimates (
  id          INTEGER PRIMARY KEY [AUTOINCREMENT / GENERATED ALWAYS AS IDENTITY],
  symbol      TEXT NOT NULL,
  region      TEXT NOT NULL DEFAULT 'us',
  period_type TEXT,          -- 'annual', 'quarterly'
  period_end  TEXT,          -- e.g. '2026-12-31'
  eps_est_mean   REAL,
  eps_est_high   REAL,
  eps_est_low    REAL,
  rev_est_mean   REAL,       -- revenue estimate in USD
  num_analysts   INTEGER,
  fetched_at  [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP]
)
-- Index: (symbol, region, period_end)

-- Historical earnings actuals vs estimates (beat/miss record)
earnings_actuals (
  id              INTEGER PRIMARY KEY,
  symbol          TEXT NOT NULL,
  period_end      TEXT NOT NULL,
  actual_eps      REAL,
  estimated_eps   REAL,
  surprise_pct    REAL,      -- (actual - estimate) / |estimate| * 100
  surprise_dir    TEXT,      -- 'beat', 'miss', 'in_line'
  reported_at     [TIMESTAMPTZ/TEXT],
  source          TEXT DEFAULT 'finnhub',
  UNIQUE(symbol, period_end)
)

-- EPS estimate revision history
estimate_revisions (
  id              INTEGER PRIMARY KEY,
  symbol          TEXT NOT NULL,
  period_end      TEXT NOT NULL,
  revision_date   TEXT NOT NULL,
  eps_est_before  REAL,
  eps_est_after   REAL,
  revision_pct    REAL,      -- (after - before) / |before| * 100
  direction       TEXT,      -- 'up', 'down', 'flat'
  UNIQUE(symbol, period_end, revision_date)
)
```

**Register**: Append to MIGRATIONS list in `services/api/app/migrations/runner.py`:
```python
from .versions.v20260228_0025_consensus_estimates import upgrade as v0025
# Add ("v20260228_0025", v0025) at end of MIGRATIONS list
```

## Engine

**File**: `services/api/app/engines/consensus_engine.py`

### Functions to implement:

**`run_consensus_refresh(symbols: list[str], region: str = "us") -> dict`**
- Batch fetch and persist for all symbols
- For each symbol: call `_fetch_and_store(symbol, conn)`
- Return `{"ok": True, "count": N, "errors": M}`
- Never raises; log failures per symbol and continue

**`_fetch_and_store(symbol: str, conn) -> bool`**
- Call Finnhub functions (imported from `integrations.finnhub`):
  - `finnhub_eps_estimates(symbol)` → upsert into `consensus_estimates`
  - `finnhub_earnings_surprises(symbol)` → upsert into `earnings_actuals`, compute surprise_dir
  - `finnhub_recommendation(symbol)` → store in signals dict (buy/hold/sell counts)
  - `finnhub_price_target(symbol)` → store sell-side PT mean/high/low in signals dict
- Compute revision history: compare new eps_est_mean to previous stored value → upsert `estimate_revisions`
- Return True on success, False on error

**`compute_revision_momentum(symbol: str, conn, lookback_days: int = 90) -> float | None`**
- Query `estimate_revisions` for symbol in last lookback_days
- Return sum of revision_pct values (positive = estimates being raised, negative = being cut)
- Return None if fewer than 2 revisions found

**`compute_beat_streak(symbol: str, conn) -> dict`**
- Query last 8 rows from `earnings_actuals` for symbol, ordered by period_end DESC
- Return `{"streak": int, "direction": "beat"|"miss"|"mixed", "beat_rate_8q": float}`
- streak = number of consecutive beats/misses from most recent backward

**`fetch_consensus_signals(symbol: str) -> dict | None`**
- Public function called by analyst.py
- Returns latest consensus data + computed signals:
  ```python
  {
    "symbol": symbol,
    "ntm_eps_est": float | None,        # nearest annual consensus EPS
    "ntm_rev_est": float | None,        # nearest annual consensus revenue
    "num_analysts": int | None,
    "sell_side_pt_mean": float | None,  # sell-side price target mean
    "revision_momentum_90d": float | None,  # sum of revisions past 90 days
    "beat_streak": int,                 # consecutive beats (negative = misses)
    "beat_rate_8q": float | None,       # pct beats in last 8 quarters
    "consensus_vs_our_target": float | None,  # filled in by analyst.py after valuation
  }
  ```
- Returns None if no data or on error

### Env vars (add to `core/config.py`):
```python
CONSENSUS_ENABLED: bool = True
CONSENSUS_TOP_N: int = 100   # max symbols to refresh per run
```

## Integration

### data/market_data.py
Find `fetch_sell_side_consensus()` — it exists as a stub with `MARKET_DATA_ENABLE_SELL_SIDE_CONSENSUS`
gate. Expand it to call `consensus_engine.fetch_consensus_signals(symbol)` and return the result.
Set the gate env var default to `"1"` (enabled).

### engines/analyst.py — Evidence Assembly
Search for the evidence assembly section (around `signals_merged` dict construction).
Add the following, guarded by feature flag:

```python
# Near top of file (with other imports)
from .consensus_engine import fetch_consensus_signals

# In the ANALYST_CONSENSUS_ENABLED env var definition section
ANALYST_CONSENSUS_ENABLED = os.getenv("ANALYST_CONSENSUS_ENABLED", "1").lower() in ("1", "true", "yes")

# In evidence assembly, after existing market data fetch
if ANALYST_CONSENSUS_ENABLED:
    try:
        consensus = fetch_consensus_signals(symbol)
        if consensus:
            signals_merged["revision_momentum"] = consensus.get("revision_momentum_90d")
            signals_merged["beat_streak"] = consensus.get("beat_streak")
            signals_merged["sell_side_pt"] = consensus.get("sell_side_pt_mean")
            extra_context["consensus"] = consensus
    except Exception as e:
        log.warning("consensus fetch failed for %s: %s", symbol, e)
```

### engines/screener.py — Quality Signal
In the quality score computation section (search for `score_quality`), add:
```python
# After existing quality z-score computation:
# Positive revision_momentum boosts quality, negative cuts it
revision_mom = row.get("revision_momentum_90d", 0) or 0
quality_adj = max(-0.3, min(0.3, revision_mom / 10.0))  # cap at ±0.3 z-score
score_quality = score_quality + quality_adj
```

### workers/scheduler.py
Add job to refresh consensus daily:
```python
def job_consensus_refresh():
    log.info("scheduler: starting consensus_refresh")
    try:
        from app.engines.consensus_engine import run_consensus_refresh
        from app.engines.coverage_manager import get_all_active_coverage_symbols
        symbols = get_all_active_coverage_symbols(region="us")
        if not symbols:
            # Fall back to top screener results
            from app.engines.screener import get_top_symbols
            symbols = get_top_symbols(n=100)
        result = run_consensus_refresh(symbols=symbols, region="us")
        log.info("scheduler: consensus_refresh done: %s", result)
    except Exception as e:
        log.exception("scheduler: consensus_refresh failed: %s", e)

# In setup_scheduler():
scheduler.add_job(job_consensus_refresh, "cron", hour=6, minute=0,
                  id="consensus_refresh", replace_existing=True)
```

Note: `get_all_active_coverage_symbols` will not exist until Phase 2A. Until then, fall back
to `get_top_symbols(n=100)` from screener.py (check if this function exists, or query
screen_results directly).

### routes/engines.py
Add endpoint at end of file:
```python
@router.get("/engines/consensus/{symbol}")
async def get_consensus(symbol: str, region: str = "us", user=Depends(get_current_user_optional)):
    from app.engines.consensus_engine import fetch_consensus_signals
    result = fetch_consensus_signals(symbol.upper())
    if result is None:
        raise HTTPException(status_code=404, detail=f"No consensus data for {symbol}")
    return result
```

## Tests

**File**: `services/api/tests/test_consensus_engine.py`

```python
# Tests to write:

def test_run_consensus_refresh_empty(db_engine, monkeypatch):
    # Mock finnhub calls to return empty/None
    # run_consensus_refresh([]) should return ok=True, count=0

def test_fetch_consensus_signals_missing(db_engine, monkeypatch):
    # No data in DB → fetch_consensus_signals("AAPL") should return None

def test_compute_beat_streak_all_beats(db_engine, monkeypatch):
    # Seed earnings_actuals with 4 beats → compute_beat_streak returns streak=4, direction='beat'

def test_compute_beat_streak_miss_then_beats(db_engine, monkeypatch):
    # Miss in most recent quarter → streak should be negative

def test_compute_revision_momentum_positive(db_engine, monkeypatch):
    # Seed estimate_revisions with positive revisions → positive momentum

def test_consensus_disabled_skips(db_engine, monkeypatch):
    # monkeypatch CONSENSUS_ENABLED=False → run returns skipped=True

def test_fetch_consensus_signals_found(db_engine, monkeypatch):
    # Seed consensus_estimates row → fetch returns correct dict with ntm_eps_est populated
```

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_consensus_engine.py -v
# All 7 tests should pass

./scripts/test_local.sh
# Full suite: all existing tests + new tests should pass
```

Manually verify against live Finnhub data:
```bash
cd services/api
source .venv/bin/activate
PYTHONPATH=. python -c "
from app.engines.consensus_engine import fetch_consensus_signals, run_consensus_refresh
result = run_consensus_refresh(['AAPL', 'MSFT'], region='us')
print('refresh:', result)
signals = fetch_consensus_signals('AAPL')
print('signals:', signals)
"
```
Expected: `signals` dict with `ntm_eps_est`, `revision_momentum_90d`, `beat_streak` populated.
