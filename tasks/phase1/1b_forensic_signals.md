# Task 1B: Forensic Signals

## Objective
Compute Beneish M-score, Piotroski F-score, and accruals signals entirely from existing XBRL
data in `company_facts`. No new data sources. Fully deterministic — no LLM. These signals
surface earnings manipulation risk and financial quality that is not visible in price momentum alone.

## Prerequisites
None. All required data is already in `company_facts` (populated by the doc loader).

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/engines/analyst.py` lines 1-120 — tunables/config pattern
3. `services/api/app/engines/analyst_modules/evidence.py` — how signals are assembled
4. `services/api/app/engines/screener.py` — quality score computation (search for `score_quality`)
5. `services/api/app/migrations/versions/v20260227_0024_watchlist_items.py` — migration format

## Migration

**File**: `services/api/app/migrations/versions/v20260228_0026_forensic_signals.py`

```sql
forensic_signals (
  id              INTEGER PRIMARY KEY,
  symbol          TEXT NOT NULL,
  region          TEXT NOT NULL DEFAULT 'us',
  run_ts          [TIMESTAMPTZ/TEXT],
  -- Beneish M-score components
  beneish_m       REAL,           -- M-score value; > -1.78 = probable manipulator
  beneish_flag    [BOOL/INTEGER], -- True if M > -1.78
  beneish_inputs  [JSONB/TEXT],   -- intermediate variable values for audit
  -- Piotroski F-score
  piotroski_f     INTEGER,        -- 0-9 scale; ≥7 strong, ≤2 distressed
  piotroski_signals [JSONB/TEXT], -- dict of 9 binary signals with values
  -- Accruals signals
  accruals_ratio  REAL,           -- (NI - CFO) / avg_assets; negative = cash-rich
  sloan_ratio     REAL,           -- operating accruals / avg_assets
  -- Summary
  interpretation  TEXT,           -- 'high_quality', 'medium_quality', 'low_quality', 'manipulation_flag'
  data_quality    TEXT,           -- 'full', 'partial', 'insufficient'
  created_at      [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP]
)
-- Index: (symbol, region, run_ts DESC)
```

**Register**: Append `("v20260228_0026", v0026)` to MIGRATIONS in `runner.py`.

## Engine

**File**: `services/api/app/engines/forensic_signals.py`

### XBRL Concept Mappings
When querying `company_facts`, search for concept names in this priority order:

```python
REVENUE_CONCEPTS = [
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
]
RECEIVABLES_CONCEPTS = ["AccountsReceivableNetCurrent"]
COGS_CONCEPTS = ["CostOfGoodsAndServicesSold", "CostOfRevenue", "CostOfGoodsSold"]
PPE_CONCEPTS = ["PropertyPlantAndEquipmentNet"]
TOTAL_ASSETS_CONCEPTS = ["Assets"]
CURRENT_ASSETS_CONCEPTS = ["AssetsCurrent"]
CURRENT_LIAB_CONCEPTS = ["LiabilitiesCurrent"]
LT_DEBT_CONCEPTS = ["LongTermDebt", "LongTermDebtNoncurrent"]
DEPRECIATION_CONCEPTS = ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization"]
SGA_CONCEPTS = ["SellingGeneralAndAdministrativeExpense"]
CFO_CONCEPTS = ["NetCashProvidedByUsedInOperatingActivities"]
NET_INCOME_CONCEPTS = ["NetIncomeLoss", "ProfitLoss"]
GROSS_PROFIT_CONCEPTS = ["GrossProfit"]
CAPEX_CONCEPTS = ["PaymentsToAcquirePropertyPlantAndEquipment"]
SHARES_CONCEPTS = ["CommonStockSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic"]
CURRENT_RATIO_NUMER = ["AssetsCurrent"]
CURRENT_RATIO_DENOM = ["LiabilitiesCurrent"]
ASSET_TURNOVER_NUMER = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"]
```

### Functions to implement:

**`_extract_facts(conn, symbol: str) -> dict`**
Query `company_facts` for symbol. For each concept list above, find the most recent annual value
AND the prior year annual value (use `fp='FY'` filter, order by `period_end DESC`).
Return dict: `{"revenue_t": float, "revenue_t1": float, "receivables_t": float, ...}`
Return `{}` if fewer than 2 years of data for any key concept.

**`compute_beneish(facts: dict) -> dict | None`**
Pure function. Takes `facts` dict. Computes 8 variables and M-score:
```
DSRI = (rec_t / rev_t) / (rec_t1 / rev_t1)
GMI  = ((rev_t1 - cogs_t1) / rev_t1) / ((rev_t - cogs_t) / rev_t)
AQI  = (1 - (ca_t + ppe_t) / assets_t) / (1 - (ca_t1 + ppe_t1) / assets_t1)
SGI  = rev_t / rev_t1
DEPI = (dep_t1 / (ppe_t1 + dep_t1)) / (dep_t / (ppe_t + dep_t))
SGAI = (sga_t / rev_t) / (sga_t1 / rev_t1)
LVGI = ((ltd_t + cl_t) / assets_t) / ((ltd_t1 + cl_t1) / assets_t1)
TATA = (ni_t - cfo_t) / assets_t

M = -4.84 + 0.920*DSRI + 0.528*GMI + 0.404*AQI + 0.892*SGI
    + 0.115*DEPI - 0.172*SGAI + 4.679*TATA - 0.327*LVGI
```
Return `{"beneish_m": float, "beneish_flag": bool, "inputs": {DSRI: ..., GMI: ..., ...}}`
Return None if any required variable cannot be computed (missing data → skip gracefully).

**`compute_piotroski(facts: dict) -> dict | None`**
Pure function. 9 binary signals (1=pass, 0=fail):
```
Profitability (4):
  F1: roa_t > 0           (ROA = net_income / avg_assets)
  F2: cfo_t > 0
  F3: roa_t > roa_t1      (ROA improving)
  F4: cfo_t > ni_t        (CFO > Net Income, i.e., accruals negative)

Leverage/Liquidity/Source (3):
  F5: (ltd_t / assets_t) < (ltd_t1 / assets_t1)  (leverage decreasing)
  F6: (ca_t / cl_t) > (ca_t1 / cl_t1)            (current ratio improving)
  F7: shares_t <= shares_t1                        (no dilution)

Operating Efficiency (2):
  F8: gross_margin_t > gross_margin_t1
  F9: (rev_t / assets_t) > (rev_t1 / assets_t1)   (asset turnover improving)
```
Return `{"piotroski_f": int, "signals": {F1: bool, F2: bool, ...}}`
Return None if fewer than 6 signals can be computed.

**`compute_accruals(facts: dict) -> dict | None`**
```
accruals_ratio = (ni_t - cfo_t) / ((assets_t + assets_t1) / 2)
operating_accruals = (ca_t - cash_t) - (cl_t - std_t) - dep_t
  where cash_t = CashAndCashEquivalentsAtCarryingValue
        std_t = ShortTermBorrowings (or 0 if missing)
sloan_ratio = operating_accruals / ((assets_t + assets_t1) / 2)
```
Return `{"accruals_ratio": float, "sloan_ratio": float}`

**`run_forensic_signals(symbols: list[str], region: str = "us") -> dict`**
Batch compute for all symbols. For each: extract facts → compute all three → upsert to DB.
Return `{"ok": True, "count": N, "errors": M}`

**`fetch_forensic_signals(symbol: str) -> dict | None`**
Return latest row from `forensic_signals` table for symbol. Return None if missing.

**`_interpret(beneish_flag: bool, piotroski_f: int, accruals_ratio: float) -> str`**
Return:
- `"manipulation_flag"` if beneish_flag=True
- `"low_quality"` if piotroski_f <= 2 or accruals_ratio > 0.05
- `"high_quality"` if piotroski_f >= 7 and accruals_ratio < -0.02
- `"medium_quality"` otherwise

### Env vars:
```python
FORENSIC_SIGNALS_ENABLED: bool = True
```

## Integration

### engines/screener.py — Quality Factor Adjustment
In quality score computation (search for `score_quality` assignment), after the z-score is computed:
```python
# After quality z-score:
from .forensic_signals import fetch_forensic_signals  # lazy import inside function to avoid circular

forensic = fetch_forensic_signals(symbol)
if forensic:
    if forensic.get("beneish_flag"):
        score_quality -= 0.5   # significant downgrade for manipulation flag
    piotroski = forensic.get("piotroski_f")
    if piotroski is not None:
        # Normalize Piotroski 0-9 to -0.3 to +0.3 z-score adjustment
        score_quality += (piotroski - 4.5) / 15.0
```

### engines/analyst.py — Evidence Assembly
```python
from .forensic_signals import fetch_forensic_signals

ANALYST_FORENSIC_ENABLED = os.getenv("ANALYST_FORENSIC_ENABLED", "1").lower() in ("1","true","yes")

# In evidence assembly:
if ANALYST_FORENSIC_ENABLED:
    try:
        forensic = fetch_forensic_signals(symbol)
        if forensic:
            signals_merged["beneish_flag"] = forensic.get("beneish_flag", False)
            signals_merged["piotroski_f"] = forensic.get("piotroski_f")
            signals_merged["accruals_ratio"] = forensic.get("accruals_ratio")
            extra_context["forensic"] = forensic
            if forensic.get("beneish_flag"):
                # Surface in risks section
                extra_context.setdefault("risk_flags", []).append(
                    "Beneish M-score flags potential earnings manipulation risk"
                )
    except Exception as e:
        log.warning("forensic fetch failed for %s: %s", symbol, e)
```

### workers/scheduler.py
```python
def job_forensic_signals():
    log.info("scheduler: starting forensic_signals")
    try:
        from app.engines.screener import get_top_screened_symbols
        from app.engines.forensic_signals import run_forensic_signals
        symbols = get_top_screened_symbols(n=200)  # or query screen_results directly
        result = run_forensic_signals(symbols=symbols, region="us")
        log.info("scheduler: forensic_signals done: %s", result)
    except Exception as e:
        log.exception("scheduler: forensic_signals failed: %s", e)

# Weekly Saturday 04:00 UTC (after doc loader runs Sunday 02:00, XBRL will be fresh)
scheduler.add_job(job_forensic_signals, "cron", day_of_week="sat", hour=4,
                  id="forensic_signals", replace_existing=True)
```

Note: Check if `get_top_screened_symbols` exists in screener.py. If not, query `screen_results`
directly: `SELECT symbol FROM screen_results ORDER BY rank LIMIT 200`.

### routes/engines.py
```python
@router.get("/engines/forensic/{symbol}")
async def get_forensic(symbol: str, user=Depends(get_current_user_optional)):
    from app.engines.forensic_signals import fetch_forensic_signals
    result = fetch_forensic_signals(symbol.upper())
    if result is None:
        raise HTTPException(404, detail=f"No forensic data for {symbol}")
    return result
```

## Tests

**File**: `services/api/tests/test_forensic_signals.py`

Tests to write:
1. `test_compute_beneish_known_case` — use Enron-like ratios (high TATA, SGI) → M > -1.78
2. `test_compute_beneish_healthy_company` — use normal ratios → M < -1.78, flag=False
3. `test_compute_piotroski_strong` — all 9 signals pass → F=9
4. `test_compute_piotroski_distressed` — only 1-2 signals pass → F≤2
5. `test_run_forensic_signals_insufficient_data` — symbol with no company_facts → data_quality='insufficient', no crash
6. `test_fetch_forensic_signals_missing` — unknown symbol → None
7. `test_interpret_manipulation_flag` — beneish_flag=True → 'manipulation_flag'
8. `test_forensic_disabled_skips` — FORENSIC_SIGNALS_ENABLED=False → skipped=True

Seed `company_facts` in test fixture with two years of revenue/NI/CFO/assets rows.

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_forensic_signals.py -v

# Manual smoke test against real data
PYTHONPATH=. python -c "
from app.engines.forensic_signals import run_forensic_signals, fetch_forensic_signals
run_forensic_signals(['AAPL', 'MSFT'], region='us')
print(fetch_forensic_signals('AAPL'))
"
```
Expected: `piotroski_f` in range 0-9, `beneish_m` negative (healthy companies), `interpretation` populated.
