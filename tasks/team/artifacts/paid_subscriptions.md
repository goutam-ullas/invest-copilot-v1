# Paid Subscriptions — Data Pipeline Requirements

_Last updated: 2026-03-22_

## Current State

Most data pipelines have stop-gap fixes using free-tier APIs (Finnhub basic-financials, SEC EDGAR gov, Stooq). The product works but with degraded quality: trailing multiples instead of forward estimates, missing momentum/beta signals, and systematically biased valuation (mostly NEGATIVE ideas because growth stocks look overvalued vs trailing sector medians).

---

## Subscriptions Needed

| # | Service | What It Unlocks | Current Gap | Price | Priority |
|---|---------|----------------|-------------|-------|----------|
| **1** | **Finnhub Premium** | Forward EPS estimates, price targets, revenue estimates | Consensus engine returns 403 on `/eps-estimate` and `/price-target` → no forward multiples → valuation anchors use trailing multiples → systematic overvaluation of growth stocks → mostly NEGATIVE ideas | **$50/mo** (Starter) or **$250/mo** (Professional) | **Critical** |
| **2** | **Polygon Starter** | Reliable daily OHLCV history, options flow, news sentiment | `market_price_daily` table is sparse → no momentum signal, no beta from history, no 52w high/low from history, TWR can't compute | **$29/mo** (Starter) or **$79/mo** (Developer) | **High** |
| **3** | **Anthropic Claude API** | LLM synthesis for analyst, debate agent, thesis generation | Already paid and working, but usage scales with analyst runs. ~$0.02-0.05 per symbol analysis | **Usage-based** (~$30-100/mo at current volume) | **Already active** |
| **4** | **Plaid** | Broker sync for all 10,000+ institutions (IBKR, Fidelity, Vanguard, E*Trade) | Users can connect but production access requires paid plan. Sandbox works for testing | **$0/mo** base + **per-user fees** (negotiated) | **High** |
| **5** | **Supabase** | Auth, user management | Free tier works for now (50K MAU), paid needed at scale | **$25/mo** (Pro) | **Low** |
| **6** | **Neon PostgreSQL** | Primary database | Free tier works (0.5 GB), paid needed for data growth | **$19/mo** (Launch) | **Low** |
| **7** | **sec-api.com** | Structured SEC filing search | Already has key, works. Free tier may have limits | **$0-49/mo** depending on volume | **Already active** |

---

## What Each Unlocks in the Product

### Finnhub Premium ($50/mo) — fixes the biggest problem

- Forward PE, revenue estimates → proper valuation anchors → POSITIVE ideas appear
- Price targets from sell-side → `sell_side_consensus` signal works
- Earnings calendar with estimates → earnings preview engine works
- Guidance data → "Insufficient data" label disappears
- **Engines unblocked**: `consensus_engine`, `forward_model`, `earnings_engine`

### Polygon Starter ($29/mo) — fixes secondary gaps

- Daily price history → momentum signal, beta, 52w range all computed from real data
- Options flow → options-based sentiment signal in analyst
- News with sentiment → news sentiment signal in analyst
- TWR/MWR performance → requires daily position snapshots
- **Engines unblocked**: `market_price_daily` ingestion, `portfolio_performance` (TWR/MWR), options flow signal

### Plaid (per-user fees) — core to the product promise

- Production broker sync for IBKR, Fidelity, Vanguard, E*Trade, and 10,000+ institutions
- Currently sandbox-only; production requires Plaid partnership agreement
- **Engines unblocked**: `broker_auto_sync` scheduler job, real-time position updates

---

## Minimum Viable Spend

| Scenario | Monthly Cost | What Works |
|----------|-------------|------------|
| **Free only** (current) | $0 data + ~$50 LLM | Basic research with trailing multiples, Finnhub basic-financials fallback, SEC filings. Most ideas show NEUTRAL/NEGATIVE |
| **Minimum paid** | ~$80/mo ($50 Finnhub + $29 Polygon) | Forward estimates, proper valuations, POSITIVE ideas, momentum, full price history, options flow |
| **Full stack** | ~$150/mo (above + Plaid + Supabase Pro) | Everything above + production broker sync + auth at scale |

---

## Recommendation

Finnhub Premium ($50/mo) alone fixes **70%** of the data gaps. Add Polygon ($29/mo) for the remaining **30%**. Total **$79/mo** gets the product to a fully functional state with real forward-looking valuations, momentum signals, and balanced POSITIVE/NEGATIVE/NEUTRAL idea distribution.

---

## All APIs Currently Integrated (Reference)

| API | Purpose | Tier | Env Var | Status |
|---|---|---|---|---|
| Finnhub | Market data, quotes, fundamentals | Free (basic-financials only) | `FINNHUB_API_KEY` | Active, limited |
| Polygon | Options, news, OHLC, sentiment | Not subscribed | `POLYGON_API_KEY` | Key present, unused |
| SEC EDGAR (gov) | Filings, 10-K/10-Q/8-K | Free | None | Active |
| SEC EDGAR (API) | Filings via sec-api.com | Paid | `SEC_API_KEY` | Active |
| Alpha Vantage | Quotes fallback | Free | `ALPHAVANTAGE_API_KEY` | Active |
| Stooq | Quotes, price history | Free | None | Active |
| MarketAux | News aggregation | Free tier | `MARKETAUX_API_TOKEN` | Active |
| yfinance | Quote/data fallback | Free | None | Active (fallback) |
| Anthropic Claude | LLM synthesis | Paid (usage) | `ANTHROPIC_API_KEY` | Active |
| OpenAI | LLM fallback | Paid (usage) | `OPENAI_API_KEY` | Active (fallback) |
| Plaid | Investment data sync | Sandbox only | `PLAID_CLIENT_ID/SECRET` | Gated |
| Schwab | Account/positions | Free (OAuth) | `SCHWAB_CLIENT_ID/SECRET` | Gated |
| IBKR | Account/positions | Free (local API) | `IBKR_HOST/PORT` | Gated |
| Supabase | Auth/JWT | Free tier | `SUPABASE_URL` | Active |
| Neon | Database (PostgreSQL) | Free tier | `NEON_CONN_STR` | Active |
| Stripe | Billing/subscriptions | Paid (fees) | `STRIPE_SECRET_KEY` | Active |
| AWS S3 | Document storage | Paid | `DOCLOADER_S3_*` | Gated |
| FMP | Financial data (legacy) | Paid | `FMP_API_KEY` | Minimal |
| BEA | Macro data (legacy) | Free | `BEA_API_KEY` | Minimal |
