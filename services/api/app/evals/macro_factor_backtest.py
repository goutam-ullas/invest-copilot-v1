# app/evals/macro_factor_backtest.py
"""P1 — does a regime/macro-factor tilt ADD to momentum? (deterministic, PIT, walk-forward)

Layer A of the structured real-economy engine. For each quarterly anchor over a deep
grid (2015+), we:
  1. recompute every name's macro factor betas PIT (`macro_betas`, from `factor_panel`);
  2. WALK-FORWARD predict the name's forward return by fitting a cross-sectional ridge
     of realized forward return on the beta vector using ONLY prior resolved anchors
     (expanding window — no look-ahead, premia never fit on the eval anchor);
  3. ablate the macro-factor signal, and momentum+macro, against momentum-alone on the
     institutional harness (`portfolio_metrics` + `forecast_significance`).

Keeper test: momentum+macro beats momentum on net L/S Sharpe AND the IC lift is
significant (paired CI excludes 0), walk-forward. No LLM, no fitting on the eval.

Run on a machine with prod DB (after `factor_panel.ensure_factor_panel`):
    python -m app.evals.macro_factor_backtest
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from typing import Any

from ..db import get_engine
from . import forecast_significance as fs
from . import macro_betas as mb
from . import pit_fundamentals as pf
from . import portfolio_metrics as pm
from . import quant_signals as qs
from . import research_config as rc
from . import factor_panel as fpanel

HORIZONS = (90, 180, 365)
MIN_TRAIN_ANCHORS = 6      # need this many prior resolved anchors before predicting
RIDGE_ALPHA = 5.0          # cross-sectional ridge shrinkage (standardized design)


def extended_anchors() -> list[str]:
    """Quarterly anchors 2015-01 .. 2026-04 (deep grid for multi-regime power)."""
    out: list[str] = []
    for yr in range(2015, 2027):
        for md in ("01-02", "04-01", "07-01", "10-01"):
            if yr == 2026 and md in ("07-01", "10-01"):
                continue
            out.append(f"{yr}-{md}")
    return out


def _zmap(raw: dict[str, float]) -> dict[str, float]:
    """Standardize a {symbol: value} map (one anchor's cross-section)."""
    vals = [v for v in raw.values() if v is not None and math.isfinite(v)]
    if len(vals) < 3:
        return {}
    m = sum(vals) / len(vals)
    sd = math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals)) or 1.0
    return {s: (v - m) / sd for s, v in raw.items() if v is not None and math.isfinite(v)}


def _ridge_fit(X: list[list[float]], y: list[float], alpha: float):
    import numpy as np
    A = np.array(X, dtype=float)
    yv = np.array(y, dtype=float)
    mu = A.mean(axis=0)
    sd = A.std(axis=0)
    sd[sd == 0] = 1.0
    As = (A - mu) / sd
    ybar = yv.mean()
    yc = yv - ybar
    p = As.shape[1]
    coef = np.linalg.solve(As.T @ As + alpha * np.eye(p), As.T @ yc)
    return (mu, sd, ybar, coef)


def _ridge_pred(model, x: list[float]) -> float:
    import numpy as np
    mu, sd, ybar, coef = model
    xs = (np.array(x, dtype=float) - mu) / sd
    return float(ybar + xs @ coef)


def run(*, symbols: tuple[str, ...] | None = None, anchors: list[str] | None = None,
        horizons: tuple[int, ...] = HORIZONS, region: str = "us",
        lookback_weeks: int = mb.DEFAULT_LOOKBACK) -> dict[str, Any]:
    symbols = list(symbols or rc.EXPANDED_UNIVERSE)
    anchors = list(anchors or extended_anchors())
    eng = get_engine()
    factors = list(fpanel.FACTORS)

    # ---- one pass: PIT context + betas + momentum per anchor --------------- #
    ctx_all: dict[str, dict] = {}
    betas_by_anchor: dict[str, dict[str, dict[str, float]]] = {}
    mom_by_anchor: dict[str, dict[str, float]] = {}
    with eng.connect() as conn:
        for anc in anchors:
            ctx = pf.pit_context(conn, symbols=symbols, anchors=[anc],
                                 horizons=list(horizons), region=region)
            if not ctx:
                continue
            ctx_all[anc] = ctx
            betas_by_anchor[anc] = mb.betas_for_universe(
                conn, symbols=symbols, as_of=anc, lookback_weeks=lookback_weeks, region=region)
            qmx = qs.feature_matrix(conn, symbols=symbols, anchors=[anc], region=region,
                                    context=ctx, sector_neutral=False)
            mom_by_anchor[anc] = {k[0]: row["mom_12_1"] for k, row in qmx.items()
                                  if "mom_12_1" in row}

    ok_anchors = [a for a in anchors if a in betas_by_anchor and betas_by_anchor[a]]
    coverage = {"anchors_total": len(anchors), "anchors_with_betas": len(ok_anchors),
                "factors": factors,
                "avg_names_with_betas": (sum(len(betas_by_anchor[a]) for a in ok_anchors) /
                                         len(ok_anchors)) if ok_anchors else 0}

    out: dict[str, Any] = {"coverage": coverage, "by_horizon": {}}
    for h in horizons:
        # walk-forward: accumulate resolved training rows, predict each anchor from prior anchors
        train_X: list[list[float]] = []
        train_y: list[float] = []
        rows_macro: list[dict] = []
        rows_mom: list[dict] = []
        rows_both: list[dict] = []
        prior_anchor_count = 0
        for anc in [a for a in anchors if a in ok_anchors]:
            ctx = ctx_all[anc]
            betas = betas_by_anchor[anc]
            # predict from model fit on PRIOR anchors only
            macro_raw: dict[str, float] = {}
            if prior_anchor_count >= MIN_TRAIN_ANCHORS and len(train_y) >= 50:
                model = _ridge_fit(train_X, train_y, RIDGE_ALPHA)
                for sym, bvec in betas.items():
                    x = [bvec.get(f, 0.0) for f in factors]
                    macro_raw[sym] = _ridge_pred(model, x)
            macro_z = _zmap(macro_raw)
            mom_z = _zmap(mom_by_anchor.get(anc, {}))
            # assemble rows for THIS anchor/horizon
            for sym in betas:
                meta = ctx.get((sym.upper(), anc))
                if not meta:
                    continue
                realized = meta.get(f"realized_{h}d")
                sec = meta.get("sector") or "UNKNOWN"
                base = {"symbol": sym.upper(), "anchor": anc, "horizon": h, "sector": sec,
                        "realized_return": realized}
                if realized is not None and sym in mom_z:
                    rows_mom.append({**base, "implied_return": mom_z[sym]})
                if realized is not None and sym in macro_z:
                    rows_macro.append({**base, "implied_return": macro_z[sym]})
                    if sym in mom_z:
                        rows_both.append({**base, "implied_return": mom_z[sym] + macro_z[sym]})
            # AFTER predicting, add THIS anchor's resolved rows to the training pool
            added = 0
            for sym, bvec in betas.items():
                meta = ctx.get((sym.upper(), anc))
                if not meta:
                    continue
                realized = meta.get(f"realized_{h}d")
                if realized is not None:
                    train_X.append([bvec.get(f, 0.0) for f in factors])
                    train_y.append(float(realized))
                    added += 1
            if added > 0:
                prior_anchor_count += 1

        # restrict momentum to the SAME cells the macro signal predicted (fair paired compare)
        macro_keys = {(r["symbol"], r["anchor"]) for r in rows_macro}
        rows_mom_matched = [r for r in rows_mom if (r["symbol"], r["anchor"]) in macro_keys]

        def _slim(o):
            if not o.get("ok"):
                return {"ok": False, "reason": o.get("reason"), "n": o.get("n")}
            lsn, lon, mkt = o["long_short_net"], o["long_only_vs_market_net"], o["market_benchmark"]
            return {"ok": True, "n_rebalances": o["n_rebalances"],
                    "ls_net_sharpe": lsn.get("sharpe"), "ls_net_ann_return": lsn.get("ann_return"),
                    "lo_net_ir": lon.get("information_ratio"), "lo_net_alpha_ann": lon.get("alpha_ann"),
                    "lo_net_beta": lon.get("beta"), "market_ann_return": mkt.get("ann_return")}

        pf_macro = pm.evaluate(rows_macro, horizon=h, sector_neutral=True)
        pf_mom = pm.evaluate(rows_mom_matched, horizon=h, sector_neutral=True)
        pf_both = pm.evaluate(rows_both, horizon=h, sector_neutral=True)
        keeper = ("pooled_ic", "sn_ic", "top_bottom_spread", "magnitude_corr")
        cmp_both = fs.compare(rows_both, rows_mom_matched, label_a="mom+macro", label_b="mom")
        cmp_macro = fs.compare(rows_macro, rows_mom_matched, label_a="macro", label_b="mom")
        out["by_horizon"][h] = {
            "n_rows": {"macro": len(rows_macro), "mom_matched": len(rows_mom_matched),
                       "both": len(rows_both)},
            "portfolio": {"mom": _slim(pf_mom), "macro": _slim(pf_macro), "both": _slim(pf_both)},
            "ic_points": {
                "mom": {m: cmp_both["b_ci"][m]["point"] for m in keeper},
                "macro": {m: cmp_macro["a_ci"][m]["point"] for m in keeper},
                "both": {m: cmp_both["a_ci"][m]["point"] for m in keeper}},
            "add_significance_both_minus_mom": {m: {
                "diff": cmp_both["paired_diff"][m]["diff_point"],
                "ci95": cmp_both["paired_diff"][m]["diff_ci95"],
                "p": cmp_both["paired_diff"][m]["bootstrap_p_two_sided"],
                "significant": cmp_both["paired_diff"][m]["significant_5pct"]} for m in keeper},
        }
    return out


def _verdict(out: dict[str, Any]) -> str:
    h = out["by_horizon"].get(90) or next(iter(out["by_horizon"].values()))
    pm_, pb = h["portfolio"]["mom"], h["portfolio"]["both"]
    sig = h["add_significance_both_minus_mom"]["sn_ic"]
    if not (pm_.get("ok") and pb.get("ok")):
        return "INCONCLUSIVE: insufficient walk-forward coverage at 90d."
    sharpe_up = (pb.get("ls_net_sharpe") or -9) > (pm_.get("ls_net_sharpe") or -9)
    ic_sig_up = sig["significant"] and (sig["diff"] or 0) > 0
    if sharpe_up and ic_sig_up:
        return "MACRO FACTOR ADDS: mom+macro beats momentum on net L/S Sharpe + significant IC lift."
    if sharpe_up:
        return "WEAK: Sharpe up but IC lift not significant — treat as noise."
    return "MACRO FACTOR DOES NOT ADD (walk-forward): momentum stays the floor."


if __name__ == "__main__":
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\nVERDICT:", _verdict(res))
