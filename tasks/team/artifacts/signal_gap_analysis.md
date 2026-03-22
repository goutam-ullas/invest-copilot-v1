# Signal Gap Analysis — Dawo vs Leading Equity Funds

_Last updated: 2026-03-22_

## Coverage Summary

Dawo currently covers ~40% of the signals used by top equity funds (Bridgewater, Renaissance, Point72, Citadel). The biggest gap is forward-looking data (blocked by Finnhub free tier).

---

## Gap Matrix

| Signal Category | What Top Funds Use | What Dawo Has | Gap |
|---|---|---|---|
| **Valuation** | Forward PE, EV/EBITDA, PEG, FCF yield, DCF, reverse DCF, sum-of-parts, residual income | PE, PS, EV/EBITDA, FCF yield, DCF-lite | Reverse DCF, sum-of-parts, residual income |
| **Earnings Quality** | Beneish M, Piotroski F, accruals ratio, cash conversion, revenue recognition flags | Beneish, Piotroski, accruals | Cash conversion ratio, deferred revenue trends |
| **Growth** | Revenue CAGR, EPS growth, NTM estimates, revision momentum, guidance vs consensus | Rev CAGR (trailing) | NTM estimates, revision momentum, guidance (blocked by Finnhub free tier) |
| **Insider/Institutional** | Insider buys/sells, 13F institutional ownership changes, short interest | Insider net buys | 13F ownership flow, short interest ratio |
| **Momentum/Technical** | 12m momentum, mean reversion, RSI, moving avg crossovers, vol regime | 12m momentum (screener) | RSI, MA crossovers, vol regime detection |
| **Macro/Factor** | Factor exposure (value, momentum, quality, size, vol), sector rotation, yield curve | Factor exposure engine exists | Yield curve, credit spreads, macro regime |
| **Sentiment/Alt Data** | News NLP sentiment, earnings call tone, social sentiment, options flow, analyst revisions | News (basic), options (empty) | Earnings call NLP, social sentiment, analyst revision scoring |
| **Risk** | VaR, CVaR, drawdown, correlation matrix, tail risk, liquidity risk | Vol, drawdown, beta | VaR/CVaR, correlation, tail risk, liquidity |
| **Comps/Relative** | Peer regression, relative valuation z-scores, sector decile ranks | Comps engine, sector medians | Z-score ranking, decile positioning |
| **ESG/Governance** | Board quality, executive comp alignment, ESG scores | None | Entire category missing |

---

## Implementation Plan

### Tier 1: Quick Wins (no paid data, pure computation)

These use data already in the database. Estimated effort: 1-2 days each.

| Signal | Data Source | Engine To Modify | Priority |
|---|---|---|---|
| RSI (14-day) | `market_price_daily` | New: `technical_signals.py` | High |
| Moving average crossovers (50/200 SMA) | `market_price_daily` | Same as above | High |
| Cash conversion ratio | `company_facts` (CFO / Net Income) | `forensic_signals.py` | High |
| Deferred revenue trend | `company_facts` (DeferredRevenue QoQ) | `forensic_signals.py` | Medium |
| VaR / CVaR (95%, 1-day) | `market_price_daily` (returns) | New: `risk_analytics.py` | High |
| Correlation matrix (portfolio) | `market_price_daily` | `portfolio_xray.py` | Medium |
| Sector decile z-scores | `screen_results` | `screener.py` | Medium |
| Relative valuation z-score | `screen_results` (pe_fwd vs sector) | `analyst.py` valuation section | Medium |

### Tier 2: Paid Data Wins ($79/mo — see paid_subscriptions.md)

| Signal | Data Source | Cost | Priority |
|---|---|---|---|
| NTM EPS/revenue estimates | Finnhub `/eps-estimate` | $50/mo (Premium) | Critical |
| Revision momentum (3m EPS revision) | Finnhub `/eps-estimate` history | Same | Critical |
| Sell-side price targets | Finnhub `/price-target` | Same | High |
| Guidance vs consensus | Finnhub `/eps-estimate` + earnings | Same | High |
| Options flow / unusual activity | Polygon options API | $29/mo (Starter) | High |
| Short interest ratio | Polygon short interest | Same | High |
| News sentiment (scored) | Polygon news with sentiment | Same | Medium |

### Tier 3: Advanced (custom pipelines, higher effort)

| Signal | Approach | Effort | Priority |
|---|---|---|---|
| Earnings call NLP tone | Whisper transcription + Claude sentiment | 3-5 days | Medium |
| Social sentiment | Reddit/Twitter API + sentiment model | 3-5 days | Low |
| 13F institutional ownership flow | SEC EDGAR 13F filings (free) | 2-3 days | Medium |
| Reverse DCF (implied growth rate) | Pure computation from price + FCF | 1 day | High |
| Residual income model | Pure computation from ROE + cost of equity | 1 day | Medium |
| Yield curve / credit spreads | FRED API (free) | 1-2 days | Low |
| Macro regime detection | FRED + VIX + yield curve | 2-3 days | Low |
| ESG scores | MSCI ESG or Sustainalytics (expensive) | N/A | Low |

---

## Impact on Holistic Eval Score

| Implementation | Estimated Score Impact |
|---|---|
| Current state | ~35-45/100 |
| + Tier 1 (quick wins) | ~45-55/100 |
| + Tier 2 (paid data, $79/mo) | ~65-75/100 |
| + Tier 3 (advanced pipelines) | ~80-90/100 |
| Professional fund grade | 90-100/100 |

---

## Recommended Sequence

1. **Now**: Implement Tier 1 quick wins (RSI, MA crossovers, cash conversion, VaR) — free, 3-4 days
2. **Next**: Subscribe Finnhub Premium ($50/mo) — unlocks all growth/forward signals
3. **Then**: Subscribe Polygon ($29/mo) — unlocks options, short interest, news sentiment
4. **Later**: Build Tier 3 pipelines as user base grows
