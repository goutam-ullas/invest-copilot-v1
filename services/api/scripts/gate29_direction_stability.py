"""Phase 2.9 GATE — is the REBUILT judgement layer a judgement source?

Replaces 2.7b/2.7c, which would have measured the wrong thing more precisely.

BARS, REGISTERED IN THE PLAN BEFORE THIS RAN:
  1. DIRECTION STABILITY — no driver reverses sign across replicates of
     identical evidence, on any symbol. This is the metric that actually failed
     under the old harness (AVGO reversed on 4/4 drivers) and it needs no clip
     to interpret.
  2. DISPERSION MEASURED PRE-CLIP — < 0.5 x span on >= 3 of 4 symbols, n >= 10.
  3. ORDER INVARIANCE — |bull-order mean - bear-order mean| < 0.25 x span.

WHY PRE-CLIP, DECIDED BEFORE THE RUN. The 2.7 gate measured dispersion AFTER the
kappa clip and passed everything, because the clip pins every over-cap replicate
to the same value and suppresses the spread by construction. A single 0.5-sigma
step already saturates kappa on AVGO's 8.1pp span, so measuring post-clip again
would reproduce the same artifact. The clip is a PUBLISHING bound, not a
measurement instrument, so it is disabled here and reported separately.

SECONDARY METRIC, THRESHOLD FIXED BEFORE THIS RE-RUN. The 2.9 follow-ups
registered that binary flip is sample-size dependent -- it asks whether ANY
assertion carried the opposite sign, which is likelier the more often a driver
is asserted, so it partly ranks assertion FREQUENCY. Majority-direction
consistency is the robust replacement. Bar, stated now and not after:

    every driver with n >= 5 assertions is >= 80% one direction, on every symbol

THE DECIDING BARS REMAIN THE THREE ABOVE, as registered for 2.9. The secondary
metric is reported alongside; it does not overturn a failure on the primary
bars. Swapping the deciding metric after a failed run is the move the
pre-registration exists to prevent.

WHY THIS IS A RE-MEASUREMENT AND NOT A SECOND ATTEMPT. The 2026-08-29 run priced
on a kernel missing all seven DCF v2 flags -- a configuration production has
never run. That is a defect in the instrument, not an unlucky result. Whatever
this returns stands: a pass is a pass, and a failure re-confirms the original
decision to ship Track A alone.

Reported but NOT barred (diagnostics, per risk 1c -- never pooled):
  * per-driver stability, per symbol
  * contested-driver rate: a driver asserted both ways in one response, which
    the sizing refuses to resolve
  * abstention rate
"""
from __future__ import annotations
import json, os, statistics as st, sys, collections

os.environ["XE_ONFRONTIER_KAPPA"] = "999"          # BEFORE the import that reads it
from app.core.local_parity import apply_prod_parity
apply_prod_parity()
os.environ["XE_ONFRONTIER_KAPPA"] = "999"          # parity must not re-set it

from app.db import get_engine
from app.engines.expectations.expectations_card import build_card, judgment_pack
from app.engines.expectations.claim_typer import type_claims
from app.engines.expectations import inversion_seat as seat
import app.engines.expectations.resolve_expectations as rx

assert rx.KAPPA > 100, f"clip must be disabled for this measurement, got {rx.KAPPA}"

SYMBOLS = ["MSFT", "AVGO", "AMZN", "KO"]
K = int(os.getenv("GATE29_K", "10"))
OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/gate29.json"

results, calls = {}, 0
with get_engine().connect() as conn:
    for sym in SYMBOLS:
        pack = judgment_pack(build_card(sym, conn=conn))
        if not pack or not pack.get("required_path"):
            results[sym] = {"error": "no_pack_or_path"}; continue
        claims = (type_claims(sym, "us", conn=conn) or {}).get("claims") or []
        by_id = {c["claim_id"]: c for c in claims if c.get("claim_id")}
        base = rx.resolve(sym, None, conn=conn)
        span = base.get("frontier_span_pp")

        reps = []
        for k in range(K):
            cl = list(claims) if k < K // 2 else list(reversed(claims))
            framing = "bull_order" if k < K // 2 else "bear_order"
            o = seat.run(pack, cl, by_id)
            calls += 1
            sz = o.get("sizing") or {}
            n = {x["driver"]: x["delta_sigma"] for x in (o.get("notches") or [])}
            r = rx.resolve(sym, n or None, conn=conn)
            reps.append({"k": k, "framing": framing, "notches": n,
                         "abstained": bool(o.get("abstained")),
                         "n_assertions": len(o.get("assertions") or []),
                         "contested": sz.get("contested_drivers") or [],
                         "judged_cagr": r.get("judged_cagr"),
                         "displacement_pp": r.get("displacement_pp"),
                         "clipped": r.get("clipped_to_kappa")})
            print(f"  {sym} k={k} [{framing}] n={n} contested={sz.get('contested_drivers')} "
                  f"-> {(r.get('judged_cagr') or 0)*100:.2f}% "
                  f"({r.get('displacement_pp')}pp)", flush=True)

        # direction stability, per driver
        per = collections.defaultdict(list)
        for x in reps:
            for d, v in (x["notches"] or {}).items():
                per[d].append(v)
        flips = sorted(d for d, v in per.items() if min(v) < 0 < max(v))
        cag = [x["judged_cagr"] for x in reps if x["judged_cagr"] is not None]
        dsp = [x["displacement_pp"] for x in reps if x["displacement_pp"] is not None]
        bull = [x["displacement_pp"] for x in reps
                if x["framing"] == "bull_order" and x["displacement_pp"] is not None]
        bear = [x["displacement_pp"] for x in reps
                if x["framing"] == "bear_order" and x["displacement_pp"] is not None]
        sd_pp = st.stdev(cag) * 100 if len(cag) > 1 else 0.0
        gap = abs((st.mean(bull) if bull else 0) - (st.mean(bear) if bear else 0))
        # majority-direction consistency, per driver (secondary, threshold above)
        maj = {}
        for d, v in per.items():
            pos = sum(1 for x in v if x > 0)
            maj[d] = {"n": len(v), "consistency": round(max(pos, len(v) - pos) / len(v), 3)}
        weak = sorted(d for d, m in maj.items()
                      if m["n"] >= 5 and m["consistency"] < 0.80)

        results[sym] = {
            "majority": maj, "weak_drivers": weak,
            "span_pp": span, "n": len(cag), "sd_pp": round(sd_pp, 3),
            "sd_frac_of_span": round(sd_pp / span, 4) if span else None,
            "sign_flips": flips, "per_driver": {k: v for k, v in per.items()},
            "order_gap_pp": round(gap, 3),
            "order_gap_frac": round(gap / span, 4) if span else None,
            "contested_rate": round(sum(1 for x in reps if x["contested"]) / len(reps), 3),
            "abstain_rate": round(sum(1 for x in reps if x["abstained"]) / len(reps), 3),
            "clip_would_bind": sum(1 for x in reps if x["clipped"]),
            "reps": reps,
        }

print("\n" + "=" * 74)
print("PHASE 2.9 GATE — rebuilt layer, measured PRE-CLIP")
print("=" * 74)
print(f"K={K}  LLM calls={calls}  kappa disabled ({rx.KAPPA})")
print(f"{'sym':6s} {'span':>7s} {'SDpre':>7s} {'SD/span':>8s} {'ordGap':>8s} "
      f"{'contest':>8s} {'abst':>6s}  sign-flips")
b1 = b2 = b3 = 0
scored = [(s, r) for s, r in results.items() if "error" not in r]
for s, r in scored:
    f = r["sign_flips"]
    b1 += bool(f); b2 += (r["sd_frac_of_span"] or 9) >= 0.5; b3 += (r["order_gap_frac"] or 9) >= 0.25
    print(f"{s:6s} {r['span_pp']:6.1f}p {r['sd_pp']:6.2f}p {r['sd_frac_of_span']:8.4f} "
          f"{r['order_gap_frac']:8.4f} {r['contested_rate']:8.2f} {r['abstain_rate']:6.2f}  "
          f"{f if f else 'none'}")
n = len(scored)
print(f"\n  BAR 1 direction stability : {n-b1}/{n} symbols with NO sign flip   "
      f"{'PASS' if b1 == 0 else 'FAIL'}")
print(f"  BAR 2 dispersion pre-clip : {n-b2}/{n} under 0.5x span              "
      f"{'PASS' if (n-b2) >= 3 else 'FAIL'}")
print(f"  BAR 3 order invariance    : {n-b3}/{n} under 0.25x span             "
      f"{'PASS' if b3 == 0 else 'FAIL'}")
b4 = sum(1 for _, r in scored if r["weak_drivers"])
print(f"\n  SECONDARY majority-direction consistency (>=80% on every driver with n>=5):")
for s_, r in scored:
    detail = "  ".join(f"{d}:{m['consistency']:.0%}(n{m['n']})" for d, m in sorted(r["majority"].items()))
    print(f"    {s_:6s} {detail}   {'weak: ' + str(r['weak_drivers']) if r['weak_drivers'] else 'ok'}")
print(f"  secondary: {n-b4}/{n} symbols clean   {'PASS' if b4 == 0 else 'FAIL'}"
      f"   (does not overturn the primary bars)")
json.dump(results, open(OUT, "w"), indent=2, default=str)
print(f"\nwrote {OUT}")
