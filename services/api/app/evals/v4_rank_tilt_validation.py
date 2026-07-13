# app/evals/v4_rank_tilt_validation.py
"""Cached validation for V4 rank-tilt assumption-priced targets.

This module does not write rows and makes no LLM calls. It rebuilds V4
assumption packets in memory across a small bridge-parameter grid, prices them
with the deterministic V4 valuation harness, and scores them through the same
model scorecard used for ship-dark ledger rows.
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from typing import Any

from ..db import get_engine
from ..engines.expectations import shared_research_substrate as substrate_lib
from . import model_scorecard as scorecard
from . import v3_pod_bridge_diagnostic as diag
from . import v4_assumption_valuation as v4
from . import v4_packet_generator as gen


DEFAULT_REGION = "us"
DEFAULT_SYMBOLS = diag.DEFAULT_SYMBOLS
DEFAULT_ANCHORS = gen.DEFAULT_ANCHORS
DEFAULT_HORIZONS = gen.DEFAULT_HORIZONS
DEFAULT_GLOBAL_WEIGHTS = (0.0, 0.35, 0.50)
DEFAULT_SECTOR_WEIGHTS = (0.50, 0.65, 1.00)
DEFAULT_TILT_SCALES = (0.0, 0.04, 0.06, 0.08, 0.10, 0.12)
DEFAULT_CENTER_SHIFTS = (-0.04, -0.02, 0.0, 0.02)
DEFAULT_WIDTH_MULTS = (1.00, 1.15, 1.30, 1.50, 1.75)


@dataclass(frozen=True)
class Candidate:
    name: str
    global_weight: float
    sector_weight: float
    tilt_scale_180: float
    tilt_scale_365: float
    center_shift_180: float = 0.0
    center_shift_365: float = 0.0
    width_mult_180: float = 1.0
    width_mult_365: float = 1.0

    def scale_for_horizon(self, horizon: int) -> float:
        return self.tilt_scale_180 if int(horizon) <= 180 else self.tilt_scale_365

    def center_for_horizon(self, horizon: int) -> float:
        return self.center_shift_180 if int(horizon) <= 180 else self.center_shift_365

    def width_for_horizon(self, horizon: int) -> float:
        return self.width_mult_180 if int(horizon) <= 180 else self.width_mult_365


def _csv(value: str | None) -> list[str]:
    return [x.strip().upper() for x in str(value or "").split(",") if x.strip()]


def _csv_dates(value: str | None) -> list[str]:
    return [x.strip() for x in str(value or "").split(",") if x.strip()]


def _csv_ints(value: str | None) -> list[int]:
    return [int(x) for x in _csv_dates(value)]


def _float_csv(value: str | None, default: tuple[float, ...]) -> tuple[float, ...]:
    if not value:
        return tuple(default)
    return tuple(float(x) for x in value.split(",") if x.strip())


def _mean(values: list[float | None]) -> float | None:
    xs = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    return sum(xs) / len(xs) if xs else None


def default_candidates(
    *,
    global_weights: tuple[float, ...] = DEFAULT_GLOBAL_WEIGHTS,
    sector_weights: tuple[float, ...] = DEFAULT_SECTOR_WEIGHTS,
    tilt_scales: tuple[float, ...] = DEFAULT_TILT_SCALES,
) -> list[Candidate]:
    out = [
        Candidate("heuristic_v1", 0.0, 0.0, 0.0, 0.0),
        Candidate("rank_tilt_current", 0.35, 0.65, 0.08, 0.10),
    ]
    seen = {c.name for c in out}
    for gw in global_weights:
        for sw in sector_weights:
            denom = gw + sw
            if denom <= 0:
                continue
            ngw, nsw = gw / denom, sw / denom
            for scale in tilt_scales:
                name = f"rank_g{ngw:.2f}_s{nsw:.2f}_t{scale:.2f}"
                if name in seen:
                    continue
                seen.add(name)
                out.append(Candidate(name, ngw, nsw, scale, scale))
    return out


def center_width_candidates(
    *,
    base_global_weight: float = 0.50,
    base_sector_weight: float = 0.50,
    base_tilt_180: float = 0.12,
    base_tilt_365: float = 0.10,
    center_shifts: tuple[float, ...] = DEFAULT_CENTER_SHIFTS,
    width_mults: tuple[float, ...] = DEFAULT_WIDTH_MULTS,
) -> list[Candidate]:
    out = [
        Candidate(
            "balanced_fullgrid_base",
            base_global_weight,
            base_sector_weight,
            base_tilt_180,
            base_tilt_365,
        )
    ]
    for center in center_shifts:
        for width in width_mults:
            out.append(Candidate(
                f"center_{center:+.2f}_width_{width:.2f}",
                base_global_weight,
                base_sector_weight,
                base_tilt_180,
                base_tilt_365,
                center_shift_180=center,
                center_shift_365=0.0,
                width_mult_180=width,
                width_mult_365=1.0,
            ))
    return out


def _rank_specs_custom(
    inputs: list[dict[str, Any]],
    *,
    candidate: Candidate,
    horizon: int,
) -> dict[str, dict[str, float]]:
    raw: list[tuple[str, float | None]] = []
    by_sector: dict[str, list[tuple[str, float | None]]] = {}
    for inp in inputs:
        raw_proxy = gen._safe_float(inp["pod"].get("proxy_scalar"))
        adjusted = (
            substrate_lib.apply_substrate_overlay(raw_proxy, inp.get("substrate") or {})
            if raw_proxy is not None else None
        )
        sym = str(inp["symbol"]).upper()
        raw.append((sym, adjusted))
        by_sector.setdefault(
            str(inp.get("sector") or "UNKNOWN"), []).append((sym, adjusted))

    global_ranks = gen._centered_ranks(raw)
    sector_ranks: dict[str, float] = {}
    for sector_values in by_sector.values():
        ranks = gen._centered_ranks(sector_values)
        if len(ranks) >= 2:
            sector_ranks.update(ranks)

    scale = candidate.scale_for_horizon(horizon)
    out: dict[str, dict[str, float]] = {}
    for inp in inputs:
        sym = str(inp["symbol"]).upper()
        global_center = global_ranks.get(sym, 0.0)
        sector_center = sector_ranks.get(sym, global_center)
        blend = (
            candidate.global_weight * global_center
            + candidate.sector_weight * sector_center
        )
        out[sym] = {
            "global_rank_center": global_center,
            "sector_rank_center": sector_center,
            "rank_blend": blend,
            "rank_tilt_return": scale * blend,
        }
    return out


def _load_inputs(
    conn,
    *,
    symbols: list[str],
    anchors: list[str],
    horizons: list[int],
    region: str,
    pod_hash: str,
) -> dict[tuple[str, int], list[dict[str, Any]]]:
    full_hash = gen.ri._resolve_hash(conn, pod_hash, region) or pod_hash
    out: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for anchor in anchors:
        for horizon in horizons:
            vals = []
            for symbol in symbols:
                inp = gen._cell_inputs(
                    conn,
                    symbol=symbol.upper(),
                    anchor=anchor,
                    horizon=int(horizon),
                    region=region,
                    pod_hash=full_hash,
                )
                if inp:
                    vals.append(inp)
            out[(anchor, int(horizon))] = vals
    return out


def _ledger_rows_for_candidate(
    inputs_by_cell: dict[tuple[str, int], list[dict[str, Any]]],
    *,
    candidate: Candidate,
    region: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for (anchor, horizon), inputs in sorted(inputs_by_cell.items()):
        specs = _rank_specs_custom(inputs, candidate=candidate, horizon=horizon)
        for inp in inputs:
            spec = specs.get(str(inp["symbol"]).upper(), {})
            packet = gen.build_packet(
                **inp,
                bridge_mode=(
                    gen.BRIDGE_STREET_POD_HEURISTIC
                    if candidate.name == "heuristic_v1"
                    else gen.BRIDGE_SECTOR_RANK_TILT
                ),
                center_shift_return=candidate.center_for_horizon(horizon),
                width_mult=candidate.width_for_horizon(horizon),
                **spec,
            )
            if not packet:
                continue
            priced = v4.price_assumption_packet(
                packet,
                spot=float(inp["spot"]),
                street_target=inp["sell_side"].get("target_mean"),
            )
            if not priced.get("ok"):
                continue
            payload = v4.price_quantile_payload(
                packet=packet,
                priced=priced,
                model_version=f"v4_rank_tilt_validation:{candidate.name}",
            )
            rows.append({
                "symbol": str(inp["symbol"]).upper(),
                "region": region,
                "run_ts": anchor,
                "model_version": f"v4_rank_tilt_validation:{candidate.name}",
                "object_type": v4.OBJECT_TYPE,
                "payload_json": payload,
                "horizon_days": int(horizon),
                "spot_at_publish": float(inp["spot"]),
            })
    return rows


def _metric(summary: dict[str, Any], horizon: int, model: str) -> dict[str, Any]:
    ms = ((summary.get("by_horizon") or {}).get(str(horizon), {})
          .get("models", {}).get(model, {}))
    dist = ms.get("distribution") or {}
    cal = ms.get("calibration") or {}
    rank = ms.get("ranking") or {}
    econ = ms.get("economic") or {}
    return {
        "n": dist.get("n"),
        "crps": dist.get("crps_mean"),
        "coverage": cal.get("coverage_p10_p90"),
        "rank_ic": rank.get("pooled_rank_ic"),
        "sector_neutral_ic": rank.get("sector_neutral_rank_ic"),
        "top_bottom_spread": econ.get("long_short_top_bottom_return_mean"),
    }


def _score_rows(
    candidate_rows: list[dict[str, Any]],
    *,
    context: dict[tuple[str, str], dict[str, Any]],
    sell_side_rows: list[dict[str, Any]],
    horizons: list[int],
) -> dict[str, Any]:
    rows = scorecard._canonical_rows(
        candidate_rows, context, include_source_notch=False)
    rows.extend(scorecard._canonical_sell_side_target_rows(
        sell_side_rows, context, horizons=horizons))
    return scorecard.score_rows(rows, baseline_model=scorecard.SELL_SIDE_TARGET_MODEL)


def _filter_score_rows(rows: list[dict[str, Any]], *, anchor: str | None = None,
                       horizon: int | None = None) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        if anchor is not None and str(r.get("run_ts"))[:10] != anchor:
            continue
        if horizon is not None and int(r.get("horizon_days") or 0) != int(horizon):
            continue
        out.append(r)
    return out


def _select_candidate(
    train_scores: dict[str, dict[str, Any]],
    *,
    horizon: int,
    objective: str,
) -> str | None:
    ranked = []
    for name, summary in train_scores.items():
        model = f"v4_rank_tilt_validation:{name}"
        m = _metric(summary, horizon, model)
        if objective == "rank":
            val = m.get("rank_ic")
            if val is not None:
                ranked.append((-float(val), name))
        else:
            val = m.get("crps")
            if val is not None:
                ranked.append((float(val), name))
    return sorted(ranked)[0][1] if ranked else None


def run(
    *,
    symbols: list[str],
    anchors: list[str],
    horizons: list[int],
    region: str = DEFAULT_REGION,
    pod_hash: str = gen.DEFAULT_POD_HASH,
    candidates: list[Candidate] | None = None,
) -> dict[str, Any]:
    candidates = candidates or default_candidates()
    with get_engine().connect() as conn:
        inputs_by_cell = _load_inputs(
            conn,
            symbols=symbols,
            anchors=anchors,
            horizons=horizons,
            region=region,
            pod_hash=pod_hash,
        )
        context = scorecard._load_context_meta(
            conn, symbols=symbols, anchors=anchors, region=region)
        sell_side_rows = scorecard._load_sell_side_target_rows(
            conn, symbols=symbols, anchors=anchors, region=region)

    candidate_rows = {
        c.name: _ledger_rows_for_candidate(
            inputs_by_cell, candidate=c, region=region)
        for c in candidates
    }
    all_rows = [r for rows in candidate_rows.values() for r in rows]
    all_summary = _score_rows(
        all_rows, context=context, sell_side_rows=sell_side_rows, horizons=horizons)

    fixed = {}
    for c in candidates:
        model = f"v4_rank_tilt_validation:{c.name}"
        fixed[c.name] = {
            str(h): _metric(all_summary, h, model)
            for h in horizons
        }

    loo: dict[str, Any] = {}
    for objective in ("crps", "rank"):
        selected_rows: list[dict[str, Any]] = []
        folds = []
        for heldout in anchors:
            train_scores = {}
            for c in candidates:
                train_rows = [
                    r for r in candidate_rows[c.name]
                    if str(r.get("run_ts"))[:10] != heldout
                ]
                train_scores[c.name] = _score_rows(
                    train_rows,
                    context=context,
                    sell_side_rows=[
                        r for r in sell_side_rows
                        if str(r.get("anchor"))[:10] != heldout
                    ],
                    horizons=horizons,
                )
            for horizon in horizons:
                picked = _select_candidate(
                    train_scores, horizon=horizon, objective=objective)
                if not picked:
                    continue
                for row in _filter_score_rows(
                    candidate_rows[picked], anchor=heldout, horizon=horizon
                ):
                    selected_rows.append({
                        **row,
                        "model_version": f"v4_rank_tilt_validation:loo_{objective}",
                    })
                folds.append({
                    "heldout_anchor": heldout,
                    "horizon": int(horizon),
                    "selected": picked,
                })
        summary = _score_rows(
            selected_rows,
            context=context,
            sell_side_rows=sell_side_rows,
            horizons=horizons,
        )
        model = f"v4_rank_tilt_validation:loo_{objective}"
        loo[objective] = {
            "folds": folds,
            "metrics": {str(h): _metric(summary, h, model) for h in horizons},
            "street_overlap": (
                summary.get("street_overlap_price_target_scorecard") or {}
            ),
        }

    return {
        "ok": True,
        "version": "v4_rank_tilt_validation:v1",
        "region": region,
        "symbols": symbols,
        "anchors": anchors,
        "horizons": horizons,
        "n_candidates": len(candidates),
        "candidate_rows": {k: len(v) for k, v in candidate_rows.items()},
        "fixed": fixed,
        "loo": loo,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=DEFAULT_SYMBOLS)
    ap.add_argument("--anchors", default=DEFAULT_ANCHORS)
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--pod-hash", default=gen.DEFAULT_POD_HASH)
    ap.add_argument("--global-weights", default=None)
    ap.add_argument("--sector-weights", default=None)
    ap.add_argument("--tilt-scales", default=None)
    ap.add_argument("--candidate-family", default="rank",
                    choices=["rank", "center_width"])
    ap.add_argument("--center-shifts", default=None)
    ap.add_argument("--width-mults", default=None)
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args()
    if args.candidate_family == "center_width":
        candidates = center_width_candidates(
            center_shifts=_float_csv(args.center_shifts, DEFAULT_CENTER_SHIFTS),
            width_mults=_float_csv(args.width_mults, DEFAULT_WIDTH_MULTS),
        )
    else:
        candidates = default_candidates(
            global_weights=_float_csv(
                args.global_weights, DEFAULT_GLOBAL_WEIGHTS),
            sector_weights=_float_csv(args.sector_weights, DEFAULT_SECTOR_WEIGHTS),
            tilt_scales=_float_csv(args.tilt_scales, DEFAULT_TILT_SCALES),
        )
    res = run(
        symbols=_csv(args.symbols),
        anchors=_csv_dates(args.anchors),
        horizons=_csv_ints(args.horizons),
        region=args.region,
        pod_hash=args.pod_hash,
        candidates=candidates,
    )
    text = json.dumps(res, indent=2, sort_keys=True, default=str)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
