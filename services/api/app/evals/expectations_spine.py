# app/evals/expectations_spine.py
"""Step 1 (FREE, zero-LLM) — the deterministic expectations spine + the SEPARABILITY gate for the LLM spend.

Honest reframe (why this is not just "does the gap correlate"):
  * A purely deterministic expectations-gap, PIT-clean, reduces to cheapness-vs-own-history = the VALUE factor,
    which we already measured = zero FF-alpha. So its raw IC is a foregone, uninformative result.
  * `consensus_estimates` is a SNAPSHOT (`fetched_at` all current) -> NOT PIT -> a forward "realistic" anchor
    isn't available deterministically without look-ahead. `company_facts` (EPS/NI/Rev) IS PIT-clean.
  * Therefore the deterministic "realistic expectations" is either naive (trailing) or must come from the LLM
    judgment (step 2). This is precisely WHY the LLM is the crux, not an add-on.

So the decisive FREE gate is the architecture's own premise: within the CHEAP bucket (market pricing in low
expectations = candidate underpriced), is there wide DISPERSION of forward outcomes — value-traps vs real-value
winners — that a judgment layer could separate?
  * Wide, bimodal cheap-bucket dispersion -> a large separable opportunity the LLM judgment targets -> spend justified.
  * Uniform cheap-bucket outcomes -> cheapness already tells the story -> judgment can't add -> don't spend.

Uses within_sector_v2.assemble (PIT price / realized / sector / value_composite = cheapness / momentum), all
quarterly anchors, anchor-block CIs. value_composite (EV-yields: ebitda/fcf/earnings/sales/book) is the inverse
of market-implied expectations — high = cheap = low implied growth.

    python -m app.evals.expectations_spine
"""
from __future__ import annotations

import json
import logging
import math
import statistics
from collections import defaultdict
from typing import Any

from . import conditional_ensemble as ce
from . import forecast_significance as fs
from . import within_sector_v2 as wv2

log = logging.getLogger(__name__)

HORIZONS = (90, 180, 365, 500)
N_BUCKETS = 3          # terciles by cheapness within (anchor, sector)


def _finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def _quintile_spread(vals):
    """top-quintile mean minus bottom-quintile mean of a list of realized returns."""
    v = sorted(x for x in vals if _finite(x))
    if len(v) < 10:
        return None
    k = max(1, len(v) // 5)
    return sum(v[-k:]) / k - sum(v[:k]) / k


def run(*, anchors=None, region="us", n_boot=300) -> dict[str, Any]:
    ac, syms, smap, _v, _va = wv2.assemble(anchors=anchors, region=region, horizons=HORIZONS)
    feats = ce._build(ac)
    val_by = {(c["symbol"], c["anchor"]): c.get("value_composite")
              for cells in ac.values() for c in cells}
    for f in feats:
        f["value"] = val_by.get((f["symbol"], f["anchor"]))

    by_anchor = defaultdict(list)
    for f in feats:
        by_anchor[f["anchor"]].append(f)
    # z the cheapness + momentum within anchor for the IC baseline
    for grp in by_anchor.values():
        vz = ce._znorm({f["symbol"]: f["value"] for f in grp if _finite(f.get("value"))})
        mz = ce._znorm({f["symbol"]: f["mom"] for f in grp if _finite(f.get("mom"))})
        for f in grp:
            f["value_z"] = vz.get(f["symbol"])
            f["mom_z"] = mz.get(f["symbol"])
        # assign cheapness bucket WITHIN (anchor, sector): 0=expensive .. N-1=cheapest
        bysec = defaultdict(list)
        for f in grp:
            if _finite(f.get("value")):
                bysec[f["sector"]].append(f)
        for sec, fl in bysec.items():
            fl.sort(key=lambda x: x["value"])      # ascending: low=expensive, high=cheap
            n = len(fl)
            for i, f in enumerate(fl):
                f["cheap_bucket"] = min(N_BUCKETS - 1, (i * N_BUCKETS) // n) if n >= N_BUCKETS else None

    def rows(key, h):
        out = []
        for f in feats:
            v, r = f.get(key), f["realized"].get(h)
            if not _finite(v) or r is None:
                continue
            out.append({"symbol": f["symbol"], "anchor": f["anchor"], "horizon": h,
                        "sector": f["sector"], "implied_return": v, "realized_return": r})
        return out

    out: dict[str, Any] = {"n_feats": len(feats), "n_anchors": len(by_anchor), "by_horizon": {}}
    for h in HORIZONS:
        # (1) baseline: is cheapness (deterministic expectations proxy) predictive + does it beat momentum?
        R_val, R_mom = rows("value_z", h), rows("mom_z", h)
        ci_v = fs.bootstrap_ci(R_val, "sn_ic", n_boot=n_boot, block="anchor")
        pd_vm = fs.paired_diff(R_val, R_mom, "sn_ic", n_boot=n_boot, block="anchor")

        # (2) THE GATE: dispersion of realized within each cheapness bucket (cheap vs expensive)
        buckets = defaultdict(list)          # bucket -> [realized]
        for f in feats:
            b = f.get("cheap_bucket")
            r = f["realized"].get(h)
            if b is not None and r is not None:
                buckets[b].append(r)
        disp = {}
        for b in range(N_BUCKETS):
            rs = buckets.get(b, [])
            disp[b] = {"n": len(rs),
                       "mean": round(statistics.mean(rs), 4) if rs else None,
                       "std": round(statistics.pstdev(rs), 4) if len(rs) > 1 else None,
                       "q_spread": round(_quintile_spread(rs), 4) if _quintile_spread(rs) is not None else None}
        cheap, exp = disp[N_BUCKETS - 1], disp[0]
        out["by_horizon"][h] = {
            "cheapness_ic": round(fs.sn_ic(R_val) or 0, 4),
            "cheapness_anchor_block_ci": [round(x, 4) if x is not None else None for x in ci_v["ci95"]],
            "cheapness_vs_mom": {"diff": round(pd_vm["diff_point"], 4) if pd_vm["diff_point"] is not None else None,
                                 "ci95": [round(x, 4) if x is not None else None for x in pd_vm["diff_ci95"]]},
            "dispersion_by_cheapness_bucket": disp,
            "GATE_cheap_bucket": {"mean": cheap["mean"], "std": cheap["std"], "q_spread": cheap["q_spread"], "n": cheap["n"]},
            "GATE_expensive_bucket": {"mean": exp["mean"], "std": exp["std"], "q_spread": exp["q_spread"]},
            # separable opportunity within cheap = how much a perfect judge could add over buying the whole bucket
            "GATE_cheap_separability_q_spread": cheap["q_spread"],
        }
    return out


def _summary(o):
    lines = [f"anchors={o['n_anchors']} feats={o['n_feats']}"]
    for h, d in o["by_horizon"].items():
        c, e = d["GATE_cheap_bucket"], d["GATE_expensive_bucket"]
        lines.append(
            f"[{h}d] cheapness ic={d['cheapness_ic']} ci={d['cheapness_anchor_block_ci']} "
            f"| CHEAP bucket mean={c['mean']} std={c['std']} q_spread={c['q_spread']} (n={c['n']}) "
            f"| EXPENSIVE mean={e['mean']} q_spread={e['q_spread']} "
            f"|| GATE separable_q_spread(cheap)={d['GATE_cheap_separability_q_spread']}")
    return " || ".join(lines)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[EXP-SPINE] " + _summary(res))
