# Engine Module Boundaries

Monolith engines have been decomposed into focused modules. All migrations are non-breaking — modules are wired from the parent engine.

## Symbol Management & Data Priority
| Module | Purpose |
|---|---|
| `coverage_manager.py` | Data refresh priority tiers (`active_coverage` / `watching`). Does NOT gate analysis depth. |
| `symbol_priority.py` | Hot/Warm/Cold data refresh selection for pipeline orchestrator |
| `coverage_slots.py` | Per-user coverage slot allocation for analyst batch |
| `symbol_enrichment.py` | Centralized per-symbol metadata (profile, sector, market cap, asset class) |
| `symbol_lifecycle.py` | Designed but not active in production (table is empty; system falls back to coverage_manager) |
| `reanalysis_triggers.py` | Event-driven refresh — detects material events (earnings, price moves, filings, estimate revisions, rating changes) and triggers full debate reanalysis |
| `quant_briefing.py` | Deterministic quant context assembly for debate agent (valuation, forensic, consensus, technical, insider, sentiment) with sector-aware guidance |
| `debate_agent.py` | Adversarial 3-analyst debate (bull/bear/arbitrator) — runs for ALL symbols, not tiered |

## analyst_modules (migrated)
| Module | Purpose |
|---|---|
| `config_store.py` | Analyst configuration persistence |
| `pipeline.py` | Per-symbol input prep (price, evidence, facts, valuation, targets) |
| `ranking.py` | Scoring, decision assembly, checklist enrichment |
| `evidence.py` | Narrative/facts merge (LLM + fallback paths), structured output parsing |
| `persistence.py` | DB persistence writers for research and rankings |

## docloader_modules (migrated)
| Module | Purpose |
|---|---|
| `control.py` | Ingestion control, rate limiting, retry policy |

## screener_modules
- Universe management
- Filter application
- Scoring computation
- Explainability + snapshots

## advisor_modules
- Intent routing
- Evidence retrieval
- Answer construction
- Guardrails and policy gates
