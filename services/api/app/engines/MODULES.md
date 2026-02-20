# Engine module boundaries (incremental refactor)

This project now includes boundary modules intended to break monolith engines into safer units.

## analyst_modules
- `evidence` (currently represented via `AnalystOrchestrator.build_evidence`)
- `facts_signals`
- `valuation`
- `ranking`
- `persistence` (next step)

## docloader_modules
- SEC client
- parser
- facts loader
- writer
- retry policy (next step)

## screener_modules
- universe
- filters
- scoring
- explainability + snapshots

## advisor_modules
- intent router
- retrieval
- answer builder
- guardrails

These are additive/non-breaking scaffolds so we can migrate functionality in slices without interrupting production behavior.

## Migrated in Phase 2 (implemented)
- Analyst config persistence moved into `analyst_modules/config_store.py` and wired from `analyst.py`.
- Analyst per-symbol input prep (price/evidence/facts/valuation/target precompute) moved into `analyst_modules/pipeline.py` and wired from `run_analyst_latest`.
- Analyst scoring/decision assembly + checklist enrichment moved into `analyst_modules/ranking.py` and wired from `run_analyst_latest`.
- Analyst narrative/facts merge branch (LLM + fallback path) moved into `analyst_modules/evidence.py` and wired from `run_analyst_latest`.
- Analyst DB persistence writers moved into `analyst_modules/persistence.py` and wired from `_write_research` / `_write_rankings` wrappers.
- Docloader ingestion control moved into `docloader_modules/control.py` and wired from `docloader.py`.
