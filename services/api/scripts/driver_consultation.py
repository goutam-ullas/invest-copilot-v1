#!/usr/bin/env python3
"""The consultation read for a list of names (driver-model plan, Phase 3 gate).

    python -m scripts.driver_consultation --symbols=AAPL,MSFT

Prints the driver table (reported / trend / price-implied), sensitivities and
the two Phase 3 checks: the trend-priced model versus the DCF's own baseline,
and the inversion round trip.
"""
from __future__ import annotations

import json
import sys


def main() -> int:
    symbols = []
    for a in sys.argv[1:]:
        if a.startswith("--symbols="):
            symbols = [x.strip().upper() for x in a.split("=", 1)[1].split(",") if x.strip()]
    if not symbols:
        print("--symbols=A,B required"); return 2
    from app.engines.drivers.consultation import consult
    summary = []
    for s in symbols:
        r = consult(s, "us")
        if not r.get("ok"):
            print(f"\n{s}: NOT OK {r.get('reason') or r.get('error')}"); summary.append({"symbol": s, "ok": False}); continue
        st, pr = r["structure"], r["price"]
        print(f"\n{s}: {st['archetype']} v{st['version']} {st['status']}  spot={pr['spot']}  model_baseline={pr['model_baseline']}  at_trend={pr['at_trend']}")
        print(f"   {'driver':40s} {'reported':>9s} {'trend0':>8s} {'price_needs':>11s}  basis")
        rt_ok = []
        for did, row in r["drivers"].items():
            rep = row["reported"].get("value"); t0 = (row["trend"].get("path") or [None])[0]; pi = row["price_implied"]
            f = lambda v: "-" if v is None else f"{v:+.1%}"
            note = pi.get("basis", "")[:70]
            if pi.get("value") is not None and pi.get("price_at") and pr["spot"]:
                rt_ok.append(abs(pi["price_at"] / pr["spot"] - 1) <= 0.005)
            print(f"   {did:40s} {f(rep):>9s} {f(t0):>8s} {f(pi.get('value')):>11s}  {note}")
        cg = pr.get("needs_common_growth_delta") or {}
        cgv = cg.get("value")
        print(f"   price needs (common shift on every priced growth driver): {'-' if cgv is None else format(cgv, '+.1%')}  {str(cg.get('basis'))[:110]}")
        print("   sensitivities:", ", ".join(f"{e['driver_id']}={e.get('span_pct', 0):.0%}" for e in r["sensitivities"][:5]))
        cov = r["coverage"]; share = cov.get("share_with_4_quarterly")
        print(f"   coverage gate: {share if share is None else f'{share:.0%}'}   round-trips ok: {sum(rt_ok)}/{len(rt_ok)}   solved: {len(r['variant_perception'])}/{len(r['drivers'])}")
        summary.append({"symbol": s, "ok": True, "solved": len(r["variant_perception"]), "drivers": len(r["drivers"]),
                        "round_trip_ok": sum(rt_ok), "round_trips": len(rt_ok), "at_trend": pr["at_trend"], "baseline": pr["model_baseline"], "spot": pr["spot"]})
    print("\nSUMMARY", json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
