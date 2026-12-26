"""Does the avoid-side edge survive CONCENTRATION? Resolves `prereg-concentration-survival-v1.md`.

THE GATE. The framework asserted two incompatible things: below ~$1M capital forces a LOW-BREADTH
corner, and this engine's skill is on the AVOID side. But three of the four "we avoid well" findings
are HIGH-BREADTH results -- 88% of the QV spread is D0, a decile of ~3,000 names. "Avoid the worst
decile" is intrinsically a breadth operation.

DESIGN. Identical cells, anchors, sector-neutrality, winsorization, borrow and cost model as
`qv_pod.rebuild_series`. ONLY the construction varies. All six arms are computed in ONE pass over the
cells -- assembling them six times would be six times the (already ~11 min) build, and the worker
OOMs if cells are held.

Concentrated arms take top-n PER SECTOR, not top-N globally, so concentration is not confounded with
losing sector-neutrality. That matters: a 25-name global book would be sector-bet + concentrated, and
a negative result would not tell you which caused it.

PRIMARY ENDPOINT is S-only vs L-only. The D0 finding says the information is in the bottom tail, so a
25-name short leg should carry most of the edge. If it does not, the effect needed the decile.

    python scripts/measure_concentration_survival.py
"""
from __future__ import annotations

import json
import math
import os
import pathlib
import random
import sys
from collections import defaultdict
from datetime import date

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

# (label, names per leg target, use_long, use_short). None => full tercile.
ARMS = [
    ("T",       None, True,  True),    # incumbent
    ("C50",     50,   True,  True),
    ("C30",     30,   True,  True),
    ("C20",     20,   True,  True),
    ("S_only",  50,   False, True),    # isolates the AVOID side
    ("L_only",  50,   True,  False),
]
N_BOOT = 2000
BLOCK = 6          # anchor-block bootstrap, ~6-month blocks


def _ensure_env() -> None:
    if os.getenv("NEON_CONN_STR"):
        return
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    for p in ("${PROJECT_ROOT}/services/.env",
              os.path.expanduser("~/Developer/invest-copilot-v1/services/.env")):
        if os.path.exists(p):
            load_dotenv(p)
            if os.getenv("NEON_CONN_STR"):
                return


def _sharpe(v):
    if len(v) < 12:
        return None
    mu = sum(v) / len(v)
    sd = (sum((x - mu) ** 2 for x in v) / len(v)) ** 0.5
    return (mu * 12) / (sd * (12 ** 0.5)) if sd else None


def _maxdd(v):
    eq, peak, dd = 1.0, 1.0, 0.0
    for x in v:
        eq *= (1 + x)
        peak = max(peak, eq)
        dd = min(dd, eq / peak - 1)
    return dd


def _block_boot(a, b, n=N_BOOT, block=BLOCK):
    """Anchor-block bootstrap of the PAIRED difference mean(a)-mean(b). Returns (lo, hi, frac>0)."""
    m = min(len(a), len(b))
    d = [a[i] - b[i] for i in range(m)]
    if m < 24:
        return None, None, None
    rng = random.Random(12345)
    nb = max(1, m // block)
    out = []
    for _ in range(n):
        s = []
        for _ in range(nb):
            st = rng.randrange(0, max(1, m - block))
            s.extend(d[st:st + block])
        if s:
            out.append(sum(s) / len(s))
    out.sort()
    return out[int(0.025 * len(out))], out[int(0.975 * len(out))], sum(1 for x in out if x > 0) / len(out)


def main() -> int:
    _ensure_env()
    from app.evals import qv_pod as qp
    from app.evals import factor_library as flib
    from app.evals.factor_library import build, _score_factors
    from app.evals.factor_blend import _add_blends
    from app.evals import borrow_costs as bc
    from app.evals import cost_model as cm
    from app.evals import realized as rz
    from app.evals.deep_backbone import _finite
    from app.db import get_engine

    flib.HORIZONS = (qp.FWD_DAYS,)
    anchors = qp._monthly_anchors("2005-01", "2026-07")
    print(f"anchors={len(anchors)}  {anchors[0]}..{anchors[-1]}", flush=True)

    # detail[arm][anchor] = {"ls":..., "w":..., "borrow":...}
    detail = {a[0]: {} for a in ARMS}
    ftd_cache: dict = {}
    CH = 12
    for i in range(0, len(anchors), CH):
        cells = build(anchors[i:i + CH], with_vol=False)
        _score_factors(cells)
        _add_blends(cells)
        for a in anchors[i:i + CH]:
            bysec = defaultdict(list)
            chars = {}
            ftd_ok = bc.has_ftd_coverage(a)
            ftd = ftd_cache.get(a)
            if ftd is None and ftd_ok:
                with get_engine().connect() as c:
                    ftd = bc.ftd_htb_symbols(c, a)
                ftd_cache[a] = ftd
            for r in cells.get(a, []):
                v, rr = r.get(f"_z_{qp.QV_SIG}"), r["realized"].get(qp.FWD_DAYS)
                if _finite(v) and rr is not None:
                    bysec[r["sector"]].append((v, rr, r["ticker"]))
                    chars[r["ticker"]] = (r.get("_px"), r.get("_mktcap"))
            secs = [s for s, arr in bysec.items() if len(arr) >= 12]
            if not secs:
                continue
            # sort ONCE per sector; every arm reads the same sorted array
            srt = {}
            for s in secs:
                arr = bysec[s]
                b = rz.clip_bounds([x[1] for x in arr], qp.WINSOR)
                if b:
                    arr = [(v, rz.clip(rr, b), sym) for v, rr, sym in arr]
                arr.sort(key=lambda x: x[0])
                srt[s] = arr

            for label, target, use_L, use_S in ARMS:
                sec_ls, Lset, Sset, wmap = [], set(), set(), {}
                for s in secs:
                    arr = srt[s]
                    if target is None:
                        k = max(1, int(len(arr) * qp.TERCILE))
                    else:
                        k = max(1, round(target / len(secs)))
                        k = min(k, len(arr) // 2)
                        if k < 1:
                            continue
                    longs, shorts = arr[-k:], arr[:k]
                    if use_S and qp.BORROW_EXCLUDE_HTB:
                        shorts = [x for x in shorts
                                  if not bc.hard_to_borrow_at(x[2], *(chars.get(x[2]) or (None, None)),
                                                              ftd, ftd_available=ftd_ok)]
                    if use_S and not shorts:
                        continue
                    lr = sum(x[1] for x in longs) / len(longs) if (use_L and longs) else 0.0
                    sr = sum(x[1] for x in shorts) / len(shorts) if (use_S and shorts) else 0.0
                    sec_ls.append(lr - sr)
                    if use_L:
                        Lset.update(x[2] for x in longs)
                        for x in longs:
                            wmap[x[2]] = wmap.get(x[2], 0.0) + 1.0 / len(longs)
                    if use_S:
                        Sset.update(x[2] for x in shorts)
                        for x in shorts:
                            wmap[x[2]] = wmap.get(x[2], 0.0) - 1.0 / len(shorts)
                if not sec_ls:
                    continue
                nsec = len(sec_ls)
                sw = {t: 1.0 / len(Sset) for t in Sset} if Sset else {}
                detail[label][a] = {
                    "ls": sum(sec_ls) / nsec,
                    "w": {t: w / nsec for t, w in wmap.items()},
                    "borrow": bc.monthly_short_drag(sw, chars, multiplier=qp.BORROW_MULTIPLIER) if sw else 0.0,
                    "n_names": len(Lset) + len(Sset),
                }
        del cells
        print(f"  built {min(i+CH, len(anchors))}/{len(anchors)}", flush=True)

    # net series per arm, using the SAME cost model as production
    series = {}
    nnames = {}
    for label, *_ in ARMS:
        anc = sorted(detail[label])
        s = {}
        for j, a in enumerate(anc):
            c = cm.rebalance_cost(detail[label][anc[j - 1]].get("w") if j > 0 else None,
                                  detail[label][a].get("w") or {}, qp.QV_BOOK_TYPE)
            s[a[:7]] = detail[label][a]["ls"] - c - detail[label][a].get("borrow", 0.0)
        series[label] = s
        ns = [detail[label][a]["n_names"] for a in anc]
        nnames[label] = round(sum(ns) / len(ns), 1) if ns else None

    common = sorted(set.intersection(*[set(series[l]) for l, *_ in ARMS]))
    print(f"\ncommon months: {len(common)}", flush=True)

    out = {"n_months": len(common), "anchors": len(anchors), "arms": {}}
    T = [series["T"][m] for m in common]

    # POWER FIRST: MDE on the incumbent, before any arm is judged.
    mu = sum(T) / len(T)
    sd = (sum((x - mu) ** 2 for x in T) / len(T)) ** 0.5
    mde_ret = 2.8 * sd / math.sqrt(len(common))          # ~80% power, alpha .05, two-sided
    out["power"] = {
        "n_months": len(common),
        "incumbent_monthly_vol": round(sd, 5),
        "mde_monthly_return": round(mde_ret, 5),
        "mde_annualised_return": round(mde_ret * 12, 5),
        "mde_in_sharpe_terms": round((mde_ret * 12) / (sd * (12 ** 0.5)), 3) if sd else None,
        "note": "computed BEFORE judging any arm, per the pre-registration",
    }

    for label, *_ in ARMS:
        v = [series[label][m] for m in common]
        lo, hi, fr = _block_boot(v, T)
        out["arms"][label] = {
            "avg_names": nnames[label],
            "sharpe": round(_sharpe(v) or 0, 3),
            "ann_return": round(sum(v) / len(v) * 12, 5),
            "maxdd": round(_maxdd(v), 4),
            "paired_diff_vs_T_ann": round((sum(v) / len(v) - mu) * 12, 5),
            "boot_ci_monthly": [round(lo, 5) if lo is not None else None,
                                round(hi, 5) if hi is not None else None],
            "boot_frac_gt_0": fr,
        }

    s_only = out["arms"]["S_only"]["sharpe"]
    l_only = out["arms"]["L_only"]["sharpe"]
    out["P2_primary"] = {
        "S_only_sharpe": s_only, "L_only_sharpe": l_only,
        "avoid_side_stronger": s_only > l_only,
        "reading": ("AVOID-side edge CONCENTRATES — short leg carries it at 25 names"
                    if s_only > l_only else
                    "AVOID-side edge is BREADTH-DEPENDENT — no asymmetry at 25 names"),
    }
    print("\n" + json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
