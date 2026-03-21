# Sprint 4 — Data Quality + Conviction Accuracy
_Target dates: TBD_
_Owned by: Strategy_

---

## Sprint Goal
Improve conviction accuracy to ≥ 60% and data freshness to ≥ 90%. These are prerequisites for commercial launch — we need to credibly claim institutional-grade quality before charging users.

---

## Completed Sprints (Summary)

### Sprint 1 — Chat-First Foundation ✅
AppShell layout, ChatProvider, 5 artifact cards, VizPanel, streaming chat, conversation history.

### Sprint 2 — Multi-Asset UI + Automation Engines ✅
GoalCard, ActionQueueCard, action loop engine, new-money allocator, investment goals, portfolio X-ray, ETF reference, VizPanel enrichment, landing page consolidation.

### Sprint 3 — Panels-First Layout Inversion ✅
Layout flipped to panels-first: CardStage center, ChatDrawer right, MobileTabBar bottom. Quick actions bypass chat. ArtifactPanel simplified.

---

## Sprint 4 Tasks

### [Backend] Task 1: Forensic Cap on Conviction
**Priority**: P0
**Description**: High forensic risk should cap conviction to prevent false BUY signals.

- [ ] Beneish M > -2.22 → cap conviction at 50, add "forensic_flag_beneish" to cap_reasons
- [ ] Piotroski F < 4 → cap conviction at 55, add "forensic_flag_piotroski"
- [ ] Beneish < -3.0 AND Piotroski ≥ 7 → +8 bonus ("forensic_quality_bonus")
- [ ] Guarded by `ANALYST_FORENSIC_CAP_ENABLED` env var
- [ ] Tests in `tests/test_conviction_improvements.py`

### [Backend] Task 2: Evidence Floor
**Priority**: P0
**Description**: Insufficient data should yield NEUTRAL, not confident BUY.

- [ ] `evidence_count < 3` → cap conviction at 50 (was < 2)
- [ ] `evidence_count < 5` → cap conviction at 60 (was < 3)
- [ ] Tests cover all floor scenarios

### [Backend] Task 3: Sector Momentum Signal
**Priority**: P1
**Description**: Underperforming sector + POSITIVE view → penalty; outperforming sector → bonus.

- [ ] `sector_headwind_penalty = -15` for underperforming sector
- [ ] `sector_tailwind_bonus = +8` for outperforming sector
- [ ] Guarded by `ANALYST_SECTOR_MOMENTUM_PENALTY_ENABLED`

### [Backend] Task 4: Consensus Disagreement Signal
**Priority**: P1
**Description**: Model disagrees with street consensus → lower conviction.

- [ ] Model POSITIVE + street sell/strong_sell → conviction -20
- [ ] Model NEGATIVE + street strong_buy/buy → conviction -15
- [ ] Guarded by `ANALYST_CONSENSUS_DISAGREEMENT_ENABLED`

### [Backend] Task 5: Signal Population Audit
**Priority**: P1
**Description**: Audit which of the 15 signals are actually populated vs empty across the stock universe.

- [ ] Script that scans `analyst_research` for signal population rates
- [ ] Report: average signals populated per stock (target: 11+/15)
- [ ] Identify data source gaps (Finnhub premium, Polygon limits)

### [Ops] Task 6: Data Freshness Dashboard
**Priority**: P1
**Description**: Monitoring page showing freshness of all key data tables.

- [ ] Endpoint: `GET /engines/ops/freshness` showing age of latest row per table
- [ ] Tables: analyst_rankings, consensus_estimates, insider_signals, forensic_signals, market_price_daily
- [ ] Alert when any active_coverage symbol has data > 48h old

### [Analytics] Task 7: Eval Baseline + Delta
**Priority**: P0
**Description**: Measure conviction accuracy before and after Tasks 1-4.

- [ ] Pre-improvement baseline: holistic score, G1-G5 gate status, conviction accuracy %
- [ ] Post-improvement delta: same metrics after deploying Tasks 1-4
- [ ] Report in `tasks/team/artifacts/reports/eval_sprint4.md`

---

## Definition of Done
- [ ] `./scripts/test_local.sh` passes (612+ tests + new tests)
- [ ] Conviction accuracy G1 ≥ 60% (or delta documented with root cause)
- [ ] Data freshness G2 ≥ 90%
- [ ] Eval holistic score improvement documented
- [ ] All new code paths guarded by env vars with safe defaults

## Next Sprint Preview (Sprint 5)
- Stripe billing + plan gating
- UpgradeGate component
- Settings page billing section
- Deep coverage slot limits by tier
