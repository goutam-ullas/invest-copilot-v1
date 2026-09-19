# Dawo — Capabilities & Feature Tree

> Internal reference document. Structured inventory of all Dawo capabilities, organized as a 3-layer hierarchy mapped to pricing tiers.

**Last updated**: 2026-04-17

---

## Capability Areas

Dawo's features are organized into **5 capability areas** that answer "what can Dawo do?":

| # | Area | One-liner | Primary Screen |
|---|---|---|---|
| 1 | **Track** | See your portfolio clearly | Portfolio |
| 2 | **Analyze** | Understand what's happening | Analysis |
| 3 | **Research** | Deep-dive any stock | Research + SlideOver |
| 4 | **Plan** | Compare research paths you choose to test | Research Paths Panel |
| 5 | **Ask** | Talk to Dawo about anything | Copilot Panel |

### Tier Boundary Principle

> **Starter = Visibility.** See your portfolio clearly and get basic AI intelligence.
> **Pro = Intelligence + Planning.** Full analytical depth, tax-cost maps, and unlimited AI access.

- **Track** is mostly free (the hook — users see value in their portfolio data)
- **Analyze** has free basics + blurred Pro previews (users see deeper analysis exists)
- **Research** is the conversion lever (1 free taste/day, then paywall)
- **Plan** is mostly Pro (tax-cost maps and scenario paths are the paid differentiator)
- **Ask** has a free taste (3 msgs/day) then converts

---

## 1. TRACK — "See your portfolio clearly"

*Primary screen: Portfolio*

| Feature | Description | Starter | Pro |
|---|---|---|---|
| **Portfolio Dashboard** | Total value, day change, unrealized P&L, position count | Yes | Yes |
| **Holdings Table** | All positions with price, weight, P&L, cost basis | Yes | Yes |
| **Import & Sync** | CSV upload (holdings + transactions), SnapTrade read-only broker connection | Yes | Yes |
| **Sector & Asset Breakdown** | Pie charts for sector, asset class, geography | Yes | Yes |
| **Performance Chart** | Historical performance with configurable windows, benchmark overlay | Yes | Yes |
| **Concentration Flags** | Alerts for over-concentrated positions | Yes | Yes |
| **ETF X-Ray** | See-through ETF holdings to find hidden overlaps | Blurred preview | Yes |

### Sub-features

**Performance Chart**: Windows (1W, 1M, 3M, 6M, YTD, 1Y, ALL), chart modes (line, area), benchmark overlays (S&P 500, QQQ, custom), key metrics display (total return, alpha, Sharpe, max drawdown).

**Import & Sync**: Two CSV modes (holdings snapshot, transaction history with automatic cost basis calculation), SnapTrade read-only broker connection.

---

## 2. ANALYZE — "Understand what's happening"

*Primary screen: Analysis*

| Feature | Description | Starter | Pro |
|---|---|---|---|
| **Exposure Dashboard** | Position weights, sector tilts, basic metrics | Yes | Yes |
| **Earnings Calendar** | Upcoming earnings dates for holdings | Yes | Yes |
| **Portfolio Alerts** | Events affecting your portfolio (earnings, forensic flags, thesis changes) | Count only ("3 items") | Full detail |
| **Risk Analytics** | VaR, CVaR, drawdown, volatility, correlation matrix, stress tests | Blurred preview | Yes |
| **Factor Exposure** | Style factor analysis (value, growth, quality, momentum) | Blurred preview | Yes |
| **Performance Attribution** | What drove your gains/losses, factor-based attribution | Blurred preview | Yes |
| **Portfolio Review** | AI-generated attention items + opportunities (rebalancing, ETF strategy) | Blurred preview | Yes |

### Sub-features

**Risk Analytics**: 1-day VaR (95%/99%), CVaR, max drawdown, rolling volatility, correlation matrix, beta, up/down capture ratios, stress test scenarios (2008 Financial Crisis, COVID Crash, Rate Shock, Tech Selloff, Stagflation).

**Portfolio Review**: Attention items (overweight positions, forensic flags, earnings approaching), Opportunities (rebalancing suggestions, ETF consolidation, sector tilt corrections).

---

## 3. RESEARCH — "Deep-dive any stock"

*Primary screen: Research + SlideOver cards*

| Feature | Description | Starter | Pro |
|---|---|---|---|
| **Stock Read** | Sourced drivers, price-needs, scenario range, evidence, and watches | 1/day | Unlimited |
| **Adversarial Stress** | Every Lead Analyst run executes an adversarial-challenge tool + stress scenarios + scorecard gate before finalizing the read | Yes | Yes |
| **Key Signals** | PE, momentum, RSI, basic technicals (3 signals per lookup) | 1/day | Unlimited, all signals |
| **Forensic Check** | Beneish M-score, Piotroski F-score, accruals, earnings quality | No | Yes |
| **Valuation Deep Dive** | DCF, reverse DCF, FCF yield, sector comparables, forward model | No | Yes |
| **Sell-Side Consensus** | Analyst ratings, price targets, upgrades/downgrades | No | Yes |
| **Management Sentiment** | SEC filing NLP — management tone, guidance direction, key themes | No | Yes |
| **Insider & Institutional** | Form 4 net buys, 13F institutional flow, top holders | No | Yes |
| **Peer Comparison** | Comparable companies with relative valuation metrics | No | Yes |
| **Living Thesis** | Evolving bull/bear case that updates with new data | No | Yes |
| **Daily Stock Ideas** | AI-scored names to examine from screened universe | Top 3 | All with evidence scores |

### Sub-features

**Forensic Check**: Beneish M-score (8 components: DSRI, GMI, AQI, SGI, DEPI, SGAI, LVGI, TATA), Piotroski F-score (9 components), accruals ratio, cash conversion, receivables flag, inventory flag, goodwill/intangibles ratio, dilution check.

**Valuation Deep Dive**: Sector PE/PS/EV-EBITDA medians, reverse DCF (implied growth), FCF yield, forward model with bull/base/bear scenarios, intrinsic value range.

**Living Thesis**: Auto-generated and evolving investment thesis per stock. Lead Analyst continuously refreshes the thesis on material events (earnings, filings, ≥10% price moves, estimate revisions, rating changes). Tracks bull case, bear case, key catalysts, and evidence changes over time.

---

## 4. PLAN — "Compare research paths you choose to test"

*Primary screen: Research Paths Panel (right sidebar)*

| Feature | Description | Starter | Pro |
|---|---|---|---|
| **Trade Simulator** | What-if analysis for adding/removing positions | No | Yes |
| **New-Money Allocator** | Personalized allocation for new contributions based on goals + gaps | No | Yes |
| **Research Paths** | Prioritized paths to examine (rebalance, tax-cost map, etc.) | No | Yes |
| **Natural Language Screener** | Search 2,500+ stocks with plain English queries | No | Yes |
| **Tax Intelligence** | Tax-loss harvesting candidates, wash sale detection, liability estimate | No | Yes |
| **Deep Coverage Toggles** | Pin stocks for continuous deep monitoring | 1 auto (top holding) | All + 75 pins |
| **Investment Goals** | Set target allocation and risk tolerance so research paths use the right context | Yes | Yes |

### Sub-features

**Trade Simulator**: Add/remove position, adjust weight, see impact on sector exposure + risk metrics + expected return, before/after comparison bars.

**Tax Intelligence**: Capital gains/losses tracking, tax-loss harvesting candidates, wash sale detection, estimated tax liability, tax-lot optimization.

**Natural Language Screener**: Plain English queries ("high growth tech stocks under $50B market cap with strong cash flow") search across 2,500+ scored stocks with filters across value, growth, quality, and momentum factors.

---

## 5. ASK — "Talk to Dawo about anything"

*Primary screen: Copilot Panel (left sidebar)*

| Feature | Description | Starter | Pro |
|---|---|---|---|
| **AI Chat** | Natural language conversation about portfolio and markets | 3 msgs/day | Unlimited |
| **Portfolio-Aware Answers** | Dawo knows your holdings, performance, and goals | Yes (within limit) | Yes |
| **Deep Research Tools** | Chat can trigger forensic checks, valuation dives, peer comparisons | Upgrade prompt | Yes |
| **Artifact Cards** | Research results appear as interactive cards in SlideOver | Yes (within limit) | Yes |
| **Quick Prompts** | Pre-built buttons for common queries (portfolio review, price assumptions, tax-cost map, etc.) | Yes (within limit) | Yes |

### Sub-features

**Deep Research Tools (via chat)**: `forensic_check`, `valuation_deep_dive`, `peer_comparison` — triggered by LLM tool-use or keyword matching in conversation. Starter users get an upgrade prompt instead of results.

**Artifact Cards**: Stock research cards, contribution allocation cards, simulation results — all rendered as interactive SlideOver panels triggered from chat responses.

---

## Pricing Tiers

| | Starter (Free) | Pro ($19/mo or $149/yr) | Advisor (Coming Soon) |
|---|---|---|---|
| Portfolio import (CSV + brokers) | Yes | Yes | Yes |
| Holdings, P&L, sectors, performance | Yes | Yes | Yes |
| Concentration flags | Yes | Yes | Yes |
| AI chat | 3/day | Unlimited | Unlimited |
| Stock research | 1/day (price-needs + 3 signals) | Unlimited (full depth) | Unlimited |
| Daily stock ideas | Top 3 | All with evidence scores | All |
| Risk analytics & stress tests | Blurred preview | Yes | Yes |
| Portfolio review & actions | Blurred preview | Yes | Yes |
| Trade simulator & screener | No | Yes | Yes |
| Deep research (forensic, valuation, insider, thesis) | No | Yes | Yes |
| New-money allocator & tax intelligence | No | Yes | Yes |
| ETF X-Ray | Blurred preview | Yes | Yes |
| Deep coverage slots | 1 (auto) | All + 75 pins | 200+ |
| Client portfolios | 1 | 1 | 25 |
| Broker connections | 1 | 1 | 10 |
| Team seats | — | — | 3 |

---

## Analysis Coverage

**All symbols get the same deep analysis** — Lead Analyst (agentic Sonnet 4 loop via `lead_analyst.py`) with **13 tools** and a mandatory 6-step scorecard sequence. There is no tiered analysis depth. Every stock in the eligible universe (~100 holdings + top screener symbols) receives the same quality of research.

**What the analysis produces** (post-Phase 1–6.1 forward-looking pipeline, shipped 2026-04-18):
- **Read status** (model above price / near model range / model below price) + **evidence score** (0–100), gated by a 6-dimension scorecard vote
- **Variant perception** — what consensus misses, with peer-analog citations and reverse-DCF gap calls
- **Risk/reward ratio** — bull upside ÷ bear downside vs. current price
- **Time to catalyst** — days to next material event (earnings, regulatory decision, product launch)
- **Aggregate DCF + segment-level DCF** (sum-of-parts via `segment_model`, auto-seeded from FMP segment revenues for ~94% of the universe)
- **Reverse DCF** — market-implied 5y growth rate with consensus comparison
- **Tornado sensitivity** — ranks which assumption moves model-implied value most
- **Probability-weighted scenarios** — bull/base/bear weights from the assumptions researcher; produces an `expected_price`
- **Symmetric bull/bear evidence** — `bull_champion` and `adversarial_challenge` tools surface the strongest case from each side from disclosed Item 1A risks (`filing_risk_factors`) and Item 7 MD&A opportunities (`filing_opportunities`)
- **Multi-quarter guidance trajectory** — `durable_raise` / `durable_cut` patterns from 4 quarters of transcript signals layer on top of per-quarter rules

**Refresh model**: Event-driven. Symbols are re-analyzed when material events occur:
- Earnings reported
- Price moved >10%
- New SEC filing (10-K/10-Q/8-K)
- Estimate revised >5%
- Analyst rating changed

**Data refresh priority** (separate from analysis):
| Tier | Symbols | Data Refresh |
|---|---|---|
| Hot (portfolio holdings) | All user holdings | Daily (all sources) |
| Warm (watchlist + recent) | Recently researched | 3-day (consensus, price, technical) |
| Cold (screener top) | Top screener results | Weekly (consensus only) |

---

## Usage Limits

| Limit | Starter | Pro |
|---|---|---|
| Chat messages/day | 3 | Unlimited |
| Research lookups/day | 1 | Unlimited |
| Stock ideas shown | Top 3 | All scored |
| Screener access | None | Full (2,500+ stocks) |

Resets daily (UTC). Tracked in `user_daily_usage` table. Pro bypasses all limits via `is_plan_at_least()`.

---

## UpgradeGate Key Mapping

How frontend gate keys map to the capability tree:

| Gate Key | Area | Feature |
|---|---|---|
| `full_xray` | Track | ETF X-Ray |
| `portfolio_review` | Analyze | Portfolio Review + Risk Analytics |
| `factor_exposure` | Analyze | Factor Exposure |
| `attribution` | Analyze | Performance Attribution |
| `daily_pulse_full` | Analyze | Portfolio Alerts (full detail) |
| `daily_insights` | Analyze | Portfolio Alerts (duplicate — consolidate with `daily_pulse_full`) |
| `deep_research` | Research | Forensic + Valuation + Sell-Side + Sentiment |
| `research_deep` | Research | (Duplicate — consolidate with `deep_research`) |
| `research_limit` | Research | Stock Verdict (daily limit enforced) |
| `top_ideas` | Research | Daily Stock Ideas |
| `action_queue` | Plan | Research Paths |
| `new_money` | Plan | New-Money Allocator |
| `screener_full` | Plan | Natural Language Screener |
| `active_coverage` | Plan | Deep Coverage Toggles (data refresh priority) |
| `chat_limit` | Ask | AI Chat (daily limit enforced) |

**Consolidation opportunities**: `deep_research`/`research_deep` are duplicates. `daily_pulse_full`/`daily_insights` overlap. Can reduce from 16 to ~12 keys.

---

## Backend Route Gating (`require_plan("pro")`)

All these endpoints return HTTP 403 `"upgrade_required"` for Starter users:

**Portfolio routes** (`/portfolio/*`):
- `POST /portfolio/review` — AI portfolio review
- `GET /portfolio/xray` — ETF X-Ray
- `GET /portfolio/new-money` — New-money allocator
- `GET /portfolio/actions` — Research paths
- `GET /portfolio/risk-budget` — Risk analytics
- `GET /portfolio/tax/*` — All tax features (config, gains/losses, liability, harvesting, wash sales)
- `GET /portfolio/attribution` — Performance attribution
- `GET /portfolio/stress-test-all` — Stress testing

**Engine routes** (`/engines/*`):
- `GET /engines/deep-insight/{symbol}` — Deep research
- `GET /engines/deep-insights` — List deep insights
- `GET /engines/forensic/{symbol}` — Forensic signals
- `GET /engines/insider/{symbol}` — Insider signals
- `GET /engines/comps/{symbol}` — Comparable companies
- `GET /engines/forward-model/{symbol}` — Forward valuation model
- `GET /engines/thesis/{symbol}` — Living thesis
- `GET /engines/thesis-history/{symbol}` — Thesis history
- `GET /engines/portfolio-attribution` — Portfolio attribution
- `GET /engines/knowledge/{symbol}` — Deep knowledge base

Frontend detects 403 and shows upgrade CTA instead of error messages.

---

## Data Pipeline (Reference)

113 backend engines power the features above. Data flows:

```
External Sources (FMP, Polygon, SEC EDGAR, Finnhub, API Ninjas)
    → Symbol Lifecycle + Pipeline Orchestrator (daily + event-driven)
    → Data Tables: consensus, price, technical, ratings, sentiment, intraday
                   + filing_risk_factors (Item 1A, Haiku-extracted)
                   + filing_opportunities (Item 7 MD&A + Item 1, Haiku-extracted)
                   + earnings_transcript_signals (forward_guidance + analyst_endorsements,
                     4-quarter trajectory backfilled)
                   + company_segments (FMP product + geographic segmentation, ~94% coverage)
    → Assumptions Researcher (Haiku — calibrated DCF inputs + scenario_probabilities)
    → Lead Analyst Pipeline (agentic Sonnet loop, 13 tools, 6-step scorecard)
    → analyst_research (model_version='lead_analyst:v1', 7-day freshness)
    → Ideas + Research Cards + Chat
```

Key sources: FMP (estimates, ratings, fundamentals, **revenue segmentation** by product + geography), Polygon (2.3M+ daily OHLCV rows + 15-min intraday polls during market hours), SEC EDGAR (10-K Item 1A risk factors / Item 7 MD&A / Item 1 Business, 10-Q/8-K, Form 4, XBRL companyfacts), Finnhub (fallback fundamentals + earnings calendar with 90-day date range), API Ninjas (earnings transcripts, Developer tier), Claude Sonnet 4 (primary LLM — Lead Analyst), Claude Haiku (research + extraction engines), OpenAI (fallback LLM).
