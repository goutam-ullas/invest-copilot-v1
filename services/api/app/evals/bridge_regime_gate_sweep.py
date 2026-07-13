# app/evals/bridge_regime_gate_sweep.py
"""Cached regime-gate sweep for E1.1 analyst rank overlays.

Zero new LLM calls. Replays cached bridge rows and tests whether a deterministic
macro/sector gate can preserve analyst_proxy's useful rank signal while shrinking
2022-style long-duration growth optimism.
"""
from __future__ import annotations

import argparse
import json
import math
from typing import Any

from . import bridge_composite_sweep as sweep
from ..engines.expectations import llm_rank_overlay as overlay
from .rank_ic_probe import _sign_test

DEFAULT_REGION = "us"
DEFAULT_HORIZONS = (180, 365)


def _mean(vals: list[Any]) -> float | None:
    xs = [float(v) for v in vals if isinstance(v, (int, float))]
    return sum(xs) / len(xs) if xs else None

def _regime_gate(conn, anchor: str, region: str) -> dict:
    return overlay.regime_gate(conn, anchor, region)


def _apply_gate(raw: float | None, sector: str | None, gate: float,
                params: dict[str, float]) -> float | None:
    return overlay.apply_regime_gate(raw, sector, gate, params)


def _param_grid() -> list[dict[str, float]]:
    params = []
    for haircut in (0.25, 0.50, 0.75, 1.00):
        for rescue in (0.00, 0.25, 0.50, 0.75):
            for tilt in (0.0, 1.0, 2.0, 3.0):
                params.append({"haircut": haircut, "rescue": rescue,
                               "tilt": tilt})
    return params


def _score_rows(rows: list[dict], key: str) -> dict:
    score = sweep._anchor_scores(rows, key)
    score["regime"] = sweep._regime_scores(rows, key)
    return score


def _best_params(rows: list[dict], params_grid: list[dict[str, float]]) -> dict:
    best = None
    for params in params_grid:
        trial = [dict(r) for r in rows]
        for row in trial:
            row["analyst_proxy_regime_adj"] = _apply_gate(
                row.get("analyst_proxy"), row.get("sector"),
                float(row.get("regime_gate") or 0.0), params)
        score = _score_rows(trial, "analyst_proxy_regime_adj")
        cand = {"params": params, **score}
        key = (
            cand["pooled_rank_ic"] if cand["pooled_rank_ic"] is not None else -9,
            cand["pooled_sector_neutral_ic"]
            if cand["pooled_sector_neutral_ic"] is not None else -9,
        )
        if best is None or key > best["_key"]:
            best = {**cand, "_key": key}
    return {k: v for k, v in (best or {}).items() if k != "_key"}


def _leave_one_anchor_out(rows: list[dict], params_grid: list[dict[str, float]]) -> dict:
    anchors = sorted({r["anchor"] for r in rows})
    folds = []
    eval_rows_all = []
    for heldout in anchors:
        train = [dict(r) for r in rows if r["anchor"] != heldout]
        test = [dict(r) for r in rows if r["anchor"] == heldout]
        if not train or not test:
            continue
        selected = _best_params(train, params_grid)
        params = selected["params"]
        for row in test:
            row["analyst_proxy_regime_adj"] = _apply_gate(
                row.get("analyst_proxy"), row.get("sector"),
                float(row.get("regime_gate") or 0.0), params)
        score = sweep._anchor_scores(test, "analyst_proxy_regime_adj")
        per = (score.get("per_anchor") or [{}])[0]
        folds.append({
            "heldout_anchor": heldout,
            "n": len(test),
            "selected_params": params,
            "train_pooled_rank_ic": selected.get("pooled_rank_ic"),
            "train_pooled_sector_neutral_ic":
                selected.get("pooled_sector_neutral_ic"),
            "rank_ic": per.get("rank_ic"),
            "sector_neutral_ic": per.get("sector_neutral_ic"),
        })
        eval_rows_all.extend(test)
    freq: dict[str, dict] = {}
    for fold in folds:
        params = fold["selected_params"]
        key = json.dumps(params, sort_keys=True)
        freq.setdefault(key, {"params": params, "count": 0})["count"] += 1
    return {
        "pooled_rank_ic": _mean([f["rank_ic"] for f in folds]),
        "pooled_sector_neutral_ic": _mean(
            [f["sector_neutral_ic"] for f in folds]),
        "sign_test": _sign_test([f["rank_ic"] for f in folds]),
        "sector_neutral_sign_test": _sign_test(
            [f["sector_neutral_ic"] for f in folds]),
        "folds": folds,
        "selected_param_frequency": sorted(
            freq.values(), key=lambda x: x["count"], reverse=True),
        "regime": sweep._regime_scores(eval_rows_all,
                                       "analyst_proxy_regime_adj"),
    }


def _qspread(rows: list[dict], key: str) -> dict | None:
    xs = [r for r in rows if r.get(key) is not None and r.get("realized") is not None]
    xs.sort(key=lambda r: float(r[key]))
    if len(xs) < 10:
        return None
    n = max(1, len(xs) // 5)
    lo, hi = xs[:n], xs[-n:]
    return {
        "n_each": n,
        "top_mean_realized": _mean([r["realized"] for r in hi]),
        "bottom_mean_realized": _mean([r["realized"] for r in lo]),
        "top_minus_bottom": (_mean([r["realized"] for r in hi]) or 0.0)
        - (_mean([r["realized"] for r in lo]) or 0.0),
    }


def _misses(rows: list[dict], key: str, n: int = 10) -> dict:
    xs = [r for r in rows if r.get(key) is not None and r.get("realized") is not None]
    if not xs:
        return {}
    sigs = sorted(float(r[key]) for r in xs)
    rets = sorted(float(r["realized"]) for r in xs)

    def pct(vals: list[float], v: float) -> float:
        return sum(1 for x in vals if x <= v) / len(vals)

    enriched = []
    for r in xs:
        e = dict(r)
        e["signal_pct"] = pct(sigs, float(r[key]))
        e["realized_pct"] = pct(rets, float(r["realized"]))
        e["miss"] = e["signal_pct"] - e["realized_pct"]
        enriched.append(e)
    fields = ("symbol", "sector", key, "realized", "regime_gate",
              "signal_pct", "realized_pct", "miss")
    return {
        "false_positives": [
            {f: r.get(f) for f in fields}
            for r in sorted(enriched, key=lambda r: r["miss"], reverse=True)[:n]
        ],
        "false_negatives": [
            {f: r.get(f) for f in fields}
            for r in sorted(enriched, key=lambda r: r["miss"])[:n]
        ],
    }


def run(contract_hash: str, *, region: str = DEFAULT_REGION,
        horizons: tuple[int, ...] = DEFAULT_HORIZONS,
        symbols: list[str] | None = None,
        anchors: list[str] | None = None,
        conn=None) -> dict:
    from ..db import get_engine

    own = conn is None
    if own:
        conn = get_engine().connect()
    try:
        rows_by_h = sweep._collect_rows(
            contract_hash, region=region, horizons=horizons, symbols=symbols,
            anchors=anchors, conn=conn)
        params_grid = _param_grid()
        gate_by_anchor = {
            a: _regime_gate(conn, a, region)
            for rows in rows_by_h.values() for a in {r["anchor"] for r in rows}
        }
        by_horizon = {}
        fixed_params = dict(overlay.DEFAULT_REGIME_GATE_PARAMS)
        for h, rows0 in sorted(rows_by_h.items()):
            rows = [dict(r) for r in rows0]
            for row in rows:
                g = gate_by_anchor.get(row["anchor"], {"gate": 0.0})
                row["regime_gate"] = float(g.get("gate") or 0.0)
                row["analyst_proxy_regime_adj_fixed"] = _apply_gate(
                    row.get("analyst_proxy"), row.get("sector"),
                    row["regime_gate"], fixed_params)
            best = _best_params(rows, params_grid)
            best_rows = [dict(r) for r in rows]
            for row in best_rows:
                row["analyst_proxy_regime_adj"] = _apply_gate(
                    row.get("analyst_proxy"), row.get("sector"),
                    row["regime_gate"], best["params"])
            loo = _leave_one_anchor_out(rows, params_grid)
            by_anchor = {}
            for a in sorted({r["anchor"] for r in rows}):
                ar = [r for r in rows if r["anchor"] == a]
                br = [r for r in best_rows if r["anchor"] == a]
                by_anchor[a] = {
                    "n": len(ar),
                    "regime_gate": gate_by_anchor.get(a),
                    "raw_analyst_proxy": sweep._anchor_scores(
                        ar, "analyst_proxy"),
                    "fixed_regime_adj": sweep._anchor_scores(
                        ar, "analyst_proxy_regime_adj_fixed"),
                    "best_regime_adj": sweep._anchor_scores(
                        br, "analyst_proxy_regime_adj"),
                    "raw_qspread": _qspread(ar, "analyst_proxy"),
                    "fixed_qspread": _qspread(
                        ar, "analyst_proxy_regime_adj_fixed"),
                    "best_qspread": _qspread(br, "analyst_proxy_regime_adj"),
                }
                if a == "2022-01-03":
                    by_anchor[a]["raw_misses"] = _misses(ar, "analyst_proxy")
                    by_anchor[a]["best_misses"] = _misses(
                        br, "analyst_proxy_regime_adj")
            by_horizon[str(h)] = {
                "n_cells": len(rows),
                "gate_by_anchor": gate_by_anchor,
                "raw_analyst_proxy": _score_rows(rows, "analyst_proxy"),
                "fixed_regime_adj": {
                    "params": fixed_params,
                    **_score_rows(rows, "analyst_proxy_regime_adj_fixed"),
                },
                "best_in_sample_regime_adj": best,
                "best_in_sample_by_anchor": sweep._anchor_scores(
                    best_rows, "analyst_proxy_regime_adj"),
                "leave_one_anchor_out": loo,
                "notch_p_exceed": _score_rows(
                    rows, "notch_p_exceed") if any(
                        r.get("notch_p_exceed") is not None for r in rows)
                    else None,
                "by_anchor": by_anchor,
            }
        return {
            "ok": True,
            "version": "bridge_regime_gate_sweep:v1",
            "contract_hash": contract_hash,
            "region": region,
            "horizons": [int(h) for h in horizons],
            "n_llm_calls_made": 0,
            "by_horizon": by_horizon,
        }
    finally:
        if own:
            conn.close()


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
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    horizons = tuple(int(x) for x in (_parse_csv(args.horizons) or []))
    res = run(args.contract_hash, region=args.region,
              horizons=horizons or DEFAULT_HORIZONS,
              symbols=_parse_csv(args.symbols), anchors=_parse_csv(args.anchors))
    if args.json:
        print(json.dumps(res, indent=2, default=str))
    else:
        print(json.dumps({
            "ok": res.get("ok"),
            "by_horizon": {
                h: {
                    "raw": v.get("raw_analyst_proxy", {}).get(
                        "pooled_rank_ic"),
                    "fixed": v.get("fixed_regime_adj", {}).get(
                        "pooled_rank_ic"),
                    "best": v.get("best_in_sample_regime_adj", {}).get(
                        "pooled_rank_ic"),
                    "loo": v.get("leave_one_anchor_out", {}).get(
                        "pooled_rank_ic"),
                }
                for h, v in (res.get("by_horizon") or {}).items()
            },
        }, indent=2, default=str))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
