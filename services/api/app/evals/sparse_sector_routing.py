# app/evals/sparse_sector_routing.py
"""S1-sharpen — HELD-OUT sparse per-sector routing (anti-Goodhart, PIT, zero LLM).

S1 fed all 21 features into every sector's fit; S0 showed each sector has only 2-4
that work, so the rest dilute. The fix is to route only each sector's best features
— but choosing them on the same data we test on would be Goodhart. So we split:

  * SELECT (train, 2015 .. 2020-07): per sector, rank features by within-sector IC on
    TRAIN ONLY; keep those with IC >= threshold (capped). This freezes the routing.
  * TEST (held-out, 2020-07 .. 2026): walk-forward per-sector ridge on ONLY the frozen
    selected features; evaluate within-sector IC + sector-neutral Sharpe on TEST anchors
    the selection never saw.

Compared on the held-out test window: momentum vs full-feature sector-model vs
sparse-routed sector-model. Keeper: sparse beats momentum on within-sector IC,
SIGNIFICANT, on the held-out half. No LLM, no eval-set tuning.

    python -m app.evals.sparse_sector_routing
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import timedelta
from typing import Any

from ..db import get_engine
from ..engines.expectations import common
from . import forecast_significance as fs
from . import portfolio_metrics as pm
from . import research_config as rc
from .macro_factor_backtest import extended_anchors
from .sector_selection_model import _ridge, _standardize_cells
from .within_sector_ic import ALL_FEATURES, _assemble

HORIZON = 90
TEST_START = "2020-07-01"        # everything >= this is held out for evaluation
SELECT_IC_MIN = 0.02             # a feature must clear this TRAIN within-sector IC to be routed
SELECT_MAX = 6
RIDGE_ALPHA = 10.0
SHRINK_K = 300


def _within_ic(rows):
    return fs.sn_ic(rows)


def _rows_feature(cells, feat, sector):
    out = []
    for c in cells:
        if c["sector"] != sector:
            continue
        v = c["feats"].get(feat)
        if v is None or not math.isfinite(v):
            continue
        out.append({"symbol": c["symbol"], "anchor": c["anchor"], "horizon": HORIZON,
                    "sector": sector, "implied_return": v, "realized_return": c["realized"]})
    return out


def select_features(train_cells) -> dict[str, list[str]]:
    """Per sector: features with TRAIN within-sector IC >= threshold (top SELECT_MAX)."""
    sectors = sorted({c["sector"] for c in train_cells if c["sector"] != "UNKNOWN"})
    routing: dict[str, list[str]] = {}
    for sec in sectors:
        scored = []
        for f in ALL_FEATURES:
            rows = _rows_feature(train_cells, f, sec)
            if len(rows) < 60:
                continue
            ic = _within_ic(rows)
            if ic is not None:
                scored.append((f, ic))
        scored.sort(key=lambda x: -x[1])
        keep = [f for f, ic in scored if ic >= SELECT_IC_MIN][:SELECT_MAX]
        if len(keep) < 2:                       # fall back to top-2 if too sparse
            keep = [f for f, _ in scored[:2]]
        routing[sec] = keep
    return routing


def _cols(idx, xz):
    return [xz[i] for i in idx]


def run(*, symbols=None, region="us", n_boot=500):
    symbols = [s.upper() for s in (symbols or rc.EXPANDED_UNIVERSE)]
    anchors = extended_anchors()
    eng = get_engine()
    with eng.connect() as conn:
        cells = _assemble(conn, symbols, anchors, region)
    _standardize_cells(cells)

    feat_idx = {f: i for i, f in enumerate(ALL_FEATURES)}
    anchor_dt = {a: common._to_dt(a) for a in anchors}
    hd = timedelta(days=HORIZON)

    train_cells = [c for c in cells if c["anchor"] < TEST_START]
    routing = select_features(train_cells)      # frozen on train

    by_anchor = defaultdict(list)
    by_anchor_sector = defaultdict(list)
    for c in cells:
        by_anchor[c["anchor"]].append(c)
        by_anchor_sector[(c["anchor"], c["sector"])].append(c)
    sorted_anchors = [a for a in anchors if a in by_anchor]
    test_anchors = [a for a in sorted_anchors if a >= TEST_START]

    S_pred, F_pred = {}, {}                      # sparse-routed, full-feature
    for t in test_anchors:
        # global full-feature fit (resolved-before-t)
        gX, gy = [], []
        for tp in sorted_anchors:
            if tp >= t:
                break
            if anchor_dt[tp] + hd <= anchor_dt[t]:
                for c in by_anchor[tp]:
                    gX.append(c["xz"]); gy.append(c["ydem"])
        if len(gy) < 150:
            continue
        coef_g = _ridge(gX, gy, RIDGE_ALPHA)
        for c in by_anchor[t]:
            F_pred[(c["symbol"], c["anchor"])] = float(sum(a * b for a, b in zip(c["xz"], coef_g)))
        for sec in {c["sector"] for c in by_anchor[t]}:
            sel = routing.get(sec) or []
            idx = [feat_idx[f] for f in sel if f in feat_idx]
            if len(idx) < 2:
                continue
            sX, sy = [], []
            for tp in sorted_anchors:
                if tp >= t:
                    break
                if anchor_dt[tp] + hd <= anchor_dt[t]:
                    for c in by_anchor_sector.get((tp, sec), []):
                        sX.append(_cols(idx, c["xz"])); sy.append(c["ydem"])
            n_s = len(sy)
            if n_s < 40:
                continue
            coef_s = _ridge(sX, sy, RIDGE_ALPHA)
            # shrink coef magnitude toward 0 for thin sectors (no cross-feature global here)
            w = n_s / (n_s + SHRINK_K)
            coef = [w * cs for cs in coef_s]
            for c in by_anchor_sector.get((t, sec), []):
                S_pred[(c["symbol"], c["anchor"])] = float(sum(a * b for a, b in zip(_cols(idx, c["xz"]), coef)))

    # ---- evaluate on the HELD-OUT test window only --------------------------
    realized = {(c["symbol"], c["anchor"]): c["realized"] for c in cells}
    sector = {(c["symbol"], c["anchor"]): c["sector"] for c in cells}
    mom = {(c["symbol"], c["anchor"]): c["feats"].get("mom_12_1") for c in cells}

    def rows_of(sig):
        out = []
        for k, z in sig.items():
            r = realized.get(k)
            if z is None or r is None or not math.isfinite(z):
                continue
            out.append({"symbol": k[0], "anchor": k[1], "horizon": HORIZON,
                        "sector": sector.get(k, "UNKNOWN"), "implied_return": z, "realized_return": r})
        return out

    cellset = set(S_pred) & set(F_pred)
    rows = {"mom": rows_of({k: mom.get(k) for k in cellset if mom.get(k) is not None}),
            "full": rows_of({k: F_pred[k] for k in cellset}),
            "sparse": rows_of({k: S_pred[k] for k in cellset})}

    def slim(o):
        if not o.get("ok"):
            return {"ok": False}
        return {"sn_sharpe": round(o["long_short_net"]["sharpe"], 3)
                if o["long_short_net"].get("sharpe") is not None else None,
                "n_reb": o["n_rebalances"]}

    out: dict[str, Any] = {
        "test_window": f">= {TEST_START}", "n_test_cells": len(cellset),
        "routing": routing,
        "within_sector_ic": {k: round(fs.sn_ic(v) or 0, 4) for k, v in rows.items()},
        "portfolio": {k: slim(pm.evaluate(v, horizon=HORIZON, sector_neutral=True)) for k, v in rows.items()},
    }

    def paired(a, b, label):
        res = {"label": label}
        for m in ("sn_ic", "top_bottom_spread"):
            pd = fs.paired_diff(rows[a], rows[b], m, n_boot=n_boot)
            res[m] = {"diff": round(pd["diff_point"], 4) if pd["diff_point"] is not None else None,
                      "p": pd["bootstrap_p_two_sided"], "sig": pd["significant_5pct"]}
        return res
    out["marginal"] = {
        "sparse_vs_mom": paired("sparse", "mom", "sparse-routed vs momentum (held-out)"),
        "sparse_vs_full": paired("sparse", "full", "sparse-routed vs full-feature (held-out)"),
    }
    return out


def _summary(o):
    ic = o["within_sector_ic"]; p = o["portfolio"]; m = o["marginal"]
    return (f"S1-sharpen HELD-OUT ({o['test_window']}): within-sector IC — mom {ic['mom']} | "
            f"full {ic['full']} | sparse {ic['sparse']}. sector-neutral Sharpe — mom "
            f"{p['mom'].get('sn_sharpe')} | full {p['full'].get('sn_sharpe')} | sparse "
            f"{p['sparse'].get('sn_sharpe')}. sparse vs mom sn_ic diff={m['sparse_vs_mom']['sn_ic']['diff']} "
            f"p={m['sparse_vs_mom']['sn_ic']['p']} sig={m['sparse_vs_mom']['sn_ic']['sig']}")


if __name__ == "__main__":
    res = run()
    print("routing (frozen on train):")
    for sec, fs_ in res["routing"].items():
        print(f"  {sec:24s} {fs_}")
    print(json.dumps({k: v for k, v in res.items() if k != "routing"}, indent=2, default=str))
    print("\n" + _summary(res))
    print("SPARSE_DONE")
