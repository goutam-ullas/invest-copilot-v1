# app/evals/bridge_composite_sweep.py
"""Cached composite bridge sweep for E1.1.

The bridge ablation showed three analyst surfaces worth combining:

  proxy_cached       raw notch-sum signal
  p_exceed           aggregate probability channel
  delta_final        priced analyst-over-spine delta

This harness replays the already-cached seats with zero LLM calls, z-scores
those components within each anchor, and sweeps convex weights. It reports
pooled rank-IC, sector-neutral rank-IC, sign tests, and regime splits so we can
decide whether a composite bridge is robust enough to justify a paid v3 pod
collect.
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
import math
from itertools import product
from typing import Any

from . import bridge_ablation_confirm as ba
from . import kernel_confirm as kc
from . import rank_ic_iterate as iterate
from .rank_ic_probe import _spearman, _sign_test

log = logging.getLogger(__name__)

DEFAULT_REGION = "us"
DEFAULT_HORIZONS = (180, 365)
COMPONENTS = ("proxy", "p_exceed", "delta_final")
REGIMES = {
    "covid_window_2019_2021": {"2019-01-02", "2020-01-02", "2021-01-04"},
    "rate_ai_regime_2022_2024": {"2022-01-03", "2023-01-03", "2024-01-02"},
}


def _mean(vals: list[Any]) -> float | None:
    xs = [float(v) for v in vals if isinstance(v, (int, float, bool))]
    return sum(xs) / len(xs) if xs else None


def _std(xs: list[float]) -> float | None:
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    v = sum((x - m) ** 2 for x in xs) / len(xs)
    return math.sqrt(v) if v > 0 else None


def _zscore_rows(rows: list[dict], keys: tuple[str, ...]) -> None:
    for key in keys:
        vals = [float(r[key]) for r in rows if r.get(key) is not None]
        sd = _std(vals)
        mean = (sum(vals) / len(vals)) if vals else None
        for row in rows:
            if row.get(key) is None or mean is None or not sd:
                row[f"{key}_z"] = None
            else:
                row[f"{key}_z"] = (float(row[key]) - mean) / sd


def _sector_residualize(rows: list[dict], key: str) -> list[tuple[float, float]]:
    """Return (signal_resid, realized_resid) pairs after sector demeaning."""
    by_sector: dict[str, list[dict]] = {}
    for row in rows:
        if row.get(key) is None or row.get("realized") is None:
            continue
        sector = str(row.get("sector") or "UNKNOWN")
        by_sector.setdefault(sector, []).append(row)
    pairs: list[tuple[float, float]] = []
    for sector_rows in by_sector.values():
        if len(sector_rows) < 2:
            continue
        sx = [float(r[key]) for r in sector_rows]
        sy = [float(r["realized"]) for r in sector_rows]
        mx = sum(sx) / len(sx)
        my = sum(sy) / len(sy)
        pairs.extend((x - mx, y - my) for x, y in zip(sx, sy))
    return pairs


def _rank_ic(rows: list[dict], key: str) -> float | None:
    pairs = [
        (float(r[key]), float(r["realized"]))
        for r in rows
        if r.get(key) is not None and r.get("realized") is not None
    ]
    if len(pairs) < 2:
        return None
    return _spearman([p[0] for p in pairs], [p[1] for p in pairs])


def _sector_neutral_ic(rows: list[dict], key: str) -> float | None:
    pairs = _sector_residualize(rows, key)
    if len(pairs) < 2:
        return None
    return _spearman([p[0] for p in pairs], [p[1] for p in pairs])


def _anchor_scores(rows: list[dict], key: str) -> dict:
    by_anchor: dict[str, list[dict]] = {}
    for row in rows:
        by_anchor.setdefault(row["anchor"], []).append(row)
    per_anchor = []
    for anchor, anchor_rows in sorted(by_anchor.items()):
        per_anchor.append({
            "anchor": anchor,
            "n": len(anchor_rows),
            "rank_ic": _rank_ic(anchor_rows, key),
            "sector_neutral_ic": _sector_neutral_ic(anchor_rows, key),
        })
    return {
        "pooled_rank_ic": _mean([r["rank_ic"] for r in per_anchor]),
        "pooled_sector_neutral_ic": _mean(
            [r["sector_neutral_ic"] for r in per_anchor]),
        "sign_test": _sign_test([r["rank_ic"] for r in per_anchor]),
        "sector_neutral_sign_test": _sign_test(
            [r["sector_neutral_ic"] for r in per_anchor]),
        "per_anchor": per_anchor,
    }


def _regime_scores(rows: list[dict], key: str) -> dict:
    out = {}
    for name, anchors in REGIMES.items():
        regime_rows = [r for r in rows if r.get("anchor") in anchors]
        out[name] = _anchor_scores(regime_rows, key) if regime_rows else {}
    return out


def _weight_grid(step: float = 0.05) -> list[dict[str, float]]:
    vals = [round(i * step, 10) for i in range(int(1.0 / step) + 1)]
    weights = []
    for wp, wpe in product(vals, vals):
        wd = round(1.0 - wp - wpe, 10)
        if wd < -1e-9:
            continue
        if wd < 0:
            wd = 0.0
        weights.append({"proxy": wp, "p_exceed": wpe, "delta_final": wd})
    return weights


def _score_composite(rows: list[dict], weights: dict[str, float],
                     prefix: str, out_key: str) -> None:
    for row in rows:
        vals = []
        for comp, weight in weights.items():
            if not weight:
                continue
            z = row.get(f"{prefix}_{comp}_z")
            if z is None:
                vals = []
                break
            vals.append(weight * float(z))
        row[out_key] = sum(vals) if vals else None


def _score_weight(rows: list[dict], weights: dict[str, float],
                  prefix: str, key: str) -> dict:
    for anchor in sorted({r["anchor"] for r in rows}):
        anchor_rows = [r for r in rows if r["anchor"] == anchor]
        _zscore_rows(anchor_rows, tuple(f"{prefix}_{c}" for c in COMPONENTS))
    _score_composite(rows, weights, prefix, key)
    score = _anchor_scores(rows, key)
    score["regime"] = _regime_scores(rows, key)
    return score


def _prepare_component_zscores(rows: list[dict], prefix: str) -> None:
    """Attach per-anchor component z-scores in place.

    The normalization uses only same-anchor signal values, never realized
    returns, so it is safe for leave-one-anchor-out scoring.
    """
    by_anchor = {}
    for row in rows:
        row[f"{prefix}_proxy"] = row.get(f"{prefix}_proxy")
        row[f"{prefix}_p_exceed"] = row.get(f"{prefix}_p_exceed")
        row[f"{prefix}_delta_final"] = row.get(f"{prefix}_delta_final")
        by_anchor.setdefault(row["anchor"], []).append(row)
    for anchor_rows in by_anchor.values():
        _zscore_rows(
            anchor_rows,
            (f"{prefix}_proxy", f"{prefix}_p_exceed",
             f"{prefix}_delta_final"),
        )


def _best_weight(rows: list[dict], weights: list[dict[str, float]],
                 prefix: str) -> dict:
    best = None
    for w in weights:
        rows_copy = [dict(r) for r in rows]
        _score_composite(rows_copy, w, prefix, "score")
        score = _anchor_scores(rows_copy, "score")
        candidate = {
            "weights": w,
            "pooled_rank_ic": score["pooled_rank_ic"],
            "pooled_sector_neutral_ic": score["pooled_sector_neutral_ic"],
        }
        key = (
            candidate["pooled_rank_ic"]
            if candidate["pooled_rank_ic"] is not None else -9,
            candidate["pooled_sector_neutral_ic"]
            if candidate["pooled_sector_neutral_ic"] is not None else -9,
        )
        if best is None or key > best["_key"]:
            best = {**candidate, "_key": key}
    return {k: v for k, v in (best or {}).items() if k != "_key"}


def _leave_one_anchor_out(rows: list[dict], weights: list[dict[str, float]],
                          prefix: str) -> dict:
    """Select weights on all-but-one anchor and score the held-out anchor."""
    anchors = sorted({r["anchor"] for r in rows})
    folds = []
    eval_rows_all = []
    for heldout in anchors:
        train_rows = [dict(r) for r in rows if r["anchor"] != heldout]
        eval_rows = [dict(r) for r in rows if r["anchor"] == heldout]
        if not train_rows or not eval_rows:
            continue
        selected = _best_weight(train_rows, weights, prefix)
        if not selected:
            continue
        _score_composite(eval_rows, selected["weights"], prefix, "score")
        fold_score = _anchor_scores(eval_rows, "score")
        fold = {
            "heldout_anchor": heldout,
            "n": len(eval_rows),
            "selected_weights": selected["weights"],
            "train_pooled_rank_ic": selected["pooled_rank_ic"],
            "train_pooled_sector_neutral_ic":
                selected["pooled_sector_neutral_ic"],
            "rank_ic": (fold_score["per_anchor"] or [{}])[0].get("rank_ic"),
            "sector_neutral_ic":
                (fold_score["per_anchor"] or [{}])[0].get(
                    "sector_neutral_ic"),
        }
        folds.append(fold)
        eval_rows_all.extend(eval_rows)

    freq: dict[str, dict] = {}
    for fold in folds:
        w = fold["selected_weights"]
        key = json.dumps(w, sort_keys=True)
        freq.setdefault(key, {"weights": w, "count": 0})["count"] += 1
    selected_frequency = sorted(
        freq.values(), key=lambda x: x["count"], reverse=True)

    return {
        "pooled_rank_ic": _mean([f["rank_ic"] for f in folds]),
        "pooled_sector_neutral_ic": _mean(
            [f["sector_neutral_ic"] for f in folds]),
        "sign_test": _sign_test([f["rank_ic"] for f in folds]),
        "sector_neutral_sign_test": _sign_test(
            [f["sector_neutral_ic"] for f in folds]),
        "folds": folds,
        "selected_weight_frequency": selected_frequency,
        "regime": _regime_scores(eval_rows_all, "score"),
    }


def _collect_rows(contract_hash: str, *, region: str, horizons: tuple[int, ...],
                  symbols: list[str] | None, anchors: list[str] | None,
                  conn=None) -> dict[int, list[dict]]:
    from ..db import get_engine
    from ..engines.expectations import forecast_seats, prior_assembler

    own = conn is None
    if own:
        conn = get_engine().connect()

    rows_by_horizon = {int(h): [] for h in horizons}
    try:
        iterate.ensure_cache_tables(conn)
        full_hash = iterate._resolve_hash(conn, contract_hash, region)
        if full_hash is None:
            raise ValueError(f"no_or_ambiguous_hash:{contract_hash}")
        all_cells = kc._distinct_cells(conn, full_hash, region)
        sym_set = {s.strip().upper() for s in symbols} if symbols else None
        anc_set = {a.strip() for a in anchors} if anchors else None
        cells = [
            (s, a) for s, a in all_cells
            if (sym_set is None or s in sym_set)
            and (anc_set is None or a in anc_set)
        ]
        for sym, anchor in cells:
            cached = kc._cached_seat_output(conn, sym, region, anchor, full_hash)
            if cached is None or cached.get("abstained"):
                continue
            pd = prior_assembler.build_distribution(
                sym, region, conn=conn, seed=12345, anchor_date=anchor,
                anchor_pit=True) or {}
            prior = pd.get("prior") or {}
            if not pd.get("invertible") or not prior.get("invertible"):
                continue
            spot = pd.get("spot") or prior.get("spot")
            sector = pd.get("sector") or prior.get("sector")
            det = forecast_seats.run_seats_for_symbol(
                sym, region, conn=conn, as_of=anchor, run_llm=False)
            det_seats = list(det.get("seats") or [])
            analyst_seats = det_seats + [copy.deepcopy(cached)]
            notch_payload = kc._cached_seat_output(
                conn, sym, region, anchor, iterate.NOTCH_LAYER_CONTRACT_HASH)
            notch_llm = [
                copy.deepcopy(s)
                for s in ((notch_payload or {}).get("seats") or [])
                if isinstance(s, dict) and s.get("seat_kind") == "llm"
            ]
            notch_seats = det_seats + notch_llm if notch_llm else None
            for horizon in horizons:
                horizon = int(horizon)
                realized = ba._realized_from_context(
                    conn, sym, region, anchor, horizon)
                if realized is None:
                    continue
                spine = ba._price_arm(
                    conn, sym, region, anchor, prior, sector, spot,
                    det_seats, horizon)
                analyst = ba._price_arm(
                    conn, sym, region, anchor, prior, sector, spot,
                    analyst_seats, horizon)
                if not (spine.get("ok") and analyst.get("ok")):
                    continue
                row = {
                    "symbol": sym,
                    "anchor": anchor,
                    "horizon": horizon,
                    "sector": sector,
                    "realized": realized,
                    "analyst_proxy": iterate._proxy_scalar(cached, "notches"),
                    "analyst_p_exceed": analyst.get("p_exceed"),
                    "analyst_delta_final": (
                        analyst.get("final_upside") - spine.get("final_upside")
                        if analyst.get("final_upside") is not None
                        and spine.get("final_upside") is not None else None),
                }
                if notch_seats is not None:
                    notch = ba._price_arm(
                        conn, sym, region, anchor, prior, sector, spot,
                        notch_seats, horizon)
                    if notch.get("ok"):
                        row.update({
                            "notch_proxy": notch.get("proxy_llm"),
                            "notch_p_exceed": notch.get("p_exceed"),
                            "notch_delta_final": (
                                notch.get("final_upside")
                                - spine.get("final_upside")
                                if notch.get("final_upside") is not None
                                and spine.get("final_upside") is not None
                                else None),
                        })
                rows_by_horizon[horizon].append(row)
        return rows_by_horizon
    finally:
        if own:
            conn.close()


def run_composite_sweep(contract_hash: str, *, region: str = DEFAULT_REGION,
                        horizons: tuple[int, ...] = DEFAULT_HORIZONS,
                        symbols: list[str] | None = None,
                        anchors: list[str] | None = None,
                        step: float = 0.05,
                        conn=None) -> dict:
    rows_by_horizon = _collect_rows(
        contract_hash, region=region, horizons=horizons, symbols=symbols,
        anchors=anchors, conn=conn)
    weights = _weight_grid(step)
    by_horizon = {}
    for horizon, rows in sorted(rows_by_horizon.items()):
        analyst_rows = [dict(r) for r in rows]
        notch_rows = [dict(r) for r in rows if r.get("notch_proxy") is not None]
        for prefix in ("analyst", "notch"):
            target = analyst_rows if prefix == "analyst" else notch_rows
            by_anchor = {}
            for row in target:
                row[f"{prefix}_proxy"] = row.get(f"{prefix}_proxy")
                row[f"{prefix}_p_exceed"] = row.get(f"{prefix}_p_exceed")
                row[f"{prefix}_delta_final"] = row.get(f"{prefix}_delta_final")
                by_anchor.setdefault(row["anchor"], []).append(row)
            for anchor_rows in by_anchor.values():
                _zscore_rows(
                    anchor_rows,
                    (f"{prefix}_proxy", f"{prefix}_p_exceed",
                     f"{prefix}_delta_final"),
                )

        analyst_scores = []
        for w in weights:
            rows_copy = [dict(r) for r in analyst_rows]
            # z-scores are already present in analyst_rows; copying preserves them.
            key = "score"
            _score_composite(rows_copy, w, "analyst", key)
            score = _anchor_scores(rows_copy, key)
            analyst_scores.append({
                "weights": w,
                "pooled_rank_ic": score["pooled_rank_ic"],
                "pooled_sector_neutral_ic": score["pooled_sector_neutral_ic"],
                "sign_test": score["sign_test"],
                "sector_neutral_sign_test": score["sector_neutral_sign_test"],
                "regime": _regime_scores(rows_copy, key),
            })
        analyst_scores.sort(
            key=lambda s: (
                s["pooled_rank_ic"] if s["pooled_rank_ic"] is not None else -9,
                s["pooled_sector_neutral_ic"]
                if s["pooled_sector_neutral_ic"] is not None else -9,
            ),
            reverse=True,
        )

        notch_equal = None
        if notch_rows:
            rows_copy = [dict(r) for r in notch_rows]
            w_equal = {c: 1 / 3 for c in COMPONENTS}
            _score_composite(rows_copy, w_equal, "notch", "score")
            notch_equal = {
                "weights": w_equal,
                **_anchor_scores(rows_copy, "score"),
                "regime": _regime_scores(rows_copy, "score"),
            }

        single_keys = [
            "analyst_proxy", "analyst_p_exceed", "analyst_delta_final",
            "notch_proxy", "notch_p_exceed", "notch_delta_final",
        ]
        single_scores = {
            k: _anchor_scores(
                analyst_rows if k.startswith("analyst") else notch_rows, k)
            for k in single_keys
            if (analyst_rows if k.startswith("analyst") else notch_rows)
        }
        by_horizon[str(horizon)] = {
            "n_cells": len(rows),
            "top_analyst_composites": analyst_scores[:20],
            "notch_equal_composite": notch_equal,
            "single_component_scores": single_scores,
        }

    return {
        "ok": True,
        "version": "bridge_composite_sweep:v1",
        "contract_hash": contract_hash,
        "region": region,
        "horizons": [int(h) for h in horizons],
        "n_llm_calls_made": 0,
        "weight_step": step,
        "by_horizon": by_horizon,
    }


def run_leave_one_anchor_out(contract_hash: str, *, region: str = DEFAULT_REGION,
                             horizons: tuple[int, ...] = DEFAULT_HORIZONS,
                             symbols: list[str] | None = None,
                             anchors: list[str] | None = None,
                             step: float = 0.05,
                             conn=None) -> dict:
    rows_by_horizon = _collect_rows(
        contract_hash, region=region, horizons=horizons, symbols=symbols,
        anchors=anchors, conn=conn)
    weights = _weight_grid(step)
    by_horizon = {}
    preferred = {"proxy": 0.45, "p_exceed": 0.35, "delta_final": 0.2}
    for horizon, rows in sorted(rows_by_horizon.items()):
        analyst_rows = [dict(r) for r in rows]
        notch_rows = [dict(r) for r in rows if r.get("notch_proxy") is not None]
        _prepare_component_zscores(analyst_rows, "analyst")
        if notch_rows:
            _prepare_component_zscores(notch_rows, "notch")

        pref_rows = [dict(r) for r in analyst_rows]
        _score_composite(pref_rows, preferred, "analyst", "score")
        by_horizon[str(horizon)] = {
            "n_cells": len(rows),
            "analyst_leave_one_anchor_out": _leave_one_anchor_out(
                analyst_rows, weights, "analyst"),
            "analyst_preferred_045_035_020": {
                "weights": preferred,
                **_anchor_scores(pref_rows, "score"),
                "regime": _regime_scores(pref_rows, "score"),
            },
            "single_component_scores": {
                k: _anchor_scores(
                    analyst_rows if k.startswith("analyst") else notch_rows, k)
                for k in [
                    "analyst_proxy", "analyst_p_exceed",
                    "analyst_delta_final", "notch_proxy", "notch_p_exceed",
                    "notch_delta_final",
                ]
                if (analyst_rows if k.startswith("analyst") else notch_rows)
            },
        }
        if notch_rows:
            notch_pref_rows = [dict(r) for r in notch_rows]
            w_equal = {c: 1 / 3 for c in COMPONENTS}
            _score_composite(notch_pref_rows, w_equal, "notch", "score")
            by_horizon[str(horizon)]["notch_equal_composite"] = {
                "weights": w_equal,
                **_anchor_scores(notch_pref_rows, "score"),
                "regime": _regime_scores(notch_pref_rows, "score"),
            }

    return {
        "ok": True,
        "version": "bridge_composite_loo:v1",
        "contract_hash": contract_hash,
        "region": region,
        "horizons": [int(h) for h in horizons],
        "n_llm_calls_made": 0,
        "weight_step": step,
        "selection": "leave_one_anchor_out",
        "by_horizon": by_horizon,
    }


def _parse_csv(v: str | None) -> list[str] | None:
    if not v:
        return None
    return [x.strip() for x in v.split(",") if x.strip()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--contract-hash", required=True)
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--horizons", default="180,365")
    ap.add_argument("--symbols")
    ap.add_argument("--anchors")
    ap.add_argument("--step", type=float, default=0.05)
    ap.add_argument("--loo", action="store_true",
                    help="select bridge weights on all-but-one anchor and "
                         "evaluate the held-out anchor")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    horizons = tuple(int(x) for x in (_parse_csv(args.horizons) or []))
    runner = run_leave_one_anchor_out if args.loo else run_composite_sweep
    res = runner(
        args.contract_hash,
        region=args.region,
        horizons=horizons or DEFAULT_HORIZONS,
        symbols=_parse_csv(args.symbols),
        anchors=_parse_csv(args.anchors),
        step=args.step,
    )
    if args.json:
        print(json.dumps(res, indent=2, default=str))
    else:
        print(json.dumps({
            "ok": res.get("ok"),
            "by_horizon": {
                h: (v.get("top_analyst_composites") or [])[:5]
                for h, v in (res.get("by_horizon") or {}).items()
            },
        }, indent=2, default=str))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
