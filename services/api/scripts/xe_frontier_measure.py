#!/usr/bin/env python
"""Measure `implied_frontier` on the live kernel, so the commit-or-delete
decision rests on numbers rather than on the module's own argument.

WHY NOW. `implied_frontier.py` has sat untracked since 2026-08-01. It was
withheld for one stated reason: its numbers rested on a `margin_start` that was
wrong for ~77% of names. Phase 0 fix A is now LIVE in prod
(`XE_INVERSION_MARGIN_START_LATEST=1`) and `build_pit_kernel` was repaired
(`ce07452a`) to delegate to `xe._margin_now` and pass `s2c`/`maint_pct`, so the
helper now builds the same kernel production runs. The blocker is gone; the
measurement it was waiting for is this one.

THE CLAIM UNDER TEST. Publishing "the market implies X% revenue growth" states one
arbitrary tie-break as a fact — the split between growth and margin is decided by
the relative tightness of two priors that encode no economics. If that is true,
the frontier's CAGR range should be WIDE relative to the differences the product
reports as meaningful. If the range is narrow, the point solve was already an
adequate summary and this module is complexity for nothing. **Both outcomes are
reportable and the decision rule is fixed below.**

DECISION RULE (declared before the run):
  * COMMIT if (a) coverage is high enough to be a product surface — a frontier
    for >=70% of the universe — AND (b) the median CAGR range across the grid
    exceeds 5pp, i.e. the tie-break is materially load-bearing.
  * DELETE if coverage is poor or the median range is under ~2pp (the point solve
    already says what there is to say).
  * REPORT AND DECIDE BY HAND in between.

Zero LLM spend. Read-only: `persist=False` throughout, nothing is written.

    PYTHONPATH=. python -u scripts/xe_frontier_measure.py > frontier.json
"""
from __future__ import annotations

# Without this the measurement runs on code defaults — every repair channel
# off, exit-multiple scale 1.0 — and reports a frontier production would never
# produce. The first run of this script did exactly that; the artifact's own
# `kernel_flags` block is what caught it.
from app.core.local_parity import apply_prod_parity as _apply_parity
_apply_parity()

import json
import sys
from datetime import date, datetime, timezone

REGION = "us"


def main(argv: list[str]) -> int:
    anchor = argv[1] if len(argv) > 1 else date.today().isoformat()

    from app.db import get_engine
    from app.evals.research_universe import members, RESEARCH_UNIVERSE_ID, universe_sha
    from app.evals.assumption_formation import build_pit_kernel
    from app.engines.expectations.implied_frontier import implied_frontier
    from app.engines.expectations import expectations_inversion as xe

    syms = list(members())
    rows: list[dict] = []
    conn = get_engine().connect()
    try:
        for i, sym in enumerate(syms):
            rec: dict = {"symbol": sym}
            try:
                k = build_pit_kernel(sym, conn, anchor, region=REGION, apply_fix=True)
            except Exception as e:
                k = None
                rec["kernel_error"] = str(e)[:200]
            if not k:
                rec["kernel_ok"] = False
                rows.append(rec)
            else:
                rec["kernel_ok"] = True
                rec["margin_start"] = k.get("margin_start")
                rec["spot"] = k.get("spot")
                rec["point_cagr"] = k.get("implied_5y_cagr")
                # The point solve's OWN terminal margin — the frontier grid is
                # anchored on `margin_start`, so these differ whenever the solve
                # pushed margin away from today's level. That difference IS the
                # tie-break this module exists to expose.
                rec["point_terminal_margin"] = k.get("terminal_margin")
                rec["solve_method"] = (k.get("meta") or {}).get("solve_method")
                rec["solve_residual"] = (k.get("meta") or {}).get("solve_residual")
                rec["sector"] = (k.get("meta") or {}).get("sector")
                rec["s2c_present"] = k.get("ctx") is not None and getattr(k["ctx"], "s2c", None) is not None
                f = implied_frontier(k, point_cagr=k.get("implied_5y_cagr"))
                if not f:
                    rec["frontier_ok"] = False
                else:
                    rec["frontier_ok"] = True
                    rec["n_points"] = len(f["points"])
                    rec["cagr_range"] = f["cagr_range"]
                    rec["cagr_span_pp"] = round(
                        (f["cagr_range"][1] - f["cagr_range"][0]) * 100.0, 3)
                    rec["at_flat_margin_cagr"] = f["at_flat_margin_cagr"]
                    rec["points"] = f["points"]
                    rec["interpretation"] = f["interpretation"]
                rows.append(rec)
            if (i + 1) % 10 == 0:
                print(f"# progress {i+1}/{len(syms)}", file=sys.stderr, flush=True)

        out = {
            "artifact": "xe_implied_frontier_measurement",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "anchor": anchor,
            "region": REGION,
            "universe_id": RESEARCH_UNIVERSE_ID,
            "universe_sha": universe_sha(),
            "universe_n": len(syms),
            "apply_fix": True,
            "kernel_flags": {
                "XE_INVERSION_MARGIN_START_LATEST": xe.XE_INVERSION_MARGIN_START_LATEST,
                "XE_INVERSION_GROWTH_REINVESTMENT": xe.XE_INVERSION_GROWTH_REINVESTMENT,
                "XE_INVERSION_BUYBACK_ENABLED": xe.XE_INVERSION_BUYBACK_ENABLED,
                "XE_INVERSION_EXIT_MULTIPLE_ENABLED": xe.XE_INVERSION_EXIT_MULTIPLE_ENABLED,
            },
            "rows": rows,
        }
        print(json.dumps(out, default=str))
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
