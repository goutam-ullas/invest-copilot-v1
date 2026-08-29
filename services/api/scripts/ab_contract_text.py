"""Is mstar's instability the QUANTITY, or the prompt I wrote for it?

`lam` got two lines saying what it means, which way is which, and what drives
it. `mstar` got one line. If prompt depth explains the split, equalising them
should stabilise mstar -- and my evidence-horizon reading would be wrong.

A/B on the three symbols where mstar flipped. Only the driver block changes;
same pack, same claims, same K, same ordering split.
"""
from __future__ import annotations
import json, os, sys, collections, statistics as st
os.environ["XE_ONFRONTIER_KAPPA"] = "999"
from app.core.local_parity import apply_prod_parity; apply_prod_parity()
os.environ["XE_ONFRONTIER_KAPPA"] = "999"
from app.db import get_engine
from app.engines.expectations.expectations_card import build_card, judgment_pack
from app.engines.expectations.claim_typer import type_claims
from app.engines.expectations import inversion_seat as seat
import app.engines.expectations.resolve_expectations as rx

THIN = """  mstar  — the terminal EBITDA margin the business settles at"""
RICH = """  mstar  — the terminal EBITDA margin the business settles at once its current
           mix and cost structure mature. HIGHER mstar means it ends up
           structurally more profitable than its cohort. Operating leverage,
           mix shift toward higher-margin lines, and pricing power push it UP;
           competitive intensity, input-cost inflation and price-taking push it
           DOWN."""
assert THIN in seat._CONTRACT, "thin mstar line not found — contract changed?"

SYMBOLS = ["MSFT", "AVGO", "KO"]     # the three where mstar flipped
K = int(os.getenv("AB_K", "10"))
OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/ab.json"
BASE = seat._CONTRACT
res, calls = {}, 0

with get_engine().connect() as conn:
    for sym in SYMBOLS:
        pack = judgment_pack(build_card(sym, conn=conn))
        claims = (type_claims(sym, "us", conn=conn) or {}).get("claims") or []
        by_id = {c["claim_id"]: c for c in claims if c.get("claim_id")}
        for arm, text in (("thin", BASE), ("rich", BASE.replace(THIN, RICH))):
            seat._CONTRACT = text
            vals = collections.defaultdict(list)
            for k in range(K):
                cl = list(claims) if k < K // 2 else list(reversed(claims))
                o = seat.run(pack, cl, by_id); calls += 1
                for x in (o.get("notches") or []):
                    vals[x["driver"]].append(x["delta_sigma"])
            flips = sorted(d for d, v in vals.items() if min(v) < 0 < max(v))
            ms = vals.get("mstar", [])
            res[f"{sym}:{arm}"] = {"flips": flips, "mstar": ms,
                                   "mstar_flips": bool(ms and min(ms) < 0 < max(ms))}
            print(f"  {sym:5s} [{arm}] mstar={ms} flips={flips}", flush=True)
seat._CONTRACT = BASE

print("\n" + "=" * 62)
print("A/B — does a richer mstar description stabilise it?")
print("=" * 62)
print(f"K={K}  LLM calls={calls}")
print(f"{'symbol':7s} {'thin mstar flips':>18s} {'rich mstar flips':>18s}")
t = r = 0
for s in SYMBOLS:
    a, b = res[f"{s}:thin"]["mstar_flips"], res[f"{s}:rich"]["mstar_flips"]
    t += a; r += b
    print(f"{s:7s} {str(a):>18s} {str(b):>18s}")
print(f"\n  mstar flipped: thin {t}/{len(SYMBOLS)}   rich {r}/{len(SYMBOLS)}")
print("  -> prompt depth explains it" if r < t else
      "  -> prompt depth does NOT explain it; the quantity is the problem")
json.dump(res, open(OUT, "w"), indent=2, default=str)
