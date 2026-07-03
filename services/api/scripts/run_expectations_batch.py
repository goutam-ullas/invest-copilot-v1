#!/usr/bin/env python3
"""Run the Expectations Engine (expectations_engine:v1) over a symbol set.

Mirrors scripts/run_lead_analyst_batch.py's flags:

  --symbols=NVDA,KO,AAPL   explicit symbol list (overrides the universe)
  --all                    the full coverage universe (active + watching)
  --tier=watching          restrict the universe to one coverage tier
  --no-llm                 deterministic seats only (cheap smoke; no LLM cost)
  --region=us              region (default us)
  --seed=12345             MC seed (determinism)

"Run nightly from the moment it works — these runs ARE the burn-in." The batch
persist path is GATED by XE_ENGINE_ENABLED (default off): without it,
run_symbol_batch returns skipped=True. Pass XE_ENGINE_ENABLED=1 to actually
persist the ledger + forecast_distributions + the compat rows.

This writes the analyst_rankings/analyst_research COMPAT rows under
model_version='expectations_engine:v1' but does NOT flip any read path — the
existing surfaces still read lead_analyst:v1 until the separate cutover step.
"""
from __future__ import annotations

import logging
import os
import sys
import time

logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
logging.getLogger("app.engines.expectations").setLevel(logging.INFO)

from sqlalchemy import text  # noqa: E402

from app.db import get_engine  # noqa: E402
from app.engines.expectations.expectations_pipeline import (  # noqa: E402
    run_symbol, persist_symbol, run_symbol_batch, _flag_enabled,
)


def _load_universe(tier: str | None = None) -> list[str]:
    """Coverage universe from coverage_universe (active_coverage + watching),
    optionally restricted to one tier. Falls back to the screener top names."""
    eng = get_engine()
    syms: list[str] = []
    with eng.connect() as conn:
        try:
            if tier:
                rows = conn.execute(text(
                    "SELECT DISTINCT symbol FROM coverage_universe "
                    "WHERE tier = :t AND removed_at IS NULL ORDER BY symbol"
                ), {"t": tier}).fetchall()
            else:
                rows = conn.execute(text(
                    "SELECT DISTINCT symbol FROM coverage_universe "
                    "WHERE removed_at IS NULL ORDER BY symbol"
                )).fetchall()
            syms = [r[0] for r in rows if r[0]]
        except Exception as e:
            print(f"WARN: coverage_universe read failed ({e}); trying screener")
    if not syms:
        with eng.connect() as conn:
            try:
                latest = conn.execute(text(
                    "SELECT MAX(run_ts) FROM screen_results WHERE score_total IS NOT NULL"
                )).scalar()
                if latest:
                    rows = conn.execute(text(
                        "SELECT DISTINCT symbol FROM screen_results "
                        "WHERE run_ts = :ts AND symbol IS NOT NULL ORDER BY symbol LIMIT 100"
                    ), {"ts": latest}).fetchall()
                    syms = [r[0] for r in rows if r[0]]
            except Exception as e:
                print(f"WARN: screener fallback failed: {e}")
    return syms


def main() -> int:
    symbols: list[str] = []
    tier: str | None = None
    region = "us"
    run_llm = True
    seed = 12345
    want_all = False

    for arg in sys.argv[1:]:
        if arg.startswith("--symbols="):
            symbols = [s.strip().upper() for s in arg.split("=", 1)[1].split(",") if s.strip()]
        elif arg == "--all":
            want_all = True
        elif arg.startswith("--tier="):
            tier = arg.split("=", 1)[1].strip()
        elif arg.startswith("--region="):
            region = arg.split("=", 1)[1].strip()
        elif arg == "--no-llm":
            run_llm = False
        elif arg.startswith("--seed="):
            try:
                seed = int(arg.split("=", 1)[1])
            except ValueError:
                pass
        elif arg in ("-h", "--help"):
            print(__doc__)
            return 0

    if not symbols and (want_all or tier):
        symbols = _load_universe(tier)

    if not symbols:
        print("No symbols. Use --symbols=X,Y or --all or --tier=watching.")
        return 1

    if not _flag_enabled():
        print("NOTE: XE_ENGINE_ENABLED is off — the batch persist path is a "
              "no-op. Set XE_ENGINE_ENABLED=1 to persist. Running a DRY per-symbol "
              "pass (no writes) so you can inspect output...")
        eng = get_engine()
        with eng.connect() as conn:
            for sym in symbols:
                t0 = time.time()
                res = run_symbol(sym, region, conn=conn, run_llm=run_llm, seed=seed)
                dt = time.time() - t0
                if res.get("abstain"):
                    reasons = (res.get("abstain_decision") or {}).get("reasons")
                    print(f"  {sym:6} ABSTAIN ({dt:.1f}s) reasons={reasons}")
                elif not res.get("ok"):
                    print(f"  {sym:6} ERROR ({dt:.1f}s) {res.get('reason') or res.get('error')}")
                else:
                    c = res.get("compat") or {}
                    print(f"  {sym:6} {c.get('view'):8} conv={c.get('conviction')} "
                          f"upside={c.get('upside_pct')} ({dt:.1f}s)")
                try:
                    conn.rollback()
                except Exception:
                    pass
        return 0

    # persist path (flag on)
    print(f"Running Expectations Engine over {len(symbols)} symbols "
          f"(region={region}, run_llm={run_llm}, seed={seed})...")
    t0 = time.time()
    result = run_symbol_batch(symbols, region, run_llm=run_llm, seed=seed)
    print(f"Done in {time.time() - t0:.1f}s: {result}")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
