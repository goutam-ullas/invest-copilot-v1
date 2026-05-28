#!/usr/bin/env python3
"""Backfill clinical_trial_signals for the pharma/biotech cohort.

Usage (from services/api, with venv active):
  PYTHONPATH=. .venv/bin/python scripts/backfill_clinical_trials.py
  PYTHONPATH=. .venv/bin/python scripts/backfill_clinical_trials.py PFE MRK LLY

Sector-gated inside the engine — non-pharma symbols passed on the CLI are
silently skipped. Default scope is the curated entity-override profile set
(same scope the weekly scheduler job uses)."""
from __future__ import annotations

import os
import sys

# The engine respects CLINICAL_TRIALS_ENGINE_ENABLED. For an explicit backfill
# we override to "1" so the runner doesn't no-op even when prod has it off.
os.environ.setdefault("CLINICAL_TRIALS_ENGINE_ENABLED", "1")

from app.engines.clinical_trials_engine import (
    fetch_clinical_signal,
    run_clinical_trials_refresh,
)


def _resolve_profiles(argv: list[str]) -> list[dict]:
    args = [a.upper() for a in argv if a and not a.startswith("-")]
    if args:
        # Build minimal profiles — the engine resolves the sponsor name via
        # entity_resolution.resolve(symbol) when company_name is missing.
        return [
            {"symbol": s, "company_name": None, "sector": "Healthcare"}
            for s in args
        ]
    from app.engines.entity_resolution import iter_override_profiles
    return list(iter_override_profiles())


def main() -> None:
    profiles = _resolve_profiles(sys.argv[1:])
    print(f"Requested {len(profiles)} symbols; running clinical_trials refresh…")
    result = run_clinical_trials_refresh(profiles, region="us")
    print(f"Refresh result: {result}\n")

    # Verification readback for the marquee pharma cohort.
    check = sorted({
        p["symbol"].upper()
        for p in profiles
        if (p.get("sector") or "").lower().startswith(("health", "pharma", "biotech"))
    })[:8]
    for sym in check:
        sig = fetch_clinical_signal(sym)
        if not sig:
            print(f"{sym}: NO DATA")
            continue
        print(
            f"{sym}: P3 active={sig['phase3_active_count']} "
            f"P2={sig['phase2_active_count']} P1={sig['phase1_active_count']} "
            f"| P3 readouts 12mo={sig['phase3_completions_12mo']} "
            f"| sponsor={sig['sponsor_name']!r}"
        )
        for tr in (sig.get("notable_trials") or [])[:3]:
            print(
                f"    [{tr.get('phase')}] {tr.get('title','')[:80]} "
                f"(primary completion {tr.get('primary_completion') or 'n/a'}, "
                f"NCT={tr.get('nct_id')})"
            )


if __name__ == "__main__":
    main()
