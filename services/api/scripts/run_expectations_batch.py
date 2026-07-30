#!/usr/bin/env python3
"""Run the Expectations Engine (expectations_engine:v1) over a symbol set.

Mirrors scripts/run_lead_analyst_batch.py's flags:

  --symbols=NVDA,KO,AAPL   explicit symbol list (overrides the universe)
  --all                    the full coverage universe (active + watching)
  --tier=watching          restrict the universe to one coverage tier
  --no-llm                 deterministic seats only (cheap smoke; no LLM cost)
  --region=us              region (default us)
  --seed=12345             MC seed (determinism)
  --phase-size=50          PHASED sweep: process the universe in chunks of N,
                           printing a health report (publish rate, width
                           min/median/max, ⚠️ DEGENERATE names, est cost) after
                           each phase so a WMT-class pathology surfaces mid-run.
  --start-phase=3          resume a phased sweep from chunk K (1-based)

The breadth-first burn-in leg (front-loaded, operator-run on the worker):
  XE_ENGINE_ENABLED=1 python -m scripts.run_expectations_batch --all --phase-size=50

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
    run_symbol, persist_symbol, run_symbol_batch, _flag_enabled, _symbol_health,
)

# Measured on prod (MSFT, a large well-covered name): 2×Sonnet + 2×Haiku + 1×GPT
# ≈ 26K in / 4.3K out ≈ $0.10. Smaller names are cheaper; treat as an upper-ish
# per-PUBLISHED-symbol estimate (prior-abstained names skip the seats → ~free).
_PER_SYMBOL_COST_USD = float(os.getenv("XE_BURNIN_COST_PER_SYMBOL", "0.10"))


def _report_phase(label: str, result: dict, elapsed: float) -> int:
    """Print a compact health report for one phase and return its degenerate
    count (so the caller can decide to stop). Reads run_symbol_batch's `health`."""
    health = result.get("health") or []
    widths = sorted(h["width"] for h in health if h.get("width"))
    degen = [h["symbol"] for h in health if h.get("degenerate")]
    ran = result.get("symbols_ok", 0) + result.get("errored", 0)
    est_cost = ran * _PER_SYMBOL_COST_USD
    wmin = widths[0] if widths else None
    wmed = widths[len(widths) // 2] if widths else None
    wmax = widths[-1] if widths else None
    print(f"\n── {label} ── {elapsed:.0f}s  ~${est_cost:.2f}")
    print(f"   ok={result.get('symbols_ok')} abstain={result.get('abstained')} "
          f"error={result.get('errored')} | ledger+={result.get('ledger_written')} "
          f"dist+={result.get('distributions_written')} "
          f"compat+={result.get('compat_rows_written')}")
    if widths:
        print(f"   published widths (p90/p10): min/median/max = "
              f"{wmin}/{wmed}/{wmax}x  (n={len(widths)})")
    if degen:
        print(f"   ⚠️  DEGENERATE ({len(degen)}): {', '.join(degen[:20])}"
              f"{' …' if len(degen) > 20 else ''}")
    return len(degen)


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
    # The llm_usage ledger is installed by a startup monkeypatch in main.py, which a
    # standalone `python -m scripts.run_expectations_batch` never runs. So every
    # seat call this batch made was invisible: `SELECT sum(estimated_cost_usd) FROM
    # llm_usage` read ZERO through a run that was really spending ~$0.10/symbol
    # across 4 LLM seats, and a spend check against that table reported "nothing
    # spent" while the meter was simply unplugged. The batch is the single largest
    # LLM consumer in the codebase, so it is the last thing that should be exempt.
    try:
        from app.integrations.llm_usage import install_llm_usage_tracking
        _tracked = install_llm_usage_tracking()
        print(f"llm usage tracking installed: {_tracked}")
    except Exception as e:  # never let observability block the run
        print(f"llm usage tracking UNAVAILABLE ({e}) — spend will be unrecorded")

    symbols: list[str] = []
    tier: str | None = None
    region = "us"
    run_llm = True
    seed = 12345
    want_all = False
    phase_size = 0      # 0 = one shot; >0 = process in chunks of this size
    start_phase = 1     # 1-based: resume the phased sweep from chunk K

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
        elif arg.startswith("--phase-size="):
            try:
                phase_size = max(0, int(arg.split("=", 1)[1]))
            except ValueError:
                pass
        elif arg.startswith("--start-phase="):
            try:
                start_phase = max(1, int(arg.split("=", 1)[1]))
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
        degen = 0
        with eng.connect() as conn:
            for sym in symbols:
                t0 = time.time()
                res = run_symbol(sym, region, conn=conn, run_llm=run_llm, seed=seed)
                dt = time.time() - t0
                h = _symbol_health(sym, res)
                mark = " ⚠️DEGENERATE" if h["degenerate"] else ""
                degen += 1 if h["degenerate"] else 0
                if res.get("abstain"):
                    reasons = (res.get("abstain_decision") or {}).get("reasons")
                    print(f"  {sym:6} ABSTAIN ({dt:.1f}s) reasons={reasons}")
                elif not res.get("ok"):
                    print(f"  {sym:6} ERROR ({dt:.1f}s) {res.get('reason') or res.get('error')}")
                else:
                    c = res.get("compat") or {}
                    print(f"  {sym:6} {str(c.get('view')):8} conv={c.get('conviction')} "
                          f"upside={c.get('upside_pct')} width={h['width']}x{mark} ({dt:.1f}s)")
                try:
                    conn.rollback()
                except Exception:
                    pass
        print(f"\nDRY pass done. degenerate={degen}/{len(symbols)}")
        return 0

    # ---- persist path (flag on) --------------------------------------------
    # One shot, or a PHASED sweep (--phase-size=N) that reports health after each
    # chunk so a WMT-class degeneracy surfaces mid-run instead of after the whole
    # universe. The breadth-first burn-in leg runs `--all --phase-size=50`.
    if phase_size <= 0:
        print(f"Running Expectations Engine over {len(symbols)} symbols "
              f"(region={region}, run_llm={run_llm}, seed={seed})...")
        t0 = time.time()
        result = run_symbol_batch(symbols, region, run_llm=run_llm, seed=seed)
        _report_phase("all", result, time.time() - t0)
        return 0 if result.get("ok") else 1

    phases = [symbols[i:i + phase_size] for i in range(0, len(symbols), phase_size)]
    total_degen = 0
    est_total = len(symbols) * _PER_SYMBOL_COST_USD
    print(f"PHASED sweep: {len(symbols)} symbols in {len(phases)} phases of "
          f"{phase_size} (starting phase {start_phase}); est ≤ ${est_total:.2f} total.")
    for k, chunk in enumerate(phases, start=1):
        if k < start_phase:
            continue
        t0 = time.time()
        result = run_symbol_batch(chunk, region, run_llm=run_llm, seed=seed)
        if not result.get("ok"):
            print(f"\n⚠️  phase {k}/{len(phases)} FAILED: {result.get('error')}")
            print(f"   resume with --start-phase={k} once fixed.")
            return 1
        total_degen += _report_phase(f"phase {k}/{len(phases)}", result, time.time() - t0)
    print(f"\nPHASED sweep complete. total degenerate={total_degen}. "
          f"{'⚠️  Inspect the flagged names before trusting the sweep.' if total_degen else 'Clean.'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
