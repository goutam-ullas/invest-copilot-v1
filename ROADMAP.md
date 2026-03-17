# Roadmap

Last updated: 2026-03-17.

---

## Current State

**Backend**: Complete. 62+ engines across 7 phases, all tested (477 tests passing). 15 analyst signals per stock. Structured LLM output with bull/bear cases, scenario triggers, monitoring, and why-now catalysts. Debate agent for active coverage symbols.

**Frontend**: Transitioning from 6,787-line monolithic `page.tsx` to chat-first architecture. StockResearchCard artifact component built and data-driven. AppShell, ChatProvider, and streaming infrastructure in progress.

**Data coverage**: S&P 500 (full), Russell 1000 (mostly), Russell 2000 (degraded), micro-cap/international (limited). Top 100 screened stocks get SEC filing ingestion.

---

## Active Priorities

### P0 — Chat-First Frontend (in progress)
The core UX shift: chat with Alex as primary interface, artifact cards in side panel.

- [x] Design system: B&W + steel blue color palette
- [x] StockResearchCard: data-driven component consuming full API response
- [x] Backend: structured LLM output schema (bull_cases, bear_cases, scenario_triggers, monitoring)
- [x] Backend: dual-channel API response with scorecard, forensic, valuation sections
- [ ] AppShell layout: two-panel split (chat + artifacts)
- [ ] ChatShell + ChatInput components
- [ ] useChat hook wrapping streamAdvisorMessage()
- [ ] SSE streaming with artifact detection
- [ ] PortfolioSummaryCard artifact
- [ ] DailyBriefCard artifact
- [ ] Conversation memory (session context in advisor streaming)
- [ ] Chat-based portfolio upload (CSV drop)
- [ ] Mobile responsive (single-column)

### P1 — Data Quality
- [ ] Re-run analyst pipeline with new structured LLM schema (max_tokens 3500)
- [ ] Signal population rate: target 11+/15 average (currently ~9/15)
- [ ] Wire signal detail values in StockResearchCard (show "1.18x" not just "improving")
- [ ] Evidence letter grade mapping in frontend
- [ ] Update TypeScript AnalystResearchResponse type for new API shape

### P2 — Tier Gating
- [ ] Chat-native usage limits (Starter: 5 analyses/month, 10 messages/day)
- [ ] Stripe checkout initiated from chat conversation
- [ ] Feature gates: forward models, debate agent, factor attribution (Pro tier)

### P3 — Polish for Pilot
- [ ] Pre-populate top 100 S&P 500 with new schema data
- [ ] Error states: timeout messages, missing data handling, streaming retry
- [ ] Onboarding: wizard → land in chat, Alex greets with context
- [ ] Delete old monolith code from page.tsx

---

## What's Built (Backend Phases 1-7)

All phases complete. See [ARCHITECTURE.md](ARCHITECTURE.md) for full engine inventory.

| Phase | Engines |
|---|---|
| 1. Data Foundation | Consensus estimates, forensic signals (Beneish/Piotroski), insider engine |
| 2. Coverage + Comps | 3-tier coverage universe, peer comps with regression fair value |
| 3. Forward Model + Thesis | 3-scenario DCF, living thesis with versioning |
| 4. Earnings Engine | Pre-earnings preview, post-earnings review, thesis update trigger |
| 5. Catalysts + Events | SEC filing catalyst extraction, EDGAR event monitor (15-min poll) |
| 6. Portfolio Intelligence | Factor exposure, risk budget, Brinson attribution |
| 7. Agent Evolution | Debate agent (bull/bear/adjudicator), knowledge base, short book |

---

## Future (post-pilot)

- Learned confidence model (logistic regression on historical outcomes)
- Portfolio-level optimizer (joint selection with correlation/turnover budgets)
- India region (NSE/BSE data pipeline)
- Multi-user scale (1,000+ users, shared research reuse)
- Real-time thesis updates on material 8-K filings
