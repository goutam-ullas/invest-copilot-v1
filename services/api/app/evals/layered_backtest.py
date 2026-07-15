# app/evals/layered_backtest.py
"""P2 — layered ablation: does the demand-supply cycle (B) add to momentum and to
the macro-factor spine (A)? (deterministic, PIT, walk-forward for A, zero LLM)

Signals per (symbol, anchor) at the clean 90d horizon:
  mom      12-1 price momentum (z within anchor)
  A        macro-factor tilt   (ridge on PIT betas, premia fit walk-forward)   [P1 winner]
  B        demand-supply cycle (industry demand/cost momentum → name)           [P2, new]
  A+B, mom+A, mom+A+B   equal-weight z-sums

We evaluate each on the institutional harness and ask the marginal questions:
  * B vs mom                 — does demand-supply add over momentum alone?
  * mom+A+B vs mom+A         — does B add on top of the validated momentum+macro spine?
Reported on the FULL universe and (since B only covers ~64 physical-economy names)
restricted to B-COVERED cells, which is the honest test of B's marginal value.

    python -m app.evals.layered_backtest
"""
from __future__ import annotations

import json
import math
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from . import demand_supply_signals as ds
from . import forecast_significance as fs
from . import macro_betas as mb
from . import portfolio_metrics as pm
from . import factor_panel as fpanel
from .macro_factor_backtest import RIDGE_ALPHA
from .macro_factor_robustness import HORIZON, _betas, _preload, _walkforward


def _load_name_industry(conn, symbols) -> dict[str, str]:
    rows = conn.execute(text(
        "SELECT symbol, industry FROM company_profiles WHERE symbol = ANY(:s)"),
        {"s": list(symbols)}).fetchall()
    return {r[0].upper(): r[1] for r in rows if r[1]}


def _zmap_by_anchor(raw: dict[tuple[str, str], float]) -> dict[tuple[str, str], float]:
    """Standardize within each anchor over the cells present (covered names)."""
    from collections import defaultdict
    groups = defaultdict(list)
    for (sym, anc), v in raw.items():
        groups[anc].append((sym, v))
    out: dict[tuple[str, str], float] = {}
    for anc, items in groups.items():
        vals = [v for _, v in items if v is not None and math.isfinite(v)]
        if len(vals) < 3:
            continue
        m = sum(vals) / len(vals)
        sd = math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals)) or 1.0
        for sym, v in items:
            if v is not None and math.isfinite(v):
                out[(sym, anc)] = (v - m) / sd
    return out


def _rows(signal: dict, realized: dict, sector: dict, cells) -> list[dict]:
    out = []
    for key in cells:
        z = signal.get(key)
        r = realized.get(key)
        if z is None or r is None:
            continue
        out.append({"symbol": key[0], "anchor": key[1], "horizon": HORIZON,
                    "sector": sector.get(key, "UNKNOWN"), "implied_return": z,
                    "realized_return": r})
    return out


def _slim(o):
    if not o.get("ok"):
        return {"ok": False, "reason": o.get("reason")}
    lsn = o["long_short_net"]
    return {"sharpe": round(lsn["sharpe"], 3) if lsn.get("sharpe") is not None else None,
            "ann_ret": round(lsn.get("ann_return"), 3) if lsn.get("ann_return") is not None else None,
            "n_reb": o["n_rebalances"]}


def run(*, symbols=None, region="us", n_boot=500):
    from . import research_config as rc
    symbols = [s.upper() for s in (symbols or rc.EXPANDED_UNIVERSE)]
    eng = get_engine()
    with eng.connect() as conn:
        state = _preload(conn, symbols, region)
        name_ind = _load_name_industry(conn, symbols)
        driver_cache = ds.load_driver_cache(conn, region)
    anchors = state["sorted_anchors"]

    # ---- A (macro-factor, walk-forward) + mom, from the P1 machinery --------
    betas = _betas(None, state, tuple(fpanel.FACTORS), mb.DEFAULT_LOOKBACK, anchors)
    rows_mom, rows_macro, _ = _walkforward(state, betas, list(fpanel.FACTORS), anchors, RIDGE_ALPHA)
    M_z = {(r["symbol"], r["anchor"]): r["implied_return"] for r in rows_mom}
    A_z = {(r["symbol"], r["anchor"]): r["implied_return"] for r in rows_macro}
    realized = {(r["symbol"], r["anchor"]): r["realized_return"] for r in rows_mom}
    sector = {(r["symbol"], r["anchor"]): r["sector"] for r in rows_mom}

    # ---- B (demand-supply cycle) -------------------------------------------
    B_raw = ds.feature_map(None, symbols=symbols, anchors=anchors,
                           name_industry=name_ind, driver_cache=driver_cache, region=region)
    B_z = _zmap_by_anchor(B_raw)
    covered_cells = set(B_z)

    def comb(*maps):
        out: dict[tuple[str, str], float] = {}
        keys = set().union(*[set(m) for m in maps]) if maps else set()
        # only keep cells where at least the momentum anchor exists (defined universe)
        for k in keys:
            vals = [m[k] for m in maps if k in m]
            if vals:
                out[k] = sum(vals)
        return out

    signals = {
        "mom": M_z, "A": A_z, "B": B_z,
        "A+B": comb(A_z, B_z), "mom+A": comb(M_z, A_z), "mom+A+B": comb(M_z, A_z, B_z),
    }

    # full-universe cells = those with realized + momentum defined
    full_cells = [k for k in realized if k in M_z]
    out: dict[str, Any] = {
        "coverage": {"anchors": len(anchors), "full_cells": len(full_cells),
                     "B_covered_cells": len(covered_cells),
                     "B_covered_names": len({k[0] for k in covered_cells})},
        "portfolio": {}, "ic": {},
    }
    for name, sig in signals.items():
        rows = _rows(sig, realized, sector, full_cells)
        out["portfolio"][name] = _slim(pm.evaluate(rows, horizon=HORIZON, sector_neutral=True))
        out["ic"][name] = {"pooled_ic": round(fs.pooled_ic(rows) or 0, 4),
                           "sn_ic": round(fs.sn_ic(rows) or 0, 4)}

    # ---- marginal tests -----------------------------------------------------
    def paired(a_sig, b_sig, cells, label):
        ra = _rows(signals[a_sig], realized, sector, cells)
        rb = _rows(signals[b_sig], realized, sector, cells)
        res = {}
        for m in ("pooled_ic", "sn_ic", "top_bottom_spread"):
            pd = fs.paired_diff(ra, rb, m, n_boot=n_boot)
            res[m] = {"diff": round(pd["diff_point"], 4) if pd["diff_point"] is not None else None,
                      "p": pd["bootstrap_p_two_sided"], "sig": pd["significant_5pct"]}
        return {"label": label, "n_cells_a": len(ra), **res}

    covered_full = [k for k in full_cells if k in covered_cells]
    out["marginal"] = {
        "B_vs_mom_covered": paired("B", "mom", covered_full, "B vs mom (covered names)"),
        "momAB_vs_momA_full": paired("mom+A+B", "mom+A", full_cells, "mom+A+B vs mom+A (full)"),
        "momAB_vs_momA_covered": paired("mom+A+B", "mom+A", covered_full, "mom+A+B vs mom+A (covered)"),
        "AB_vs_A_covered": paired("A+B", "A", covered_full, "A+B vs A (covered)"),
    }
    return out


def _summary(out):
    p = out["portfolio"]
    def sh(k): return p.get(k, {}).get("sharpe")
    m = out["marginal"]
    return (f"P2: 90d L/S net Sharpe — mom {sh('mom')} | A {sh('A')} | B {sh('B')} | "
            f"mom+A {sh('mom+A')} | mom+A+B {sh('mom+A+B')}. "
            f"B adds on covered? momAB>momA diff_ic={m['momAB_vs_momA_covered']['pooled_ic']['diff']} "
            f"(sig={m['momAB_vs_momA_covered']['pooled_ic']['sig']}); "
            f"B vs mom(covered) diff_ic={m['B_vs_mom_covered']['pooled_ic']['diff']}")


if __name__ == "__main__":
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
