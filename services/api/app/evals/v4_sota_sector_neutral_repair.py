# app/evals/v4_sota_sector_neutral_repair.py
"""Phase 0 diagnosis + Workstream A: sector-neutral center repair of the champion.

The current priced champion `assumption_priced_targets_v4_sota_a1_full_hybrid:v1`
moves the published center 100% to analyst-A1's priced fair value. On the
corrected 4-anchor / 140-row panel it wins CRPS/abs-p50/coverage/pooled-rank at
both horizons, but its 365d SECTOR-NEUTRAL rank IC is weak (0.149 vs calibrated
V4 0.255). Because `model_scorecard._sector_neutral_ic` demeans `implied_return`
WITHIN each (anchor, sector), sector-neutral IC is invariant to any per-sector
center shift — so the weakness is a WITHIN-sector ordering problem, not a level
problem. Calibrated V4 (and the SOTA blend) carry stronger within-sector rank
that A1 discards when the center moves fully to A1.

Repair (zero LLM, harness-side, engine untouched): decompose each source's
implied return into a per-(anchor, sector) mean plus a within-sector residual,
then publish a center that keeps A1's sector-level call (which drives the price
level, pooled rank, and CRPS) while blending the WITHIN-sector residual toward a
donor source that ranks better within sector:

    implied_repaired = sector_mean_a1 + [ λ · resid_a1 + (1 − λ) · resid_donor ]

λ = 1.0 recovers the champion exactly; λ < 1 imports donor within-sector order.
The A1 tail width is preserved around the repaired center (width is Workstream
B's job, held at the champion's 1.10 here). Candidates are scored fixed and
leave-one-anchor-out through the same `model_scorecard` path as the champion, so
the numbers are apples-to-apples with the journaled leaderboard.

Phase 0 also emits a diagnosis: how much of each source's 365d rank is
cross-sector vs within-sector, the per-sector within-sector IC for the champion,
and each source's donatable within-sector IC.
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
from .rank_ic_probe import _spearman

log = logging.getLogger(__name__)

DEFAULT_REGION = "us"
DEFAULT_ANCHORS = ("2022-01-03", "2023-01-03", "2024-01-02", "2025-01-02")
DEFAULT_HORIZONS = (180, 365)
DEFAULT_DONORS = ("calibrated", "blend", "a2")
DEFAULT_LAMBDAS = (0.0, 0.25, 0.50, 0.75, 1.0)
DEFAULT_APPLY = ("365only", "both")
CHAMPION_WIDTH_MULT = 1.10
MODEL_PREFIX = "v4_sota_sn_repair"


def _safe_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _mean(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _implied(q: dict[str, float] | None, spot: float | None) -> float | None:
    if not q or spot in (None, 0):
        return None
    p50 = _safe_float(q.get("p50"))
    return (p50 / float(spot) - 1.0) if p50 is not None else None


# --------------------------------------------------------------------------- #
# Cell assembly                                                               #
# --------------------------------------------------------------------------- #
def _assemble_cells(
    sources: dict[str, dict[tuple[str, str, int], dict[str, Any]]],
    context: dict[tuple[str, str], dict[str, Any]],
) -> list[dict[str, Any]]:
    """One record per (symbol, anchor, horizon) with implied return per source.

    A cell is kept only when the A1 center and calibrated center both price
    (A1 supplies the level + width, calibrated is the reference passthrough).
    """
    cells: list[dict[str, Any]] = []
    a1_rows = sources.get("a1") or {}
    for key, a1_row in sorted(a1_rows.items()):
        symbol, anchor, horizon = key
        meta = context.get((symbol, anchor), {})
        spot = _safe_float(a1_row.get("spot_at_publish")) or meta.get("spot")
        if spot in (None, 0):
            continue
        a1_q = hyb._q(a1_row)
        if not a1_q:
            continue
        implied: dict[str, float | None] = {}
        quants: dict[str, dict[str, float] | None] = {}
        for alias in hyb.SOURCE_MODELS:
            q = hyb._q(sources.get(alias, {}).get(key))
            quants[alias] = q
            implied[alias] = _implied(q, spot)
        if implied.get("a1") is None:
            continue
        cells.append({
            "symbol": symbol,
            "anchor": anchor,
            "horizon": int(horizon),
            "sector": meta.get("sector") or "UNKNOWN",
            "spot": float(spot),
            "spot_at_publish": a1_row.get("spot_at_publish"),
            "implied": implied,
            "a1_q": a1_q,
        })
    return cells


def _sector_means(
    cells: list[dict[str, Any]], *, aliases: tuple[str, ...]
) -> dict[tuple[str, int, str, str], float]:
    """Mean implied return per (anchor, horizon, sector, source alias)."""
    buckets: dict[tuple[str, int, str, str], list[float]] = {}
    for c in cells:
        gkey = (c["anchor"], c["horizon"], c["sector"])
        for alias in aliases:
            v = c["implied"].get(alias)
            if v is not None:
                buckets.setdefault((*gkey, alias), []).append(float(v))
    return {k: (sum(v) / len(v)) for k, v in buckets.items() if v}


# --------------------------------------------------------------------------- #
# Phase 0 — diagnosis                                                          #
# --------------------------------------------------------------------------- #
def _within_sector_pairs(
    cells: list[dict[str, Any]],
    context: dict[tuple[str, str], dict[str, Any]],
    *,
    alias: str,
    horizon: int,
) -> tuple[list[float], list[float]]:
    """Return within-sector-demeaned (implied, realized) residual pairs."""
    by_group: dict[tuple[str, str], list[tuple[float, float]]] = {}
    for c in cells:
        if c["horizon"] != horizon:
            continue
        imp = c["implied"].get(alias)
        meta = context.get((c["symbol"], c["anchor"]), {})
        rr = meta.get(f"realized_{horizon}d")
        if imp is None or rr is None:
            continue
        by_group.setdefault((c["anchor"], c["sector"]), []).append(
            (float(imp), float(rr)))
    xs: list[float] = []
    ys: list[float] = []
    for pairs in by_group.values():
        if len(pairs) < 2:
            continue
        mx = sum(p[0] for p in pairs) / len(pairs)
        my = sum(p[1] for p in pairs) / len(pairs)
        for a, b in pairs:
            xs.append(a - mx)
            ys.append(b - my)
    return xs, ys


def _diagnose(
    cells: list[dict[str, Any]],
    context: dict[tuple[str, str], dict[str, Any]],
    *,
    horizons: list[int],
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for horizon in horizons:
        h_cells = [c for c in cells if c["horizon"] == horizon]
        # per-source pooled vs within-sector IC
        source_ic: dict[str, Any] = {}
        for alias in hyb.SOURCE_MODELS:
            pooled_x, pooled_y = [], []
            for c in h_cells:
                imp = c["implied"].get(alias)
                meta = context.get((c["symbol"], c["anchor"]), {})
                rr = meta.get(f"realized_{horizon}d")
                if imp is not None and rr is not None:
                    pooled_x.append(float(imp))
                    pooled_y.append(float(rr))
            wx, wy = _within_sector_pairs(
                h_cells, context, alias=alias, horizon=horizon)
            source_ic[alias] = {
                "pooled_ic": _spearman(pooled_x, pooled_y) if len(pooled_x) >= 2 else None,
                "within_sector_ic": _spearman(wx, wy) if len(wx) >= 2 else None,
                "n": len(pooled_x),
            }
        # variance decomposition of A1 implied: cross-sector vs within-sector
        a1_vals: list[tuple[str, float]] = []
        sector_of: dict[int, str] = {}
        for i, c in enumerate(h_cells):
            v = c["implied"].get("a1")
            if v is not None:
                a1_vals.append((c["anchor"] + "|" + c["sector"], float(v)))
        grand = _mean([v for _, v in a1_vals]) or 0.0
        # between-sector (per anchor+sector mean) vs residual variance
        grp: dict[str, list[float]] = {}
        for g, v in a1_vals:
            grp.setdefault(g, []).append(v)
        ss_between = 0.0
        ss_within = 0.0
        for g, vs in grp.items():
            gm = sum(vs) / len(vs)
            ss_between += len(vs) * (gm - grand) ** 2
            ss_within += sum((v - gm) ** 2 for v in vs)
        ss_total = ss_between + ss_within
        # per-sector within-sector IC for the champion (a1)
        by_sector_ic: dict[str, Any] = {}
        sec_groups: dict[str, list[tuple[float, float]]] = {}
        for c in h_cells:
            imp = c["implied"].get("a1")
            meta = context.get((c["symbol"], c["anchor"]), {})
            rr = meta.get(f"realized_{horizon}d")
            if imp is not None and rr is not None:
                sec_groups.setdefault(c["sector"], []).append((float(imp), float(rr)))
        for sector, pairs in sorted(sec_groups.items()):
            ic = _spearman([p[0] for p in pairs], [p[1] for p in pairs]) if len(pairs) >= 3 else None
            by_sector_ic[sector] = {"n": len(pairs), "ic": ic}
        out[str(horizon)] = {
            "n_cells": len(h_cells),
            "source_ic": source_ic,
            "a1_variance_share": {
                "cross_sector": (ss_between / ss_total) if ss_total else None,
                "within_sector": (ss_within / ss_total) if ss_total else None,
            },
            "champion_by_sector_within_ic": by_sector_ic,
        }
    return out


# --------------------------------------------------------------------------- #
# Workstream A — repaired candidate rows                                       #
# --------------------------------------------------------------------------- #
def _repaired_rows(
    cells: list[dict[str, Any]],
    sector_means: dict[tuple[str, int, str, str], float],
    *,
    donor: str,
    lam: float,
    apply_horizons: set[int],
    region: str,
    model_version: str,
    width_mult: float = CHAMPION_WIDTH_MULT,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    lam = max(0.0, min(1.0, float(lam)))
    for c in cells:
        horizon = c["horizon"]
        implied_a1 = c["implied"].get("a1")
        if implied_a1 is None:
            continue
        gkey = (c["anchor"], horizon, c["sector"])
        if horizon in apply_horizons:
            sm_a1 = sector_means.get((*gkey, "a1"), implied_a1)
            resid_a1 = implied_a1 - sm_a1
            implied_donor = c["implied"].get(donor)
            if implied_donor is None:
                resid_d = resid_a1  # donor missing -> fall back to champion cell
            else:
                sm_d = sector_means.get((*gkey, donor), implied_donor)
                resid_d = implied_donor - sm_d
            implied_rep = sm_a1 + lam * resid_a1 + (1.0 - lam) * resid_d
        else:
            implied_rep = implied_a1  # keep champion at non-applied horizons
        spot = c["spot"]
        p50 = spot * (1.0 + implied_rep)
        a1_q = c["a1_q"]
        left = max(0.01, float(a1_q["p50"]) - float(a1_q["p10"]))
        right = max(0.01, float(a1_q["p90"]) - float(a1_q["p50"]))
        p10 = max(0.01, p50 - width_mult * left)
        p90 = max(p50 + 0.01, p50 + width_mult * right)
        rows.append({
            "symbol": c["symbol"],
            "region": region,
            "run_ts": c["anchor"],
            "model_version": model_version,
            "object_type": v4.OBJECT_TYPE,
            "payload_json": {
                "quantiles": {"p10": p10, "p50": p50, "p90": p90},
                "basis": "v4_sota_sector_neutral_repair",
                "model_version": model_version,
                "donor": donor,
                "lambda": lam,
                "apply_horizons": sorted(apply_horizons),
                "ship_dark": True,
                "does_not_affect_price": True,
            },
            "horizon_days": horizon,
            "spot_at_publish": c["spot_at_publish"],
        })
    return rows


def _passthrough_rows(
    cells: list[dict[str, Any]], *, alias: str, region: str, model_version: str,
    width_mult: float = CHAMPION_WIDTH_MULT,
) -> list[dict[str, Any]]:
    """Baseline: publish a source's own center with A1 width (champion when a1)."""
    rows: list[dict[str, Any]] = []
    for c in cells:
        implied = c["implied"].get(alias)
        if implied is None:
            continue
        spot = c["spot"]
        p50 = spot * (1.0 + implied)
        a1_q = c["a1_q"]
        left = max(0.01, float(a1_q["p50"]) - float(a1_q["p10"]))
        right = max(0.01, float(a1_q["p90"]) - float(a1_q["p50"]))
        p10 = max(0.01, p50 - width_mult * left)
        p90 = max(p50 + 0.01, p50 + width_mult * right)
        rows.append({
            "symbol": c["symbol"],
            "region": region,
            "run_ts": c["anchor"],
            "model_version": model_version,
            "object_type": v4.OBJECT_TYPE,
            "payload_json": {
                "quantiles": {"p10": p10, "p50": p50, "p90": p90},
                "basis": f"passthrough_{alias}",
                "model_version": model_version,
            },
            "horizon_days": c["horizon"],
            "spot_at_publish": c["spot_at_publish"],
        })
    return rows


def _candidate_defs(
    donors: tuple[str, ...], lambdas: tuple[float, ...], apply: tuple[str, ...]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for a in apply:
        applied = {365} if a == "365only" else {180, 365}
        for donor in donors:
            for lam in lambdas:
                out.append({
                    "name": f"snrepair_{donor}_l{lam:.2f}_{a}",
                    "donor": donor,
                    "lambda": float(lam),
                    "apply_horizons": applied,
                })
    return out


# --------------------------------------------------------------------------- #
# Scoring                                                                      #
# --------------------------------------------------------------------------- #
def _metrics_for(rows: list[dict[str, Any]], context, *, horizons) -> dict[str, Any]:
    metric_rows = hyb._candidate_metric_rows(rows, context=context)
    return hyb._metrics_from_metric_rows(metric_rows, horizons=horizons)


def _sn_objective(metrics: dict[str, Any], baseline: dict[str, Any]) -> float:
    """Reward sector-neutral IC gains, penalise CRPS/coverage regression."""
    score = 0.0
    for horizon, w in (("180", 0.35), ("365", 0.65)):
        m = metrics.get(horizon) or {}
        b = baseline.get(horizon) or {}
        sn = _safe_float(m.get("sector_neutral_ic"))
        b_sn = _safe_float(b.get("sector_neutral_ic"))
        crps = _safe_float(m.get("crps"))
        b_crps = _safe_float(b.get("crps"))
        cov = _safe_float(m.get("coverage"))
        b_cov = _safe_float(b.get("coverage"))
        if sn is not None and b_sn is not None:
            score += w * (sn - b_sn)
        # hard-ish guard: subtract CRPS regression (normalised), no reward for improving it
        if crps is not None and b_crps not in (None, 0):
            reg = (crps - b_crps) / b_crps
            if reg > 0:
                score -= w * 0.5 * reg
        if cov is not None and b_cov is not None and cov < b_cov:
            score -= w * 0.25 * (b_cov - cov)
    return score


def _loo(
    cells, sector_means, context, *,
    candidates: list[dict[str, Any]], anchors: list[str], horizons: list[int],
    region: str,
) -> dict[str, Any]:
    """Select the SN-objective-best candidate on train anchors, eval held-out."""
    # Precompute per-candidate metric rows once (per anchor filtering is cheap).
    cand_metric_rows: dict[str, list[dict[str, Any]]] = {}
    for cd in candidates:
        rows = _repaired_rows(
            cells, sector_means, donor=cd["donor"], lam=cd["lambda"],
            apply_horizons=cd["apply_horizons"], region=region,
            model_version=f"{MODEL_PREFIX}:{cd['name']}")
        cand_metric_rows[cd["name"]] = hyb._candidate_metric_rows(rows, context=context)
    champ_rows = _passthrough_rows(
        cells, alias="a1", region=region, model_version=f"{MODEL_PREFIX}:champion")
    champ_metric_rows = hyb._candidate_metric_rows(champ_rows, context=context)

    def metrics_on(metric_rows, keep_anchor=None, drop_anchor=None):
        rows = [
            r for r in metric_rows
            if (keep_anchor is None or str(r.get("anchor"))[:10] == keep_anchor)
            and (drop_anchor is None or str(r.get("anchor"))[:10] != drop_anchor)
        ]
        return hyb._metrics_from_metric_rows(rows, horizons=horizons)

    folds = []
    held_metric_rows: list[dict[str, Any]] = []
    for held in anchors:
        base_train = metrics_on(champ_metric_rows, drop_anchor=held)
        best_name, best_obj = None, -1e9
        for cd in candidates:
            m_train = metrics_on(cand_metric_rows[cd["name"]], drop_anchor=held)
            obj = _sn_objective(m_train, base_train)
            if obj > best_obj:
                best_obj, best_name = obj, cd["name"]
        if best_name is None:
            continue
        held_rows = [
            r for r in cand_metric_rows[best_name]
            if str(r.get("anchor"))[:10] == held
        ]
        held_metric_rows.extend(held_rows)
        folds.append({"heldout_anchor": held, "selected": best_name})
    held_metrics = hyb._metrics_from_metric_rows(held_metric_rows, horizons=horizons)
    return {"folds": folds, "metrics": held_metrics}


def run(
    *,
    anchors: list[str],
    horizons: list[int],
    region: str = DEFAULT_REGION,
    donors: tuple[str, ...] = DEFAULT_DONORS,
    lambdas: tuple[float, ...] = DEFAULT_LAMBDAS,
    apply: tuple[str, ...] = DEFAULT_APPLY,
    conn=None,
) -> dict[str, Any]:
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

    cells = _assemble_cells(sources, context)
    sector_means = _sector_means(cells, aliases=tuple(hyb.SOURCE_MODELS))
    diagnosis = _diagnose(cells, context, horizons=horizons)

    # Baselines
    baseline_rows = {
        "champion_a1_full": _passthrough_rows(
            cells, alias="a1", region=region,
            model_version=f"{MODEL_PREFIX}:champion_a1_full"),
        "calibrated_passthrough": _passthrough_rows(
            cells, alias="calibrated", region=region,
            model_version=f"{MODEL_PREFIX}:calibrated_passthrough"),
    }
    fixed: dict[str, Any] = {
        name: _metrics_for(rows, context, horizons=horizons)
        for name, rows in baseline_rows.items()
    }

    candidates = _candidate_defs(donors, lambdas, apply)
    for cd in candidates:
        rows = _repaired_rows(
            cells, sector_means, donor=cd["donor"], lam=cd["lambda"],
            apply_horizons=cd["apply_horizons"], region=region,
            model_version=f"{MODEL_PREFIX}:{cd['name']}")
        fixed[cd["name"]] = _metrics_for(rows, context, horizons=horizons)

    baseline = fixed["champion_a1_full"]
    ranked = sorted(
        ((_sn_objective(m, baseline), name) for name, m in fixed.items()),
        reverse=True)
    best_fixed = {
        "name": ranked[0][1] if ranked else None,
        "objective": ranked[0][0] if ranked else None,
        "top": [{"name": n, "objective": o} for o, n in ranked[:12]],
    }

    loo = _loo(
        cells, sector_means, context, candidates=candidates,
        anchors=anchors, horizons=horizons, region=region)

    return {
        "ok": True,
        "version": f"{MODEL_PREFIX}:v1",
        "region": region,
        "anchors": anchors,
        "horizons": horizons,
        "n_llm_calls_made": 0,
        "source_counts": {k: len(v) for k, v in sources.items()},
        "n_cells": len(cells),
        "diagnosis": diagnosis,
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
    ap.add_argument("--donors", default=",".join(DEFAULT_DONORS))
    ap.add_argument("--lambdas", default=",".join(str(x) for x in DEFAULT_LAMBDAS))
    ap.add_argument("--apply", default=",".join(DEFAULT_APPLY))
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)
    res = run(
        anchors=[a.strip() for a in args.anchors.split(",") if a.strip()],
        horizons=[int(x) for x in args.horizons.split(",") if x.strip()],
        region=args.region,
        donors=tuple(d.strip() for d in args.donors.split(",") if d.strip()),
        lambdas=tuple(float(x) for x in args.lambdas.split(",") if x.strip()),
        apply=tuple(a.strip() for a in args.apply.split(",") if a.strip()),
    )
    out = json.dumps(res, indent=2, sort_keys=True, default=str)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            fh.write(out + "\n")
    print(out)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
