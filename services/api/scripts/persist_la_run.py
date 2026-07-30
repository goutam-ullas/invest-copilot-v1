#!/usr/bin/env python3
"""Phase 7.9 prep — run the Lead Analyst on a symbol AND persist to
analyst_research so the frontend sees the full Phase 7.5+7.6+7.7+7.8
payload (modeling_frame, per_scenario_assumptions,
per_scenario_method_prices, per_scenario_blended_prices,
reconciliation_insights, variant_perception, caveats, llm_usage).

Differs from scripts/test_la_ab.py which runs in-memory only and never
persists. Use this script to populate scenario_detail for symbols being
used in UI polish work or demos.

Usage:
    python -m scripts.persist_la_run AAPL
    python -m scripts.persist_la_run TSLA claude-opus-4-7

Second arg is optional — defaults to LEAD_ANALYST_MODEL env var (Opus
4.7 in production).
"""
from __future__ import annotations

import os
import sys
import time

# Match the env defaults the test_la_ab smoke script uses so behavior is
# identical up to the persist step.
os.environ.setdefault("LEAD_ANALYST_ENABLED", "1")
os.environ.setdefault("LA_RECONCILE_VERDICT", "1")
os.environ.setdefault("LA_CALIBRATOR_BEAR_V2", "1")
os.environ.setdefault("LA_SCENARIO_PIPELINE", "1")
os.environ.setdefault("RISK_FACTORS_ENABLED", "1")
os.environ.setdefault("OPPORTUNITIES_ENABLED", "1")
os.environ.setdefault("TRANSCRIPTS_ENABLED", "1")


def main(symbol: str, model: str | None = None) -> int:
    # Resolve model with same precedence as test_la_ab
    model = model or os.environ.get("LEAD_ANALYST_MODEL") or "claude-opus-4-8"
    os.environ["LEAD_ANALYST_MODEL"] = model

    from app.engines import lead_analyst as _la
    _la.LEAD_ANALYST_MODEL = model  # belt + braces

    from app.engines.lead_analyst import run_lead_analyst, persist_verdict
    from app.db import get_engine
    from sqlalchemy import text

    symbol = symbol.upper()
    print(f"=== persist_la_run: {symbol} on {model} ===")

    eng = get_engine()
    with eng.connect() as conn:
        row = conn.execute(text("""
            SELECT price, market_cap, sector, industry
            FROM screen_results
            WHERE symbol = :sym
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": symbol}).fetchone()
    if not row:
        print(f"ERROR: no screen_results row for {symbol}", file=sys.stderr)
        return 2
    price = float(row[0]) if row[0] is not None else None
    market_cap = float(row[1]) if row[1] is not None else None
    sector, industry = row[2], row[3]

    briefing = (
        f"Symbol: {symbol}\nSector: {sector}\nCurrent Price: ${price:.2f}\n"
        f"Market Cap: ${(market_cap or 0) / 1e9:.1f}B\n\n"
        "Build the valuation using your tools. Report with probability-"
        "weighted expected_price and scenario_probabilities consistent "
        "with your view."
    )

    t0 = time.time()
    verdict = run_lead_analyst(
        symbol=symbol,
        quant_briefing_text=briefing,
        evidence_context="",
        sector=sector,
        price=price,
        market_cap=market_cap,
    )
    dt = time.time() - t0
    print(f"[{model}] LA finished in {dt:.1f}s")

    # Same tight summary as test_la_ab
    sp = verdict.get("scenario_probabilities") or {}
    print(f"  view          = {verdict.get('view')}")
    print(f"  conviction    = {verdict.get('conviction_score')}")
    print(f"  target_base   = {verdict.get('target_base')}")
    upside = None
    if price and verdict.get("expected_price"):
        upside = (float(verdict["expected_price"]) / price - 1.0) * 100
        print(f"  upside        = {upside:+.1f}%")
    print(f"  probs         = bull={sp.get('bull')} base={sp.get('base')} bear={sp.get('bear')}")
    print(f"  _finalize_retries = {verdict.get('_finalize_retries', 0)}")

    usage = verdict.get("_llm_usage") or {}
    if usage:
        print(
            f"  cost=${usage.get('estimated_cost_usd')} "
            f"cache_hit={usage.get('cache_hit_rate')}"
        )

    # Audit: confirm the scenario pipeline artifacts are on the verdict
    # before persistence. If any are missing the row will still write but
    # the frontend ScenarioAnalysisPanel will render nothing.
    pipeline_ok = True
    for key in (
        "per_scenario_assumptions",
        "per_scenario_method_prices",
        "per_scenario_blended_prices",
    ):
        present = verdict.get(key) is not None
        marker = "✓" if present else "✗"
        print(f"  {marker} verdict.{key}")
        if not present:
            pipeline_ok = False
    ro = verdict.get("run_overrides") or {}
    mf_present = isinstance(ro, dict) and ro.get("modeling_frame") is not None
    marker = "✓" if mf_present else "✗"
    print(f"  {marker} run_overrides.modeling_frame")
    if not mf_present:
        pipeline_ok = False

    # Persist. This writes to analyst_research + symbol_assumptions +
    # analyst_predictions, same as the production path.
    print(f"\n  persisting verdict for {symbol}...")
    t1 = time.time()
    ok = persist_verdict(
        symbol=symbol,
        verdict=verdict,
        sector=sector,
        price=price,
        region="us",
    )
    dt_persist = time.time() - t1
    if ok:
        print(f"  ✓ persisted in {dt_persist:.1f}s")
    else:
        print(f"  ✗ persist_verdict returned False (check logs)")
        return 3

    # Verify by reading back. Column names on analyst_research are `view`
    # and `conviction` (not analyst_view / conviction_score — those are
    # verdict-side names).
    with eng.connect() as conn:
        chk = conn.execute(text("""
            SELECT
                view,
                conviction,
                run_ts,
                checklist_json ? 'modeling_frame' AS has_frame,
                checklist_json ? 'per_scenario_assumptions' AS has_psa,
                checklist_json ? 'per_scenario_method_prices' AS has_psm,
                checklist_json ? 'per_scenario_blended_prices' AS has_psb,
                checklist_json ? 'reconciliation_insights' AS has_ri,
                checklist_json ? 'llm_usage' AS has_usage
            FROM analyst_research
            WHERE symbol = :sym AND region = 'us'
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": symbol}).fetchone()
    if chk:
        print(
            f"  db verification: view={chk[0]} conv={chk[1]} "
            f"frame={chk[3]} psa={chk[4]} psm={chk[5]} psb={chk[6]} "
            f"ri={chk[7]} usage={chk[8]}"
        )

    print()
    return 0 if pipeline_ok else 4


if __name__ == "__main__":
    # Standalone entry point: install the llm_usage ledger, which is
    # otherwise only applied by main.py's startup patch — without it this
    # script spends real money invisibly.
    from app.integrations.llm_usage import ensure_tracking_for_standalone_run
    ensure_tracking_for_standalone_run('persist la run')

    if len(sys.argv) < 2:
        print("Usage: python -m scripts.persist_la_run SYMBOL [MODEL]", file=sys.stderr)
        sys.exit(1)
    sym = sys.argv[1]
    mdl = sys.argv[2] if len(sys.argv) >= 3 else None
    raise SystemExit(main(sym, mdl))
