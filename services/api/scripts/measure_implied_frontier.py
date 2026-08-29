"""Measure the implied frontier across the research universe.

Re-creates `xe-implied-frontier-measurement-*.json`. The original was ad-hoc and
was not kept, so the numbers it produced could not be reproduced -- which
matters now, because the 2026-08-28 run predates the discovery that all seven
DCF v2 flags were missing from prod-parity.env and therefore priced on a
different kernel than production. Committed this time.

The artifact records the FULL kernel_config, not the four inversion channels the
first version recorded: the earlier artifact omitted the exit-multiple scale and
the DCF family, so it could not tell you which kernel produced it.
"""
from __future__ import annotations
import json, os, sys, statistics as st
from datetime import datetime, timezone

from app.core.local_parity import apply_prod_parity
apply_prod_parity()

from app.db import get_engine
from app.evals.research_universe import members, universe_sha
from app.evals.assumption_formation import build_pit_kernel
from app.engines.expectations.implied_frontier import implied_frontier
from app.engines.expectations.expectations_inversion import kernel_config, kernel_id

ANCHOR = os.getenv("FRONTIER_ANCHOR") or datetime.now(timezone.utc).strftime("%Y-%m-%d")
OUT = sys.argv[1] if len(sys.argv) > 1 else f"/tmp/frontier-{ANCHOR}.json"

syms = list(members())
rows = []
with get_engine().connect() as conn:
    for i, sym in enumerate(syms, 1):
        row = {"symbol": sym, "kernel_ok": False, "frontier_ok": False}
        try:
            k = build_pit_kernel(sym, conn, ANCHOR, apply_fix=True)
            if k:
                row.update(kernel_ok=True, spot=k.get("spot"),
                           sector=(k.get("meta") or {}).get("sector"),
                           point_cagr=k.get("implied_5y_cagr"),
                           margin_start=k.get("margin_start"))
                fr = implied_frontier(k, point_cagr=k.get("implied_5y_cagr"))
                if fr:
                    rng = fr.get("cagr_range") or []
                    row.update(
                        frontier_ok=True, cagr_range=rng,
                        cagr_span_pp=round((rng[1] - rng[0]) * 100, 2) if len(rng) == 2 else None,
                        n_points=len(fr.get("points") or []),
                        at_flat_margin_cagr=fr.get("at_flat_margin_cagr"))
        except Exception as e:
            row["error"] = str(e)[:120]
        rows.append(row)
        if i % 25 == 0:
            print(f"  {i}/{len(syms)}", flush=True)

ok = [r for r in rows if r.get("frontier_ok")]
spans = sorted(r["cagr_span_pp"] for r in ok if r.get("cagr_span_pp") is not None)
art = {
    "artifact": "xe_implied_frontier_measurement",
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "anchor": ANCHOR, "region": "us", "universe_id": "ru:v2",
    "universe_sha": universe_sha(), "universe_n": len(syms),
    "apply_fix": True,
    # The FULL kernel, not four of its channels.
    "kernel_config": kernel_config(None), "kernel_id": kernel_id(None),
    "summary": {
        "kernel_ok": sum(1 for r in rows if r.get("kernel_ok")),
        "frontier_ok": len(ok),
        "median_span_pp": st.median(spans) if spans else None,
        "share_span_gt_5pp": round(sum(1 for s in spans if s > 5) / len(spans), 4) if spans else None,
        "share_span_lt_2pp": round(sum(1 for s in spans if s < 2) / len(spans), 4) if spans else None,
    },
    "rows": rows,
}
json.dump(art, open(OUT, "w"), indent=1, default=str)
s = art["summary"]
print(f"\n  universe {len(syms)} · kernel {s['kernel_ok']} · frontier {s['frontier_ok']}")
print(f"  median span {s['median_span_pp']}pp · >5pp {s['share_span_gt_5pp']} · <2pp {s['share_span_lt_2pp']}")
print(f"  kernel_id {art['kernel_id']}")
print(f"  wrote {OUT}")
