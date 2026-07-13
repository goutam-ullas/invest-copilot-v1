# app/evals/rank_center_bridge_sweep.py
"""Cached rank-signal center bridge sweep.

Keeps the cached notch-layer distribution width, but moves p50 by a small
amount according to same-anchor z-scored rank signals such as analyst_proxy.
This tests whether the LLM's cross-sectional signal can repair price rank IC
without letting its raw fair values price the full distribution.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

from . import bridge_composite_sweep as bridge
from . import kernel_confirm as kc
from . import price_bridge_calibration as pbc
from . import rank_ic_iterate as ri
from . import v3_pod_bridge_diagnostic as diag


DEFAULT_REGION = "us"
DEFAULT_SYMBOLS = diag.DEFAULT_SYMBOLS
DEFAULT_ANCHORS = (
    "2019-01-02", "2020-01-02", "2021-01-04",
    "2022-01-03", "2023-01-03", "2024-01-02",
)
DEFAULT_HORIZONS = (180, 365)
DEFAULT_SIGNALS = (
    "analyst_proxy",
    "analyst_p_exceed",
    "analyst_delta_final",
    "notch_proxy",
    "notch_p_exceed",
)
DEFAULT_LAMBDAS = (0.05, 0.10, 0.15, 0.20, 0.30)


def _csv(value: str | None, default: tuple[str, ...] = ()) -> list[str]:
    if not value:
        return list(default)
    return [x.strip() for x in value.split(",") if x.strip()]


def _float_csv(value: str | None, default: tuple[float, ...]) -> tuple[float, ...]:
    return tuple(float(x) for x in _csv(value)) if value else tuple(default)


def _int_csv(value: str | None, default: tuple[int, ...]) -> tuple[int, ...]:
    return tuple(int(x) for x in _csv(value)) if value else tuple(default)


def _default_symbols_arg() -> str:
    return DEFAULT_SYMBOLS if isinstance(DEFAULT_SYMBOLS, str) else ",".join(DEFAULT_SYMBOLS)


def _mean(vals: list[Any]) -> float | None:
    xs = [float(v) for v in vals if isinstance(v, (int, float)) and math.isfinite(float(v))]
    return sum(xs) / len(xs) if xs else None


def _std(vals: list[float]) -> float | None:
    if len(vals) < 2:
        return None
    m = sum(vals) / len(vals)
    v = sum((x - m) ** 2 for x in vals) / len(vals)
    return math.sqrt(v) if v > 0 else None


def _attach_anchor_zscores(rows: list[dict], signals: tuple[str, ...]) -> None:
    by_anchor: dict[str, list[dict]] = {}
    for row in rows:
        by_anchor.setdefault(row["anchor"], []).append(row)
    for anchor_rows in by_anchor.values():
        for sig in signals:
            vals = [float(r[sig]) for r in anchor_rows if r.get(sig) is not None]
            mu = _mean(vals)
            sd = _std(vals)
            for row in anchor_rows:
                if row.get(sig) is None or mu is None or not sd:
                    row[f"{sig}_z"] = None
                else:
                    row[f"{sig}_z"] = (float(row[sig]) - mu) / sd


def _p50_return_scale(rows: list[dict]) -> float:
    vals = []
    for row in rows:
        res = row.get("notch") or {}
        q = res.get("fair_value") or {}
        spot = res.get("spot_at_anchor")
        try:
            vals.append(float(q["p50"]) / float(spot) - 1.0)
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
    sd = _std(vals)
    return sd if sd and sd > 1e-6 else 0.25


def _center_bridge(res: dict, signal_z: float | None, lam: float,
                   ret_scale: float) -> dict:
    q = res.get("fair_value") or {}
    spot = res.get("spot_at_anchor")
    if signal_z is None or not spot:
        return res
    try:
        p50 = float(q["p50"])
        down = p50 - float(q["p10"])
        up = float(q["p90"]) - p50
        new_p50 = max(0.01, p50 + float(spot) * float(lam) * float(ret_scale) * float(signal_z))
    except (KeyError, TypeError, ValueError):
        return res
    return pbc._with_quantiles(res, {
        "p10": max(0.01, new_p50 - down),
        "p50": new_p50,
        "p90": new_p50 + up,
    })


def _notch_result(conn, sym: str, anchor: str, region: str, horizon: int) -> dict | None:
    from .pit_backtest import run_engine_pit

    cell = kc._confirm_cell(
        conn, sym, anchor, region, ri.NOTCH_LAYER_CONTRACT_HASH,
        run_engine_pit, horizons=(int(horizon),), include_notch=True)
    if cell.get("status") != "confirmed":
        return None
    hres = ((cell.get("by_horizon") or {}).get(int(horizon)) or {})
    # Direct notch-layer confirms surface the priced cached notch arm under
    # "analyst"; a separate "notch" arm is only populated when confirming an
    # analyst contract with include_notch=True.
    return hres.get("notch") or hres.get("analyst")


def _collect_rows(contract_hash: str, *, symbols: list[str] | None,
                  anchors: list[str] | None, horizons: tuple[int, ...],
                  region: str, progress_path: str | None) -> dict[int, list[dict]]:
    from ..db import get_engine

    with get_engine().connect() as conn:
        rows_by_h = bridge._collect_rows(
            contract_hash, region=region, horizons=horizons, symbols=symbols,
            anchors=anchors, conn=conn)
        total = sum(len(v) for v in rows_by_h.values())
        done = 0
        for h, rows in rows_by_h.items():
            for row in rows:
                row["notch"] = _notch_result(
                    conn, row["symbol"], row["anchor"], region, int(h))
                done += 1
                if progress_path:
                    try:
                        Path(progress_path).write_text(json.dumps({
                            "ok": True,
                            "version": "rank_center_bridge_sweep:collect_progress:v1",
                            "rows_done": done,
                            "rows_total": total,
                            "current_symbol": row["symbol"],
                            "current_anchor": row["anchor"],
                            "current_horizon": int(h),
                        }, indent=2, sort_keys=True))
                    except Exception:
                        pass
        return rows_by_h


def _score_variants(rows: list[dict], signals: tuple[str, ...],
                    lambdas: tuple[float, ...], horizon: int) -> dict:
    rows = [r for r in rows if r.get("notch") is not None]
    _attach_anchor_zscores(rows, signals)
    by_anchor: dict[str, list[dict]] = {}
    for row in rows:
        by_anchor.setdefault(row["anchor"], []).append(row)

    per_anchor = []
    for anchor, anchor_rows in sorted(by_anchor.items()):
        ret_scale = _p50_return_scale(anchor_rows)
        rows_by_variant = {
            "notch": {r["symbol"]: r["notch"] for r in anchor_rows}
        }
        for sig in signals:
            if not any(r.get(f"{sig}_z") is not None for r in anchor_rows):
                continue
            for lam in lambdas:
                rows_by_variant[f"{sig}_lam_{lam:.2f}"] = {
                    r["symbol"]: _center_bridge(
                        r["notch"], r.get(f"{sig}_z"), float(lam), ret_scale)
                    for r in anchor_rows
                }
        per_anchor.append(pbc._aggregate_anchor(anchor, rows_by_variant, horizon))
    variants = sorted({
        v for a in per_anchor for v in (a.get("rank", {}).get("ic", {}) or {})
    })
    summary = pbc._summarize(per_anchor, variants)
    ranked_rank = sorted(
        variants,
        key=lambda v: (
            ((summary.get("variants") or {}).get(v) or {}).get("pooled_rank_ic")
            is None,
            -(((summary.get("variants") or {}).get(v) or {}).get("pooled_rank_ic") or -9),
        ),
    )
    return {
        "n_cells": len(rows),
        "per_anchor": per_anchor,
        "summary": summary,
        "ranked_by_rank_ic": ranked_rank,
    }


def run(contract_hash: str, *, symbols: list[str] | None = None,
        anchors: list[str] | None = None,
        region: str = DEFAULT_REGION,
        horizons: tuple[int, ...] = DEFAULT_HORIZONS,
        signals: tuple[str, ...] = DEFAULT_SIGNALS,
        lambdas: tuple[float, ...] = DEFAULT_LAMBDAS,
        progress_path: str | None = None) -> dict[str, Any]:
    rows_by_h = _collect_rows(
        contract_hash, symbols=symbols, anchors=anchors, horizons=horizons,
        region=region, progress_path=progress_path)
    return {
        "ok": True,
        "version": "rank_center_bridge_sweep:v1",
        "contract_hash": contract_hash,
        "region": region,
        "horizons": [int(h) for h in horizons],
        "signals": list(signals),
        "lambdas": [float(x) for x in lambdas],
        "n_llm_calls_made": 0,
        "by_horizon": {
            str(h): _score_variants(rows, signals, lambdas, int(h))
            for h, rows in sorted(rows_by_h.items())
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--contract-hash", required=True)
    ap.add_argument("--symbols", default=None)
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--horizons", default=",".join(str(h) for h in DEFAULT_HORIZONS))
    ap.add_argument("--signals", default=",".join(DEFAULT_SIGNALS))
    ap.add_argument("--lambdas", default=",".join(str(x) for x in DEFAULT_LAMBDAS))
    ap.add_argument("--progress-path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = run(
        args.contract_hash,
        symbols=[s.upper() for s in _csv(args.symbols)] if args.symbols else None,
        anchors=_csv(args.anchors, DEFAULT_ANCHORS),
        region=args.region,
        horizons=_int_csv(args.horizons, DEFAULT_HORIZONS),
        signals=tuple(_csv(args.signals, DEFAULT_SIGNALS)),
        lambdas=_float_csv(args.lambdas, DEFAULT_LAMBDAS),
        progress_path=args.progress_path,
    )
    print(json.dumps(res, indent=2, sort_keys=True, default=str)
          if args.json else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
