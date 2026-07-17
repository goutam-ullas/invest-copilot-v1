# app/evals/seq_value_momentum.py
"""SEQUENTIAL value->momentum screen vs ADDITIVE blend (the founder's layered-strategy spec).

Our blend is ADDITIVE (mom_z + value_z) -> it CAN buy expensive momentum if the momentum z is high enough. The
founder's design is SEQUENTIAL: cheap filter FIRST (EV/EBITDA bottom 30%), THEN momentum rank within that
sub-universe -> structurally cannot buy a value trap OR momentum at a dangerous peak. Different portfolios,
different tails. This tests whether the SEQUENCING adds anything over the additive blend and over momentum alone.

Value metric: `value_composite` = z-avg of ebitda_yield (EBITDA/EV = the founder's EV/EBITDA, inverted so higher
= cheaper), fcf_yield, sales_yield, earnings_yield(NI/EV), book_yield. CAVEAT: it includes book_yield (a P/B
component the founder wanted to avoid) as 1 of 5 -> this is EV-yield-dominated but not pure EV/EBITDA. The
SEQUENCING question is robust to this.

Signals (within-sector, size/beta/sector-neutralized via conditional_ensemble._build; z within anchor):
  MOM               = momentum only
  ADDITIVE          = mom_z + value_z (all names)
  SEQUENTIAL        = mom_z, but ONLY for names in the CHEAPEST 30% by value within (anchor, sector); others
                      excluded -> tests "does momentum work inside the value sub-universe"
Judged: SN-IC + top/bottom-decile spread + anchor-block paired diff vs MOM, at 90/180/365/500d (survivor
universe — fundamentals need company_facts; survivorship bias measured ~0 this session).

    python -m app.evals.seq_value_momentum
"""
from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from typing import Any

from . import conditional_ensemble as ce
from . import forecast_significance as fs
from . import within_sector_v2 as wv2

log = logging.getLogger(__name__)

HORIZONS = (90, 180, 365, 500)
CHEAP_FRAC = 0.30


def _finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def run(*, anchors=None, region="us", n_boot=200) -> dict[str, Any]:
    ac, syms, smap, _v, _va = wv2.assemble(anchors=anchors, region=region, horizons=HORIZONS)
    feats = ce._build(ac)
    # value_composite lives on the raw cells, not on _build's feats -> attach it
    val_by = {(c["symbol"], c["anchor"]): c.get("value_composite")
              for cells in ac.values() for c in cells}
    for f in feats:
        f["value"] = val_by.get((f["symbol"], f["anchor"]))

    by_anchor = defaultdict(list)
    for f in feats:
        by_anchor[f["anchor"]].append(f)
    for grp in by_anchor.values():
        mz = ce._znorm({f["symbol"]: f["mom"] for f in grp if _finite(f.get("mom"))})
        vz = ce._znorm({f["symbol"]: f["value"] for f in grp if _finite(f.get("value"))})
        for f in grp:
            f["mom_z"] = mz.get(f["symbol"])
            f["value_z"] = vz.get(f["symbol"])
        # SEQUENTIAL cheap gate: within (anchor, sector), keep top CHEAP_FRAC by value
        bysec = defaultdict(list)
        for f in grp:
            if _finite(f.get("value")):
                bysec[f["sector"]].append(f)
        cheap = set()
        for sec, fl in bysec.items():
            fl.sort(key=lambda x: x["value"], reverse=True)   # higher value_composite = cheaper
            k = max(1, int(len(fl) * CHEAP_FRAC))
            cheap.update(id(x) for x in fl[:k])
        for f in grp:
            f["_is_cheap"] = id(f) in cheap

    def rows(fn, h):
        out = []
        for f in feats:
            v = fn(f)
            r = f["realized"].get(h)
            if not _finite(v) or r is None:
                continue
            out.append({"symbol": f["symbol"], "anchor": f["anchor"], "horizon": h,
                        "sector": f["sector"], "implied_return": v, "realized_return": r})
        return out

    def _mom(f): return f.get("mom_z")
    def _add(f):
        return (f["mom_z"] + f["value_z"]) if _finite(f.get("mom_z")) and _finite(f.get("value_z")) else None
    def _seq(f):
        return f["mom_z"] if (f.get("_is_cheap") and _finite(f.get("mom_z"))) else None
    SIGS = {"MOM": _mom, "ADDITIVE": _add, "SEQUENTIAL": _seq}

    out: dict[str, Any] = {"n_feats": len(feats), "n_anchors": len(by_anchor),
                           "cheap_frac": CHEAP_FRAC, "by_horizon": {}}
    for h in HORIZONS:
        R = {k: rows(fn, h) for k, fn in SIGS.items()}
        table = {k: {"sn_ic": round(fs.sn_ic(v) or 0, 4),
                     "decile": round(fs.top_bottom_spread(v, top_frac=0.1) or 0, 4),
                     "n": len(v), "names": len({r["symbol"] for r in v})} for k, v in R.items()}

        def vs_mom(key):
            pd = fs.paired_diff(R[key], R["MOM"], "sn_ic", n_boot=n_boot, block="anchor")
            return {"diff": round(pd["diff_point"], 4) if pd["diff_point"] is not None else None,
                    "ci95": [round(x, 4) if x is not None else None for x in pd["diff_ci95"]],
                    "beats": (pd["diff_ci95"][0] is not None and pd["diff_ci95"][0] > 0)}
        out["by_horizon"][h] = {"table": table,
                                "ADDITIVE_vs_MOM": vs_mom("ADDITIVE"),
                                "SEQUENTIAL_vs_MOM": vs_mom("SEQUENTIAL")}
    return out


def _summary(o):
    lines = [f"anchors={o['n_anchors']} cheap_frac={o['cheap_frac']}"]
    for h, d in o["by_horizon"].items():
        t = d["table"]
        lines.append(
            f"[{h}d] MOM ic={t['MOM']['sn_ic']} dec={t['MOM']['decile']} | "
            f"ADD ic={t['ADDITIVE']['sn_ic']} dec={t['ADDITIVE']['decile']} | "
            f"SEQ ic={t['SEQUENTIAL']['sn_ic']} dec={t['SEQUENTIAL']['decile']} (names={t['SEQUENTIAL']['names']}) "
            f"|| ADD-MOM {d['ADDITIVE_vs_MOM']['diff']} beats={d['ADDITIVE_vs_MOM']['beats']} "
            f"SEQ-MOM {d['SEQUENTIAL_vs_MOM']['diff']} beats={d['SEQUENTIAL_vs_MOM']['beats']}")
    return " || ".join(lines)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[SEQ-VAL-MOM] " + _summary(res))
