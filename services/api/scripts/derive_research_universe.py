"""Derive a REPRESENTATIVE research universe (ru:v2) and prove it is representative.

ru:v1 was built from holdings. That was wrong: only 5 accounts carry an email, and
the 579 "holders" of AAPL were demo sessions (app_users.is_demo is False for all 582
rows, so nothing distinguishes them). A universe weighted by that is a universe
weighted by one sample portfolio.

So: stratify over the runnable pool instead, on the axes that decide whether a
cross-sectional read generalises -- sector, size, and style -- and FORCE in the few
names that must be present for continuity (mu:v1) and for the product's front door
(the demo portfolio, which is what every demo session renders).

Prints composition diagnostics comparing the selection to the pool, because
"representative" is a claim that has to be checked, not asserted.
"""
import json
from collections import Counter, defaultdict

from sqlalchemy import text

from app.db import get_engine
from app.evals import measurement_universe as mu

TARGET = 120
REV = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
       "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"]
EXCL = {"APPL", "GOOG", "SQ"}   # typo / dup share class / superseded ticker

eng = get_engine()


def q(s, p=None):
    with eng.connect() as c:
        return c.execute(text(s), p or {}).fetchall()


def tier(mc):
    mc = float(mc or 0)
    return ("mega" if mc >= 200e9 else "large" if mc >= 10e9
            else "mid" if mc >= 2e9 else "small")


# ---- pool: runnable + profiled + scored ----------------------------------
rows = q("""
 SELECT cp.symbol, cp.sector, cp.market_cap,
   (SELECT count(DISTINCT period_end) FROM company_facts f WHERE f.symbol=cp.symbol
      AND f.concept=ANY(CAST(:rev AS text[])) AND f.fp='FY' AND f.filed IS NOT NULL) fy,
   (SELECT count(*) FROM market_price_daily p WHERE p.symbol=cp.symbol AND p.region='us') npx,
   (SELECT score_value FROM screen_scores s WHERE s.symbol=cp.symbol ORDER BY run_ts DESC LIMIT 1) sv,
   (SELECT score_growth FROM screen_scores s WHERE s.symbol=cp.symbol ORDER BY run_ts DESC LIMIT 1) sg,
   (SELECT score_quality FROM screen_scores s WHERE s.symbol=cp.symbol ORDER BY run_ts DESC LIMIT 1) sq
 FROM company_profiles cp
 WHERE cp.sector IS NOT NULL AND cp.market_cap IS NOT NULL
""", {"rev": REV})

pool = {}
for sym, sec, mc, fy, npx, sv, sg, sq in rows:
    if sym in EXCL or (fy or 0) < 5 or (npx or 0) < 500:
        continue
    pool[sym] = {"symbol": sym, "sector": sec, "mcap": float(mc or 0), "tier": tier(mc),
                 "sv": float(sv) if sv is not None else None,
                 "sg": float(sg) if sg is not None else None,
                 "sq": float(sq) if sq is not None else None}

# ---- forced inclusions ---------------------------------------------------
muv1 = set(mu.members())
# 2026-07-30 — these two predicates used to be "no email" / "has email",
# because `app_users.is_demo` was False on all 582 prod rows and therefore
# useless. The flag is now written at demo-session creation and backfilled
# (migration v20260730_0233), so read it directly. Verified against prod: the
# demo and real symbol sets are byte-identical to what the email heuristic
# produced, so ru:v2's frozen membership is unchanged by this switch.
demo = {r[0] for r in q("""SELECT p.symbol FROM portfolio_positions p
        LEFT JOIN app_users u ON u.id::text=p.user_id
        WHERE COALESCE(u.is_demo, FALSE) = TRUE GROUP BY 1
        HAVING count(DISTINCT p.user_id) >= 50""")}
real = {r[0] for r in q("""SELECT DISTINCT p.symbol FROM portfolio_positions p
        JOIN app_users u ON u.id::text=p.user_id
        WHERE u.email IS NOT NULL AND u.email<>''
          AND COALESCE(u.is_demo, FALSE) = FALSE""")}

forced = {s for s in (muv1 | demo | real) if s in pool}
print(f"pool={len(pool)}  forced={len(forced)} "
      f"(mu:v1 {len(muv1 & set(pool))}, demo {len(demo & set(pool))}, real {len(real & set(pool))})")

# ---- stratified fill -----------------------------------------------------
# Quota per sector proportional to the POOL's sector shares, so the selection
# mirrors the opportunity set rather than imposing a flat 1/11 that would
# over-weight thin sectors like Real Estate.
sectors = sorted({v["sector"] for v in pool.values()})
pool_by_sec = defaultdict(list)
for v in pool.values():
    pool_by_sec[v["sector"]].append(v)

sel = set(forced)
quota = {s: max(4, round(TARGET * len(pool_by_sec[s]) / len(pool))) for s in sectors}

def style_axis(v):
    """Value-minus-growth. Sorting on it and taking evenly spaced picks spans the
    style spectrum instead of clustering on whatever the screener ranks highest."""
    sv, sg = v.get("sv"), v.get("sg")
    if sv is None or sg is None:
        return 0.0
    return sv - sg

for s in sectors:
    have = [v for v in pool_by_sec[s] if v["symbol"] in sel]
    need = quota[s] - len(have)
    if need <= 0:
        continue
    cands = sorted((v for v in pool_by_sec[s] if v["symbol"] not in sel),
                   key=lambda v: (style_axis(v), -v["mcap"], v["symbol"]))
    if not cands:
        continue
    # evenly spaced across the style axis -> value, blend and growth names alike
    step = max(1, len(cands) // max(1, need))
    picks = [cands[i] for i in range(0, len(cands), step)][:need]
    sel.update(p["symbol"] for p in picks)

selected = sorted(sel)
print(f"SELECTED n={len(selected)}  est cost ${len(selected)*0.10:.2f}\n")

# ---- representativeness diagnostics --------------------------------------
def dist(items, key):
    c = Counter(key(v) for v in items)
    n = sum(c.values())
    return {k: f"{100*v/n:.0f}%" for k, v in sorted(c.items(), key=lambda kv: -kv[1])}

sel_v = [pool[s] for s in selected]
print("%-24s %-34s %s" % ("SECTOR share", "pool", "selected"))
ps, ss = dist(pool.values(), lambda v: v["sector"]), dist(sel_v, lambda v: v["sector"])
for s in sectors:
    print("%-24s %-34s %s" % (s, ps.get(s, "0%"), ss.get(s, "0%")))
print("\nCAP tier   pool:", dist(pool.values(), lambda v: v["tier"]))
print("CAP tier   sel :", dist(sel_v, lambda v: v["tier"]))

def stats(items, k):
    xs = [v[k] for v in items if v.get(k) is not None]
    if not xs:
        return "n/a"
    xs.sort()
    return (f"n={len(xs)} min={xs[0]:+.2f} p25={xs[len(xs)//4]:+.2f} "
            f"med={xs[len(xs)//2]:+.2f} p75={xs[3*len(xs)//4]:+.2f} max={xs[-1]:+.2f}")
for k, lbl in (("sv", "value"), ("sg", "growth"), ("sq", "quality")):
    print(f"\n{lbl:8} pool: {stats(list(pool.values()), k)}")
    print(f"{'':8} sel : {stats(sel_v, k)}")

print("\ncoverage: mu:v1 %d/%d  demo %d/%d  real-held %d/%d"
      % (len(muv1 & sel), len(muv1 & set(pool)), len(demo & sel), len(demo & set(pool)),
         len(real & sel), len(real & set(pool))))
print("\nSELECTED LIST:")
print(json.dumps(selected))
