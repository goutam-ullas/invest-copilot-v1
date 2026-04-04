# Sprint 6 — ETF Verdicts + Polish for Pilot
_Target dates: TBD_
_Owned by: Strategy_

---

## Sprint Goal
Get proper verdicts on ETF holdings (equity ETFs get LLM thesis, bond/alt ETFs get rule-based verdicts). Polish for first 10 paying users.

---

## Completed Sprints (Summary)

### Sprint 1 — Chat-First Foundation ✅
AppShell layout, ChatProvider, 5 artifact cards, VizPanel, streaming chat, conversation history.

### Sprint 2 — Multi-Asset UI + Automation Engines ✅
GoalCard, ActionQueueCard, action loop engine, new-money allocator, investment goals, portfolio X-ray, ETF reference, VizPanel enrichment, landing page consolidation.

### Sprint 3 — Screen-Based Layout ✅
Layout flipped to screen-based: CopilotPanel (left) + Content Zone (center) + ActionsPanel (right). Hash routing. SlideOver system for modals.

### Sprint 4 — Data Quality + Symbol Lifecycle ✅
Forensic cap on conviction. Evidence floor. Centralized symbol enrichment layer. Factor profile scoring. Deep analysis quota tightening. Unified symbol lifecycle (INDEXED→TRACKED→COVERED→DEEP_COVERED) replacing 3 overlapping systems.

### Sprint 5 — Billing + Plan Gating ✅
Stripe billing + plan gating. UpgradeGate component (blur+modal, 30+ features). "Show don't hide" upgrade nudges everywhere: VizPanel alerts/ideas, ResearchScreen slots, PortfolioSummaryCard DC column (lock icons), StockResearchCard DeepSections (403→nudge), HoldingDetail forensic section. Symbol lifecycle with plan-aware limits. Holding detail fix (price backfill + position data passthrough).

---

## Sprint 6 Tasks

### [Backend] Task 1: ETF Verdict Engine
**Priority**: P0
**Description**: LLM verdicts for equity ETFs, rule-based for bond/alt ETFs.

- [ ] New engine: `app/engines/etf_verdict_engine.py`
- [ ] Equity ETFs (VOO, QQQ, VTI): assemble ETF metrics → Claude Haiku → view, conviction, thesis, key_risks
- [ ] Bond/alternative ETFs: rule-based scoring (expense, yield, duration) → verdict from thresholds
- [ ] Store in `analyst_rankings` with `asset_type` field
- [ ] Tests in `tests/test_etf_verdict.py`

### [Backend] Task 2: ETF Eligibility Routing
**Priority**: P0
**Description**: Route ETFs to ETF pipeline instead of rejecting.

- [ ] Modify `eligibility.py`: ETFs return `{"eligible": False, "reason": "etf_pipeline", "asset_type": "equity_etf"}`
- [ ] Analyst dispatcher routes to `etf_verdict_engine` instead of skipping
- [ ] Cash ETFs and intl stocks stay at INDEXED (no verdict needed)

### [Frontend] Task 3: Morning Brief Email
**Priority**: P1
**Description**: Daily digest via scheduler.

- [ ] Resend integration for transactional emails
- [ ] Morning brief template with portfolio status + alerts
- [ ] Scheduler job for daily send

### [Frontend] Task 4: Mobile Polish
**Priority**: P1
**Description**: Touch targets 48px, test 375px layout.

- [ ] Audit all touch targets
- [ ] Test on 375px viewport
- [ ] Fix responsive issues

### [Ops] Task 5: Data Freshness Dashboard
**Priority**: P1
**Description**: Monitoring page showing freshness of all key data tables.

- [ ] Endpoint: `GET /engines/ops/freshness` showing age of latest row per table
- [ ] Tables: analyst_rankings, consensus_estimates, insider_signals, forensic_signals, market_price_daily
- [ ] Alert when any deep_covered symbol has data > 48h old

---

## Definition of Done
- [ ] `./scripts/test_local.sh` passes (all test files)
- [ ] ETF holdings get proper verdicts in UI (not "pending" or "N/A")
- [ ] All new code paths guarded by env vars with safe defaults
- [ ] Mobile layout tested on 375px viewport

## Next Sprint Preview (Sprint 7)
- Demo mode (sample portfolio without signup)
- First-run guided experience
- Chat streaming quality polish
- Error states and loading skeletons
