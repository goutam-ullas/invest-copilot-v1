# Architecture Nomenclature

This document defines the canonical agent/engine topology for this codebase.

## 1) Top-Level Agent Model

### 1.1 Consumer Advisor Agent (Only Consumer-Facing Agent)
- Purpose: The single conversational interface for end users.
- Responsibilities:
  - Understand user intent.
  - Parse intent with a hybrid router (deterministic rules + constrained LLM classifier).
  - Answer directly when grounded data is sufficient.
  - Delegate analysis or refresh tasks to downstream agents/tools.
  - Orchestrate handovers and return unified responses.
  - Enforce recommendation policy gate before returning definitive BUY/HOLD/SELL outputs.
- Core code: `services/api/app/engines/advisor.py`
- Intent/router policy module: `services/api/app/engines/advisor_intent.py`
- Primary routes:
  - `POST /advisor/ask`
  - `POST /advisor/set-screener`

### 1.2 Consumer Analyst Agent (Per-Consumer, Strategy-Aware)
- Purpose: Consumer-specific analysis orchestrator with per-user tunables/methods.
- Responsibilities:
  - Translate user financial goals into executable research plans.
  - Select strategy parameters, valuation methodology, and run sequence per user.
  - Invoke deterministic tools/engines and return artifacts to Advisor Agent.
- Core code: `services/api/app/engines/analyst_agent.py`
- Primary routes:
  - `POST /engines/analyst-agent/session`
  - `POST /engines/analyst-agent/session/{session_id}/message`
  - `POST /engines/analyst-agent/session/{session_id}/artifact`
  - `POST /engines/analyst-agent/session/{session_id}/run`
  - `GET /engines/analyst-agent/session/{session_id}`
  - `GET /engines/analyst-agent/session/{session_id}/artifacts`
  - `GET /engines/analyst-agent/artifacts/{artifact_id}`

### 1.3 Shared Analyst Agents (Consumer-Agnostic, Stock-Centric)
- Purpose: Shared analyst outputs per stock/symbol that can be reused by all consumers.
- Components:
  - `Core Shared Analyst Engine` -> `services/api/app/engines/analyst.py`
  - `Industry Analyst Engine` -> `services/api/app/engines/industry_analyst.py`
  - `Shared Deep Dive Analyst Engine` -> `services/api/app/engines/analyst_deep_dive.py`
  - `Shared Quality Eval Engine` -> `services/api/app/engines/quality_eval.py`
- Primary routes:
  - `POST /engines/analyst/run`
  - `POST /engines/analyst/run-with-ideas`
  - `POST /engines/analyst/industry/run`
  - `GET /engines/analyst/industry/latest`
  - `GET /engines/analyst/industry/list`
  - `POST /engines/ops/analyst/industry/run`
  - `GET /engines/ops/analyst/industry/latest`
  - `GET /engines/ops/analyst/industry/list`
  - `POST /engines/analyst/deep-dive/run`
  - `POST /engines/analyst/quality-eval/run`
  - `POST /engines/ops/shared-analyst/refresh`
  - `GET /engines/analyst/latest*`
  - `GET /engines/ideas/today`
  - `GET /engines/analyst/changes`

### 1.4 Shared Data Agent (Freshness + External Data Reliability)
- Purpose: Keep shared data fresh and complete via external provider ingestion/sync.
- Components:
  - Discovery data prep -> `services/api/app/engines/screener.py` (`discovery_task`)
  - Filings/facts ingestion -> `services/api/app/engines/docloader.py`
  - Market price history sync -> `services/api/app/engines/backfill.py` (`run_market_price_sync`)
- Primary routes:
  - `POST /engines/discovery/run`
  - `POST /engines/doc-loader/run`
  - `POST /engines/ops/market-data/sync/run`
  - `POST /engines/ops/shared-data/refresh`
  - `GET /engines/ops/market-data/sync/latest-meta`

## 2) Deterministic Engine/Tool Layer

These are deterministic (or mostly deterministic) tools callable by agents.

### 2.1 Discovery Ingestion Tool
- Core code: `services/api/app/engines/screener.py` (`discovery_task`)
- External inputs: SEC ticker map + market history providers.
- DB outputs: `screen_universe`.

### 2.2 Hybrid Screener Tool
- Core code: `services/api/app/engines/screener.py` (`run_hybrid_screener_configurable`)
- External inputs: SEC company facts + market history providers.
- DB outputs: `screen_scores`, `screen_results`, `screener_runs`, `screen_enrich_errors`.

### 2.3 Filings & Facts Ingestion Tool (Doc Loader)
- Core code: `services/api/app/engines/docloader.py` (`run_doc_loader_latest`)
- External inputs: SEC EDGAR/XBRL (US), NSE endpoints (India), optional object store.
- DB outputs: `company_docs`, `company_facts`, `docloader_runs`, ingestion state tables.

### 2.4 Market Data Sync Tool
- Core code: `services/api/app/engines/backfill.py` (`run_market_price_sync`)
- External inputs: configured thin vendor/fallback providers via `app/data/market_data.py`.
- DB outputs: `market_price_daily`, `market_data_price_sync_runs`.

### 2.5 Shared Analyst Tooling
- Core code: `services/api/app/engines/analyst.py`
- Inputs: `screen_results` + `company_docs` + `company_facts` + market data bundle.
- Outputs: `analyst_research`, `analyst_rankings`.

### 2.6 Industry Analyst Tooling
- Core code: `services/api/app/engines/industry_analyst.py`
- Inputs: latest `screen_results` + `analyst_rankings`.
- Outputs: `industry_analyst_runs`, `industry_analyst_insights`.

### 2.7 Deep Dive / Quality Tooling
- Core code: `services/api/app/engines/analyst_deep_dive.py`, `services/api/app/engines/quality_eval.py`
- Inputs: shared analyst outputs and shared evidence stores.
- Outputs: `analyst_deep_insights`, `analyst_quality_eval_runs`.

## 3) Delegation and Handover Rules

### 3.1 Consumer Advisor Agent -> Consumer Analyst Agent
- Use when user asks for strategy changes, goal-specific recommendations, or deep comparative analysis.
- Handover contract:
  - Goal/intent.
  - Region/scope.
  - Risk preference.
  - Explicit constraints (capital horizon, exclusions, sector limits).

### 3.2 Consumer Analyst Agent -> Shared Analyst Agents
- Use when reusable stock-level analysis is needed.
- Prefer shared outputs first; trigger new runs only when stale/missing.

### 3.3 Consumer Analyst Agent -> Shared Data Agent
- Use when readiness gates fail due to stale/missing data.
- Trigger deterministic refresh tools instead of improvising with incomplete data.

## 4) Runtime Data Access Policy

### 4.1 Precomputed/Async-First
- Discovery, screener, doc loader, market-data sync, shared analyst, deep-dive, quality-eval.
- Persist to DB/object store for reuse and latency control.

### 4.2 Runtime External Calls (Narrow Scope)
- Advisor Agent may fetch per-candidate live snapshot/consensus for response freshness.
- Shared Analyst tool may use market-data abstraction for price bundle when needed.
- LLM calls are runtime by design in agentic/hybrid steps.

## 5) Orchestration and Ops

### 5.1 Durable Jobs Engine
- Core code: `services/api/app/workers/durable_jobs.py`
- Responsibilities: queueing, lease/heartbeat, retries, timeout/stale reconciliation.
- Routes:
  - `GET /engines/runs`
  - `GET /engines/runs/{run_id}`
  - `POST /engines/ops/runs/{run_id}/retry`

### 5.2 Ops Summary and Control
- Core code: `services/api/app/routes/engines.py`
- Responsibilities: control plane visibility and tunables.
- Routes:
  - `GET /engines/ops/summary`
  - `GET/POST /engines/ops/config`
  - `POST /engines/ops/baseline/capture`
  - `GET /engines/ops/baseline/latest`

## 6) Naming Rules

- Use `Agent` for decision-making/orchestration entities.
- Use `Tool` or `Engine` for deterministic callable workloads.
- `Consumer` means user-scoped behavior and tunables.
- `Shared` means consumer-agnostic reusable outputs.
- `Ops` prefix means service-scope/operator controls.

## 7) Practical Pipeline Vocabulary

When describing the end-to-end flow:
1. `Shared Data Agent` refreshes discovery/filings/facts/market cache.
2. `Shared Analyst Agents` produce reusable stock intelligence.
3. `Consumer Analyst Agent` tailors strategy to a specific user.
4. `Consumer Advisor Agent` is the only user-facing interface and returns final guidance.
