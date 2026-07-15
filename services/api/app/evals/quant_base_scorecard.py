# app/evals/quant_base_scorecard.py
"""L1+L2 institutional scorecard runner (zero LLM) — the honest floor.

On EXPANDED_UNIVERSE x QUARTERLY_ANCHORS this:
  1. leak-audits the PIT fundamental features,
  2. builds pit_context for horizons [90, 180, 270, 365],
  3. builds the momentum baseline rows (v4_factor_baseline) and the L2 composite rows,
  4. runs the full forecast_significance panel (composite vs momentum) per horizon,
  5. runs the portfolio_metrics institutional scorecard (L/S + long-only vs the
     equal-weight market) for BOTH the composite and momentum, sector_neutral in
     {True, False}, cost_bps=10 — horizon 90 is the primary NON-overlapping
     quarterly rebalance series; 180/365 reported for the ranking panel too.

Emits one JSON with: leak_audit, per-horizon significance panel, and the
portfolio scorecard. Deterministic. No LLM, no new data.

Run (on the Fly worker, prod DB):
  PYTHONPATH=/app python -m app.evals.quant_base_scorecard --json-out /tmp/quant_scorecard.json
"""
from __future__ import annotations

import argparse
import json
import logging
from typing import Any

from ..db import get_engine
from . import forecast_significance as fs
from . import pit_fundamentals as pf
from . import portfolio_metrics as pm
from . import quant_base as qb
from . import v4_factor_baseline as fb
from .research_config import EXPANDED_UNIVERSE, QUARTERLY_ANCHORS

log = logging.getLogger(__name__)

DEFAULT_HORIZONS = (90, 180, 270, 365)
PORTFOLIO_HORIZONS = (90, 180, 365)   # 90 = non-overlapping primary
COST_BPS = 10.0


def _by_h(rows: list[dict], h: int) -> list[dict]:
    return [r for r in rows if int(r.get("horizon") or 0) == int(h)]


def run(*, symbols: list[str], anchors: list[str], horizons: list[int],
        region: str = "us", n_boot: int = 2000, conn=None) -> dict[str, Any]:
    own = conn is None
    if own:
        conn = get_engine().connect()
    try:
        leak = pf.leak_audit(conn, symbols=list(symbols), anchors=list(anchors))
        context = pf.pit_context(conn, symbols=list(symbols), anchors=list(anchors),
                                 horizons=list(horizons), region=region)
        # momentum baseline (reuse the PIT factor rows) + L2 composite
        factors = fb._factor_metric_rows(conn, anchors=list(anchors), horizons=list(horizons),
                                         region=region, context=context)
        momentum_rows = factors["momentum"]
        composite_rows = qb.build_composite_rows(
            conn, symbols=list(symbols), anchors=list(anchors), horizons=list(horizons),
            region=region, context=context)
    finally:
        if own:
            conn.close()

    result: dict[str, Any] = {
        "ok": True, "version": "quant_base_scorecard:v1", "n_llm_calls_made": 0,
        "region": region, "n_symbols": len(symbols), "anchors": list(anchors),
        "horizons": list(horizons), "cost_bps": COST_BPS,
        "n_context_cells": len(context),
        "n_composite_rows": len(composite_rows), "n_momentum_rows": len(momentum_rows),
        "leak_audit": leak,
        "significance_by_horizon": {},
        "portfolio_scorecard": {},
    }

    # --- significance panel: composite (A) vs momentum (B), per horizon ------
    for h in horizons:
        a = _by_h(composite_rows, h)
        b = _by_h(momentum_rows, h)
        if not a or not b:
            continue
        result["significance_by_horizon"][str(h)] = fs.compare(
            a, b, label_a="composite", label_b="momentum", n_boot=n_boot)

    # --- institutional portfolio scorecard -----------------------------------
    for h in PORTFOLIO_HORIZONS:
        hs = str(h)
        result["portfolio_scorecard"][hs] = {}
        for sn in (True, False):
            key = "sector_neutral" if sn else "unconstrained"
            result["portfolio_scorecard"][hs][key] = {
                "composite": pm.evaluate(composite_rows, horizon=h,
                                         sector_neutral=sn, cost_bps=COST_BPS),
                "momentum": pm.evaluate(momentum_rows, horizon=h,
                                        sector_neutral=sn, cost_bps=COST_BPS),
            }
    return result


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO)
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=",".join(EXPANDED_UNIVERSE))
    ap.add_argument("--anchors", default=",".join(QUARTERLY_ANCHORS))
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--region", default="us")
    ap.add_argument("--n-boot", type=int, default=2000)
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)
    res = run(
        symbols=[s.strip().upper() for s in args.symbols.split(",") if s.strip()],
        anchors=[a.strip() for a in args.anchors.split(",") if a.strip()],
        horizons=[int(x) for x in args.horizons.split(",") if x.strip()],
        region=args.region, n_boot=args.n_boot)
    out = json.dumps(res, indent=2, sort_keys=True, default=str)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            fh.write(out + "\n")
    print(out)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
