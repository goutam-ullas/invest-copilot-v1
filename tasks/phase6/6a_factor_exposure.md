# Task 6A: Factor Exposure Analysis

## Objective
Compute portfolio-level factor loadings (market beta, size, value, momentum, quality) and compare
to a benchmark (S&P 500). Identify unintended factor tilts so users understand what they're
actually betting on beyond individual stock selection.

## Prerequisites
- Task 2A (coverage_universe) — for symbol lists
- No other engine prerequisites; reads from existing screen_scores and market_price_daily

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/engines/portfolio_performance.py` — existing portfolio metrics pattern
3. `services/api/app/routes/portfolio.py` — route structure and existing portfolio endpoints
4. `services/api/app/engines/screener.py` — factor score computation (score_value, score_growth,
   score_quality, score_momentum, score_risk — reuse these)

## Migration

**File**: `services/api/app/migrations/versions/v20260228_0035_portfolio_factor_exposure.py`

```sql
portfolio_factor_exposure (
  id              INTEGER PRIMARY KEY,
  account_id      TEXT NOT NULL,
  user_id         TEXT,
  run_ts          [TIMESTAMPTZ/TEXT],
  -- Factor loadings (portfolio weighted average of position factor scores)
  factor_json     [JSONB/TEXT],    -- {beta, size, value, momentum, quality, risk} portfolio scores
  benchmark_json  [JSONB/TEXT],    -- {beta=1.0, size=0, value=0, momentum=0, quality=0} benchmark
  tilts_json      [JSONB/TEXT],    -- portfolio minus benchmark per factor
  active_risk     REAL,            -- approximate tracking error (annualized)
  -- Top contributors to each tilt
  top_contributors_json [JSONB/TEXT],
  created_at      [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP]
)
-- Index: (account_id, run_ts DESC)
```

**Register**: Append `("v20260228_0035", v0035)` to MIGRATIONS in `runner.py`.

## Engine

**File**: `services/api/app/engines/factor_exposure.py`

### S&P 500 Benchmark Factor Profile (hardcoded reference)
```python
BENCHMARK_FACTORS = {
    "beta": 1.0,
    "size": 0.0,       # S&P 500 is large-cap neutral
    "value": 0.0,
    "momentum": 0.0,
    "quality": 0.0,
    "risk": 0.0,
}
```

### Functions to implement:

**`_get_position_factor_scores(symbol: str, conn) -> dict | None`**
Query `screen_scores` for latest row for symbol.
Return dict: `{score_value, score_growth, score_quality, score_momentum, score_risk}`.
If symbol not in screen_scores, try `screen_results`. Return None if no data.

**`_compute_beta_from_prices(symbol: str, conn, lookback_days: int = 252) -> float | None`**
Query `market_price_daily` for symbol: last lookback_days rows.
Compute daily returns. If fewer than 60 rows, return None.
Approximate beta from volatility: beta ≈ vol_symbol / 0.18 (S&P typical annualized vol).
Cap at [0.3, 3.0]. Return float.

**`compute_portfolio_factor_loadings(account_id: str, conn) -> dict | None`**
1. Get portfolio positions from `portfolio_positions` (or `portfolio_lots`) for account_id.
   Each position: `{symbol, qty, mkt_price}` → compute market_value.
2. Total portfolio value = sum(market_values).
3. For each position:
   - weight = market_value / total_value
   - factor_scores = _get_position_factor_scores(symbol, conn)
   - beta = _compute_beta_from_prices(symbol, conn)
4. Portfolio factor = weighted average across all positions.
   - If position has no factor scores, use neutral (0) for that position.
5. Return dict: `{beta, size, value, momentum, quality, risk, total_value, position_count}`
   plus `position_factors: {symbol: {weight, beta, ...}}`.

**`compute_tilts(portfolio_factors: dict) -> dict`**
Return `{factor: portfolio[factor] - benchmark[factor] for factor in FACTORS}`.
Add interpretation:
- `|tilt| < 0.2` → 'neutral'
- `0.2 ≤ |tilt| < 0.5` → 'mild_overweight' or 'mild_underweight'
- `|tilt| ≥ 0.5` → 'significant_overweight' or 'significant_underweight'

**`compute_active_risk(account_id: str, conn) -> float`**
Simple approximation of tracking error:
- Get portfolio positions and their factor tilts
- Active risk ≈ sqrt(sum of squared tilt * factor_vol for each factor)
  where factor_vols: beta_vol=0.15, value_vol=0.08, quality_vol=0.06, momentum_vol=0.10, size_vol=0.07
- Cap at 0.30 (30% tracking error is extreme)

**`run_factor_exposure(account_id: str, user_id: str | None = None, region: str = "us") -> dict`**
Compute all factor loadings → tilts → active_risk → upsert to `portfolio_factor_exposure`.
Return `{"ok": True, "factor_json": ..., "tilts_json": ..., "active_risk": ...}`.

**`fetch_factor_exposure(account_id: str) -> dict | None`**
Return latest `portfolio_factor_exposure` row or None.

### Env vars:
```python
FACTOR_EXPOSURE_ENABLED: bool = True
```

## Integration

### routes/portfolio.py
```python
@router.get("/portfolio/factor-exposure")
async def get_factor_exposure(
    account_id: str | None = None,
    region: str = "us",
    user=Depends(get_current_user_optional),
):
    from app.engines.factor_exposure import run_factor_exposure, fetch_factor_exposure
    # Use provided account_id or default for user
    acct_id = account_id or "default"
    # Try to get existing; if stale (>24h) recompute
    existing = fetch_factor_exposure(acct_id)
    if existing is None:
        result = run_factor_exposure(account_id=acct_id, region=region)
        return result
    return existing
```

## Tests

**File**: `services/api/tests/test_factor_exposure.py`

Tests to write:
1. `test_compute_tilts_neutral` — portfolio matches benchmark → all tilts near 0
2. `test_compute_tilts_momentum_overweight` — all positions have high momentum scores → positive tilt
3. `test_compute_portfolio_no_positions` — empty portfolio → None returned
4. `test_compute_portfolio_partial_scores` — some positions lack screen_scores → handled with neutral
5. `test_run_factor_exposure_basic` — seed positions + screen_scores → factor_exposure row created
6. `test_fetch_factor_exposure_missing` — no data → None

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_factor_exposure.py -v

PYTHONPATH=. python -c "
from app.engines.factor_exposure import run_factor_exposure
result = run_factor_exposure(account_id='test_account')
print('tilts:', result.get('tilts_json'))
print('active_risk:', result.get('active_risk'))
"
```
