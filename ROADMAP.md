# Roadmap

*Last updated: 2026-03-21*

---

## Current State

- **Backend**: 62+ engines across 7 phases, 612+ tests passing. 15 analyst signals per stock. Debate agent, forward models, thesis management, earnings engine, portfolio intelligence — all complete and running in production on Fly.io.
- **Frontend**: Panels-first layout live. 8 artifact cards, streaming chat with Dawo, mobile-responsive with bottom tab bar. Deployed on Vercel.
- **Data coverage**: S&P 500 (full), Russell 1000 (mostly), Russell 2000 (degraded). Top 50 screened stocks get daily deep analysis.
- **Auth + Plans**: Supabase auth, 3-tier pricing (Starter / Investor / Fund Manager).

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
- Layout flipped: CardStage (center, 1fr) + ChatDrawer (right, 360px collapsible)
- CardStage with tab bar (permanent: Portfolio, Brief; dynamic: recent artifacts)
- MobileTabBar (fixed bottom: Portfolio / Brief / Review / Chat)
- Chat demoted to collapsible right drawer with "Chat with Dawo" header
- Quick actions bypass chat (open cards directly via setArtifact)
- ArtifactPanel simplified (no header/collapse — tab bar replaces it)
- TopBar updated with chat toggle button

---

## Pending Sprints

### Sprint 4 — Data Quality + Conviction Accuracy
**Goal**: Conviction accuracy ≥ 60%, data freshness ≥ 90%

**Backend:**
- [ ] Forensic cap on conviction (high Beneish → max HOLD)
- [ ] Evidence floor (insufficient data → NEUTRAL, not confident BUY)
- [ ] Sector momentum signal integration into analyst
- [ ] Consensus disagreement signal (wide estimate spread → lower conviction)
- [ ] Signal population audit (which signals are actually populated vs empty)

**Ops:**
- [ ] Data freshness monitoring dashboard
- [ ] Eval baseline measurement + improvement delta
- [ ] Alternative consensus data source (Finnhub premium replacement)

### Sprint 5 — Billing + Plan Gating
**Goal**: Monetization ready for pilot users

**Backend:**
- [ ] user_subscriptions table + billing engine
- [ ] Stripe integration (checkout, webhooks, customer portal)
- [ ] Plan gating middleware (route-level tier checks)
- [ ] Deep coverage slot limits by plan tier

**Frontend:**
- [ ] UpgradeGate component (value-led upgrade modals at tier boundaries)
- [ ] Settings page (plan management, billing info, account)
- [ ] Onboarding plan picker step

### Sprint 6 — Polish for Pilot
**Goal**: First 10 paying users

**Backend:**
- [ ] Morning brief email (daily digest via scheduler)
- [ ] Earnings countdown alerts (3 days before for held stocks)
- [ ] Thesis change notifications
- [ ] Advisor persona refinement + portfolio context injection

**Frontend:**
- [ ] Chat streaming quality (typing indicator, error retry)
- [ ] Mobile UX polish (responsive cards, touch interactions)
- [ ] Error states and loading skeletons across all cards
- [ ] First-run guided experience

### Sprint 7 — Fund Manager Plan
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
