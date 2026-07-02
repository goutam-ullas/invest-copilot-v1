# app/engines/expectations/__init__.py
"""Expectations Engine — Phase 0 substrate (forward-only forecast ledger).

Modules:
  scoring           — pure proper-scoring math (pinball / CRPS / RPS / Brier /
                      interval coverage). No DB, no I/O.
  common            — shared DB helpers: PIT-safe price lookups, idio-vol
                      estimation, consensus snapshots, ledger row insertion.
  baselines         — versioned, immutable baseline forecasters (uniform /
                      consensus-implied / random-walk naive / revision
                      momentum). Baselines write their own ledger rows so
                      they are scored identically to every other source.
  forecast_resolver — nightly resolution job: scores matured ledger rows,
                      fills forecast_scores, refreshes source_scoreboard.
  incumbent_adapter — one-off + nightly sweep mapping persisted
                      lead_analyst:v1 verdicts into ledger rows (historical
                      reference series; the old engine is NOT a parallel arm).

All entry points are flag-gated (env prefix XE_, default off) and follow the
engine contract: return {"ok": bool, ...}, never raise.
"""
from __future__ import annotations
