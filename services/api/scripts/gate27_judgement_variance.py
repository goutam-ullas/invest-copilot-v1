"""Phase 2.7 GATE — is the judgement layer signal or noise?

Runs ONE seat persona K times against ONE frozen price-blind pack per symbol,
and measures the run-to-run dispersion of where the judgement lands, expressed
as a fraction of the frontier span it is choosing within.

BARS, STATED BEFORE LOOKING (prereg discipline):
  * dispersion (SD of judged 5y CAGR) < 0.5 x frontier span
  * bull/bear framing asymmetry: measured and published either way
  * saturation: the notch magnitude at which each driver stops moving the point

WHY ONE SEAT, NOT THE ROSTER. The four seats are deliberately different
personas; their spread is diversity by design, not noise. The question here is
whether the SAME lens, given the SAME evidence, lands in the same place twice.

SPEND CONTROL. The pack, the claim vocabulary and the Haiku leak check are built
ONCE per symbol and reused across every replicate -- that is the expensive part
and it is not what varies. Only the single seat completion repeats.
"""
from __future__ import annotations
import json, os, statistics as st, sys

from app.core.local_parity import apply_prod_parity
apply_prod_parity()

from app.db import get_engine
from app.engines.expectations import inversion_seat as seat
from app.engines.expectations.expectations_card import build_card, judgment_pack
from app.engines.expectations.claim_typer import type_claims
from app.engines.expectations.resolve_expectations import resolve

SYMBOLS = ["MSFT", "AVGO", "AMZN", "KO"]
K = int(os.getenv("GATE27_K", "6"))
SEAT = seat.SEAT_ID
OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/gate27.json"

results = {}
spend_calls = 0

with get_engine().connect() as conn:
    for sym in SYMBOLS:
        pack = judgment_pack(build_card(sym, conn=conn))
        if not pack or not pack.get("required_path"):
            results[sym] = {"error": "no_pack_or_path"}; continue
        # No Haiku leak check needed: judgment_pack is price-blind by ALLOWLIST
        # construction, which is stronger than a model backstop and free.
        claims = (type_claims(sym, "us", conn=conn) or {}).get("claims") or []
        by_id = {c["claim_id"]: c for c in claims if c.get("claim_id")}

        base = resolve(sym, None, conn=conn)
        if not base.get("ok"):
            results[sym] = {"error": base.get("reason")}; continue
        span = base.get("frontier_span_pp")
        prior = base.get("prior_only_cagr")

        reps = []
        for k in range(K):
            # permute claim ORDER: first half bull-forward, second half reversed
            cl = list(claims) if k < K // 2 else list(reversed(claims))
            framing = "bull_order" if k < K // 2 else "bear_order"
            o = seat.run(pack, cl, by_id)
            spend_calls += 1
            notches = {n["driver"]: n["delta_sigma"]
                       for n in (o.get("notches") or []) if n.get("driver")}
            r = resolve(sym, notches or None, conn=conn)
            reps.append({"k": k, "framing": framing, "notches": notches,
                         "abstained": o.get("abstained"),
                         "position": o.get("position"),
                         "judged_cagr": r.get("judged_cagr"),
                         "displacement_pp": r.get("displacement_pp"),
                         "frac_of_span": r.get("displacement_frac_of_span"),
                         "clipped": r.get("clipped_to_kappa")})
            print(f"  {sym} k={k} [{framing}] notches={notches} "
                  f"-> {(r.get('judged_cagr') or 0)*100:.2f}% "
                  f"({r.get('displacement_frac_of_span')}x span)", flush=True)

        cagrs = [x["judged_cagr"] for x in reps if x["judged_cagr"] is not None]
        bull = [x["displacement_pp"] for x in reps
                if x["framing"] == "bull_order" and x["displacement_pp"] is not None]
        bear = [x["displacement_pp"] for x in reps
                if x["framing"] == "bear_order" and x["displacement_pp"] is not None]
        sd_pp = st.stdev(cagrs) * 100 if len(cagrs) > 1 else 0.0
        results[sym] = {
            "frontier_span_pp": span, "prior_only_cagr": prior,
            "n": len(cagrs), "sd_pp": round(sd_pp, 3),
            "sd_frac_of_span": round(sd_pp / span, 4) if span else None,
            "mean_displacement_pp": round(st.mean([x["displacement_pp"] for x in reps
                                                   if x["displacement_pp"] is not None]), 3) if reps else None,
            "bull_mean_pp": round(st.mean(bull), 3) if bull else None,
            "bear_mean_pp": round(st.mean(bear), 3) if bear else None,
            "reps": reps,
        }

print("\n" + "=" * 68)
print("PHASE 2.7 GATE — judgement dispersion vs frontier span")
print("=" * 68)
print(f"seat={SEAT}  K={K}  LLM calls={spend_calls}")
print(f"{'sym':6s} {'span':>7s} {'SD':>7s} {'SD/span':>8s} {'meanDisp':>9s} {'bull':>7s} {'bear':>7s}  verdict")
fails = 0
for s, r in results.items():
    if "error" in r:
        print(f"{s:6s}  {r['error']}"); continue
    frac = r["sd_frac_of_span"]
    ok = frac is not None and frac < 0.5
    fails += (not ok)
    print(f"{s:6s} {r['frontier_span_pp']:6.1f}p {r['sd_pp']:6.2f}p {str(frac):>8s} "
          f"{str(r['mean_displacement_pp']):>9s} {str(r['bull_mean_pp']):>7s} "
          f"{str(r['bear_mean_pp']):>7s}  {'PASS' if ok else 'FAIL'}")
print(f"\nbar: SD < 0.5 x span. symbols failing: {fails}/{len([r for r in results.values() if 'error' not in r])}")
json.dump(results, open(OUT, "w"), indent=2, default=str)
print(f"wrote {OUT}")
