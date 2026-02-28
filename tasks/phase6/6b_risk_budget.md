# Task 6B: Risk Budget + Position Sizing

## Objective
Replace hardcoded position size caps (2-25%) with conviction-weighted risk budgeting.
Higher conviction + lower correlation to existing portfolio → larger position recommendation.
Risk budget is the primary sizing input; hardcoded caps become guardrails only.

## Prerequisites
- Task 6A (factor_exposure) recommended — uses volatility data from price history
- No hard prerequisites — can fallback to heuristic if price data sparse

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/engines/portfolio_constructor.py` — read fully. Find hardcoded size caps.
   This is the primary file to modify.
3. `services/api/app/engines/user_analyst_orchestrator.py` — find where `position_size_pct`
   is currently assigned to recommendations. This gets updated too.
4. `services/api/app/engines/portfolio_performance.py` — how returns and correlations are computed

## No New Migration Needed
Risk budget is computed on-the-fly; results live in `user_recommendations.position_size_pct`
(already exists) and as a new column in `user_candidates` (optional — use JSON field if possible).

If you need to persist risk budget audit data, add to `user_recommendations` metadata_json field
rather than creating a new table.

## Engine

**File**: `services/api/app/engines/risk_budget.py`

### Functions to implement:

**`compute_volatility(symbol: str, conn, lookback_days: int = 252) -> float | None`**
Query `market_price_daily` for symbol, compute annualized volatility of daily returns.
Return None if fewer than 60 rows. Cap at [0.05, 1.50].

**`compute_correlation_matrix(symbols: list[str], conn, lookback_days: int = 252) -> dict | None`**
For each pair in symbols: compute rolling correlation of daily returns from `market_price_daily`.
Return dict: `{(sym_a, sym_b): correlation}` for all pairs.
Use pandas (already in requirements) for efficient computation.
Return None if insufficient data (< 60 days of returns for any symbol).

**`compute_marginal_risk_contribution(symbol: str, portfolio_weights: dict,
                                       volatilities: dict, correlations: dict) -> float`**
Portfolio variance = sum_i sum_j (w_i * w_j * sigma_i * sigma_j * corr_ij).
Marginal risk contribution of symbol = partial derivative w.r.t. weight_i.
If symbol not yet in portfolio (weight=0), compute the marginal addition:
  MRC = sigma_i * sum_j(w_j * sigma_j * corr_ij) / portfolio_vol
Return MRC as a fraction [0, 1].

**`allocate_risk_budget(candidates: list[dict], total_risk_budget: float = 0.15) -> dict`**
`candidates` is list of `{symbol, conviction}` dicts.
Allocate risk budget proportional to conviction:
  symbol_budget = total_risk_budget * (conviction_i / sum(convictions))
Return dict: `{symbol: risk_budget_pct}`.

**`size_position(symbol: str, conviction: int, portfolio_state: dict, conn,
                 total_risk_budget: float = 0.15) -> dict`**
`portfolio_state`: current portfolio `{symbol: {weight, volatility}}`.
`conviction`: 0-100 integer.

Steps:
1. Compute symbol volatility from `market_price_daily`
2. Get current portfolio weights from portfolio_state
3. Compute MRC for adding this symbol at a trial weight (start at 0.05)
4. Compute risk_budget_for_symbol = total_risk_budget * conviction / 100
5. implied_weight = risk_budget_for_symbol / MRC (if MRC > 0 else fallback)
6. Apply guardrails from env vars:
   - min_pct = `RISK_BUDGET_MIN_PCT` (default 0.02)
   - soft_cap = `RISK_BUDGET_SOFT_CAP` (default 0.12)
   - hard_cap = `RISK_BUDGET_HARD_CAP` (default 0.20)
   - recommended_pct = min(hard_cap, max(min_pct, implied_weight))
7. Return:
   ```python
   {
     "recommended_pct": 0.08,
     "risk_budget_pct": 0.012,  # fraction of portfolio risk used
     "volatility": 0.24,
     "conviction": 72,
     "rationale": "High conviction (72) + moderate volatility (24%) → 8% position",
     "guardrail": None  # or "soft_cap" or "hard_cap" if applied
   }
   ```

**`size_all_recommendations(recommendations: list[dict], account_id: str, conn,
                             total_risk_budget: float = 0.15) -> list[dict]`**
For a list of recommendation dicts (each with symbol + conviction):
1. Compute volatility for each recommended symbol
2. Compute correlations between all recommended symbols
3. Allocate risk budget across all symbols
4. For each: call size_position with current portfolio_state
5. Return recommendations with `position_size_pct` updated

### Env vars:
```python
RISK_BUDGET_ENABLED: bool = True
RISK_BUDGET_MIN_PCT: float = 0.02
RISK_BUDGET_SOFT_CAP: float = 0.12
RISK_BUDGET_HARD_CAP: float = 0.20
RISK_BUDGET_TOTAL: float = 0.15   # 15% of portfolio in total risk
```

## Integration

### engines/portfolio_constructor.py — Replace Hardcoded Caps
Find the position sizing section. It likely has variables like `min_size_pct`, `max_size_pct`.
Replace the size computation:

```python
from .risk_budget import size_all_recommendations, size_position

PORTFOLIO_USE_RISK_BUDGET = os.getenv("PORTFOLIO_USE_RISK_BUDGET", "1").lower() in ("1","true","yes")

# In construct_portfolio() function, after candidate selection:
if PORTFOLIO_USE_RISK_BUDGET:
    try:
        sized_recs = size_all_recommendations(
            recommendations=candidates,
            account_id=account_id,
            conn=conn,
            total_risk_budget=float(os.getenv("RISK_BUDGET_TOTAL", "0.15")),
        )
        candidates = sized_recs
    except Exception as e:
        log.warning("risk_budget sizing failed: %s — falling back to heuristic", e)
        # Fall through to existing heuristic sizing
```

Keep the existing heuristic as fallback — do not delete it.

### engines/user_analyst_orchestrator.py
In the recommendation generation, after existing confidence scoring:
```python
from .risk_budget import size_position

if RISK_BUDGET_ENABLED:
    for rec in recommendations:
        try:
            sizing = size_position(
                symbol=rec["symbol"],
                conviction=int(rec.get("conviction", 60)),
                portfolio_state={},  # empty if no holdings context
                conn=conn,
            )
            rec["position_size_pct"] = sizing["recommended_pct"]
            rec["size_rationale"] = sizing["rationale"]
        except Exception as e:
            log.warning("size_position failed for %s: %s", rec["symbol"], e)
```

## Tests

**File**: `services/api/tests/test_risk_budget.py`

Tests to write:
1. `test_compute_volatility_basic` — seed market_price_daily with returns → positive vol returned
2. `test_compute_volatility_insufficient_data` — < 60 rows → None
3. `test_allocate_risk_budget_proportional` — high conviction gets more budget
4. `test_size_position_high_conviction` — conviction=90 → recommended_pct > low conviction
5. `test_size_position_hard_cap` — implied weight > hard_cap → capped at hard_cap
6. `test_size_position_min_floor` — very low implied weight → raised to min_pct
7. `test_size_all_recommendations_empty` — empty list → empty list returned
8. `test_risk_budget_disabled` — RISK_BUDGET_ENABLED=False → fallback used

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_risk_budget.py -v

PYTHONPATH=. python -c "
from app.engines.risk_budget import size_position
from app.db import get_engine
eng = get_engine()
with eng.connect() as conn:
    result = size_position('AAPL', conviction=75, portfolio_state={}, conn=conn)
print(result)
"
```
Expected: `recommended_pct` between 0.02 and 0.20, `rationale` string populated.
