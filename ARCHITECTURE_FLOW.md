# Architecture Flow

```mermaid
flowchart TD
    U[Consumer] --> A1[Consumer Advisor Agent<br/>app.engines.advisor]
    A1 --> I1[Intent Router + Plan Builder<br/>app.engines.advisor_intent]
    I1 --> G1[Recommendation Policy Gate<br/>readiness thresholds]
    A1 --> A2[Consumer Analyst Agent<br/>app.engines.analyst_agent]
    A2 --> A3[Shared Analyst Agents<br/>core analyst + deep dive + quality eval]
    A2 --> A4[Shared Data Agent<br/>freshness + external ingestion]
    A3 --> A1
    A2 --> A1
    G1 --> A1

    T1[Discovery Tool<br/>app.engines.screener.discovery_task] --> DB[(Neon Postgres<br/>screen_universe, scores, results,<br/>docs, facts, research, runs)]
    T2[Hybrid Screener Tool<br/>app.engines.screener.run_hybrid_screener_configurable] --> DB
    T3[Doc Loader Tool<br/>app.engines.docloader.run_doc_loader_latest] --> DB
    T3 --> OS[(Object Store<br/>filing html/text artifacts)]
    T4[Market Data Sync Tool<br/>app.engines.backfill.run_market_price_sync] --> DB

    A4 --> T1
    A4 --> T3
    A4 --> T4

    T5[Core Analyst Tool<br/>app.engines.analyst.run_analyst_latest] --> DB
    T8[Industry Analyst Tool<br/>app.engines.industry_analyst.run_industry_analyst_latest] --> DB
    T6[Deep Dive Tool<br/>app.engines.analyst_deep_dive.run_analyst_deep_dive] --> DB
    T7[Quality Eval Tool<br/>app.engines.quality_eval.run_quality_eval] --> DB

    A3 --> T5
    A3 --> T8
    A3 --> T6
    A3 --> T7

    DB --> A3
    DB --> A2
    DB --> A1
    OS --> T5
    OS --> T6

    X1[Market Data Providers<br/>Finnhub, Polygon, Stooq, AlphaVantage] --> T1
    X1 --> T2
    X1 --> T4
    X2[SEC / XBRL / NSE Sources] --> T3

    X3[OpenAI API<br/>LLM reasoning] --> A1
    X3 --> A2
    X3 --> T5

    O1[Durable Jobs Engine<br/>app.workers.durable_jobs] --> T3
    O1 --> T4
    O1 --> T5
    O1 --> T6
    O1 --> T7
    O1 --> A2

    O2[Ops Control Plane<br/>app.routes.engines] --> O1
    O2 --> DB
```

## Layer Guide
- `Consumer Interface`: Consumer Advisor Agent.
- `Consumer Orchestration`: Consumer Analyst Agent.
- `Shared Intelligence`: Shared Analyst Agents.
- `Shared Freshness`: Shared Data Agent.
- `Deterministic Tools`: Discovery, Screener, Doc Loader, Market Sync, Analyst, Industry Analyst, Deep Dive, Quality Eval.
- `Orchestration`: Durable Jobs Engine + Ops Control Plane.

## Canonical Naming
- Full naming standard and route mapping: `ARCHITECTURE_NOMENCLATURE.md`.

## Research Factory v2 (implemented additive layer)
- Shared research packets:
  - `app.engines.shared_research_orchestrator.run_shared_research_refresh`
  - Domain workers:
    - `app.engines.shared_fundamentals_analyst`
    - `app.engines.shared_valuation_analyst`
    - `app.engines.shared_industry_analyst`
    - `app.engines.shared_management_analyst`
    - `app.engines.shared_news_event_analyst`
    - `app.engines.shared_risk_analyst`
- User overlay pipeline:
  - `app.engines.user_strategy_agent`
  - `app.engines.user_analyst_orchestrator`
  - `app.engines.recommendation_gate`
  - `app.engines.portfolio_constructor`
  - `app.engines.rebalance_worker`
- Evaluation layer:
  - `app.engines.eval_recommendation`
  - `app.engines.eval_calibration`
- API surfaces:
  - `/engines/ops/shared-research/*`
  - `/engines/user/strategy/*`
  - `/engines/user/analyst/*`
  - `/engines/user/recommendations/*`
  - `/engines/user/portfolio/*`
  - `/engines/user/rebalance/*`
  - `/engines/ops/eval/*`

## External Data Source Map (primary-first, thin paid fallback)
- Canonical registry module:
  - `app.engines.source_registry`
  - Persists mapped source metadata into `source_quality_registry`
  - Exposes:
    - `GET /engines/ops/data-sources/map`
    - `POST /engines/ops/data-sources/sync`
- Source tiers:
  - `primary_public`: SEC EDGAR submissions/archives, SEC XBRL companyfacts API + bulk ZIP, NSE filings + NSE XBRL
  - `thin_paid`: Finnhub, Polygon, Alpha Vantage, Marketaux
  - `fallback_public`: Stooq delayed quotes
  - `internal_cache`: Docloader object store (S3/FS) for artifact reuse
- Routing policy (enforced in map output):
  - Primary public sources first
  - Then thin paid providers (Phase 1 default: `polygon` / Massive)
  - Then delayed public fallback
  - Always prefer internal DB/object-store artifacts before external refetch
