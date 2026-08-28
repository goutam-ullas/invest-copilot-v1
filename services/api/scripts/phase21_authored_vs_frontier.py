"""Phase 2.1 gate — do historically authored growth rates lie on the
price-consistent frontier?

For every persisted Lead Analyst run carrying an authored scenario growth_cagr,
rebuild the point-in-time frontier for that symbol at that run's date and ask
whether the authored rate is a member of the price-consistent set.

Authored growth_cagr becomes revenue_growth_overrides=[g]*5 (analyst_tools:4949)
-- a flat 5y revenue growth rate, the same unit as the inversion's
implied_5y_cagr. The comparison is apples to apples.

Everything is anchor-bounded: build_pit_kernel takes fundamentals, spot and WACC
as of the anchor. No lookahead.
"""
from __future__ import annotations
import json, sys, collections
from app.core.local_parity import apply_prod_parity
apply_prod_parity()

from sqlalchemy import text
from app.db import get_engine
from app.evals.assumption_formation import build_pit_kernel
from app.engines.expectations.implied_frontier import implied_frontier


def _run_spot(ps):
    """The price the analyst actually valued against, from price_snapshot."""
    if isinstance(ps, str):
        try:
            ps = json.loads(ps.replace("'", '"'))
        except Exception:
            return None
    if isinstance(ps, dict):
        v = ps.get("price")
        return float(v) if isinstance(v, (int, float)) and v > 0 else None
    return float(ps) if isinstance(ps, (int, float)) and ps > 0 else None

OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/phase21.json"

eng = get_engine()
with eng.connect() as conn:
    rows = conn.execute(text("""
        SELECT symbol, region, run_ts, price_snapshot, thesis_json
        FROM analyst_research
        WHERE model_version='lead_analyst:v1'
        ORDER BY run_ts
    """)).fetchall()

    recs = []
    skipped = collections.Counter()
    for sym, region, ts, px, tj in rows:
        ck = (tj if isinstance(tj, dict) else json.loads(tj or "{}")).get("checklist", {})
        psa = ck.get("per_scenario_assumptions") or {}
        authored = {}
        for k in ("bear", "base", "bull"):
            g = (psa.get(k) or {}).get("growth_cagr")
            if isinstance(g, (int, float)):
                authored[k] = float(g)
        if "base" not in authored:
            skipped["no_authored_base_growth"] += 1
            continue

        anchor = ts.strftime("%Y-%m-%d")
        # Measure against the price the analyst actually ran against, not the
        # PIT close: the question is whether the authored number was consistent
        # with the price being valued. Five MSFT rows are "outside" against the
        # PIT close purely because the run used a stale screener price -- that
        # is the price-anchor defect, not an authoring inconsistency, and
        # scoring it as one would blame the architecture for a different bug.
        # lam/T stay frozen at the PIT solve.
        k = build_pit_kernel(sym, conn, anchor, region=region or "us", apply_fix=True)
        fr = None
        if k:
            rs = _run_spot(px)
            used_spot = "run"
            if rs and abs(rs - float(k.get("spot") or 0)) / rs > 0.005:
                k = dict(k)
                k["spot"] = rs
            else:
                used_spot = "pit"
            fr = implied_frontier(k, point_cagr=k.get("implied_5y_cagr"))
        if not fr:
            skipped["no_frontier_at_anchor"] += 1
            recs.append({"symbol": sym, "anchor": anchor, "authored": authored,
                         "frontier": None})
            continue

        rng = fr.get("cagr_range") or []
        lo, hi = (rng + [None, None])[:2]
        if not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)):
            skipped["frontier_no_range"] += 1
            continue
        span = hi - lo
        pt = fr.get("point_solution_cagr")

        entry = {"symbol": sym, "anchor": anchor, "run_price_snapshot": px,
                 "lo": lo, "hi": hi, "span": span, "point_cagr": pt,
                 "n_points": len(fr.get("points") or []),
                 "spot_used": k.get("spot"), "spot_basis": used_spot, "authored": {}}
        for k, g in authored.items():
            inside = lo <= g <= hi
            if inside:
                dist = 0.0
            else:
                dist = (lo - g) if g < lo else (g - hi)
            entry["authored"][k] = {
                "g": g, "inside": inside,
                "dist_pp": round(dist * 100.0, 3),
                "dist_frac_of_span": round(dist / span, 4) if span > 0 else None,
                "vs_point_pp": round((g - pt) * 100.0, 3) if isinstance(pt, (int, float)) else None,
            }
        recs.append(entry)
        print(f"  {sym:6s} {anchor}  frontier[{lo*100:6.1f}%,{hi*100:6.1f}%] "
              f"span={span*100:5.1f}pp  base={authored['base']*100:6.1f}% "
              f"{'IN ' if entry['authored']['base']['inside'] else 'OUT'}"
              f" ({entry['authored']['base']['dist_pp']:+.1f}pp)", flush=True)

scored = [r for r in recs if r.get("frontier") is not None or "lo" in r]
scored = [r for r in recs if "lo" in r]
base_in = [r for r in scored if r["authored"]["base"]["inside"]]

print("\n" + "=" * 66)
print("PHASE 2.1 — authored growth vs the price-consistent frontier")
print("=" * 66)
print(f"LA rows total                 : {len(rows)}")
print(f"skipped                       : {dict(skipped)}")
print(f"scored (frontier + authored)  : {len(scored)}")
if scored:
    print(f"base INSIDE cagr_range        : {len(base_in)}/{len(scored)} "
          f"({len(base_in)/len(scored):.0%})")
    outs = [r for r in scored if not r["authored"]["base"]["inside"]]
    if outs:
        d = sorted(r["authored"]["base"]["dist_pp"] for r in outs)
        print(f"  of those OUTSIDE, distance   : median {d[len(d)//2]:+.1f}pp  "
              f"range {d[0]:+.1f}pp .. {d[-1]:+.1f}pp")
        below = [r for r in outs if r["authored"]["base"]["g"] < r["lo"]]
        print(f"  direction                    : {len(below)} below the range, "
              f"{len(outs)-len(below)} above")
    for k in ("bear", "bull"):
        sub = [r for r in scored if k in r["authored"]]
        if sub:
            ins = sum(1 for r in sub if r["authored"][k]["inside"])
            print(f"{k+' INSIDE cagr_range':30s}: {ins}/{len(sub)} ({ins/len(sub):.0%})")
    sp = sorted(r["span"] for r in scored)
    print(f"frontier span (median)        : {sp[len(sp)//2]*100:.1f}pp")

with open(OUT, "w") as f:
    json.dump({"records": recs, "skipped": dict(skipped)}, f, indent=2, default=str)
print(f"\nwrote {OUT}")
