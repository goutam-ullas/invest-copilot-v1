# TTM from FY + DISCRETE (duration-framed) quarters since the FY close, minus the
# matched quarters of the prior year. READ ONLY.
# SEC emits no discrete Q4 duration fact (it is only in the 10-K), so a pure
# 4-quarter sum is impossible for every filer; this is the correct bridge.
import json, re
from sqlalchemy import text
from app.db import get_engine
from app.evals import research_universe as ru
from app.engines.forward_model import _CONCEPT_MAP, _extract_historical

SYMS = list(ru.xe_coverable())
FR = re.compile(r"^CY(\d{4})Q([1-4])$")
def qi(f):
    m = FR.match(f); return int(m.group(1)) * 4 + int(m.group(2)) - 1 if m else None


def build(conn, sym, concepts):
    for c in concepts:
        fy = conn.execute(text(
            "SELECT DISTINCT ON (period_end) to_char(period_end,'YYYY-MM-DD'), value "
            "FROM company_facts WHERE symbol=:s AND concept=:c AND unit='USD' AND fp='FY' "
            "AND period_end IS NOT NULL AND value IS NOT NULL "
            "ORDER BY period_end DESC, (filed IS NULL) ASC, filed DESC LIMIT 6"),
            {"s": sym, "c": c}).fetchall()
        q = conn.execute(text(
            "SELECT DISTINCT ON (frame) frame, to_char(period_end,'YYYY-MM-DD'), value "
            "FROM company_facts WHERE symbol=:s AND concept=:c AND unit='USD' "
            "AND frame ~ '^CY[0-9]{4}Q[1-4]$' AND period_end IS NOT NULL AND value IS NOT NULL "
            "ORDER BY frame DESC, (filed IS NULL) ASC, filed DESC"), {"s": sym, "c": c}).fetchall()
        if not fy or not q:
            continue
        fy = sorted(((pe, float(v)) for pe, v in fy), reverse=True)
        qs = sorted(((qi(f), pe, float(v)) for f, pe, v in q), reverse=True)
        fy_pe, fy_v = fy[0]
        if len(fy) < 2:
            return None, "only_one_FY", c
        prior_pe = fy[1][0]
        cur = [x for x in qs if x[1] > fy_pe]
        pri = [x for x in qs if prior_pe < x[1] <= fy_pe]
        if not cur:
            return fy_v, "ttm_equals_FY(no_quarter_since_close)", c
        if len(cur) > 3:
            return None, "too_many_quarters_since_FY(%d)" % len(cur), c
        # match by fiscal-quarter ordinal: k-th quarter after the FY close
        cur_s = sorted(cur, key=lambda x: x[1])
        pri_s = sorted(pri, key=lambda x: x[1])
        if len(pri_s) < len(cur_s):
            return None, "prior_year_quarters_missing(%d<%d)" % (len(pri_s), len(cur_s)), c
        pri_m = pri_s[:len(cur_s)]
        # the matched pairs must be ~1y apart, else the fiscal alignment is off
        for (_, a, _x), (_, b, _y) in zip(cur_s, pri_m):
            ya, yb = int(a[:4]), int(b[:4])
            if not (300 <= (abs((ya - yb) * 365 + (int(a[5:7]) - int(b[5:7])) * 30)) <= 430):
                return None, "unaligned_pair(%s,%s)" % (a, b), c
        return fy_v + sum(x[2] for x in cur_s) - sum(x[2] for x in pri_m), None, c
    return None, "no_concept_with_FY_and_framed_quarters", None


res = {}
eng = get_engine()
with eng.connect() as conn:
    for sym in SYMS:
        rec = {}
        for key, cs in (("rev", _CONCEPT_MAP["revenue"]), ("oi", _CONCEPT_MAP["operating_income"]),
                        ("da", _CONCEPT_MAP["d_and_a"])):
            v, why, c = build(conn, sym, cs)
            rec[key] = {"v": v, "why": why, "concept": c}
        try:
            h = _extract_historical(sym, conn)
            if h:
                rec["fy_latest"] = h.get("ebitda_margin_latest")
                rec["fy_avg"] = h.get("ebitda_margin_avg")
                rec["fy_rev"] = h.get("latest_revenue")
        except Exception as e:
            rec["err"] = str(e)
        r, o, d = rec["rev"]["v"], rec["oi"]["v"], rec["da"]["v"]
        if r and r > 0 and o is not None and d is not None:
            rec["ttm_ebitda_margin"] = (o + d) / r
        if r and rec.get("fy_rev"):
            rec["rev_ratio"] = r / rec["fy_rev"]
        res[sym] = rec
print("=== JSON_BEGIN ===", flush=True)
print(json.dumps(res, default=str))
print("=== JSON_END ===", flush=True)
