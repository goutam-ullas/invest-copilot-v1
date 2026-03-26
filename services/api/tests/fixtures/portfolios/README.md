# Test Portfolio CSVs

5 investor profiles for end-to-end testing of portfolio analysis, strategy engine, and UI.

## Profiles

### 1. `tech_heavy_growth.csv` — Tech-Concentrated Growth
- **Holdings**: 35 stocks, ~$500K total
- **Concentration**: UBER ~34%, NVDA ~22% — HHI >1,700
- **Sectors**: Heavy tech/comm services, missing healthcare, financials, materials, utilities
- **P&L**: Mix of big winners (UBER bought at $55) and losers (SNAP bought at $15)
- **Tests**: Concentration detection, sector gap analysis, rebalance recommendations, trim sizing

### 2. `etf_only_passive.csv` — Pure ETF Index Investor
- **Holdings**: 7 ETFs, ~$300K total
- **Concentration**: Well diversified, no single position >35%
- **Coverage**: Total US (VTI), International (VXUS), Bonds (BND), Real Estate (VNQ), Emerging (VWO), TIPS (VTIP), Dividends (SCHD)
- **Tests**: ETF handling, "all clear" diagnosis, low-action scenarios, goal alignment for passive investors

### 3. `balanced_moderate.csv` — Well-Diversified Moderate
- **Holdings**: 21 stocks + 3 ETFs, ~$400K total
- **Concentration**: No position >8%, no sector >25% — HHI <800
- **Sectors**: All 11 GICS sectors represented
- **Tests**: "Portfolio looks fine" state, quality upgrade suggestions, fine-tuning vs major rebalance

### 4. `income_focused.csv` — Dividend & Income
- **Holdings**: 13 dividend stocks + 3 bond ETFs + 3 REIT/dividend ETFs, ~$350K total
- **Concentration**: Moderate, spread across income-generating assets
- **Sectors**: Consumer staples, utilities, telecoms, REITs, bonds
- **Tests**: Income goal alignment, dividend yield coverage, low-beta recommendations, bond allocation

### 5. `concentrated_conviction.csv` — Aggressive Speculative
- **Holdings**: 7 high-conviction growth/tech stocks, ~$200K total
- **Concentration**: NVDA ~25%, PLTR ~25%, TSLA ~20% — HHI >2,000
- **Risk**: All speculative growth, high beta, high correlation
- **Tests**: Extreme concentration warnings, aggressive rebalance, risk tolerance mismatch, correlation clustering

## CSV Format

```
symbol,qty,avg_cost
AAPL,10,180.50
```

- `symbol`: Ticker (stocks or ETFs)
- `qty`: Number of shares
- `avg_cost`: Average purchase price per share

## Usage

Upload via `POST /portfolio/import-csv` or use in tests:
```python
import csv
from pathlib import Path

fixture_dir = Path(__file__).parent / "fixtures" / "portfolios"
with open(fixture_dir / "tech_heavy_growth.csv") as f:
    reader = csv.DictReader(f)
    positions = list(reader)
```
