# Roadmap

*Last updated: 2026-04-05*

---

## Current State

- **Backend**: 90+ engines, 77 test files, 80 migrations, 1264 tests passing. 15 analyst signals per stock. ETF verdict engine (LLM for equity ETFs, rule-based for bond/cash/alt). Debate agent, forward models, thesis management, earnings engine, portfolio intelligence — all complete and running in production on Fly.io.
- **Analysis pipeline**: Full adversarial debate (bull/bear/arbitrator) for ALL symbols. Event-driven refresh when material events occur (earnings, price moves, filings, estimate revisions, rating changes). Sector-aware quant briefing with EBIT proxy labeling.
- **Frontend**: Screen-based layout (Portfolio, Analysis, Research) with CopilotPanel + ActionsPanel. Streaming chat with Dawo. Deployed on Vercel.
- **Pricing**: 2-tier (Starter/Pro at $19/mo) with usage tracking, rate limiting, and "show don't hide" upgrade nudges everywhere.
- **Data coverage**: S&P 500 (full), Russell 1000 (mostly), Russell 2000 (degraded). Demand-driven pipeline refreshes holdings daily.

---

## Completed Sprints

### Sprint 1 — Chat-First Foundation
- AppShell with chat + artifact panel layout
- ChatProvider with streaming, session management, keyword → artifact detection
- 5 initial artifact cards (Portfolio Summary, Stock Research, Daily Brief, Portfolio Review, Contribution)
- VizPanel left sidebar with portfolio summary and navigation
- Quick actions, conversation history, CSV portfolio upload via drag-and-drop
- Broker connect (Plaid + Schwab OAuth)

### Sprint 2 — Multi-Asset UI + Automation Engines
**Frontend:**
- GoalCard, ActionQueueCard, deep research tabs in StockResearchCard
- VizPanel enrichment (alerts, portfolio metrics, top ideas)
- Landing page consolidation, pricing page redesign

**Backend:**
- Action loop engine (buy/sell/rebalance recommendations with urgency scoring)
- Portfolio new-money allocator (contribution-first recommendations)
- Investment goals engine (goal tracking, retirement planning)
- Portfolio X-ray enhancements (geography, themes, drift detection, ETF breakdown)
- ETF reference table (metadata for X-ray decomposition)
- Advisor insights engine (proactive daily alerts)
- 7 CI test failures fixed (monkeypatch chain for migrations runner)

### Sprint 3 — Panels-First Layout Inversion
- Layout flipped to screen-based: CopilotPanel (left) + Content Zone (center) + ActionsPanel (right)
- Hash routing: `#` = Portfolio, `#strategy` = Analysis, `#research` = Research
- SlideOver system for Research, HoldingDetail, BrokerConnect, GoalForm
- CsvUploadModal for holdings + transaction history import

### Sprint 4 — Data Quality + Symbol Lifecycle ✅
- Forensic cap on conviction (high Beneish → max HOLD)
- Evidence floor (insufficient data → NEUTRAL, not confident BUY)
- Centralized symbol enrichment layer (single source of truth for per-symbol metadata)
- Factor profile scoring with proper beta + fundamentals fallback
- Deep analysis quota tightening — plugged all Starter leakage holes

### Sprint 5 — Billing + Plan Gating ✅
- user_subscriptions table + billing engine (Stripe integration)
- Plan gating middleware (route-level tier checks, `require_plan("pro")`)
- UpgradeGate component (blur+modal with 30+ feature definitions)
- Unified symbol lifecycle (INDEXED→TRACKED→COVERED→DEEP_COVERED) replacing 3 overlapping systems
- "Show don't hide" upgrade nudges everywhere — blurred previews, lock icons, upgrade CTAs
- Deep coverage column visible for all users (lock icons for Starter, toggles for Pro)
- StockResearchCard DeepSections detect 403 → "Available on Pro plan" instead of error

### Sprint 6 — ETF Verdicts ✅
- ETF verdict engine: LLM verdicts (Haiku) for equity ETFs, rule-based for bond/cash/alt ETFs
- Analyst routing: ETFs detected via classify_asset_type() before eligibility check, routed to verdict engine
- Verdicts persist to analyst_research (unified research cards) + etf_analysis (verdict columns)
- Routes: GET /etf-verdict/{symbol}, POST /ops/etf-verdict/run
- Pipeline cap audit: raised 10 caps across scheduler, analyst, routes, coverage_slots

---

## Pending Sprints

### Sprint 7 — Polish for Pilot
**Goal**: First 10 paying users

**Backend:**
- [ ] Surface advisor insights in current UI (backend generates daily insights — earnings, thesis changes, portfolio pulse — but orphaned TodayScreen/DailyBriefCard are not in current layout; need to integrate into AnalysisTerminal or PortfolioScreen)

**Frontend:**
- [ ] Chat streaming quality (typing indicator, error retry)
- [ ] Mobile UX polish (responsive cards, touch interactions)
- [ ] Error states and loading skeletons across all cards
- [ ] First-run guided experience

### Sprint 8 — Fund Manager Plan
**Goal**: $299/mo professional tier

**Backend:**
- [ ] Multi-portfolio support (client portfolios)
- [ ] Bulk research (analyze 50+ stocks in batch)
- [ ] Custom screening criteria per user
- [ ] Team seats (5-seat plan with shared coverage)
- [ ] API access for programmatic research

**Frontend:**
- [ ] Client portfolio dashboard
- [ ] Export to PDF/CSV
- [ ] Team management UI

---

## Long-Term Vision

### Horizon 1 — Portfolio Decision Layer (now → 3 months)
Self-directed investors get portfolio intelligence + new-money allocation. Ship Sprints 4–6, acquire first 100 users. Success: users identify non-obvious insights and act on contribution recommendations.

### Horizon 2 — Fund Manager OS (6–12 months)
Professional tier with multi-portfolio, bulk research, API access, team seats, white-label reports. Target: 20 fund manager accounts.

### Horizon 3 — Category Leadership (12–18 months)
Alternative data integration (satellite, job postings), advanced debate agent, India region (NSE/BSE), real-time thesis updates on material 8-K filings, learned confidence model, portfolio optimizer.

### Horizon 4 — Investment Network (18+ months)
Fund managers raise capital from investors on-platform. Requires: 50+ verified fund managers, FCA/SEC regulatory framework, custody/settlement partner. Platform fee on AUM raised.

---

## Non-Goals

- Stock picks as the core product (research supports portfolio decisions)
- Buy/sell price targets as primary output
- Broad AI advisor / open-ended chatbot as the main product
- Day trading signals or technical analysis
- Cryptocurrency coverage
- Trading automation
- Social/community features
- Daily news / market recap product
- Alert spam
- Premature network/marketplace features before regulatory framework
