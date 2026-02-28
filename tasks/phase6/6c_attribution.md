# Task 6C: Performance Attribution

## Objective
Decompose portfolio return into sector allocation effect vs stock selection (Brinson-Hood-Beebower),
factor attribution (beta vs factor tilts vs alpha), and thesis attribution for closed positions.
Show the user *why* the portfolio performed as it did and whether returns came from skill or luck.

## Prerequisites
- Task 6A (factor_exposure) required — factor tilts used in factor attribution.
- Task 3B (thesis_manager) recommended — thesis attribution reads thesis_updates.
- `portfolio_performance.py` must be functional (already exists).

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/engines/portfolio_performance.py` — read fully. Understand how returns
   and holdings are computed. Find how positions and weights are calculated.
3. `services/api/app/engines/factor_exposure.py` (Phase 6A) — `fetch_factor_exposure()`
4. `services/api/app/routes/engines.py` first 100 lines — router setup and auth dependency
5. `services/api/app/migrations/versions/v20260227_0024_watchlist_items.py` — migration format

## Migration

**File**: `services/api/app/migrations/versions/v20260228_0037_performance_attribution.py`

```sql
performance_attribution (
  id                        INTEGER PRIMARY KEY,
  account_id                TEXT NOT NULL,
  user_id                   TEXT,
  period_start              TEXT NOT NULL,   -- ISO date
  period_end                TEXT NOT NULL,   -- ISO date
  period_days               INTEGER,
  -- Portfolio return
  portfolio_return_pct      REAL,
  benchmark_return_pct      REAL,
  active_return_pct         REAL,
  -- Brinson attribution
  brinson_json              [JSONB/TEXT],    -- see schema below
  allocation_effect_total   REAL,
  selection_effect_total    REAL,
  interaction_effect_total  REAL,
  -- Factor attribution
  factor_attribution_json   [JSONB/TEXT],   -- beta_contribution, size, value, momentum, quality, alpha
  factor_alpha_pct          REAL,           -- residual after factor attribution
  -- Thesis attribution (for closed positions only)
  thesis_attribution_json   [JSONB/TEXT],   -- {right_right_reason, right_wrong_reason, wrong}
  -- Metadata
  run_ts                    [TIMESTAMPTZ/TEXT],
  created_at                [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP]
)
-- Index: (account_id, period_end DESC)
```

Brinson JSON schema:
```json
{
  "sectors": {
    "Technology": {
      "portfolio_weight": 0.35,
      "benchmark_weight": 0.28,
      "portfolio_return": 0.12,
      "benchmark_return": 0.09,
      "allocation_effect": 0.0063,
      "selection_effect": 0.0084,
      "interaction_effect": 0.0021
    }
  },
  "total_allocation_effect": 0.018,
  "total_selection_effect": 0.022,
  "total_interaction_effect": 0.005
}
```

**Register**: Append `("v20260228_0037", v0037)` to MIGRATIONS in `runner.py`.

## Engine

**File**: `services/api/app/engines/attribution.py`

### Data Sources:
- `user_portfolio_holdings` (or equivalent) — current + historical positions and weights
- `market_price_daily` — historical prices for return computation
- `portfolio_factor_exposure` (Phase 6A) — factor tilts for factor attribution
- `thesis_versions` + `thesis_updates` (Phase 3B) — thesis confirmation for thesis attribution
- Benchmark proxy: use SPY returns computed from `market_price_daily` (SPY symbol if available,
  else use a hardcoded approximate sector ETF return table)

### Functions to implement:

**`_get_portfolio_return(account_id: str, period_start: str, period_end: str, conn) -> float | None`**
Compute buy-and-hold return of portfolio over period using position weights and price changes.
If `market_price_daily` has SPY, compute benchmark return the same way.
Return portfolio_return_pct or None if insufficient data.

**`_get_sector_weights(account_id: str, conn) -> dict`**
From current holdings and `screen_results` sector tags:
Return `{sector: portfolio_weight_pct}` dict.
If sector not found for a symbol, assign to 'Other'.

**`_get_benchmark_sector_weights() -> dict`**
Hardcoded approximate S&P 500 sector weights (as of 2025):
```python
BENCHMARK_SECTOR_WEIGHTS = {
    "Technology": 0.29,
    "Healthcare": 0.13,
    "Financials": 0.13,
    "Consumer Discretionary": 0.10,
    "Industrials": 0.09,
    "Communication Services": 0.08,
    "Consumer Staples": 0.06,
    "Energy": 0.04,
    "Utilities": 0.03,
    "Real Estate": 0.02,
    "Materials": 0.02,
    "Other": 0.01,
}
```

**`_get_sector_returns(account_id: str, period_start: str, period_end: str, conn) -> dict`**
For each sector in portfolio: compute average return of portfolio positions in that sector.
For benchmark sector return: use a hardcoded approximate annual return table (based on known
sector ETF returns), interpolated for the period_days. These are approximate and serve as
directional signal, not precision measurement.
Return `{sector: {"portfolio_return": float, "benchmark_return": float}}`.

**`brinson_attribution(account_id: str, period_start: str, period_end: str, conn) -> dict`**
Classic Brinson-Hood-Beebower decomposition:
```python
# For each sector s:
allocation_effect_s = (portfolio_weight_s - benchmark_weight_s) * benchmark_return_s
selection_effect_s  = benchmark_weight_s * (portfolio_return_s - benchmark_return_s)
interaction_effect_s = (portfolio_weight_s - benchmark_weight_s) * (portfolio_return_s - benchmark_return_s)

# Totals:
total_allocation = sum(allocation_effect_s for all sectors)
total_selection  = sum(selection_effect_s for all sectors)
total_interaction = sum(interaction_effect_s for all sectors)
```
Return dict matching brinson_json schema above.

**`factor_attribution(account_id: str, period_days: int, conn) -> dict`**
Simplified factor decomposition using factor tilts from Phase 6A:
```python
# Approximate known factor returns (annualized, adjust for period_days):
FACTOR_ANNUAL_RETURNS = {
    "beta": 0.10,       # approximate market excess return
    "size": -0.02,      # small cap premium (recent drag)
    "value": 0.03,      # HML factor
    "momentum": 0.05,   # WML factor
    "quality": 0.04,    # quality factor
}

# Factor attribution:
# contribution = factor_tilt * factor_return * (period_days / 365)
# alpha = portfolio_return - sum(contributions) - benchmark_return
```
Return `{factor: {"tilt": float, "factor_return": float, "contribution_pct": float}, "alpha_pct": float}`.

**`thesis_attribution(user_id: str, conn) -> dict`**
For positions where `user_recommendations.action = 'CLOSED'` (or infer from holdings history):
```python
# Categorize each closed position:
# right_right_reason: positive return AND thesis_updates show 'confirms'/'strongly_confirms'
# right_wrong_reason: positive return BUT thesis_updates show 'challenges' or no confirmation
# wrong: negative return
# For each category: count and average return
```
Return:
```python
{
  "total_closed_positions": 12,
  "right_right_reason": {"count": 5, "avg_return_pct": 0.22},
  "right_wrong_reason": {"count": 3, "avg_return_pct": 0.08},
  "wrong": {"count": 4, "avg_return_pct": -0.14},
  "thesis_accuracy_pct": 0.67,  # (right_right + right_wrong) / total
  "skill_score": 0.42,          # right_right / total — positions correct for the right reason
}
```
Return empty dict if no closed positions.

**`run_attribution(account_id: str, user_id: str | None, period_days: int = 365, conn = None) -> dict`**
Orchestrate all three attributions. Compute period_start/end. Run brinson, factor, thesis.
Persist to `performance_attribution`. Return full attribution dict.
If conn is None: create connection from `get_engine()`.
Always returns `{"ok": bool, ...}` — never raises.

**`fetch_attribution(account_id: str, period_days: int = 365) -> dict | None`**
Return latest `performance_attribution` row matching account_id and period_days within tolerance.
Return None if no data.

### Env vars:
```python
ATTRIBUTION_ENABLED: bool = True
ATTRIBUTION_PERIOD_DAYS: int = 365  # default period for attribution
```

## Integration

### routes/engines.py — Attribution Endpoint
```python
@router.get("/portfolio/attribution")
async def get_portfolio_attribution(
    period: str = "1y",
    user=Depends(get_current_user_optional),
):
    from app.engines.attribution import run_attribution, fetch_attribution
    from app.engines.portfolio_performance import get_default_account_id

    user_id = user["sub"] if user else "default"
    account_id = get_default_account_id(user_id)
    period_days = {"1y": 365, "6m": 180, "3m": 90, "ytd": _days_since_year_start()}.get(period, 365)

    # Try cached result first (less than 24h old)
    cached = fetch_attribution(account_id, period_days)
    if cached:
        return cached

    # Compute fresh
    from app.db import get_engine
    eng = get_engine()
    with eng.connect() as conn:
        result = run_attribution(account_id=account_id, user_id=user_id,
                                 period_days=period_days, conn=conn)
    return result
```

Add helper `_days_since_year_start()` → days from Jan 1 of current year to today.

### workers/scheduler.py
```python
def job_attribution():
    log.info("scheduler: starting attribution")
    try:
        from app.engines.attribution import run_attribution
        from app.engines.portfolio_performance import get_all_account_ids
        from app.db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            for account_id in get_all_account_ids(conn):
                run_attribution(account_id=account_id, conn=conn)
        log.info("scheduler: attribution done")
    except Exception as e:
        log.exception("scheduler: attribution failed: %s", e)

# Weekly Sunday 07:00 UTC (after factor exposure at 06:00)
scheduler.add_job(job_attribution, "cron", day_of_week="sun", hour=7,
                  id="attribution", replace_existing=True)
```

If `get_all_account_ids` doesn't exist in portfolio_performance, use a direct DB query:
```python
rows = conn.execute(text("SELECT DISTINCT account_id FROM user_portfolio_holdings")).fetchall()
```

## Tests

**File**: `services/api/tests/test_attribution.py`

Tests to write:
1. `test_brinson_attribution_basic` — seed holdings + screen_results with sectors → allocation/selection effects sum to total active return (approximately)
2. `test_brinson_attribution_no_holdings` — empty portfolio → returns zeroed dict, no crash
3. `test_factor_attribution_sums` — factor contributions + alpha should approximately equal active return
4. `test_thesis_attribution_empty` — no closed positions → empty dict returned, no crash
5. `test_thesis_attribution_right_right` — seed position with positive return + 'strongly_confirms' thesis_update → right_right_reason count = 1
6. `test_run_attribution_persists` — run_attribution → performance_attribution row written to DB
7. `test_fetch_attribution_missing` — no data → None returned
8. `test_attribution_disabled` — ATTRIBUTION_ENABLED=False → skipped=True

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_attribution.py -v

PYTHONPATH=. python -c "
from app.engines.attribution import run_attribution, fetch_attribution
result = run_attribution(account_id='default', user_id='test', period_days=365)
print('Brinson total:', result.get('allocation_effect_total'), '+', result.get('selection_effect_total'))
print('Alpha:', result.get('factor_alpha_pct'))
print('Skill score:', result.get('thesis_attribution_json', {}).get('skill_score'))
"
```
Expected: `allocation_effect_total` + `selection_effect_total` ≈ `active_return_pct`.
`factor_alpha_pct` populated. `thesis_attribution_json` populated or empty if no closed positions.
