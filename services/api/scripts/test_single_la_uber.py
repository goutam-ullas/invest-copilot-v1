#!/usr/bin/env python3
"""
Phase 7.2 smoke — run the Lead Analyst on UBER with verdict reconciliation
enabled and pretty-print the result. Used to validate that:

  1. view is derived from expected_price (agent can't ship contradictions)
  2. scenario_probabilities + expected_price are populated
  3. caveats[] is populated for headwinds the DCF couldn't price in
  4. target_range.expected is persisted
  5. reconciliation_forced is False (agent finalized on 1st or 2nd attempt)

Run inside the Fly machine (or anywhere with the full Python env + DB):
    LA_RECONCILE_VERDICT=1 python -m scripts.test_single_la_uber
"""
from __future__ import annotations

import json
import os
import sys
import time

# Make sure the flag is on for this run even if the env var wasn't exported.
os.environ["LA_RECONCILE_VERDICT"] = "1"
os.environ.setdefault("LEAD_ANALYST_ENABLED", "1")
os.environ.setdefault("RISK_FACTORS_ENABLED", "1")
os.environ.setdefault("OPPORTUNITIES_ENABLED", "1")
os.environ.setdefault("TRANSCRIPTS_ENABLED", "1")


def main(symbol: str = "UBER") -> int:
    from app.engines.lead_analyst import run_lead_analyst, persist_verdict
    from app.db import get_engine
    from sqlalchemy import text

    symbol = symbol.upper()
    print(f"=== Phase 7.2 smoke: {symbol} ===")
    print(f"LA_RECONCILE_VERDICT = {os.environ.get('LA_RECONCILE_VERDICT')}")

    engine = get_engine()

    # Pull the most recent screener row for baseline data.
    with engine.connect() as conn:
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
    print(f"Baseline: price=${price:.2f}, sector={sector}, mkt_cap=${(market_cap or 0) / 1e9:.1f}B")

    # Minimal text briefing — the LA's tools (run_custom_dcf, cross_signal_analysis,
    # segment_model, etc.) pull their own data. The briefing text is mostly for
    # context framing; skipping the full `build_quant_briefing` pipeline is fine
    # for a smoke test.
    briefing_text = (
        f"Symbol: {symbol}\n"
        f"Sector: {sector}\n"
        f"Current Price: ${price:.2f}\n"
        f"Market Cap: ${(market_cap or 0) / 1e9:.1f}B\n\n"
        "Build the valuation using your available tools (DCF, segment model, comps, "
        "stress scenarios). Report with probability-weighted expected_price and "
        "a scenario_probabilities distribution consistent with your view."
    )

    # No evidence context for this smoke — the LA can still run without filings.
    evidence_ctx = ""

    print("\nRunning Lead Analyst ...")
    t0 = time.time()
    verdict = run_lead_analyst(
        symbol=symbol,
        quant_briefing_text=briefing_text,
        evidence_context=evidence_ctx,
        sector=sector,
        price=float(price) if price is not None else None,
        market_cap=float(market_cap) if market_cap is not None else None,
    )
    dt = time.time() - t0
    print(f"LA finished in {dt:.1f}s\n")

    print("=== VERDICT SUMMARY ===")
    print(f"  view                  = {verdict.get('view')}")
    print(f"  conviction            = {verdict.get('conviction_score')}")
    print(f"  target_low            = {verdict.get('target_low')}")
    print(f"  target_base           = {verdict.get('target_base')}")
    print(f"  target_high           = {verdict.get('target_high')}")
    print(f"  scenario_probs        = {verdict.get('scenario_probabilities')}")
    print(f"  expected_price        = {verdict.get('expected_price')}")
    print(f"  # caveats             = {len(verdict.get('caveats') or [])}")
    print(f"  _forced_view_override = {verdict.get('_forced_view_override')}")
    print(f"  _agent_submitted_view = {verdict.get('_agent_submitted_view')}")
    print(f"  _reconciliation_forced= {verdict.get('_reconciliation_forced')}")
    print(f"  _finalize_retries     = {verdict.get('_finalize_retries')}")
    print(f"  risk_reward_ratio     = {verdict.get('risk_reward_ratio')}")
    print(f"  time_to_catalyst_days = {verdict.get('time_to_catalyst_days')}")
    print(f"  variant_perception    = {str(verdict.get('variant_perception'))[:160]}...")

    # Compute derived metrics
    ep = verdict.get("expected_price")
    if ep and price:
        upside = (float(ep) / float(price) - 1) * 100
        print(f"\n  Implied upside from expected_price vs ${price:.2f}: {upside:+.1f}%")

    print("\n=== CAVEATS ===")
    for c in (verdict.get("caveats") or []):
        print(f"  [{c.get('severity','?')}] {c.get('category','?')}: {c.get('description','')[:100]}")
        if c.get("signal_source"):
            print(f"         source: {c['signal_source']}")

    print("\n=== FULL VERDICT (JSON, truncated) ===")
    # Drop the huge _tool_derived + researcher_packet sections for readability
    slim = {k: v for k, v in verdict.items() if k not in ("_tool_derived", "researcher_packet", "run_overrides")}
    print(json.dumps(slim, indent=2, default=str)[:4500])

    # Optionally persist so it shows up in the frontend
    if os.environ.get("PERSIST", "").lower() in ("1", "true", "yes"):
        print("\nPersisting verdict to analyst_research ...")
        ok = persist_verdict(
            symbol=symbol, verdict=verdict,
            sector=sector, price=float(price) if price else None,
        )
        print(f"persist_verdict ok = {ok}")

    return 0


if __name__ == "__main__":
    # Standalone entry point: install the llm_usage ledger, which is
    # otherwise only applied by main.py's startup patch — without it this
    # script spends real money invisibly.
    from app.integrations.llm_usage import ensure_tracking_for_standalone_run
    ensure_tracking_for_standalone_run('test single la uber')

    sym = sys.argv[1] if len(sys.argv) > 1 else "UBER"
    raise SystemExit(main(sym))
