# Architecture

## System Overview

```
Browser ──► Next.js (Vercel) ──► FastAPI (Fly.io) ──► Neon PostgreSQL
                │                      │
                │ SSE streaming        ├── Scheduler (APScheduler, 13 jobs)
                │                      ├── 62+ engines (7 phases)
                │                      └── LLM (Claude / GPT-4o)
                │
                └── Supabase Auth
```

Data flows asynchronously: shared engines run on a schedule (Fly scheduler process), persist to Neon Postgres, and are consumed at query time. LLM calls happen inside analyst and debate runs.

---

## Frontend Architecture (Panels-First)

The layout puts artifact cards center stage with chat as a secondary right drawer.

```
Desktop (3-column grid):
┌──────────┬──────────────────────────────┬────────────┐
│ VizPanel │       CardStage (1fr)        │ ChatDrawer │
│  (240px) │  ┌──────────────────────┐    │  (360px,   │
│          │  │ TabBar: Portfolio|Brief│   │ collapsible│
│ Nav +    │  ├──────────────────────┤    │  to 40px)  │
│ summary  │  │                      │    │            │
│ data     │  │   Artifact Card      │    │  Messages  │
│          │  │   (full width)       │    │  + input   │
└──────────┴──┴──────────────────────┴────┴────────────┘

Mobile:
┌──────────────────────────────┐
│         CardStage            │  ← full width, primary
│     (active artifact card)   │
├──────────────────────────────┤
│ Portfolio | Brief | Review | Chat │  ← bottom tab bar
└──────────────────────────────┘
```

### Key Frontend Components

| Component | File | Purpose |
|---|---|---|
| AppShell | `components/layout/AppShell.tsx` | 3-column grid layout, resize handles |
| CardStage | `components/layout/CardStage.tsx` | Tab bar + ArtifactPanel wrapper |
| MobileTabBar | `components/layout/MobileTabBar.tsx` | Fixed bottom bar for mobile |
| ChatShell | `components/chat/ChatShell.tsx` | Chat messages + input (right drawer) |
| ArtifactPanel | `components/chat/ArtifactPanel.tsx` | Routes artifact type → card component |
| VizPanel | `components/dashboard/VizPanel.tsx` | Left nav with portfolio summary, alerts, ideas |
| TopBar | `components/layout/TopBar.tsx` | Logo, sidebar/viz/chat toggles, account menu |
| ChatProvider | `providers/ChatProvider.tsx` | Chat state, streaming, artifact tracking |

### Artifact Cards (8 types)

| Card | Component | API |
|---|---|---|
| Portfolio Summary | `PortfolioSummaryCard` | `portfolioMetrics()` + `portfolioEnrichedHoldings()` |
| Stock Research | `StockResearchCard` | `analystResearch(symbol)` |
| Daily Pulse | `DailyBriefCard` | `advisorInsights()` (threshold-based alerts) |
| Portfolio Review | `PortfolioReviewCard` | `portfolioReview()` |
| Contribution | `ContributionCard` | `portfolioNewMoney()` |
| Goals | `GoalCard` | `investmentGoals()` |
| Action Queue | `ActionQueueCard` | `actionItems()` |
| Broker Connect | `BrokerConnectCard` | Plaid / Schwab OAuth |

### State Flow

```
User action (tab click, VizPanel click, quick action, chat keyword)
  → setArtifact({ type, symbol? })
    → CardStage re-renders active card
    → recentArtifacts updated (tab bar)

Chat message
  → sendMessage(text)
    → keyword detection → setArtifact() (if stock/portfolio/brief detected)
    → streamAdvisorMessage() → SSE tokens → assistant message
```

---

## Agent Layer

| Agent | Role | Code |
|---|---|---|
| **Dawo** (Consumer Advisor) | Answers user questions via chat, portfolio-aware | `advisor.py`, SSE streaming |
| **Analyst Agent** | Deep equity research (15 signals, LLM synthesis) | `analyst.py` (5,000 LOC) |
| **Debate Agent** | Bull/bear thesis challenge for active_coverage | `debate_agent.py` |
| **Data Agent** | SEC EDGAR ingestion, market data sync | `docloader.py`, `backfill.py` |

---

## Research Engine Pipeline

All engines follow the same pattern: batch entry point returns `{"ok": bool, ...}`, per-symbol fetch returns `dict | None`. All guarded by env-var feature flags with safe defaults.

### Phase 1 — Data Foundation
| Engine | File | DB Table | Schedule |
|---|---|---|---|
| Consensus (EPS estimates, targets) | `consensus_engine.py` | `consensus_estimates`, `earnings_actuals` | Daily 06:00 UTC |
| Forensic Signals (Beneish, Piotroski) | `forensic_signals.py` | `forensic_signals` | Sunday 04:00 UTC |
| Insider Engine (SEC Form 4) | `insider_engine.py` | `insider_signals`, `insider_transactions` | Daily 07:00 UTC |

### Phase 2 — Coverage + Comps
| Engine | File | DB Table | Schedule |
|---|---|---|---|
| Coverage Universe (tiers: discovery/watching/active_coverage) | `coverage_manager.py` | `coverage_universe` | User-managed |
| Comps Engine (peer multiples, regression) | `comps_engine.py` | `comps_results` | Sunday 05:00 UTC |

### Phase 3 — Forward Model + Thesis
| Engine | File | DB Table | Schedule |
|---|---|---|---|
| Forward Model (3-scenario DCF, WACC) | `forward_model.py` | `forward_models` | Sunday 06:00 UTC |
| Thesis Manager (living thesis, versioned) | `thesis_manager.py` | `thesis_versions`, `thesis_updates` | After analyst runs |

### Phase 4 — Earnings Engine
| Engine | File | DB Table | Schedule |
|---|---|---|---|
| Earnings Engine (preview + review) | `earnings_engine.py` | `earnings_calendar`, `earnings_events` | Daily 07:00 / 08:00 |

### Phase 5 — Catalysts + Events
| Engine | File | DB Table | Schedule |
|---|---|---|---|
| Catalyst Engine (SEC filing text) | `catalyst_engine.py` | `catalyst_events` | After analyst runs |
| Event Monitor (EDGAR poll, price moves) | `event_monitor.py` | `market_events` | Every 15 min |

### Phase 6 — Portfolio Intelligence
| Engine | File | DB Table | Schedule |
|---|---|---|---|
| Factor Exposure (beta, size, value, momentum) | `factor_exposure.py` | `portfolio_factor_exposure` | Sunday 03:00 UTC |
| Risk Budget (conviction-weighted sizing) | `risk_budget.py` | `user_recommendations` | After recommendations |
| Attribution (Brinson-Hood-Beebower) | `attribution.py` | `performance_attribution` | Sunday 08:00 UTC |

### Phase 7 — Agent Evolution
| Engine | File | DB Table | Schedule |
|---|---|---|---|
| Debate Agent (bull/bear/adjudicator) | `debate_agent.py` | (in `analyst_research`) | During analyst runs |
| Knowledge Base (per-company memory) | `knowledge_base.py` | `company_knowledge` | During analyst + earnings |
| Short Book (inverted screener signals) | `short_book.py` | `user_recommendations` | Sunday 07:00 UTC |

### User-Scoped Engines (Core Product)
| Engine | File | Purpose |
|---|---|---|
| Portfolio X-Ray | `portfolio_xray.py` | True exposure: sector/geography/theme, ETF decomposition, HHI, risk flags |
| Portfolio Review | `portfolio_review.py` | What needs attention: severity/urgency scoring, contribution-first actions, explanation layer |
| New Money Allocator | `portfolio_new_money.py` | Where contributions should go: impact-weighted allocation, rationale/tradeoff per suggestion |
| Action Loop | `action_loop.py` | Persistent action items: dedup, Done/Skip tracking, broker sync auto-detection |
| Advisor Insights | `advisor_insights.py` | Daily pulse: (1) portfolio status, (2) portfolio-relevant events, (3) market context that matters to holdings |
| Investment Goals | `investment_goals.py` | Goal tracking, retirement planning, bond carve-out for near-term goals |
| User Rankings | `user_rankings.py` | Personalized screener rankings per methodology |

### Explanation Layer Pattern

All user-facing engines follow a consistent explanation pattern. Every attention item or recommendation includes:

| Field | Purpose | Example |
|---|---|---|
| `explanation` | Why this is flagged | "AAPL is 22% of your portfolio — extreme single-stock concentration" |
| `if_act` | What improves if user acts | "Directing contributions to a broad index dilutes concentration over time" |
| `if_ignore` | What stays at risk | "A 20% drawdown in AAPL would cost 4.4% of total portfolio value" |
| `assumptions` | What this analysis assumes | "Assumes no planned sale of AAPL for tax reasons" |
| `uncertainty` | Confidence level | "low" / "medium" |
| `tradeoff` | Cost of acting | "Broad index has lower growth potential than concentrated tech" |

### Simplicity-First Output Pattern

Cards follow a consistent structure to minimize cognitive load:
- **1 summary**: Overall status ("all clear" / "needs attention" / "optimizations available")
- **3-5 findings**: Attention items ranked by severity, with expandable detail
- **1-3 actions**: Priority-ranked, contribution-first, with "no action needed" as a valid output
- Max 5 actions, max 7 attention items — enforced at the engine level

---

## Analyst Signal Pipeline (15 signals per stock)

| Signal | Source |
|---|---|
| revenue_trend | LLM (SEC filings evidence) |
| profitability_fcf | LLM (SEC filings evidence) |
| balance_sheet | LLM (SEC filings evidence) |
| guidance_outlook | LLM (SEC filings evidence) |
| competitive_growth | Screener vs sector median |
| estimate_revision_signal | Finnhub earnings quality |
| forward_estimate_signal | Finnhub EPS estimates |
| earnings_accrual_signal | SEC XBRL (CFO/NI) |
| interest_coverage_signal | SEC XBRL (EBIT/interest) |
| working_capital_signal | SEC XBRL (DSO/DIO) |
| price_momentum_signal | Market price history (3m) |
| analyst_revision_signal | Finnhub upgrade/downgrade |
| insider_sentiment_signal | Finnhub MSPR |
| short_interest_signal | Finnhub short float |
| options_flow_signal | Polygon options snapshot |

Scoring: `composite = 0.50 * quality + 0.30 * valuation + 0.20 * risk`
Conviction: `0.6 * quality_score + 0.4 * data_quality_score` + diversity bonus.

For `active_coverage` symbols: Debate Agent runs (bull → bear → adjudicator), may override thesis/conviction.

---

## Data Flow

```
Daily (scheduler):
  SEC EDGAR → company_facts, company_docs
  Market Data → market_price_daily
  Screener → screen_results, screen_scores (2,000+ stocks)
  Analyst → analyst_rankings (top 50 symbols)
  Consensus → consensus_estimates, earnings_actuals
  Forensic → forensic_signals
  Insider → insider_signals

Weekly (Sunday):
  Comps → comps_results
  Forward Model → forward_models (active_coverage)
  Factor Exposure → portfolio_factor_exposure
  Attribution → performance_attribution
  Short Book → user_recommendations (SELL)

Per-user (on demand):
  User rankings → user_screener_rankings
  Portfolio sync → portfolio_holdings
  Advisor chat → streaming SSE response
  Coverage mgmt → coverage_universe
```

---

## Holistic Eval System

Five weighted dimensions → 0–100 score → 5 launch gates:

| Dimension | Weight |
|---|---|
| Portfolio Outcomes | 30% |
| Signal Alpha | 25% |
| Output Quality | 20% |
| System Health | 15% |
| Coverage & Data | 10% |

Launch Gates: G1 (conviction ≥ 50%), G2 (data freshness ≥ 90%), G3 (narrative grounding ≥ 80%), G4 (API p95 < 3s), G5 (scheduler zero failures 24h).

---

## Infrastructure

| Component | Host | Config |
|---|---|---|
| API (FastAPI) | Fly.io `api-morning-silence-6501` | 2 app instances |
| Worker | Fly.io (process group `worker`) | 2 instances |
| Scheduler | Fly.io (process group `scheduler`) | 1 instance |
| Database | Neon PostgreSQL | `NEON_CONN_STR` |
| Frontend | Vercel | `apps/web` |

Migrations run automatically via Fly `release_command` on each deploy.
