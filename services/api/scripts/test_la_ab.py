#!/usr/bin/env python3
"""Phase 7.4 A/B smoke — run the Lead Analyst on a symbol under a
specified Anthropic model. Used to compare Sonnet (default) vs
Opus on the same deterministic canonical triad.

Usage:
    python -m scripts.test_la_ab UBER claude-opus-4-1-20250805
    python -m scripts.test_la_ab JNJ  claude-sonnet-4-6

Never persists. Prints a tight summary so we can diff the two runs
side-by-side.
"""
from __future__ import annotations

import json
import os
import sys
import time

os.environ.setdefault("LEAD_ANALYST_ENABLED", "1")
os.environ.setdefault("LA_RECONCILE_VERDICT", "1")
os.environ.setdefault("LA_CALIBRATOR_BEAR_V2", "1")
os.environ.setdefault("RISK_FACTORS_ENABLED", "1")
os.environ.setdefault("OPPORTUNITIES_ENABLED", "1")
os.environ.setdefault("TRANSCRIPTS_ENABLED", "1")


def main(symbol: str, model: str) -> int:
    # Override the module-level model constant BEFORE importing downstream
    # call sites that close over it. run_lead_analyst reads
    # LEAD_ANALYST_MODEL at module-import time, so set it here first.
    os.environ["LEAD_ANALYST_MODEL"] = model
    from app.engines import lead_analyst as _la
    _la.LEAD_ANALYST_MODEL = model  # belt + braces

    from app.engines.lead_analyst import run_lead_analyst
    from app.db import get_engine
    from sqlalchemy import text

    symbol = symbol.upper()
    print(f"=== A/B smoke: {symbol} on {model} ===")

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

    sp = verdict.get("scenario_probabilities") or {}
    caveats = verdict.get("caveats") or []
    print(f"\n  view          = {verdict.get('view')}")
    print(f"  conviction    = {verdict.get('conviction_score')}")
    print(f"  target_low    = {verdict.get('target_low')}")
    print(f"  target_base   = {verdict.get('target_base')}")
    print(f"  target_high   = {verdict.get('target_high')}")
    print(f"  expected      = {verdict.get('expected_price')}")
    upside = None
    if price and verdict.get("expected_price"):
        upside = (float(verdict["expected_price"]) / price - 1.0) * 100
        print(f"  upside        = {upside:+.1f}%")
    print(f"  probs         = bull={sp.get('bull')} base={sp.get('base')} bear={sp.get('bear')}")
    print(f"  probs.rationale:\n    {sp.get('rationale')}")
    print(f"  _forced_view_override = {verdict.get('_forced_view_override')}")
    print(f"  _finalize_retries     = {verdict.get('_finalize_retries', 0)}")
    print(f"  _reconciliation_forced= {verdict.get('_reconciliation_forced')}")
    # Phase 7.8b — LLM usage + cost telemetry
    usage = verdict.get("_llm_usage") or {}
    if usage:
        print(
            f"  _llm_usage            = in={usage.get('input_tokens')} "
            f"out={usage.get('output_tokens')} "
            f"cache_read={usage.get('cache_read_input_tokens')} "
            f"cache_create={usage.get('cache_creation_input_tokens')} "
            f"hit_rate={usage.get('cache_hit_rate')} "
            f"est_cost=${usage.get('estimated_cost_usd')}"
        )
    print(f"\n  caveats ({len(caveats)}):")
    for c in caveats:
        print(f"    [{c.get('severity')}] {c.get('category')}: {c.get('description','')[:140]}")
    vp = verdict.get("variant_perception") or ""
    print(f"\n  variant_perception:\n    {vp[:360]}...")
    print()
    return 0


if __name__ == "__main__":
    # Standalone entry point: install the llm_usage ledger, which is
    # otherwise only applied by main.py's startup patch — without it this
    # script spends real money invisibly.
    from app.integrations.llm_usage import ensure_tracking_for_standalone_run
    ensure_tracking_for_standalone_run('test la ab')

    if len(sys.argv) < 3:
        print("Usage: python -m scripts.test_la_ab SYMBOL MODEL", file=sys.stderr)
        sys.exit(1)
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
