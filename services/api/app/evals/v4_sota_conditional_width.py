# app/evals/v4_sota_conditional_width.py
"""Workstream C: per-cell conditional width from analyst disagreement.

Composes on the A+B ship-dark champion (Workstream-A repaired center +
Workstream-B 365d upside widen). Workstream B set a single per-horizon width;
this stage makes the width PER-CELL: when the analyst seats disagree (A1 vs A2,
or the 4-source spread is wide) the cell is genuinely more uncertain and its
p10-p90 should be wider; when they agree it should be tighter. Disagreement is
point-in-time available (both packets exist at the anchor), so this is honest
conditional calibration, not hindsight.

Width still moves only p10/p90 around the fixed A+B center, so rank IC,
sector-neutral IC, abs-p50 and top-bottom spread are invariant — C can only move
CRPS, coverage, interval score and pinball.

Mechanic: per cell, z-score the disagreement cross-sectionally within
(anchor, horizon), then scale the base B tail width by max(floor, 1 + kappa*z).
The scale is applied symmetrically so the B upside skew is preserved. kappa=0
reproduces the A+B champion. Candidates sweep the disagreement definition and
kappa; scored fixed and leave-one-anchor-out on CRPS + coverage-toward-nominal.

Phase 0 diagnosis: does disagreement actually predict the A+B center's realized
absolute error? If Spearman(disagreement, |error|) is materially positive, a
conditional width is justified; if ~0, it is not and B's global width stands.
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
from . import v4_sota_width_calibration as wc
from .rank_ic_probe import _spearman

log = logging.getLogger(__name__)

DEFAULT_REGION = "us"
DEFAULT_ANCHORS = ("2022-01-03", "2023-01-03", "2024-01-02", "2025-01-02")
DEFAULT_HORIZONS = (180, 365)
NOMINAL_COVERAGE = 0.80
MODEL_PREFIX = "v4_sota_cond_width"

# A+B base: repaired center (blend, lambda 0.25, 365-only) + B upside widen.
BASE_LEFT = {180: 1.10, 365: 1.10}
BASE_RIGHT = {180: 1.10, 365: 1.85}

DISAGREE_KINDS = ("a1_a2", "a1_blend", "spread4")
KAPPAS = (0.0, 0.15, 0.30, 0.50, 0.75)
Z_CLIP = 2.0
SCALE_FLOOR = 0.35


def _safe_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _std(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    v = sum((x - m) ** 2 for x in xs) / len(xs)
    return math.sqrt(v) if v > 0 else None


def _disagreement(c: dict[str, Any], kind: str) -> float | None:
    imp = c["implied"]
    a1 = imp.get("a1")
    if a1 is None:
        return None
    if kind == "a1_a2":
        a2 = imp.get("a2")
        return abs(a1 - a2) if a2 is not None else None
    if kind == "a1_blend":
        bl = imp.get("blend")
        return abs(a1 - bl) if bl is not None else None
    if kind == "spread4":
        vals = [imp.get(k) for k in ("a1", "a2", "blend", "calibrated")]
        vals = [v for v in vals if v is not None]
        return _std(vals) if len(vals) >= 2 else None
    return None


def _attach_disagreement_z(cells: list[dict[str, Any]], *, kind: str) -> None:
    """Cross-sectional z of the disagreement within each (anchor, horizon)."""
    groups: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for c in cells:
        c["_disagree"] = _disagreement(c, kind)
        groups.setdefault((c["anchor"], c["horizon"]), []).append(c)
    for group in groups.values():
        vals = [c["_disagree"] for c in group if c["_disagree"] is not None]
        if len(vals) < 2:
            for c in group:
                c["_disagree_z"] = 0.0
            continue
        mean = sum(vals) / len(vals)
        sd = _std(vals) or 1.0
        for c in group:
            d = c["_disagree"]
            c["_disagree_z"] = ((d - mean) / sd) if d is not None else 0.0


def _rows_conditional(
    cells, sector_means, *, kind: str, kappa: float, region: str, model_version: str,
) -> list[dict[str, Any]]:
    _attach_disagreement_z(cells, kind=kind)
    rows: list[dict[str, Any]] = []
    for c in cells:
        implied = wc._repaired_center_implied(
            c, sector_means, donor=wc.BASE_DONOR, lam=wc.BASE_LAMBDA,
            apply_horizons=wc.BASE_APPLY)
        if implied is None:
            continue
        horizon = c["horizon"]
        spot = c["spot"]
        p50 = spot * (1.0 + implied)
        a1_q = c["a1_q"]
        base_left = max(0.01, float(a1_q["p50"]) - float(a1_q["p10"]))
        base_right = max(0.01, float(a1_q["p90"]) - float(a1_q["p50"]))
        z = max(-Z_CLIP, min(Z_CLIP, float(c.get("_disagree_z") or 0.0)))
        scale = max(SCALE_FLOOR, 1.0 + kappa * z)
        lm = BASE_LEFT.get(horizon, 1.10) * scale
        rm = BASE_RIGHT.get(horizon, 1.10) * scale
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
                "basis": "v4_sota_conditional_width",
                "model_version": model_version,
                "disagree_kind": kind,
                "kappa": kappa,
                "ship_dark": True,
                "does_not_affect_price": True,
            },
            "horizon_days": horizon,
            "spot_at_publish": c["spot_at_publish"],
        })
    return rows


def _metrics_for(rows, context, *, horizons):
    metric_rows = hyb._candidate_metric_rows(rows, context=context)
    return hyb._metrics_from_metric_rows(metric_rows, horizons=horizons)


def _diagnose(cells, sector_means, context, *, horizons) -> dict[str, Any]:
    """Does disagreement predict the A+B center's realized absolute error?"""
    out: dict[str, Any] = {}
    for horizon in horizons:
        h_cells = [c for c in cells if c["horizon"] == horizon]
        # A+B repaired center implied + realized abs error per cell
        errs: dict[str, float] = {}
        for c in h_cells:
            center_imp = wc._repaired_center_implied(
                c, sector_means, donor=wc.BASE_DONOR, lam=wc.BASE_LAMBDA,
                apply_horizons=wc.BASE_APPLY)
            meta = context.get((c["symbol"], c["anchor"]), {})
            rr = meta.get(f"realized_{horizon}d")
            if center_imp is not None and rr is not None:
                errs[c["symbol"] + "|" + c["anchor"]] = abs(center_imp - float(rr))
        kind_corr = {}
        for kind in DISAGREE_KINDS:
            xs, ys = [], []
            for c in h_cells:
                d = _disagreement(c, kind)
                k = c["symbol"] + "|" + c["anchor"]
                if d is not None and k in errs:
                    xs.append(d)
                    ys.append(errs[k])
            kind_corr[kind] = {
                "spearman_disagree_vs_abserr": _spearman(xs, ys) if len(xs) >= 3 else None,
                "n": len(xs),
            }
        out[str(horizon)] = {"n_cells": len(h_cells), "disagreement_predicts_error": kind_corr}
    return out


def _cond_objective(metrics, baseline) -> float:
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
            score += w * 0.5 * (abs(b_cov - NOMINAL_COVERAGE) - abs(cov - NOMINAL_COVERAGE))
    return score


def _candidate_defs() -> list[dict[str, Any]]:
    out = []
    for kind in DISAGREE_KINDS:
        for kappa in KAPPAS:
            if kappa == 0.0 and kind != DISAGREE_KINDS[0]:
                continue  # kappa=0 is identical across kinds; keep one
            out.append({"name": f"cw_{kind}_k{kappa:.2f}", "kind": kind, "kappa": kappa})
    return out


def _loo(cells, sector_means, context, *, candidates, anchors, horizons, region):
    cand_metric_rows = {}
    for cd in candidates:
        rows = _rows_conditional(
            cells, sector_means, kind=cd["kind"], kappa=cd["kappa"],
            region=region, model_version=f"{MODEL_PREFIX}:{cd['name']}")
        cand_metric_rows[cd["name"]] = hyb._candidate_metric_rows(rows, context=context)
    base_rows = _rows_conditional(
        cells, sector_means, kind=DISAGREE_KINDS[0], kappa=0.0,
        region=region, model_version=f"{MODEL_PREFIX}:base")
    base_metric_rows = hyb._candidate_metric_rows(base_rows, context=context)

    def metrics_on(mr, drop_anchor=None, keep_anchor=None):
        rows = [r for r in mr
                if (drop_anchor is None or str(r.get("anchor"))[:10] != drop_anchor)
                and (keep_anchor is None or str(r.get("anchor"))[:10] == keep_anchor)]
        return hyb._metrics_from_metric_rows(rows, horizons=horizons)

    folds, held = [], []
    for h in anchors:
        base_train = metrics_on(base_metric_rows, drop_anchor=h)
        best_name, best_obj = None, -1e9
        for cd in candidates:
            m = metrics_on(cand_metric_rows[cd["name"]], drop_anchor=h)
            obj = _cond_objective(m, base_train)
            if obj > best_obj:
                best_obj, best_name = obj, cd["name"]
        if best_name is None:
            continue
        held.extend([r for r in cand_metric_rows[best_name]
                     if str(r.get("anchor"))[:10] == h])
        folds.append({"heldout_anchor": h, "selected": best_name})
    return {"folds": folds,
            "metrics": hyb._metrics_from_metric_rows(held, horizons=horizons)}


def run(*, anchors, horizons, region: str = DEFAULT_REGION, conn=None) -> dict[str, Any]:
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
    diagnosis = _diagnose(cells, sector_means, context, horizons=horizons)

    base_rows = _rows_conditional(
        cells, sector_means, kind=DISAGREE_KINDS[0], kappa=0.0,
        region=region, model_version=f"{MODEL_PREFIX}:base_AB_champion")
    fixed = {"base_AB_champion": _metrics_for(base_rows, context, horizons=horizons)}

    candidates = _candidate_defs()
    for cd in candidates:
        rows = _rows_conditional(
            cells, sector_means, kind=cd["kind"], kappa=cd["kappa"],
            region=region, model_version=f"{MODEL_PREFIX}:{cd['name']}")
        fixed[cd["name"]] = _metrics_for(rows, context, horizons=horizons)

    baseline = fixed["base_AB_champion"]
    ranked = sorted(((_cond_objective(m, baseline), name) for name, m in fixed.items()),
                    reverse=True)
    best_fixed = {"name": ranked[0][1] if ranked else None,
                  "objective": ranked[0][0] if ranked else None,
                  "top": [{"name": n, "objective": o} for o, n in ranked[:10]]}
    loo = _loo(cells, sector_means, context, candidates=candidates,
               anchors=anchors, horizons=horizons, region=region)
    return {
        "ok": True,
        "version": f"{MODEL_PREFIX}:v1",
        "region": region,
        "anchors": anchors,
        "horizons": horizons,
        "n_llm_calls_made": 0,
        "n_cells": len(cells),
        "n_candidates": len(candidates),
        "diagnosis": diagnosis,
        "fixed": fixed,
        "best_fixed": best_fixed,
        "loo": loo,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)
    res = run(
        anchors=[a.strip() for a in args.anchors.split(",") if a.strip()],
        horizons=[int(x) for x in args.horizons.split(",") if x.strip()],
        region=args.region,
    )
    out = json.dumps(res, indent=2, sort_keys=True, default=str)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            fh.write(out + "\n")
    print(out)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
