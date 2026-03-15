# Roadmap

Evidence-first buy-side research platform for individual investors.
Last updated: 2026-03-01.

---

## Product Goal

Give a non-expert investor a personal institutional research team:
1. Set goals and risk constraints (IPS).
2. Receive stock ideas with plain-language reasoning grounded in SEC filings.
3. Challenge ideas; system improves over time from feedback and live performance.

**Definition of launch-ready**: All 5 holistic eval gates passing with score ≥ 80/100.

---

## Current State (2026-03-01)

**Holistic eval score: 74.6 / 100** (quick mode)

| Gate | Status | Notes |
|---|---|---|
| G1 Conviction hit rate ≥ 50% | ✅ PASS | |
| G2 Data freshness ≥ 90% | ✅ PASS | 20/20 coverage symbols with fresh data |
| G3 Narrative grounding ≥ 80% | ✅ PASS | |
| G4 API p95 < 3s | ✅ PASS | |
| G5 Scheduler zero failures 24h | ❌ FAIL | 3 timeout jobs aging out by 2026-03-02 13:28 UTC |

**Remaining blockers:**
- G5 will self-clear as job timeout errors age out of the 24h window.
- `eval_signal_population_rate`: avg 9.0/15 signals (threshold 10). Finnhub premium and Polygon.io data would add 2–3 more signals.

**Active coverage**: 20 symbols across 3 tiers.

---

## What Is Built (Phase Status)

### ✅ Phase 1 — Data Foundation
- **1A Consensus Engine**: EPS estimates, earnings actuals, analyst price targets from Finnhub. Tables: `consensus_estimates`, `earnings_actuals`.
- **1B Forensic Signals**: Beneish M-score, Piotroski F-score, accruals ratio from SEC XBRL. Table: `forensic_signals`.
- **1C Insider Engine**: SEC Form 4 net buy/sell signals, executive buy/sell counts. Tables: `insider_signals`, `insider_transactions`.

### ✅ Phase 2 — Coverage + Comps
- **2A Coverage Universe**: 3-tier system (discovery / watching / active_coverage). Cap 75 active. Table: `coverage_universe`.
- **2B Comps Engine**: 8–12 peer group, EV/Revenue, EV/EBITDA, P/E, NTM multiples, regression-implied fair value. Table: `comps_results`.

### ✅ Phase 3 — Forward Model + Thesis
- **3A Forward Model**: 3-scenario (bull/base/bear) 5-year P&L + WACC. Table: `forward_models`.
- **3B Thesis Manager**: Living per-symbol thesis with versioning, confirm/challenge logic, audit trail. Tables: `thesis_versions`, `thesis_updates`.

### ✅ Phase 4 — Earnings Engine
- **4A Earnings Engine**: Pre-earnings preview (consensus vs model), post-earnings review (actual vs expected), thesis update trigger. Tables: `earnings_calendar`, `earnings_events`.

### ✅ Phase 5 — Catalysts + Events
- **5A Catalyst Engine**: Extracts upcoming company-specific events from SEC filing text, assigns thesis relevance. Table: `catalyst_events`.
- **5B Event Monitor**: Polls SEC EDGAR EFTS every 15 min, routes 8-Ks to earnings engine or targeted analyst refresh, monitors price moves. Tables: `market_events`, `sec_filing_processed`.

### ✅ Phase 6 — Portfolio Intelligence
- **6A Factor Exposure**: Beta, size, value, momentum, quality loadings vs S&P 500 benchmark. Table: `portfolio_factor_exposure`.
- **6B Risk Budget**: Conviction-weighted position sizing (marginal risk contribution). Env vars: `RISK_BUDGET_SOFT_CAP=0.12`, `RISK_BUDGET_HARD_CAP=0.20`.
- **6C Attribution**: Brinson-Hood-Beebower sector allocation + selection effects, factor attribution, thesis P&L attribution on closed positions. Table: `performance_attribution`.

### ✅ Phase 7 — Agent Evolution
- **7A Debate Agent**: 3-role adversarial pipeline (bull advocate → bear advocate → adjudicator) for active_coverage symbols. Overrides thesis/conviction when debate is decisive.
- **7B Knowledge Base**: Per-company persistent memory (management track record, earnings patterns, guidance accuracy, competitive position). Table: `company_knowledge`.
- **7C Short Book**: Inverted screener signals + forensic flags to generate short ideas. Env var: `SHORT_MIN_MARKET_CAP=500M`.

### ✅ Holistic Eval System
- 5-dimension weighted scoring (Portfolio Outcomes 30%, Signal Alpha 25%, Output Quality 20%, System Health 15%, Coverage & Data 10%).
- 5 launch gates (G1–G5).
- Route: `GET /engines/ops/eval/holistic?quick=true`.

---

## Near-Term Priorities

### Immediate (already self-resolving)
- [ ] G5 scheduler stability: 3 timeout failures age out by 2026-03-02 13:28 UTC. No action needed.

### Short-term (next 2–4 weeks)
- [ ] **Signal population rate**: Investigate which of the 15 signals are consistently missing. Add Finnhub premium or alternative for `forward_estimate_signal`. Target: avg 11+/15.
- [ ] **AFL forward model**: Engine returns `count=0` for AFL, GNW, TCBI — investigate missing company_facts / consensus anchor data.
- [ ] **Run full (non-quick) holistic eval**: `quick=false` mode evaluates portfolio outcomes, signal alpha, and output quality with real data. Current quick score 74.6 uses 75.0 placeholder for those 3 dimensions.
- [ ] **Expand active coverage**: Currently 20 symbols. Add more high-quality symbols to stress-test the pipeline at 40+ symbols.

### Medium-term (1–3 months)
- [ ] **Learned confidence model**: Replace heuristic conviction formula with logistic regression on historical outcomes. Target AUC > 0.55.
- [ ] **Portfolio-level optimizer**: Joint selection with correlation, concentration, and turnover budgets (currently independent per-symbol).
- [ ] **India region**: Extend data pipeline to NSE/BSE symbols. Coverage universe and analyst pipeline are region-aware but India data ingestion needs production hardening.
- [ ] **User onboarding flow**: Streamline IPS setup → first recommendation in < 5 minutes.

### Long-term
- [ ] Multi-user scale (1,000+ users) with shared research reuse and user-specific overlays.
- [ ] Streaming recommendations (real-time thesis updates on material 8-K filings).
- [ ] Mobile-native interface.

---

## Decision Log

| Date | Decision | Rationale |
|---|---|---|
| 2026-02-24 | Switch calibration metric from per-sample MAE to ECE | MAE floor ~0.40 given confidence architecture; ECE is the standard correct metric |
| 2026-02-24 | Loosen confidence caps (BUY 0.72→0.82) | Narrow band prevented AUC/ECE from reflecting true model quality |
| 2026-02-24 | Add sector-diverse constraints to canonical eval cohort | All users converged on same symbols; forced ≥ 6 sector coverage |
| 2026-03-01 | Default LLM to `claude-opus-4-6`; revert to `gpt-5-mini` (Anthropic credits) | Anthropic API credit balance depleted; revert to OpenAI until credits added |
| 2026-03-01 | Add `EVAL_SKIP_CONSENSUS` flag | Finnhub premium not available; consensus freshness check would always fail |
| 2026-03-01 | Exclude deploy-orphaned scheduler failures from G5 | Rolling deploys create `orphaned_running_no_active_worker` artifacts that are not real failures |
| 2026-03-01 | Use `process_limit=50` in targeted analyst runs | Default `process_limit=MAX_ANALYST_SYMBOLS=2500` processes entire universe before writing rankings |
