# Plan: Consolidate to Single Account Per User

## Problem
- `DEFAULT_ACCOUNT_ID` defaults to `IBKR_MAIN` but frontend hardcodes `MAIN` → same CSV creates positions in both accounts → 98 dupes (49×2)
- `enrich_holdings()` loads ALL accounts for a user without dedup → shows 98 rows
- `enrich_holdings()` has no market price fallback → $0 values for CSV uploads
- `portfolio_metrics` filters by account_id, creating mismatches

## Approach: Single Account = `MAIN`
Keep `account_id` column in schema (it's part of composite PK, changing PK is too invasive). Always use `MAIN` as the canonical account. Migration merges existing data.

## Changes

### 1. Migration `v20260319_0043_consolidate_single_account.py`
- For each user, merge all non-MAIN positions into MAIN
- On conflict (same symbol exists in both MAIN and another account): keep the row with non-zero `avg_cost`, prefer higher `qty`
- Delete the non-MAIN rows after merge
- Update `portfolio_lots` to set `account_id = 'MAIN'`
- Update `portfolio_factor_exposure` and `performance_attribution` similarly
- Register in `runner.py`

### 2. Config: `config.py`
- Change `DEFAULT_ACCOUNT_ID` default from `"IBKR_MAIN"` to `"MAIN"`

### 3. Backend: `csv_import.py`
- Always use `"MAIN"` as account_id (ignore parameter, override to MAIN)
- Re-add the `_normalize_columns` + `_POSITIONS_COL_ALIASES` fix (lost from previous session)

### 4. Backend: `portfolio_metrics.py`
- Change query to use `account_id = 'MAIN'` always (or user_id-only filter)
- Keep the function signature for backward compat but ignore account_id param

### 5. Backend: `portfolio_rebalance.py` — `enrich_holdings()`
- Add `_latest_price_by_symbol()` fallback (import from portfolio_metrics) for $0 mkt_price positions
- Add symbol-level dedup (keep first occurrence, which has highest mkt_value due to ORDER BY)
- Recalculate `mkt_value` when price fallback is used

### 6. Backend: Routes (`portfolio.py`)
- `/portfolio/accounts` endpoint: always return `["MAIN"]`
- All portfolio routes: force `account_id = "MAIN"` regardless of param
- Keep params in signature for backward compat (ignored)

### 7. Frontend: `PortfolioSummaryCard.tsx`
- Commit the `fmtPct ×100` fix (already edited locally)

### 8. Tests
- Update existing portfolio tests if they use `IBKR_MAIN`
- Add test for migration consolidation logic
- Add test for enrich_holdings dedup + price fallback

## Order of Operations
1. Write migration → register in runner.py
2. Update config.py default
3. Fix csv_import.py (normalize + force MAIN)
4. Fix portfolio_metrics.py (force MAIN)
5. Fix enrich_holdings in portfolio_rebalance.py (price fallback + dedup)
6. Update portfolio routes
7. Run tests
8. Commit fmtPct fix
