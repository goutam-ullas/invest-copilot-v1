# app/evals/v4_sota_width_calibration.py
"""Workstream B: tail-width calibration on top of the Workstream-A repaired center.

The Workstream-A champion `snrepair_blend_l0.25_365only` fixed the 365d
within-sector rank and tail spread but left the tails too narrow — coverage is
0.671 at 365d and 0.714 at 180d, both below the 0.80 p10-p90 nominal. Widening
the tails moves ONLY p10/p90, never p50, so rank IC, sector-neutral IC, abs-p50
and top-bottom spread are invariant to this stage — it composes cleanly on A and
can only touch CRPS, coverage, interval score and pinball.

This harness rebuilds the A-repaired center (blend, lambda=0.25, 365-only by
default) and sweeps per-horizon ASYMMETRIC width transforms around it:

    p10 = p50 - left_mult[h]  * (p50_a1 - p10_a1)
    p90 = p50 + right_mult[h] * (p90_a1 - p50_a1)

left_mult = right_mult = 1.10 reproduces the champion width. Downside can widen
more than upside (equity left tails are fatter). Candidates are scored fixed and
leave-one-anchor-out on CRPS plus coverage-toward-nominal, so the width is never
chosen on the evaluated fold. Engine untouched; zero LLM.
"""
from __future__ import annotations

import argparse
import json
import logging
import math
from typing import Any

from ..db import get_engine
from . import model_scorecard as scorecard
from . import v4_assumption_valuation as v4
from . import v4_sota_hybrid_validation as hyb
from . import v4_sota_sector_neutral_repair as snr

log = logging.getLogger(__name__)

DEFAULT_REGION = "us"
DEFAULT_ANCHORS = ("2022-01-03", "2023-01-03", "2024-01-02", "2025-01-02")
DEFAULT_HORIZONS = (180, 365)
NOMINAL_COVERAGE = 0.80
MODEL_PREFIX = "v4_sota_width_cal"

# A-repaired base center (the ship-dark research champion from Workstream A).
BASE_DONOR = "blend"
BASE_LAMBDA = 0.25
BASE_APPLY = {365}

# Per-horizon width grids. 180 kept symmetric; 365 allows a downside skew.
LEFT_365 = (1.10, 1.40, 1.70, 2.00)
RIGHT_365 = (1.10, 1.40, 1.70)
MULT_180 = (1.10, 1.30, 1.50)

# Restricted "upside" family: 180d and 365d downside held at the champion width
# (1.10), only the 365d UPSIDE tail is swept. This isolates the physically
# motivated lever (A1 is upside-conservative at 365d) so leave-one-anchor-out
# selection cannot overfit into downside widening.
UPSIDE_RIGHT_365 = (1.10, 1.25, 1.40, 1.55, 1.70, 1.85)


def _safe_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _repaired_center_implied(
    c: dict[str, Any],
    sector_means: dict[tuple[str, int, str, str], float],
    *,
    donor: str,
    lam: float,
    apply_horizons: set[int],
) -> float | None:
    implied_a1 = c["implied"].get("a1")
    if implied_a1 is None:
        return None
    horizon = c["horizon"]
    if horizon not in apply_horizons:
        return implied_a1
    gkey = (c["anchor"], horizon, c["sector"])
    sm_a1 = sector_means.get((*gkey, "a1"), implied_a1)
    resid_a1 = implied_a1 - sm_a1
    implied_donor = c["implied"].get(donor)
    if implied_donor is None:
        resid_d = resid_a1
    else:
        sm_d = sector_means.get((*gkey, donor), implied_donor)
        resid_d = implied_donor - sm_d
    return sm_a1 + lam * resid_a1 + (1.0 - lam) * resid_d


def _rows_for_width(
    cells: list[dict[str, Any]],
    sector_means: dict[tuple[str, int, str, str], float],
    *,
    left_mult: dict[int, float],
    right_mult: dict[int, float],
    region: str,
    model_version: str,
    donor: str = BASE_DONOR,
    lam: float = BASE_LAMBDA,
    apply_horizons: set[int] = BASE_APPLY,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for c in cells:
        implied = _repaired_center_implied(
            c, sector_means, donor=donor, lam=lam, apply_horizons=apply_horizons)
        if implied is None:
            continue
        horizon = c["horizon"]
        spot = c["spot"]
        p50 = spot * (1.0 + implied)
        a1_q = c["a1_q"]
        base_left = max(0.01, float(a1_q["p50"]) - float(a1_q["p10"]))
        base_right = max(0.01, float(a1_q["p90"]) - float(a1_q["p50"]))
        lm = left_mult.get(horizon, 1.10)
        rm = right_mult.get(horizon, 1.10)
        p10 = max(0.01, p50 - lm * base_left)
        p90 = max(p50 + 0.01, p50 + rm * base_right)
        rows.append({
            "symbol": c["symbol"],
            "region": region,
            "run_ts": c["anchor"],
            "model_version": model_version,
            "object_type": v4.OBJECT_TYPE,
            "payload_json": {
                "quantiles": {"p10": p10, "p50": p50, "p90": p90},
                "basis": "v4_sota_width_calibration",
                "model_version": model_version,
                "left_mult": {str(k): v for k, v in left_mult.items()},
                "right_mult": {str(k): v for k, v in right_mult.items()},
                "ship_dark": True,
                "does_not_affect_price": True,
            },
            "horizon_days": horizon,
            "spot_at_publish": c["spot_at_publish"],
        })
    return rows


def _candidate_defs(family: str = "full") -> list[dict[str, Any]]:
    """(name, left_mult, right_mult) per horizon. 365 asymmetric, 180 symmetric.

    family="full"   -> the whole grid (180 sym x 365 left x 365 right).
    family="upside" -> 180 and 365 downside fixed at 1.10, sweep 365 upside only.
    """
    out: list[dict[str, Any]] = []
    if family == "upside":
        for r365 in UPSIDE_RIGHT_365:
            out.append({
                "name": f"wup_365R{r365:.2f}",
                "left_mult": {180: 1.10, 365: 1.10},
                "right_mult": {180: 1.10, 365: r365},
            })
        return out
    for m180 in MULT_180:
        for l365 in LEFT_365:
            for r365 in RIGHT_365:
                name = f"w_180m{m180:.2f}_365L{l365:.2f}R{r365:.2f}"
                out.append({
                    "name": name,
                    "left_mult": {180: m180, 365: l365},
                    "right_mult": {180: m180, 365: r365},
                })
    return out


def _metrics_for(rows, context, *, horizons) -> dict[str, Any]:
    metric_rows = hyb._candidate_metric_rows(rows, context=context)
    return hyb._metrics_from_metric_rows(metric_rows, horizons=horizons)


def _width_objective(metrics: dict[str, Any], baseline: dict[str, Any]) -> float:
    """Reward CRPS improvement + coverage moving toward the 0.80 nominal."""
    score = 0.0
    for horizon, w in (("180", 0.35), ("365", 0.65)):
        m = metrics.get(horizon) or {}
        b = baseline.get(horizon) or {}
        crps = _safe_float(m.get("crps"))
        b_crps = _safe_float(b.get("crps"))
        cov = _safe_float(m.get("coverage"))
        b_cov = _safe_float(b.get("coverage"))
        if crps is not None and b_crps not in (None, 0):
            score += w * ((b_crps - crps) / b_crps)
        if cov is not None and b_cov is not None:
            improve = abs(b_cov - NOMINAL_COVERAGE) - abs(cov - NOMINAL_COVERAGE)
            score += w * 0.5 * improve
    return score


def _loo(cells, sector_means, context, *, candidates, anchors, horizons, region):
    cand_metric_rows: dict[str, list[dict[str, Any]]] = {}
    for cd in candidates:
        rows = _rows_for_width(
            cells, sector_means, left_mult=cd["left_mult"],
            right_mult=cd["right_mult"], region=region,
            model_version=f"{MODEL_PREFIX}:{cd['name']}")
        cand_metric_rows[cd["name"]] = hyb._candidate_metric_rows(rows, context=context)
    base_rows = _rows_for_width(
        cells, sector_means, left_mult={180: 1.10, 365: 1.10},
        right_mult={180: 1.10, 365: 1.10}, region=region,
        model_version=f"{MODEL_PREFIX}:base")
    base_metric_rows = hyb._candidate_metric_rows(base_rows, context=context)

    def metrics_on(metric_rows, drop_anchor=None, keep_anchor=None):
        rows = [
            r for r in metric_rows
            if (drop_anchor is None or str(r.get("anchor"))[:10] != drop_anchor)
            and (keep_anchor is None or str(r.get("anchor"))[:10] == keep_anchor)
        ]
        return hyb._metrics_from_metric_rows(rows, horizons=horizons)

    folds = []
    held_metric_rows: list[dict[str, Any]] = []
    for held in anchors:
        base_train = metrics_on(base_metric_rows, drop_anchor=held)
        best_name, best_obj = None, -1e9
        for cd in candidates:
            m_train = metrics_on(cand_metric_rows[cd["name"]], drop_anchor=held)
            obj = _width_objective(m_train, base_train)
            if obj > best_obj:
                best_obj, best_name = obj, cd["name"]
        if best_name is None:
            continue
        held_metric_rows.extend([
            r for r in cand_metric_rows[best_name]
            if str(r.get("anchor"))[:10] == held
        ])
        folds.append({"heldout_anchor": held, "selected": best_name})
    return {"folds": folds,
            "metrics": hyb._metrics_from_metric_rows(held_metric_rows, horizons=horizons)}


def run(*, anchors, horizons, region: str = DEFAULT_REGION,
        family: str = "full", conn=None) -> dict[str, Any]:
    own = conn is None
    if own:
        conn = get_engine().connect()
    try:
        sources = hyb._load_source_rows(
            conn, anchors=anchors, horizons=horizons, region=region)
        symbols = hyb._symbols_from_sources(sources)
        context = scorecard._load_context_meta(
            conn, symbols=symbols, anchors=anchors, region=region)
    finally:
        if own:
            conn.close()

    cells = snr._assemble_cells(sources, context)
    sector_means = snr._sector_means(cells, aliases=tuple(hyb.SOURCE_MODELS))

    base_rows = _rows_for_width(
        cells, sector_means, left_mult={180: 1.10, 365: 1.10},
        right_mult={180: 1.10, 365: 1.10}, region=region,
        model_version=f"{MODEL_PREFIX}:base_champion_width")
    fixed: dict[str, Any] = {
        "base_champion_width": _metrics_for(base_rows, context, horizons=horizons)}

    candidates = _candidate_defs(family)
    for cd in candidates:
        rows = _rows_for_width(
            cells, sector_means, left_mult=cd["left_mult"],
            right_mult=cd["right_mult"], region=region,
            model_version=f"{MODEL_PREFIX}:{cd['name']}")
        fixed[cd["name"]] = _metrics_for(rows, context, horizons=horizons)

    baseline = fixed["base_champion_width"]
    ranked = sorted(
        ((_width_objective(m, baseline), name) for name, m in fixed.items()),
        reverse=True)
    best_fixed = {
        "name": ranked[0][1] if ranked else None,
        "objective": ranked[0][0] if ranked else None,
        "top": [{"name": n, "objective": o} for o, n in ranked[:12]],
    }

    loo = _loo(cells, sector_means, context, candidates=candidates,
               anchors=anchors, horizons=horizons, region=region)

    return {
        "ok": True,
        "version": f"{MODEL_PREFIX}:v1",
        "region": region,
        "anchors": anchors,
        "horizons": horizons,
        "n_llm_calls_made": 0,
        "family": family,
        "base_center": {"donor": BASE_DONOR, "lambda": BASE_LAMBDA,
                        "apply_horizons": sorted(BASE_APPLY)},
        "n_cells": len(cells),
        "n_candidates": len(candidates),
        "fixed": fixed,
        "best_fixed": best_fixed,
        "loo": loo,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--family", default="full", choices=("full", "upside"))
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)
    res = run(
        anchors=[a.strip() for a in args.anchors.split(",") if a.strip()],
        horizons=[int(x) for x in args.horizons.split(",") if x.strip()],
        region=args.region,
        family=args.family,
    )
    out = json.dumps(res, indent=2, sort_keys=True, default=str)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            fh.write(out + "\n")
    print(out)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
