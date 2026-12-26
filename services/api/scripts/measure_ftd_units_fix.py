"""Measure what the ftd_pod dimensional fix actually changed — and whether the old pod was a PRICE factor.

The old intensity divided FTD SHARES by DOLLAR volume. Since dollar_vol = share_vol x price:

    intensity_old = (FTD shares / share_vol) / price = intensity_true / price

Dividing by price is monotone within a symbol but NOT across symbols, and the signal is ranked
cross-sectionally. So the pod may have been ranking on price rather than on failure-to-deliver.

THIS SCRIPT DOES NOT ASSUME THAT — it measures it three ways:

  1. CONFOUND: Spearman correlation between old-intensity rank and PRICE rank, per rebalance month.
     Strongly negative => the old signal largely WAS inverse price.
  2. AGREEMENT: how much the long/short leg membership actually changes.
  3. PERFORMANCE: net Sharpe old vs new, so the delta is recorded whichever way it goes.

A large confound does not by itself mean the old result was worthless — it means any prior claim
about `ftd_pod` must be re-labelled as possibly-price rather than quietly superseded.

    python scripts/measure_ftd_units_fix.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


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


def _spearman(a: list[float], b: list[float]) -> float:
    """Rank correlation. numpy-free; ties broken by order, which is adequate at this n."""
    n = len(a)
    if n < 3:
        return float("nan")

    def ranks(xs):
        order = sorted(range(len(xs)), key=lambda i: xs[i])
        r = [0.0] * len(xs)
        for pos, i in enumerate(order):
            r[i] = float(pos)
        return r

    ra, rb = ranks(a), ranks(b)
    ma, mb = sum(ra) / n, sum(rb) / n
    num = sum((ra[i] - ma) * (rb[i] - mb) for i in range(n))
    da = sum((x - ma) ** 2 for x in ra) ** 0.5
    db = sum((x - mb) ** 2 for x in rb) ** 0.5
    return num / (da * db) if da and db else float("nan")


def main() -> int:
    _ensure_env()
    from app.evals import ftd_pod as fp
    from app.db import get_engine

    with get_engine().connect() as conn:
        ftd, adv, ret, shv = fp._load(conn)
    print(f"loaded: {len(ftd)} FTD symbols, {len(adv)} with $ADV, {len(shv)} with share ADV",
          flush=True)
    if not ftd:
        raise SystemExit("no FTD data")

    months = sorted({m for r in ret.values() for m in r})
    months = [m for m in months if m >= "2010-01"]
    out = {"months_tested": 0, "confound": {}, "agreement": {}, "performance": {}}

    confs, jac_long, jac_short = [], [], []
    for t in months[::3]:                       # every 3rd month — enough for a stable estimate
        old = fp._intensity_at(t, ftd, adv, shv, legacy_dollar_denominator=True)
        new = fp._intensity_at(t, ftd, adv, shv)
        common = sorted(set(old) & set(new))
        if len(common) < 50:
            continue
        # implied price per name = $ADV / share ADV, from the same window the signal used
        price = {}
        for s in common:
            a = [v for v in adv.get(s, {}).values() if v > 0]
            h = [v for v in shv.get(s, {}).values() if v > 0]
            if a and h:
                price[s] = (sum(a) / len(a)) / (sum(h) / len(h))
        ps = [s for s in common if s in price]
        if len(ps) < 50:
            continue
        confs.append(_spearman([old[s] for s in ps], [price[s] for s in ps]))

        wo = fp._ls_weights(old, exclude_extreme=True)
        wn = fp._ls_weights(new, exclude_extreme=True)
        lo, ln = {s for s, w in wo.items() if w > 0}, {s for s, w in wn.items() if w > 0}
        so, sn = {s for s, w in wo.items() if w < 0}, {s for s, w in wn.items() if w < 0}
        if lo or ln:
            jac_long.append(len(lo & ln) / max(len(lo | ln), 1))
        if so or sn:
            jac_short.append(len(so & sn) / max(len(so | sn), 1))
        out["months_tested"] += 1

    def _med(xs):
        xs = sorted(x for x in xs if x == x)
        return round(xs[len(xs) // 2], 4) if xs else None

    out["confound"] = {
        "median_spearman_oldIntensity_vs_price": _med(confs),
        "n_months": len(confs),
        "reading": ("STRONG inverse-price confound — the old signal was substantially a price factor"
                    if (_med(confs) or 0) < -0.5 else
                    "moderate confound" if (_med(confs) or 0) < -0.2 else "weak confound"),
    }
    out["agreement"] = {"median_long_leg_jaccard": _med(jac_long),
                        "median_short_leg_jaccard": _med(jac_short)}

    # PERFORMANCE, both ways, on the tradable (extreme-excluded) book.
    for label, legacy in (("old_dollar_denominator", True), ("new_share_denominator", False)):
        s = fp._series(ftd, adv, ret, shv, exclude_extreme=True, legacy_dollar_denominator=legacy)
        vals = [v for _k, v in sorted(s.items())] if isinstance(s, dict) else list(s)
        if len(vals) >= 12:
            mu = sum(vals) / len(vals)
            sd = fp._std(vals)
            out["performance"][label] = {
                "n_months": len(vals),
                "ann_return": round(mu * 12, 4),
                "ann_sharpe": round((mu * 12) / (sd * (12 ** 0.5)), 3) if sd else None,
            }

    # The tradability threshold was calibrated on the OLD scale and does not transfer.
    out["threshold_warning"] = (
        f"EXTREME_INTENSITY={fp.EXTREME_INTENSITY} was calibrated against FTD_shares/DOLLAR_volume. "
        "The new denominator is share volume, so the same constant selects a DIFFERENT set of names "
        "and must be re-derived before the tradability guard means what it claims.")

    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
