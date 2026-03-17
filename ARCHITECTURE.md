# Architecture

Chat-first AI equity research platform. FastAPI backend (`services/api`) + Next.js frontend (`apps/web`).

---

## 1. System Overview

```
User (browser)
  └─► Chat Interface (Next.js)
        └─► SSE streaming ──► Advisor Agent          advisor.py
              └─► Consumer Analyst Agent              analyst_agent.py
                    ├─► Shared Analyst Engines         stock-level intelligence
                    └─► Shared Data Agent              freshness + ingestion

Artifact Cards (side panel)
  ├─► StockResearchCard  ← GET /engines/analyst/research?symbol=X
  ├─► PortfolioSummary   ← GET /portfolio/metrics + /portfolio/enriched
  └─► DailyBrief         ← GET /advisor/insights + /ideas/today
```

Data flows **asynchronously**: shared engines run on a schedule (Fly scheduler process), persist to Neon Postgres, and are consumed at query time. LLM calls happen inside analyst and debate runs.

---

## 2. Frontend Architecture (Chat-First)

The UI is a two-panel layout: chat on the left (primary), artifact cards on the right (contextual).

```
┌──────────────────────────────────────┐
│ TopBar (logo, settings)              │
├──────────────┬───────────────────────┤
│ Chat         │ Artifact Panel        │
│              │                       │
│ [Messages]   │ [StockResearchCard]   │
│ [Input]      │ [PortfolioSummary]    │
│              │ [DailyBrief]          │
└──────────────┴───────────────────────┘
Mobile: single column, artifacts inline
```

**Key components**:
- `AppShell` — Layout container with chat + artifact panel
- `ChatShell` — Message list + input, SSE streaming
- `StockResearchCard` — Full research display (thesis, scenarios, signals, forensic)
- `PortfolioSummaryCard` — Holdings, metrics, allocation
- `DailyBriefCard` — Market context, portfolio alerts, ideas

**State**: AuthProvider (Supabase session), ChatProvider (messages, streaming, artifacts), PortfolioProvider (holdings, metrics).

**Design system**: B&W with steel blue accent (`#5b8fb9`). Signal colors (green/amber/red) for data visualization only.

---

## 3. Agent Layer

### 3.1 Consumer Advisor Agent (sole user interface)
- **Code**: `app/engines/advisor.py`, `app/engines/advisor_intent.py`
- Routes: `POST /advisor/ask`, `POST /advisor/set-screener`
- Parses intent (deterministic rules + constrained LLM), answers grounded queries, delegates to Analyst Agent for research, enforces recommendation policy gate before returning BUY/HOLD/SELL.

### 3.2 Consumer Analyst Agent (per-user orchestrator)
- **Code**: `app/engines/analyst_agent.py`
- Routes: `POST /engines/analyst-agent/session`, `.../message`, `.../run`, `.../artifact`
- Translates user IPS (goals, constraints, risk) into research plans. Selects strategy parameters per user. Invokes shared engines and returns tailored artifacts.

### 3.3 Shared Analyst Engines (stock-centric, reusable)
- **Core**: `app/engines/analyst.py` — 5,000-line pipeline; 15 signals; LLM synthesis
- **Industry**: `app/engines/industry_analyst.py`
- **Deep Dive**: `app/engines/analyst_deep_dive.py`
- **Quality Eval**: `app/engines/quality_eval.py`
- Outputs: `analyst_research`, `analyst_rankings`

### 3.4 Shared Data Agent (freshness + ingestion)
- **Discovery**: `app/engines/screener.py` (`discovery_task`)
- **Screener**: `app/engines/screener.py` (`run_hybrid_screener_configurable`)
- **Doc Loader**: `app/engines/docloader.py`
- **Market Data**: `app/engines/backfill.py`

---

## 4. Research Engine Layer (Phase 1–7)

All engines follow the same pattern: batch entry point returns `{"ok": bool, ...}`, per-symbol fetch returns `dict | None`. All are guarded by env-var feature flags.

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
| Earnings Engine (preview + review) | `earnings_engine.py` | `earnings_calendar`, `earnings_events` | Daily 07:00 (calendar), 08:00 (preview) |

### Phase 5 — Catalysts + Events
| Engine | File | DB Table | Schedule |
|---|---|---|---|
| Catalyst Engine (SEC filing text) | `catalyst_engine.py` | `catalyst_events` | After analyst runs |
| Event Monitor (SEC EDGAR poll, price moves) | `event_monitor.py` | `market_events`, `sec_filing_processed` | Every 15 min |

### Phase 6 — Portfolio Intelligence
| Engine | File | DB Table | Schedule |
|---|---|---|---|
| Factor Exposure (beta, size, value, momentum) | `factor_exposure.py` | `portfolio_factor_exposure` | Sunday 03:00 UTC |
| Risk Budget (conviction-weighted position sizing) | `risk_budget.py` | `user_recommendations.position_size_pct` | After recommendations |
| Attribution (Brinson-Hood-Beebower, factor, thesis) | `attribution.py` | `performance_attribution` | Sunday 08:00 UTC |

### Phase 7 — Agent Evolution
| Engine | File | DB Table | Schedule |
|---|---|---|---|
| Debate Agent (bull/bear/adjudicator) | `debate_agent.py` | (checklist_json in analyst_research) | During analyst runs |
| Knowledge Base (per-company persistent memory) | `knowledge_base.py` | `company_knowledge` | During analyst + earnings runs |
| Short Book (inverted screener signals) | `short_book.py` | `user_recommendations` (action=SELL) | Sunday 07:00 UTC |

---

## 5. Data Flow

```
External Sources
  SEC EDGAR / XBRL  ──► Doc Loader ──────────────────────► company_docs, company_facts
  Finnhub / Polygon ──► Market Data Sync ─────────────────► market_price_daily
  SEC EDGAR         ──► Insider Engine ───────────────────► insider_signals
  Finnhub           ──► Consensus Engine ─────────────────► consensus_estimates
  SEC EDGAR EFTS    ──► Event Monitor ────────────────────► market_events

Screener Pipeline
  company_facts + market_price_daily ──► Screener ────────► screen_results, screen_scores

Analyst Pipeline (daily)
  screen_results + company_docs + company_facts
    + consensus_estimates + insider_signals
    + forward_models + comps_results
    + knowledge_base
    ──► analyst.py (15 signals + LLM + debate)
    ──► analyst_research, analyst_rankings
    ──► thesis_manager → thesis_versions
    ──► knowledge_base → company_knowledge

User Pipeline (on demand)
  analyst_rankings + risk_budget + portfolio_constructor
    ──► user_recommendations
    ──► attribution (weekly)
```

---

## 6. Analyst Signal Pipeline

The core analyst produces 15 signals per symbol, merged from LLM output and deterministic data:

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

## 7. Holistic Eval System

Five weighted dimensions → 0–100 score → 5 launch gates:

| Dimension | Weight | Key Evals |
|---|---|---|
| Portfolio Outcomes | 30% | rec P&L, short alpha, conviction calibration |
| Signal Alpha | 25% | forensic accuracy, insider alpha, revision momentum, forward model, options flow, news sentiment |
| Output Quality | 20% | narrative grounding, thesis consistency, debate quality, thesis update responsiveness |
| System Health | 15% | data freshness (all 20 coverage symbols), coverage tier routing, scheduler stability |
| Coverage & Data | 10% | coverage completeness, signal population rate |

**Launch Gates (all must pass):**
- G1: Conviction hit rate ≥ 50%
- G2: Data freshness ≥ 90% of active_coverage symbols
- G3: Narrative grounding ≥ 80%
- G4: API p95 latency < 3s
- G5: Scheduler zero failures in last 24h

API: `GET /engines/ops/eval/holistic?quick=true` (header: `X-API-Key`)

---

## 8. Infrastructure

| Component | Host | Config |
|---|---|---|
| API (FastAPI) | Fly.io `api-morning-silence-6501` | `services/api/fly.toml` |
| Worker (durable jobs) | Fly.io (process group `worker`) | 2 instances |
| Scheduler (cron jobs) | Fly.io (process group `scheduler`) | 1 instance |
| Database | Neon Postgres | `NEON_CONN_STR` secret |
| Frontend | Vercel | `apps/web` |

Fly process groups: `app=2`, `worker=2`, `scheduler=1`.
Migrations run automatically via Fly `release_command` on each deploy.

---

## 9. Naming Conventions

- **Agent**: decision-making / orchestration entity (Advisor Agent, Analyst Agent)
- **Engine** / **Tool**: deterministic callable workload (screener, analyst, comps engine)
- **Consumer**: user-scoped behavior and tunables
- **Shared**: consumer-agnostic reusable outputs
- **Ops**: operator/service-scope controls (prefix on routes and scheduler jobs)
