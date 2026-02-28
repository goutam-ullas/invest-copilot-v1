# Task 2B: Comps Engine

## Objective
Replace sector-median valuation anchors (`sector_pe`, `sector_ps`) with a normalized peer comps
table. Select 8-12 peers per stock, compute LTM and NTM multiples, calculate relative value vs
peer median, and run cross-sectional regression to find implied fair value.

## Prerequisites
- Task 1A (consensus_engine) recommended — NTM multiples use `consensus_estimates` table.
  Falls back gracefully if not available.
- Task 2A (coverage_universe) recommended — comps runs on active_coverage symbols.

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/engines/analyst.py` — search for `sector_pe`, `sector_ps`, `dcf_lite`,
   `_ALLOWED_VALUATION_METHODOLOGIES`. Understand the current valuation anchor computation.
3. `services/api/app/engines/analyst_modules/models.py` — `ValuationOutput` dataclass
4. `services/api/app/engines/screener.py` — how sector and market_cap are used in factor computation
5. `services/api/app/data/market_data.py` — `fetch_last_quote()` function

## Migration

**File**: `services/api/app/migrations/versions/v20260228_0029_comps_analysis.py`

```sql
comps_analysis (
  id                      INTEGER PRIMARY KEY,
  symbol                  TEXT NOT NULL,
  region                  TEXT NOT NULL DEFAULT 'us',
  run_ts                  [TIMESTAMPTZ/TEXT],
  peer_symbols            [JSONB/TEXT],   -- list of peer symbol strings
  peer_count              INTEGER,
  peer_multiples          [JSONB/TEXT],   -- dict: {symbol: {ev_revenue, ev_ebitda, pe, p_fcf, ntm_pe}}
  subject_multiples       [JSONB/TEXT],   -- same structure for the subject stock
  peer_median_multiples   [JSONB/TEXT],   -- median across peers
  relative_value_pct      REAL,           -- % premium/discount to peer median (composite)
  regression_implied_value REAL,          -- implied stock price from cross-sectional regression
  regression_r2           REAL,           -- quality of regression fit
  valuation_band          TEXT,           -- 'cheap', 'fair', 'rich', 'very_rich'
  summary                 TEXT,           -- one-sentence human-readable summary
  created_at              [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP]
)
-- Index: (symbol, region, run_ts DESC)
```

**Register**: Append `("v20260228_0029", v0029)` to MIGRATIONS in `runner.py`.

## Engine

**File**: `services/api/app/engines/comps_engine.py`

### Data Sources (all existing):
- `screen_results` table: sector, market_cap, symbol
- `screen_scores` or `screen_universe` table: rev_cagr_3y, ebitda_margin, roe (for regression)
- `company_facts` table: revenue, EBITDA proxy, FCF, debt, cash (LTM computation)
- `market_price_daily` table: latest price
- `consensus_estimates` table (Phase 1A, optional): NTM EPS, NTM revenue

### Functions to implement:

**`_get_ltm_financials(symbol: str, conn) -> dict | None`**
From `company_facts`, compute LTM (Last Twelve Months) values:
- LTM Revenue: sum of 4 most recent quarterly Revenues (fp in ('Q1','Q2','Q3','Q4','FY'))
  OR most recent annual if only annual available
- LTM Gross Profit: same pattern
- LTM EBITDA proxy: LTM Operating Income + D&A (if D&A available) — use `OperatingIncomeLoss` + `DepreciationDepletionAndAmortization`
- LTM Net Income: `NetIncomeLoss`
- LTM FCF: `NetCashProvidedByUsedInOperatingActivities` - `PaymentsToAcquirePropertyPlantAndEquipment`
- Net Debt: `LongTermDebt` + `ShortTermBorrowings` - `CashAndCashEquivalentsAtCarryingValue`
Return dict of above values. Return None if Revenue not available.

**`_compute_multiples(symbol: str, ltm: dict, price: float, conn) -> dict`**
Compute multiples using LTM financials + current price:
```python
market_cap = price * shares_outstanding  # from company_facts CommonStockSharesOutstanding
ev = market_cap + ltm["net_debt"]
{
    "ev_revenue": ev / ltm["ltm_revenue"] if ltm["ltm_revenue"] > 0 else None,
    "ev_ebitda": ev / ltm["ltm_ebitda"] if ltm.get("ltm_ebitda", 0) > 0 else None,
    "pe": price / (ltm["ltm_ni"] / shares_outstanding) if ltm["ltm_ni"] > 0 else None,
    "p_fcf": price / (ltm["ltm_fcf"] / shares_outstanding) if ltm.get("ltm_fcf", 0) > 0 else None,
    "ntm_pe": None,  # filled below if consensus available
    "ntm_ev_revenue": None,
}
```
If `consensus_estimates` table has NTM data for symbol:
- `ntm_pe` = price / ntm_eps_est
- `ntm_ev_revenue` = ev / ntm_rev_est

**`build_peer_group(symbol: str, conn, max_peers: int = 12) -> list[str]`**
From `screen_results` (or `screen_universe`):
1. Get subject stock's sector and market_cap
2. Select symbols where: same sector, market_cap between (0.4 × subject_mktcap) and (2.5 × subject_mktcap)
3. Exclude subject symbol itself
4. Rank by data completeness (prefer symbols with company_facts revenue data)
5. Return up to max_peers symbols

**`compute_relative_value(subject_multiples: dict, peer_multiples_list: list[dict]) -> dict`**
For each multiple (ev_revenue, ev_ebitda, pe, p_fcf):
- Compute peer median (excluding None values)
- Compute subject premium: (subject - median) / |median|
- Composite premium: average of non-None individual premiums
Return `{"composite_premium_pct": float, "by_multiple": {"ev_revenue": pct, ...}}`

**`cross_sectional_regression(peer_data: list[dict]) -> dict | None`**
Each peer_data item: `{symbol, ev_revenue, rev_cagr_3y, ebitda_margin}`
Fit: `log(EV/Revenue) = a + b * rev_cagr_3y + c * ebitda_margin` using numpy (in requirements).
Return `{"coefficients": [a, b, c], "r2": float}` or None if < 5 data points.

**`implied_value_from_regression(symbol: str, coefficients: list, growth: float, margin: float, ltm_revenue: float, shares: float) -> float | None`**
Pure function. Given regression coefficients, compute implied EV/Revenue → implied EV → implied price.

**`run_comps_engine(symbols: list[str], region: str = "us") -> dict`**
Batch compute for all symbols. For each:
1. Get current price from `market_price_daily`
2. Compute LTM financials from `company_facts`
3. Build peer group from `screen_results`
4. Compute multiples for subject + each peer
5. Compute relative value
6. Run cross-sectional regression on peers
7. Compute implied value from regression
8. Determine valuation_band: rich if composite_premium > 0.20, cheap if < -0.20, etc.
9. Upsert to `comps_analysis`
Return `{"ok": True, "count": N, "errors": M}`

**`fetch_comps(symbol: str) -> dict | None`**
Return latest `comps_analysis` row or None.

### Env vars:
```python
COMPS_ENABLED: bool = True
COMPS_MAX_PEERS: int = 12
COMPS_MIN_PEERS: int = 4   # minimum peers for valid comps (else skip regression)
```

## Integration

### engines/analyst.py — Valuation Anchors
Search for where `sector_pe`, `sector_ps`, `sector_ev_ebitda_proxy` are computed and used.
After those computations, add comps as an additional anchor:

```python
from .comps_engine import fetch_comps

ANALYST_COMPS_ENABLED = os.getenv("ANALYST_COMPS_ENABLED", "1").lower() in ("1","true","yes")

# In valuation section (after existing sector_pe computation):
if ANALYST_COMPS_ENABLED:
    try:
        comps = fetch_comps(symbol)
        if comps:
            extra_context["comps"] = {
                "relative_value_pct": comps.get("relative_value_pct"),
                "valuation_band": comps.get("valuation_band"),
                "regression_implied_value": comps.get("regression_implied_value"),
                "peer_count": comps.get("peer_count"),
                "summary": comps.get("summary"),
            }
            # Add as valuation anchor alongside existing anchors
            if comps.get("regression_implied_value"):
                valuation_anchors.append({
                    "method": "peer_regression",
                    "implied_value": comps["regression_implied_value"],
                    "confidence": min(0.7, 0.4 + comps.get("regression_r2", 0) * 0.5),
                })
    except Exception as e:
        log.warning("comps fetch failed for %s: %s", symbol, e)
```

(Adapt to the actual structure of `valuation_anchors` in analyst.py — search for how
`sector_pe` result is added to the anchor list.)

### workers/scheduler.py
```python
def job_comps_engine():
    log.info("scheduler: starting comps_engine")
    try:
        from app.engines.comps_engine import run_comps_engine
        from app.engines.coverage_manager import get_all_active_coverage_symbols
        symbols = get_all_active_coverage_symbols(region="us")
        if not symbols:
            from sqlalchemy import text
            from app.db import get_engine
            with get_engine().connect() as conn:
                rows = conn.execute(text("SELECT symbol FROM screen_results ORDER BY rank LIMIT 100")).fetchall()
            symbols = [r[0] for r in rows]
        result = run_comps_engine(symbols=symbols, region="us")
        log.info("scheduler: comps_engine done: %s", result)
    except Exception as e:
        log.exception("scheduler: comps_engine failed: %s", e)

# Weekly Sunday 05:00 UTC (after analyst runs)
scheduler.add_job(job_comps_engine, "cron", day_of_week="sun", hour=5,
                  id="comps_engine", replace_existing=True)
```

### routes/engines.py
```python
@router.get("/engines/comps/{symbol}")
async def get_comps(symbol: str, region: str = "us", user=Depends(get_current_user_optional)):
    from app.engines.comps_engine import fetch_comps
    result = fetch_comps(symbol.upper())
    if result is None:
        raise HTTPException(404, detail=f"No comps data for {symbol}")
    return result
```

## Tests

**File**: `services/api/tests/test_comps_engine.py`

Tests to write:
1. `test_get_ltm_financials_from_facts` — seed company_facts with revenue rows → correct LTM revenue
2. `test_compute_multiples_basic` — with LTM financials and price → ev_revenue computed correctly
3. `test_build_peer_group_same_sector` — seed screen_results with same-sector peers → returns correct subset
4. `test_compute_relative_value_premium` — subject EV/Rev above peer median → positive composite_premium
5. `test_cross_sectional_regression_min_peers` — fewer than min_peers → None returned
6. `test_run_comps_engine_no_facts` — symbol with no company_facts → graceful skip
7. `test_fetch_comps_missing` — no data → None
8. `test_valuation_band_rich` — composite_premium > 0.20 → 'rich'

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_comps_engine.py -v

# Manual smoke test
PYTHONPATH=. python -c "
from app.engines.comps_engine import run_comps_engine, fetch_comps
run_comps_engine(['MSFT', 'AAPL', 'GOOG'], region='us')
print(fetch_comps('MSFT'))
"
```
Expected: `peer_symbols` contains 3-12 companies, `relative_value_pct` populated, `valuation_band` set.
