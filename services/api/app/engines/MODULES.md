# Engine Module Boundaries

Monolith engines have been decomposed into focused modules. All migrations are non-breaking — modules are wired from the parent engine.

## Symbol Lifecycle (unified coverage system)
| Module | Purpose |
|---|---|
| `symbol_lifecycle.py` | **Single source of truth** — INDEXED→TRACKED→COVERED→DEEP_COVERED per user+symbol. Auto-syncs on portfolio change. Plan-aware limits. |
| `symbol_enrichment.py` | Centralized per-symbol metadata (profile, sector, market cap, asset class) |
| `coverage_manager.py` | Legacy wrapper — redirects to symbol_lifecycle via guard |
| `coverage_slots.py` | Legacy wrapper — redirects to symbol_lifecycle |
| `symbol_priority.py` | Legacy wrapper — redirects to symbol_lifecycle for Hot/Warm/Cold |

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
