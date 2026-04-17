# Roadmap

*Last updated: 2026-04-17*

---

## Current State

- **Backend**: 104 engines, 97 migrations, 126 test files, ~1,600 tests passing. ETF verdict engine (Haiku for equity ETFs, rule-based for bond/cash/alt). Forward models, thesis management, earnings engine, portfolio intelligence — all running in production on Fly.io.
- **Analysis pipeline**: **Lead Analyst v2** (agentic Sonnet 4 loop with 10 tools, 6-step scorecard gate) produces POSITIVE / NEUTRAL / NEGATIVE verdicts for all eligible symbols. Validated distribution 25/40/35. Event-driven refresh when material events occur (earnings, ≥10% price moves, new filings, estimate revisions, rating changes). Legacy `debate_agent.py` retained behind `ANALYST_ADVERSARIAL_DEBATE` as cold fallback — scheduled for removal 2026-05-13.
- **Data freshness**: 15-minute intraday price polling (`market_price_intraday`, Polygon) during market hours. All symbol-research read paths gated on `model_version='lead_analyst:v1'` + 7-day run_ts cutoff (2026-04-17).
- **Frontend**: Screen-based layout (Portfolio, Analysis, Research) with CopilotPanel + ActionsPanel. Streaming chat with Dawo. Deployed on Vercel.
- **Pricing**: 2-tier (Starter free / Pro $19/mo) with usage tracking, rate limiting, and "show don't hide" upgrade nudges everywhere.
- **Data coverage**: S&P 500 (full), Russell 1000 (mostly), Russell 2000 (degraded). Demand-driven pipeline refreshes holdings daily. Lead Analyst coverage live at 95/97 eligible symbols (98%).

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

### Sprint 7 — Lead Analyst v2 + Model-Version Gating ✅
- Lead Analyst agentic Sonnet loop (`lead_analyst.py`) with 10 tools, 6-step mandatory sequence, authoritative scorecard gate. Replaces the 3-agent debate as the primary analysis path.
- Output labels changed to POSITIVE / NEUTRAL / NEGATIVE (was BUY/HOLD/SELL). Validated distribution 25/40/35 (was 0/80/20).
- `finalize_symbol_decision` accepts `authoritative_view` / `authoritative_conviction` — stops the deterministic re-derivation that was flipping ~60% of LA verdicts. 137 historical rows backfilled from `checklist_json.debate.verdict`.
- Model-version & 7-day freshness gate on all symbol-research routes: `get_research`, `get_ideas_today`, `enrich_holdings` fallback, Opportunities pipeline.
- Retired legacy `analyst.py:v5` writes and deprecated `lead_analyst:v2` rows (45 rows backfilled to `v1`).
- Intraday price polling (`market_price_intraday`, 15-min Polygon during market hours) powering event-driven reanalysis with 4-hour dedup guard.
- Scheduler retuned: daily screener, weekly ETF verdicts, staggered 6h jobs, retention cleanup, intraday polling job.
- Health check script `check_scheduler_health.py` expanded to 12 checks (adds `la_coverage` ≥80% target and `legacy_analyst_rows` warning).
- A/B harness for Opus 4.7 vs Sonnet 4 (`scripts/ab_test_lead_analyst.py`) — decision pending run results.

---

## Pending Sprints

### Sprint 8 — Polish for Pilot
**Goal**: First 10 paying users

**Backend:**
- [ ] Surface advisor insights in current UI (backend generates daily insights — earnings, thesis changes, portfolio pulse — but orphaned TodayScreen/DailyBriefCard are not in current layout; need to integrate into AnalysisTerminal or PortfolioScreen)
- [ ] Retire `debate_agent.py` (target 2026-05-13 — 4 incident-free weeks post Lead Analyst)

**Frontend:**
- [ ] Chat streaming quality (typing indicator, error retry)
- [ ] Mobile UX polish (responsive cards, touch interactions)
- [ ] Error states and loading skeletons across all cards
- [ ] First-run guided experience

### Sprint 9 — Fund Manager Plan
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
Alternative data integration (satellite, job postings), multi-analyst committee (specialist Lead Analysts per sector), India region (NSE/BSE), real-time thesis updates on material 8-K filings, learned confidence model, portfolio optimizer.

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
