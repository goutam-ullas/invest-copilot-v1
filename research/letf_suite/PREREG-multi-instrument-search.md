# Prereg — long/short EOD search across leveraged ETF pairs

**Declared 2026-08-22, before the search is run. Power computed first.**

## The question

Do long/short EOD rules on leveraged ETF pairs add risk-adjusted return over the null of
vol-targeted long-only on the same pair — and does any pair suit this better than TQQQ/SQQQ?

## Power, computed BEFORE the search

SE(Sharpe) ≈ √((1+S²/2)/T), T in years. A strategy and its own vol-targeted null on the same
instrument are highly correlated, so the paired SE scales by √(2(1−ρ)):

| design | MDE @80% power |
|---|---:|
| 16y, unpaired | 0.80 Sharpe |
| 16y, paired ρ=0.85 | 0.44 |
| 16y, paired ρ=0.95 (best case) | **0.25** |

**The LETF suite's measured real-era edge over its null is +0.04 Sharpe.**

**So this search is underpowered by roughly 6× for the effect size actually on offer.** That is
declared now, not after seeing the result. A "winner" is expected to be noise, and the primary
output is therefore the *noise ceiling*, not the ranking.

## Universe — real fund data only, no synthetic construction

Deep history exists in `market_price_daily` for exactly three pairs, plus TQQQ/SQQQ from the
suite's own FMP cache:

| pair | underlying | real data from |
|---|---|---|
| SPXL / SPXS | S&P 500 3x | 2008-11 |
| TNA / TZA | Russell 2000 3x | 2008-11 |
| SOXL / SOXS | Semiconductors 3x | 2010-03 |
| TQQQ / SQQQ | Nasdaq-100 3x | 2010-02 |

Everything else in the warehouse (UPRO, FAS, UDOW, QLD, SSO, ERX, NUGT, YINN, LABU, DRN) has
either no short leg or ~1.5 years, and is excluded. **No synthetic pre-inception series** — the
LETF suite's edge was concentrated in exactly that era, so this avoids it by construction.

## Search space, counted in advance

4 pairs × 10 rules = **40 combinations**, each at 3 vol targets = 120 evaluations.

## Null, per pair

`benchmarks.vol_targeted_long`: same instrument, same costs, same vol target, no signal.
A strategy is compared **only against its own pair's null**, never against a passive holding
of a different volatility.

## Noise ceiling — the primary output

For each pair, the suite's randomised-direction procedure: keep realised position *sizes*,
randomise direction in 63-day blocks, take the best of 40 draws to mirror the real search
width. The 95th percentile is the bar.

## Declared outcomes

- **PASS**: a combination beats its pair's null by more than the noise ceiling AND by more than
  the 0.25 paired MDE.
- **FAIL**: no combination clears both.
- **UNRESOLVED-UNDERPOWERED**: something clears the noise ceiling but not the MDE — expected,
  given the power calculation, and must not be reported as a discovery.

## What this cannot answer

Whether these strategies work. 16 years cannot resolve a 0.04–0.20 Sharpe edge. What it can
answer is which pairs offer better *mechanical* risk/return via vol targeting, which needs no
skill claim at all.
