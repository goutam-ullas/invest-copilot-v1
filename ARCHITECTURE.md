# Architecture

## System Overview

```
Browser ──► Next.js (Vercel) ──► FastAPI (Fly.io) ──► Neon PostgreSQL
                │                      │
                │ SSE streaming        ├── Scheduler (APScheduler, 40+ jobs)
                │                      ├── 113 engines
                │                      └── LLM (Claude Sonnet 4 primary, OpenAI fallback)
                │
                └── Supabase Auth
```

Data flows asynchronously: shared engines run on a schedule (Fly scheduler process), persist to Neon Postgres, and are consumed at query time. LLM calls happen inside the Lead Analyst agentic loop and ETF verdict generation.

---

## Frontend Architecture (Screen-Based)

Three-column layout with hash routing (`#` = Portfolio, `#strategy` = Analysis, `#research`).

```
Desktop (3-column grid):
┌───────────────┬─────────────────────────────┬───────────────────┐
│ CopilotPanel  │      Content Zone (1fr)     │   ActionsPanel    │
│ (resizable,   │  ┌───────────────────────┐  │   (collapsible,   │
│  280-700px)   │  │  PortfolioScreen      │  │    collapsed by   │
│  Ask Dawo     │  │  AnalysisTerminal     │  │    default)       │
│  chat + quick │  │  ResearchScreen       │  │   Recommend,      │
│  actions      │  └───────────────────────┘  │   Simulate, Screen│
├───────────────┴─────────────────────────────┴───────────────────┤
│  SlideOver (modal): Research | HoldingDetail | BrokerConnect    │
│  CsvUploadModal (top-level modal for CSV import)                │
└─────────────────────────────────────────────────────────────────┘
```

### Key Frontend Components

| Component | File | Purpose |
|---|---|---|
| AppLayout | `components/layout/AppLayout.tsx` | Production 3-column layout (CopilotPanel + Content + ActionsPanel) |
| TopNav | `components/layout/TopNav.tsx` | Top navigation bar with screen tabs + action buttons |
| CopilotPanel | `components/copilot/CopilotPanel.tsx` | Left panel — Ask Dawo chat (resizable 280-700px) |
| ActionsPanel | `components/actions/ActionsPanel.tsx` | Right panel — recommendations, simulations, screener |
| PortfolioScreen | `components/screens/PortfolioScreen.tsx` | Portfolio holdings, P&L, sectors, risk |
| AnalysisTerminal | `components/screens/AnalysisTerminal.tsx` | Narrative analyst brief, screener, earnings |
| ResearchScreen | `components/screens/ResearchScreen.tsx` | Deep stock research with full signal depth |
| UpgradeGate | `app/components/UpgradeGate.tsx` | Blur+modal gate for Pro-only content (30+ feature defs) |
| ChatProvider | `providers/ChatProvider.tsx` | Chat state, streaming, artifact tracking |

### Artifact Cards (in SlideOver)

| Card | Component | API |
|---|---|---|
| Portfolio Summary | `PortfolioSummaryCard` | `portfolioMetrics()` + `portfolioEnrichedHoldings()` |
| Stock Research | `StockResearchCard` | `analystResearch(symbol)` |
| Holding Detail | `HoldingDetail` | `stockPrice()` + `stockForensic()` + holdingData passthrough |
| Daily Pulse | `DailyBriefCard` | `advisorInsights()` (threshold-based alerts) |
| Portfolio Review | `PortfolioReviewCard` | `portfolioReview()` |
| Contribution | `ContributionCard` | `portfolioNewMoney()` |
| Goals | `GoalFormPanel` | `investmentGoals()` |
| Broker Connect | `BrokerConnectCard` | Plaid / Schwab OAuth |

### Tier Gating UX Pattern

All Pro-only content follows a "show, don't hide" pattern:
- **UpgradeGate** component (blur + overlay + modal) for larger sections
- **Inline upgrade box** (blue-tinted CTA) for smaller sections
- **403 detection** in StockResearchCard DeepSections → "Available on Pro plan" nudge
- **Lock icons** in PortfolioSummaryCard DC column for Starter users
- **Count + CTA** in VizPanel alerts overlay ("3 alerts today — Upgrade to view →")

### State Flow

```
User action (screen tab, holding click, chat keyword)
  → setArtifact({ type, symbol? })
    → SlideOver opens relevant card
    → Screen content updates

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
| **Lead Analyst** | Agentic Sonnet loop with **13 tools** (framework selection, DCF + reverse DCF, scenario stress + tornado, sum-of-parts segment model, cross-signals, historical accuracy, bull/bear challengers, deep comps, scorecard, finalize) — produces POSITIVE / NEUTRAL / NEGATIVE verdict with conviction, variant_perception, risk_reward_ratio, time_to_catalyst_days | `lead_analyst.py` |
| **Data Agent** | SEC EDGAR ingestion, market data sync | `docloader.py`, `backfill.py` |

Legacy `analyst.py` (15-signal batch builder) and `debate_agent.py` (3-agent bull/bear/arbitrator) remain in the tree. `analyst.py` orchestrates data readiness and delegates to Lead Analyst; `debate_agent.py` is retained behind `ANALYST_ADVERSARIAL_DEBATE=1` as a cold fallback and is scheduled for removal 2026-05-13.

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
| Coverage Universe (data refresh priority tiers) | `coverage_manager.py` | `coverage_universe` | Auto-managed |
| Symbol Lifecycle (designed but not active in prod) | `symbol_lifecycle.py` | `symbol_lifecycle` | Not populated |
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
| Lead Analyst (agentic Sonnet, 13 tools, 6-step scorecard) | `lead_analyst.py` | `analyst_research` (model_version `lead_analyst:v1`) | Nightly batch + event-driven + click-to-trigger |
| Reanalysis Triggers (event detection) | `reanalysis_triggers.py` | `data_freshness` | Hourly market-hours, 6h off-hours |
| Quant Briefing (deterministic context) + helpers (`get_upcoming_catalysts`, `get_guidance_track_record`) | `quant_briefing.py` | reads `earnings_calendar`, `earnings_actuals` | Consumed by Lead Analyst loop |

### Phase 8 — Forward-Looking Pipeline (Phases 1–6.1, shipped 2026-04-18)
| Engine | File | DB Table | Schedule |
|---|---|---|---|
| Risk Factors (Item 1A → 6 categories, EV-framework metadata) | `risk_factors_engine.py` | `filing_risk_factors` | Sunday 03:30 UTC |
| Opportunities (Item 7 MD&A + Item 1 Business → 5 categories + disruption_winner) | `opportunities_engine.py` | `filing_opportunities` | Sunday 03:40 UTC |
| Segment Engine (FMP product + geographic segmentation) | `segment_engine.py` | `company_segments` | Sunday 03:50 UTC |
| Transcript Extraction (forward_guidance, qna_concerns, secular_narrative, analyst_endorsements + multi-quarter trajectory) | `transcript_extraction.py` | `earnings_transcript_signals` | Daily 14:45 UTC |
| Assumptions Researcher (Haiku DCF-input calibration; reads risks/opportunities/transcripts/segments/trajectory) | `assumptions_researcher.py` | `assumption_research_cache` | Pre-LA, Sunday 04:00 UTC |
| Knowledge Base (per-company memory) | `knowledge_base.py` | `company_knowledge` | During analyst + earnings |
| Short Book (inverted screener signals, retention candidate) | `short_book.py` | `user_recommendations` | Sunday 07:00 UTC |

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

All symbols are analyzed by the **Lead Analyst**: an agentic Sonnet 4 loop with **13 tools** registered via `analyst_tools.py`. Mandatory 6-step sequence per symbol:

1. `run_custom_dcf` (DCF baseline; supports `wacc_risk_premium_bps` scalar OR `wacc_risk_premium_curve` per-year array, `growth_overrides`, `margin_overrides`)
   - Step 1b: `segment_model` REQUIRED when any HIGH-severity risk/opportunity has `segment_affected` naming a specific segment. Auto-seeds from `company_segments` (FMP-fed) when called without an explicit `segments` array.
2. `cross_signal_analysis` (multi-signal pattern detection)
3. `run_scenario_stress` OR `deep_comps` (scenario stress accepts optional `segment` field for per-segment attribution; bull/base/bear scenarios produce `expected_price`, `risk_reward_ratio`, `upside_pct`, `downside_pct`)
   - Step 3b: `run_tornado_analysis` (optional sensitivity ranking)
   - Step 3c: `run_reverse_dcf` (optional — back-solves market-implied growth, compares to consensus)
4. `adversarial_challenge` (bear) AND `bull_champion` (bull) — symmetric counterparts that surface the strongest case from each side
5. `submit_valuation_scorecard` (6 dimensions: valuation, quality, momentum, consensus, risk, optionality; vote-counting → suggested view)
6. `finalize_report` (REQUIRED `variant_perception`, `risk_reward_ratio`, `time_to_catalyst_days`, plus the usual view/conviction/targets/thesis)

Pre-LA, the **Assumptions Researcher** (Haiku) reads symbol-level signals — risks, opportunities, transcripts, segments, multi-quarter `guidance_trajectory`, consensus revision momentum, deterministic `_skipped_due_to_consensus` annotations — and emits a calibrated `AssumptionsPacket` with per-input rationales + `scenario_probabilities`. The LA receives both the Quant Briefing (deterministic facts) and the Researcher Packet (calibrated assumptions) as context.

Tool diagnostics (`run_tornado_analysis`, `run_scenario_stress`, `run_reverse_dcf`) flow through `_summarize_tool_results` → `verdict["_tool_derived"]` → `analyst_research.thesis_json.checklist["sensitivity_analysis"|"stress_summary"|"reverse_dcf"]` so the frontend can render without re-running the LLM.

Event-driven refresh re-runs Lead Analyst when material events occur (earnings, price moves ≥10%, new filings, estimate revisions, rating changes). Validated distribution: **25% POSITIVE / 40% NEUTRAL / 35% NEGATIVE**.

### Model versions in `analyst_research`

All symbol-research reads filter on two gates:
- `model_version = 'lead_analyst:v1'` — the single canonical row type. Legacy `analyst.py:v5` and deprecated `lead_analyst:v2` writes have been retired; historical rows were backfilled to `v1`.
- `run_ts >= now() - interval '7 days'` — freshness cutoff. Stale rows are treated as missing and trigger an on-click reanalysis via `ensure_analysis_for_click`.

These gates are applied consistently in `get_research`, `get_ideas_today`, `enrich_holdings` (portfolio fallback), and the Opportunities pipeline.

---

## Data Flow

```
Daily (scheduler):
  SEC EDGAR → company_facts, company_docs
  Market Data → market_price_daily
  Market Price (intraday) → market_price_intraday (15-min Polygon polls, market hours)
  Screener → screen_results, screen_scores (2,000+ stocks)
  Lead Analyst → analyst_research + analyst_rankings (all eligible symbols, model_version='lead_analyst:v1')
  Consensus → consensus_estimates, earnings_actuals
  Forensic → forensic_signals
  Insider → insider_signals

Weekly (Sunday):
  Comps → comps_results
  Forward Model → forward_models (active_coverage symbols)
  Factor Exposure → portfolio_factor_exposure
  Attribution → performance_attribution
  ETF Verdicts → etf_analysis + analyst_research (weekly)
  Short Book → user_recommendations (SELL)

Per-user (on demand):
  User rankings → user_screener_rankings
  Portfolio sync → portfolio_holdings
  Advisor chat → streaming SSE response
  Event-driven reanalysis → Lead Analyst re-run (hourly during market hours, 6h off-hours)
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
