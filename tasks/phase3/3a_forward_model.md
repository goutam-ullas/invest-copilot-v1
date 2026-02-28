# Task 3A: Forward Model Engine

## Objective
Replace `dcf_lite` with an explicit 3-scenario (bull/base/bear) 5-year P&L projection for each
active_coverage stock. Compute WACC from first principles (risk-free + beta × ERP + size premium).
Output intrinsic value per scenario and a sensitivity table (IV vs WACC × terminal growth).

## Prerequisites
- Task 1A (consensus_engine) required — base case anchored to consensus NTM estimates.
- Task 2A (coverage_universe) required — only active_coverage stocks get forward models.

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/engines/analyst.py` — search for `TARGET_DCF_YEARS`, `dcf_lite`,
   `TARGET_DCF_BASE_RF`, `TARGET_DCF_BASE_ERP`. Read the full dcf_lite section carefully.
3. `services/api/app/engines/analyst_modules/models.py` — ValuationOutput and related dataclasses
4. `services/api/app/engines/consensus_engine.py` (Phase 1A) — `fetch_consensus_signals()`
5. `services/api/app/engines/coverage_manager.py` (Phase 2A) — `is_active_coverage()`

## Migration

**File**: `services/api/app/migrations/versions/v20260228_0030_forward_models.py`

```sql
forward_models (
  id                INTEGER PRIMARY KEY,
  symbol            TEXT NOT NULL,
  user_id           TEXT,
  region            TEXT NOT NULL DEFAULT 'us',
  run_ts            [TIMESTAMPTZ/TEXT],
  -- WACC inputs
  wacc              REAL,
  beta              REAL,
  risk_free_rate    REAL,
  erp               REAL,
  size_premium      REAL,
  -- Scenarios
  scenario_json     [JSONB/TEXT],   -- {bull, base, bear}: see schema below
  -- Assumptions
  assumptions_json  [JSONB/TEXT],   -- historical CAGR, margin trends, capex intensity
  -- Output
  intrinsic_value_json [JSONB/TEXT], -- {bull_iv, base_iv, bear_iv, upside_bull, upside_base, upside_bear}
  sensitivity_json  [JSONB/TEXT],   -- 5x3 matrix (WACC ± 100bps × TG 1-3%)
  -- Metadata
  model_version     TEXT DEFAULT 'v1',
  data_quality      TEXT,           -- 'full' (5yr history), 'partial' (3yr), 'insufficient'
  data_notes        TEXT,
  created_at        [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP]
)
-- Index: (symbol, user_id, region, run_ts DESC)
```

Scenario JSON schema (per scenario: bull, base, bear):
```json
{
  "revenue_cagr": 0.12,
  "year1_revenue": 400000000,
  "year5_revenue": 700000000,
  "ebitda_margin_y1": 0.28,
  "ebitda_margin_y5": 0.30,
  "capex_pct_revenue": 0.05,
  "nwc_delta_pct_revenue": 0.02,
  "year5_fcf": 120000000,
  "terminal_value": 1400000000,
  "present_value_fcfs": 380000000,
  "intrinsic_value": 1780000000,
  "implied_price": 185.0,
  "upside_pct": 0.22
}
```

**Register**: Append `("v20260228_0030", v0030)` to MIGRATIONS in `runner.py`.

## Engine

**File**: `services/api/app/engines/forward_model.py`

### Functions to implement:

**`_extract_historical(symbol: str, conn) -> dict | None`**
From `company_facts`, query 5 most recent annual periods (fp='FY') for:
revenue, gross_profit, operating_income, net_income, cfo, capex, d_and_a, total_assets, shares_outstanding.
Compute:
- `rev_cagr_5y`: (rev[-1] / rev[0])^(1/N) - 1 where N is number of years
- `ebitda_margin_avg`: avg(operating_income + d_and_a) / revenue over available years
- `ebitda_margin_trend`: latest margin - earliest margin (positive = improving)
- `capex_pct_rev_avg`: avg(capex / revenue)
- `nwc_delta_approx`: approximated from balance sheet changes (or 0 if unavailable)
- `rev_std_dev`: std dev of annual revenue growth rates

Return dict with all of above. Return None if fewer than 3 years of revenue data.

**`_compute_wacc(symbol: str, conn, market_cap: float) -> dict`**
```python
risk_free = float(os.getenv("WACC_RISK_FREE", "0.042"))
erp = float(os.getenv("WACC_ERP", "0.055"))

# Beta: rolling 252-day regression of daily returns vs market index
# Use market_price_daily for both symbol and "SPY" (if SPY data available)
# or use screen_universe.vol_1y as proxy: beta ≈ corr × (vol_stock / vol_market)
# Approximate: beta = vol_1y / 0.18 (S&P typical vol), capped at [0.4, 2.5]
beta = _compute_beta(symbol, conn) or 1.0

size_premium = 0.015 if market_cap < 2e9 else (0.0075 if market_cap < 10e9 else 0.0)
wacc = risk_free + beta * erp + size_premium
wacc = max(0.07, min(0.18, wacc))  # sanity bounds

return {"wacc": wacc, "beta": beta, "risk_free": risk_free, "erp": erp, "size_premium": size_premium}
```

**`_beta_from_price_history(symbol: str, conn) -> float | None`**
Query `market_price_daily` for symbol, compute 252-day daily returns.
If no benchmark (SPY) data available, approximate: vol_1y from `screen_universe` / 0.18, capped [0.4, 2.5].
Return beta float or None.

**`_project_scenario(historical: dict, scenario: str, consensus_anchor: dict | None, wacc: float) -> dict`**
Pure function. `scenario` in ('bull', 'base', 'bear').

Assumptions by scenario:
- base: rev_cagr = consensus NTM growth (if available) else historical CAGR × 0.9
  margin = historical avg margin, stable
- bull: rev_cagr = historical CAGR + 1σ, margins expand +50bps/yr
- bear: rev_cagr = max(historical CAGR - 1σ, -0.05), margins compress -100bps/yr

Project 5 years:
```
For each year t in 1..5:
  revenue_t = revenue_0 * (1 + cagr)^t
  ebitda_t = revenue_t * ebitda_margin_t
  fcf_t = ebitda_t × (1 - tax_rate) - capex_t - nwc_delta_t
         where tax_rate=0.21, capex_t = revenue_t * capex_pct, nwc_delta_t = revenue_t * nwc_pct

terminal_growth = float(os.getenv("WACC_TERMINAL_GROWTH_BASE", "0.025"))
terminal_value = fcf_5 * (1 + terminal_growth) / (wacc - terminal_growth)

# Discount all FCFs + terminal value
pv_fcfs = sum(fcf_t / (1+wacc)^t for t in 1..5)
pv_terminal = terminal_value / (1+wacc)^5
intrinsic_ev = pv_fcfs + pv_terminal
intrinsic_equity = intrinsic_ev - net_debt
implied_price = intrinsic_equity / shares_outstanding
```

**`_sensitivity_table(base_scenario: dict, wacc_base: float, tg_base: float) -> list[list]`**
5×3 matrix: rows = WACC ± [100, 50, 0, -50, -100] bps, cols = TG [0.01, 0.02, 0.03].
For each cell: recompute terminal value with that WACC/TG, return implied price.
Return as list of lists (serializable to JSON).

**`build_forward_model(symbol: str, user_id: str | None, conn) -> dict | None`**
Orchestrate: extract historical → compute WACC → fetch consensus → project 3 scenarios → sensitivity.
Return full model dict matching `forward_models` schema. Return None if data_quality='insufficient'.

**`run_forward_model(symbols: list[str], region: str = "us") -> dict`**
Batch: for each symbol in active_coverage, build_forward_model and upsert.

**`fetch_forward_model(symbol: str) -> dict | None`**
Return latest `forward_models` row or None.

### Env vars:
```python
FORWARD_MODEL_ENABLED: bool = True
WACC_RISK_FREE: float = 0.042
WACC_ERP: float = 0.055
WACC_TERMINAL_GROWTH_BASE: float = 0.025
```

## Integration

### engines/analyst.py — Replace dcf_lite
Search for the `dcf_lite` computation block (env vars `TARGET_DCF_YEARS`, `TARGET_DCF_BASE_RF`).
Add forward model as primary anchor BEFORE dcf_lite runs, falling back to dcf_lite if unavailable:

```python
from .forward_model import fetch_forward_model
from .coverage_manager import get_coverage_tier

ANALYST_USE_FORWARD_MODEL = os.getenv("ANALYST_USE_FORWARD_MODEL", "1").lower() in ("1","true","yes")

# In valuation section, before existing dcf_lite:
forward_model_result = None
if ANALYST_USE_FORWARD_MODEL:
    coverage_tier = context.get("coverage_tier")
    if coverage_tier == "active_coverage":
        try:
            forward_model_result = fetch_forward_model(symbol)
            if forward_model_result and forward_model_result.get("data_quality") != "insufficient":
                iv_json = forward_model_result.get("intrinsic_value_json") or {}
                # Use base case as primary target
                base_iv = iv_json.get("base_iv") or iv_json.get("implied_price")
                bull_iv = iv_json.get("bull_iv")
                bear_iv = iv_json.get("bear_iv")
                if base_iv:
                    # Override target_range with forward model scenarios
                    target_range["forward_model"] = {
                        "base": base_iv,
                        "bull": bull_iv,
                        "bear": bear_iv,
                        "method": "forward_model_dcf",
                    }
                    extra_context["forward_model"] = forward_model_result
        except Exception as e:
            log.warning("forward model fetch failed for %s: %s", symbol, e)
```

### workers/scheduler.py
```python
def job_forward_model():
    log.info("scheduler: starting forward_model")
    try:
        from app.engines.forward_model import run_forward_model
        from app.engines.coverage_manager import get_all_active_coverage_symbols
        symbols = get_all_active_coverage_symbols(region="us")
        result = run_forward_model(symbols=symbols, region="us")
        log.info("scheduler: forward_model done: %s", result)
    except Exception as e:
        log.exception("scheduler: forward_model failed: %s", e)

# Weekly Sunday 06:00 UTC
scheduler.add_job(job_forward_model, "cron", day_of_week="sun", hour=6,
                  id="forward_model", replace_existing=True)
```

### routes/engines.py
```python
@router.get("/engines/forward-model/{symbol}")
async def get_forward_model(symbol: str, region: str = "us", user=Depends(get_current_user_optional)):
    from app.engines.forward_model import fetch_forward_model
    result = fetch_forward_model(symbol.upper())
    if result is None:
        raise HTTPException(404, detail=f"No forward model for {symbol}")
    return result
```

## Tests

**File**: `services/api/tests/test_forward_model.py`

Tests to write:
1. `test_extract_historical_insufficient` — < 3 years data → returns None, no crash
2. `test_extract_historical_five_years` — seed 5 years in company_facts → correct CAGR
3. `test_compute_wacc_large_cap` — market_cap > 10B → size_premium = 0
4. `test_compute_wacc_small_cap` — market_cap < 2B → size_premium = 0.015
5. `test_project_scenario_base` — historical 10% CAGR, flat margins → base IV > 0
6. `test_project_scenario_bull_gt_base_gt_bear` — bull IV > base IV > bear IV
7. `test_sensitivity_table_shape` — returns 5×3 list of lists, all values positive
8. `test_run_forward_model_no_active_coverage` — no symbols → count=0, no crash
9. `test_fetch_forward_model_missing` — no data → None

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_forward_model.py -v

PYTHONPATH=. python -c "
from app.engines.coverage_manager import add_to_coverage
from app.engines.forward_model import run_forward_model, fetch_forward_model
add_to_coverage('test', 'AAPL', tier='active_coverage')
run_forward_model(['AAPL'], region='us')
m = fetch_forward_model('AAPL')
print('WACC:', m['wacc'])
print('Base IV:', m['intrinsic_value_json'])
print('Data quality:', m['data_quality'])
"
```
Expected: WACC ~8-11%, three scenarios with distinct implied prices, sensitivity_json is 5×3 matrix.
