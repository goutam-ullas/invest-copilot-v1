# app/evals/price_bridge_calibration.py
"""Zero-LLM price-bridge calibration diagnostics for cached analyst pod rows.

This module answers a narrower question than kernel_confirm:

  If the analyst pod has rank signal but worsens CRPS when priced, is the damage
  coming from center movement, interval width, or both?

It reprices cached spine/notch/analyst arms once per cell, then scores synthetic
post-kernel bridge variants without new LLM calls:

  - quantile_shrink: full analyst distribution shrunk toward notch
  - center_shrink_notch_width: move p50 only, keep notch width
  - width_only: keep notch p50, multiply notch p10-p90 width

These are diagnostics, not production pricing rules.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from typing import Any

from . import kernel_confirm as kc
from . import rank_ic_iterate as ri

DEFAULT_REGION = "us"
DEFAULT_HORIZONS = (180, 365)
DEFAULT_LAMBDAS = (0.0, 0.10, 0.20, 0.30, 0.50, 0.75, 1.0)
DEFAULT_WIDTH_MULTS = (0.75, 1.0, 1.25, 1.5, 2.0)


def _csv(v: str | None) -> list[str]:
    return [x.strip() for x in str(v or "").split(",") if x.strip()]


def _mean(vals: list[Any]) -> float | None:
    xs = [float(v) for v in vals if isinstance(v, (int, float, bool))]
    return sum(xs) / len(xs) if xs else None


def _q(res: dict | None) -> dict:
    return dict((res or {}).get("fair_value") or {})


def _spot(res: dict | None) -> float | None:
    try:
        v = (res or {}).get("spot_at_anchor")
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _blend(a: Any, b: Any, lam: float) -> float | None:
    try:
        return float(a) + float(lam) * (float(b) - float(a))
    except (TypeError, ValueError):
        return None


def _quantile_shrink(notch: dict, analyst: dict, lam: float) -> dict:
    return {
        k: _blend(notch.get(k), analyst.get(k), lam)
        for k in ("p10", "p50", "p90")
    }


def _center_shrink_notch_width(notch: dict, analyst: dict, lam: float) -> dict:
    p50 = _blend(notch.get("p50"), analyst.get("p50"), lam)
    try:
        n50 = float(notch["p50"])
        down = n50 - float(notch["p10"])
        up = float(notch["p90"]) - n50
    except (KeyError, TypeError, ValueError):
        return {"p10": None, "p50": p50, "p90": None}
    if p50 is None:
        return {"p10": None, "p50": None, "p90": None}
    return {"p10": max(0.01, p50 - down), "p50": p50, "p90": p50 + up}


def _width_only(notch: dict, mult: float) -> dict:
    try:
        p50 = float(notch["p50"])
        down = p50 - float(notch["p10"])
        up = float(notch["p90"]) - p50
        m = float(mult)
    except (KeyError, TypeError, ValueError):
        return {"p10": None, "p50": None, "p90": None}
    return {"p10": max(0.01, p50 - down * m), "p50": p50, "p90": p50 + up * m}


def _with_quantiles(base_res: dict, q: dict) -> dict:
    out = copy.deepcopy(base_res)
    out["fair_value"] = dict(q)
    spot = _spot(out)
    p50 = q.get("p50")
    try:
        out["upside_pct"] = float(p50) / float(spot) - 1.0
    except (TypeError, ValueError, ZeroDivisionError):
        out["upside_pct"] = None
    return out


def _variant_results(hres: dict, lambdas: tuple[float, ...],
                     width_mults: tuple[float, ...]) -> dict[str, dict]:
    spine = hres.get("spine")
    notch = hres.get("notch")
    analyst = hres.get("analyst")
    out = {"spine": spine, "notch": notch, "analyst": analyst}
    nq = _q(notch)
    aq = _q(analyst)
    if notch and analyst:
        for lam in lambdas:
            out[f"quantile_shrink_lam_{lam:.2f}"] = _with_quantiles(
                notch, _quantile_shrink(nq, aq, lam))
            out[f"center_shrink_notch_width_lam_{lam:.2f}"] = _with_quantiles(
                notch, _center_shrink_notch_width(nq, aq, lam))
    if notch:
        for mult in width_mults:
            out[f"width_only_mult_{mult:.2f}"] = _with_quantiles(
                notch, _width_only(nq, mult))
    return out


def _p50_abs_error_pp(res: dict | None, horizon: int) -> float | None:
    key = kc._REALIZED_KEY_BY_HORIZON.get(horizon, kc.REALIZED_KEY)
    q = _q(res)
    spot = _spot(res)
    try:
        p50_ret = float(q["p50"]) / float(spot) - 1.0
        return abs(p50_ret - float((res or {}).get(key))) * 100.0
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None


def _width_pct(res: dict | None) -> float | None:
    q = _q(res)
    spot = _spot(res)
    try:
        return (float(q["p90"]) - float(q["p10"])) / float(spot) * 100.0
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None


def _aggregate_anchor(anchor: str, rows_by_variant: dict[str, dict[str, dict]],
                      horizon: int) -> dict:
    arms = tuple(sorted(rows_by_variant))
    rank_rows = {
        arm: {
            sym: kc._extract_row(res, horizon=horizon)
            for sym, res in rows.items()
        }
        for arm, rows in rows_by_variant.items()
    }
    score_rows = {
        arm: {
            sym: kc._extract_score_row(res, horizon=horizon)
            for sym, res in rows.items()
        }
        for arm, rows in rows_by_variant.items()
    }
    rank = kc._confirm_anchor_rank_ic(rank_rows, arms=arms)
    score = kc._confirm_anchor_scores(score_rows, arms=arms)
    return {"anchor": anchor, "rank": rank, "score": score}


def _summarize(per_anchor: list[dict], variants: list[str]) -> dict:
    out = {}
    for v in variants:
        out[v] = {
            "pooled_rank_ic": _mean([
                a.get("rank", {}).get("ic", {}).get(v) for a in per_anchor]),
            "crps_mean": _mean([
                a.get("score", {}).get("metrics", {}).get(v, {}).get("crps_mean")
                for a in per_anchor]),
            "coverage": _mean([
                a.get("score", {}).get("metrics", {}).get(v, {}).get("coverage")
                for a in per_anchor]),
            "interval_score_mean": _mean([
                a.get("score", {}).get("metrics", {}).get(v, {}).get(
                    "interval_score_mean")
                for a in per_anchor]),
            "bias_pp_mean": _mean([
                a.get("score", {}).get("metrics", {}).get(v, {}).get("bias_pp_mean")
                for a in per_anchor]),
        }
    baseline_crps = (out.get("notch") or {}).get("crps_mean")
    spine_crps = (out.get("spine") or {}).get("crps_mean")
    for v, d in out.items():
        d["crps_minus_notch_pct"] = kc._ratio_delta(d.get("crps_mean"),
                                                    baseline_crps)
        d["crps_minus_spine_pct"] = kc._ratio_delta(d.get("crps_mean"),
                                                   spine_crps)
    ranked = sorted(
        out.items(),
        key=lambda kv: (
            kv[1].get("crps_mean") is None,
            kv[1].get("crps_mean") if kv[1].get("crps_mean") is not None else 1e18,
        ),
    )
    return {"variants": out, "ranked_by_crps": [k for k, _ in ranked]}


def run(contract_hash: str, *, symbols: list[str] | None = None,
        anchors: list[str] | None = None, region: str = DEFAULT_REGION,
        horizons: tuple[int, ...] = DEFAULT_HORIZONS,
        lambdas: tuple[float, ...] = DEFAULT_LAMBDAS,
        width_mults: tuple[float, ...] = DEFAULT_WIDTH_MULTS,
        progress_path: str | None = None) -> dict:
    from ..db import get_engine
    from .pit_backtest import run_engine_pit

    with get_engine().connect() as conn:
        ri.ensure_cache_tables(conn)
        full_hash = ri._resolve_hash(conn, ri._as_hash(contract_hash), region)
        if full_hash is None:
            return {"ok": False, "reason": f"no_or_ambiguous_hash:{contract_hash}"}
        if symbols is not None and anchors is not None:
            syms = [s.strip().upper() for s in symbols if s and s.strip()]
            ancs = [a.strip() for a in anchors if a and a.strip()]
            cells = [(s, a) for a in ancs for s in syms]
        else:
            all_cells = kc._distinct_cells(conn, full_hash, region)
            sym_set = ({s.strip().upper() for s in symbols}
                       if symbols is not None else None)
            anc_set = ({a.strip() for a in anchors}
                       if anchors is not None else None)
            cells = [
                (s, a) for (s, a) in all_cells
                if (sym_set is None or s in sym_set)
                and (anc_set is None or a in anc_set)
            ]
        cells_by_anchor: dict[str, list[str]] = {}
        for sym, anchor in cells:
            cells_by_anchor.setdefault(anchor, []).append(sym)

        by_horizon_anchor: dict[int, list[dict]] = {int(h): [] for h in horizons}
        attribution_rows: list[dict] = []
        skips = []
        confirmed = 0
        anchors_total = len(cells_by_anchor)
        anchors_done = 0
        for anchor, syms in cells_by_anchor.items():
            rows_by_h: dict[int, dict[str, dict[str, dict]]] = {
                int(h): {} for h in horizons}
            for sym in syms:
                cell = kc._confirm_cell(
                    conn, sym, anchor, region, full_hash, run_engine_pit,
                    horizons=tuple(int(h) for h in horizons), include_notch=True)
                if cell.get("status") != "confirmed":
                    skips.append({"symbol": sym, "anchor": anchor,
                                  "status": cell.get("status"),
                                  "reason": cell.get("reason")})
                    continue
                confirmed += 1
                for h in horizons:
                    h = int(h)
                    hres = cell["by_horizon"][h]
                    variants = _variant_results(hres, lambdas, width_mults)
                    for v, res in variants.items():
                        rows_by_h[h].setdefault(v, {})[sym] = res
                    attribution_rows.append({
                        "symbol": sym, "anchor": anchor, "horizon": h,
                        "spine_p50_abs_error_pp":
                            _p50_abs_error_pp(hres.get("spine"), h),
                        "notch_p50_abs_error_pp":
                            _p50_abs_error_pp(hres.get("notch"), h),
                        "analyst_p50_abs_error_pp":
                            _p50_abs_error_pp(hres.get("analyst"), h),
                        "spine_width_pct": _width_pct(hres.get("spine")),
                        "notch_width_pct": _width_pct(hres.get("notch")),
                        "analyst_width_pct": _width_pct(hres.get("analyst")),
                    })
            for h, rows_by_variant in rows_by_h.items():
                if rows_by_variant:
                    by_horizon_anchor[h].append(
                        _aggregate_anchor(anchor, rows_by_variant, h))
            anchors_done += 1
            if progress_path:
                try:
                    Path(progress_path).write_text(json.dumps({
                        "ok": True,
                        "version": "price_bridge_calibration:progress:v1",
                        "contract_hash": full_hash,
                        "current_anchor": anchor,
                        "anchors_done": anchors_done,
                        "anchors_total": anchors_total,
                        "cells_confirmed": confirmed,
                        "skips": len(skips),
                    }, indent=2, sort_keys=True))
                except Exception:
                    pass

    by_horizon = {}
    for h, per_anchor in by_horizon_anchor.items():
        variants = sorted({
            v for a in per_anchor
            for v in (a.get("rank", {}).get("ic", {}) or {}).keys()
        })
        by_horizon[str(h)] = {
            "per_anchor": per_anchor,
            "summary": _summarize(per_anchor, variants),
            "attribution": {
                "spine_p50_abs_error_pp": _mean([
                    r["spine_p50_abs_error_pp"] for r in attribution_rows
                    if r["horizon"] == h]),
                "notch_p50_abs_error_pp": _mean([
                    r["notch_p50_abs_error_pp"] for r in attribution_rows
                    if r["horizon"] == h]),
                "analyst_p50_abs_error_pp": _mean([
                    r["analyst_p50_abs_error_pp"] for r in attribution_rows
                    if r["horizon"] == h]),
                "spine_width_pct": _mean([
                    r["spine_width_pct"] for r in attribution_rows
                    if r["horizon"] == h]),
                "notch_width_pct": _mean([
                    r["notch_width_pct"] for r in attribution_rows
                    if r["horizon"] == h]),
                "analyst_width_pct": _mean([
                    r["analyst_width_pct"] for r in attribution_rows
                    if r["horizon"] == h]),
            },
        }
    return {
        "ok": True,
        "version": "price_bridge_calibration:v1",
        "contract_hash": full_hash,
        "region": region,
        "horizons": [int(h) for h in horizons],
        "lambdas": [float(x) for x in lambdas],
        "width_mults": [float(x) for x in width_mults],
        "n_llm_calls_made": 0,
        "cells_confirmed": confirmed,
        "skips": skips,
        "by_horizon": by_horizon,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--contract-hash", required=True)
    ap.add_argument("--symbols")
    ap.add_argument("--anchors")
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--horizons", default="180,365")
    ap.add_argument("--lambdas", default=",".join(str(x) for x in DEFAULT_LAMBDAS))
    ap.add_argument("--width-mults",
                    default=",".join(str(x) for x in DEFAULT_WIDTH_MULTS))
    ap.add_argument("--progress-path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    res = run(
        args.contract_hash,
        symbols=[s.upper() for s in _csv(args.symbols)] if args.symbols else None,
        anchors=_csv(args.anchors) if args.anchors else None,
        region=args.region,
        horizons=tuple(int(x) for x in _csv(args.horizons)),
        lambdas=tuple(float(x) for x in _csv(args.lambdas)),
        width_mults=tuple(float(x) for x in _csv(args.width_mults)),
        progress_path=args.progress_path,
    )
    if args.json:
        print(json.dumps(res, indent=2, sort_keys=True, default=str))
    else:
        print(json.dumps({
            "ok": res.get("ok"),
            "cells_confirmed": res.get("cells_confirmed"),
            "by_horizon": {
                h: {
                    "attribution": hv.get("attribution"),
                    "top_crps": (hv.get("summary", {}).get("ranked_by_crps")
                                 or [])[:10],
                }
                for h, hv in (res.get("by_horizon") or {}).items()
            },
        }, indent=2, sort_keys=True, default=str))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
