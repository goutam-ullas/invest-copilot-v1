"""Phase A — Assumptions Researcher packet sanity dry-run.

Force-enables the researcher IN-PROCESS ONLY (does not touch prod env / Fly
secrets), calls research_assumptions(force_refresh=True) on a representative
sample, and reports:
  - packet success rate (ok vs validation_failed vs haiku_failed)
  - per-symbol latency
  - the calibrated DCF inputs + raw scenario_probabilities
  - the anchor+tilt scenario_probabilities the LA would actually receive
    (via packet_to_run_overrides — exercises the Phase 1 wiring too)

Side effect: primes the 48h packet cache for these symbols, so a subsequent
LA A/B run (Phase B) reuses them with no extra Haiku cost.

Run on the worker:
  cd /app && PYTHONPATH=. python scripts/dryrun_assumptions_researcher.py
"""
from __future__ import annotations

import sys
import time

from app.db import get_engine
from app.engines import assumptions_researcher as ar

SYMS = (sys.argv[1].split(",") if len(sys.argv) > 1 else
        ["TSLA", "NVDA", "MU", "KO", "DUK", "JNJ", "PFE", "MMM", "BMY",
         "GOOGL", "COST", "GS", "JPM", "XOM", "AMZN"])

# Force-enable in this process only (module global is read at call time).
ar.ASSUMPTIONS_RESEARCHER_ENABLED = True
print(f"In-process flag forced ON. model={ar.ASSUMPTIONS_RESEARCHER_MODEL}")
print(f"Symbols: {len(SYMS)}\n")

eng = get_engine()
tally = {"ok": 0, "validation_failed": 0, "haiku_failed": 0, "other": 0}
rows = []
with eng.connect() as conn:
    for s in SYMS:
        t0 = time.time()
        try:
            res = ar.research_assumptions(s, region="us", force_refresh=True, conn=conn)
        except Exception as e:
            res = {"ok": False, "error": f"raised: {e}"}
        dt = time.time() - t0
        if res.get("ok") and res.get("packet"):
            tally["ok"] += 1
            pkt = res["packet"]
            ov = ar.packet_to_run_overrides(pkt)
            sp_ov = (ov.get("scenario_probabilities") or {}).get("value") or {}
            g = pkt.get("growth") or {}
            m = pkt.get("margin") or {}
            w = pkt.get("wacc") or {}
            em = pkt.get("exit_multiple") or {}
            rawsp = pkt.get("scenario_probabilities") or {}
            rows.append({
                "sym": s, "dt": dt,
                "g": (g.get("bear"), g.get("base"), g.get("bull")),
                "m": (m.get("start"), m.get("y5")),
                "wacc_beta": w.get("beta"), "rf": w.get("risk_free"),
                "exit": em.get("value"), "tg": pkt.get("terminal_growth"),
                "rawsp": (rawsp.get("bull"), rawsp.get("base"), rawsp.get("bear")),
                "ovsp": (sp_ov.get("bull"), sp_ov.get("base"), sp_ov.get("bear")),
            })
        else:
            err = (res.get("error") or "")
            key = ("validation_failed" if "validation" in err
                   else "haiku_failed" if "haiku" in err
                   else "other" if not res.get("skipped") else "other")
            tally[key] += 1
            rows.append({"sym": s, "dt": dt, "err": err or res})
        print(f"  {s:<6} {dt:6.1f}s  {'OK' if res.get('ok') and res.get('packet') else 'FAIL: '+str(res.get('error'))[:60]}")

n = len(SYMS)
print(f"\n=== Packet success: {tally['ok']}/{n} "
      f"({100*tally['ok']/n:.0f}%)  validation_failed={tally['validation_failed']} "
      f"haiku_failed={tally['haiku_failed']} other={tally['other']} ===")
lat = [r["dt"] for r in rows]
if lat:
    print(f"latency: mean={sum(lat)/len(lat):.1f}s  max={max(lat):.1f}s")
print("Haiku cost: ~$0.005-0.02/symbol (single structured call) — negligible.\n")

print("=== Calibrated DCF inputs + scenario probs (raw Haiku → anchor+tilt) ===")
print(f"{'sym':<6} {'growth(bear/base/bull)':<24} {'margin(s→y5)':<14} "
      f"{'beta':<5} {'exit':<5} {'tg':<6} {'rawSP(b/ba/be)':<20} {'ovSP(b/ba/be)':<20}")
for r in rows:
    if "err" in r:
        print(f"{r['sym']:<6} ERR {str(r['err'])[:80]}")
        continue
    def f3(t):
        return "/".join(f"{x:.2f}" if isinstance(x, (int, float)) else "?" for x in t)
    print(f"{r['sym']:<6} {f3(r['g']):<24} "
          f"{(str(r['m'][0])+'→'+str(r['m'][1])):<14} "
          f"{str(r['wacc_beta']):<5} {str(r['exit']):<5} {str(r['tg']):<6} "
          f"{f3(r['rawsp']):<20} {f3(r['ovsp']):<20}")
