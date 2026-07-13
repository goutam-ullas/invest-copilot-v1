# app/evals/premc_width_calibration_sweep.py
"""Zero-LLM pre-MC input-band calibration sweep.

This is the structural counterpart to price_bridge_calibration.width_only:
instead of squeezing p10/p90 after the Monte Carlo has already produced a price
distribution, it narrows or widens the uncertainty inputs that feed the real
aggregator + MC kernel:

  - driver_sigma_mult: prior driver standard deviations before aggregation
  - terminal_exit_multiple_sd_mult: terminal exit multiple dispersion
  - seat_delta_mult: authored seat notch magnitudes before aggregation

All variants replay cached notch-layer seats. No LLM calls are made here.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from . import kernel_confirm as kc
from . import price_bridge_calibration as pbc
from . import rank_ic_iterate as ri
from . import v3_pod_bridge_diagnostic as diag


DEFAULT_REGION = "us"
DEFAULT_SYMBOLS = diag.DEFAULT_SYMBOLS
DEFAULT_ANCHORS = (
    "2019-01-02",
    "2020-01-02",
    "2021-01-04",
    "2022-01-03",
    "2023-01-03",
    "2024-01-02",
)
DEFAULT_HORIZONS = (180, 365)
DEFAULT_DRIVER_MULTS = (0.65, 0.75, 0.85, 1.0)
DEFAULT_SEAT_MULTS = (0.50, 0.75, 1.0)
DEFAULT_COMBO_MULTS = (0.65, 0.75, 0.85)


def _csv(value: str | None, default: tuple[str, ...] = ()) -> list[str]:
    if not value:
        return list(default)
    return [x.strip() for x in value.split(",") if x.strip()]


def _float_csv(value: str | None, default: tuple[float, ...]) -> tuple[float, ...]:
    if not value:
        return tuple(default)
    return tuple(float(x) for x in _csv(value))


def _int_csv(value: str | None, default: tuple[int, ...]) -> tuple[int, ...]:
    if not value:
        return tuple(default)
    return tuple(int(x) for x in _csv(value))


def _default_symbols_arg() -> str:
    if isinstance(DEFAULT_SYMBOLS, str):
        return DEFAULT_SYMBOLS
    return ",".join(DEFAULT_SYMBOLS)


def _variant_specs(*, driver_mults: tuple[float, ...] = DEFAULT_DRIVER_MULTS,
                   seat_mults: tuple[float, ...] = DEFAULT_SEAT_MULTS,
                   combo_mults: tuple[float, ...] = DEFAULT_COMBO_MULTS,
                   include_exit_mult: bool = True) -> dict[str, dict | None]:
    out: dict[str, dict | None] = {"notch": None}
    for m in driver_mults:
        spec: dict[str, Any] = {"driver_sigma_mult": float(m)}
        if include_exit_mult:
            spec["terminal_exit_multiple_sd_mult"] = float(m)
        out[f"premc_driver_{m:.2f}"] = spec
    for m in seat_mults:
        out[f"premc_seat_{m:.2f}"] = {"seat_delta_mult": float(m)}
    for m in combo_mults:
        spec = {"driver_sigma_mult": float(m), "seat_delta_mult": float(m)}
        if include_exit_mult:
            spec["terminal_exit_multiple_sd_mult"] = float(m)
        out[f"premc_driver_seat_{m:.2f}"] = spec
    return out


def _notch_result(conn, *, sym: str, anchor: str, region: str, horizon: int,
                  overrides: dict | None):
    from ..engines.expectations import forecast_seats
    from .pit_backtest import run_engine_pit

    cached = kc._cached_seat_output(
        conn, sym, region, anchor, ri.NOTCH_LAYER_CONTRACT_HASH)
    if cached is None:
        return None
    det_res = forecast_seats.run_seats_for_symbol(
        sym, region, conn=conn, as_of=anchor, run_llm=False)
    if not det_res.get("ok"):
        return None
    override = kc._compose_seats_override_notch_layer(det_res, cached)
    return run_engine_pit(
        sym, anchor, region, conn=conn, run_llm=True,
        seat_impl="notch", seats_override=override, persist=False,
        horizon_days_override=int(horizon),
        premc_width_overrides=overrides)


def _score_rows(rows_by_horizon: dict[int, dict[str, dict[str, dict]]],
                anchor: str) -> dict[int, dict]:
    out = {}
    for h, rows_by_variant in rows_by_horizon.items():
        if rows_by_variant:
            out[int(h)] = pbc._aggregate_anchor(anchor, rows_by_variant, int(h))
    return out


def run(*, symbols: list[str], anchors: list[str],
        region: str = DEFAULT_REGION,
        horizons: tuple[int, ...] = DEFAULT_HORIZONS,
        driver_mults: tuple[float, ...] = DEFAULT_DRIVER_MULTS,
        seat_mults: tuple[float, ...] = DEFAULT_SEAT_MULTS,
        combo_mults: tuple[float, ...] = DEFAULT_COMBO_MULTS,
        include_exit_mult: bool = True,
        progress_path: str | None = None) -> dict[str, Any]:
    from ..db import get_engine

    specs = _variant_specs(
        driver_mults=driver_mults,
        seat_mults=seat_mults,
        combo_mults=combo_mults,
        include_exit_mult=include_exit_mult,
    )
    per_anchor_by_h: dict[int, list[dict]] = {int(h): [] for h in horizons}
    totals = {"cells": 0, "kernel_runs": 0, "skips": 0, "errors": 0}

    with get_engine().connect() as conn:
        ri.ensure_cache_tables(conn)
        anchors_done = 0
        for anchor in anchors:
            rows_by_h: dict[int, dict[str, dict[str, dict]]] = {
                int(h): {name: {} for name in specs} for h in horizons}
            for sym in symbols:
                totals["cells"] += 1
                for h in horizons:
                    for name, overrides in specs.items():
                        try:
                            res = _notch_result(
                                conn, sym=sym, anchor=anchor, region=region,
                                horizon=int(h), overrides=overrides)
                            totals["kernel_runs"] += 1
                        except Exception:
                            totals["errors"] += 1
                            continue
                        row = kc._extract_score_row(res, horizon=int(h))
                        rank_row = kc._extract_row(res, horizon=int(h))
                        if not row or not rank_row:
                            totals["skips"] += 1
                            continue
                        rows_by_h[int(h)][name][sym] = res
            scored = _score_rows(rows_by_h, anchor)
            for h, anchor_score in scored.items():
                per_anchor_by_h[int(h)].append(anchor_score)
            anchors_done += 1
            if progress_path:
                try:
                    Path(progress_path).write_text(json.dumps({
                        "ok": True,
                        "version": "premc_width_calibration_sweep:progress:v1",
                        "current_anchor": anchor,
                        "anchors_done": anchors_done,
                        "anchors_total": len(anchors),
                        "totals": totals,
                    }, indent=2, sort_keys=True))
                except Exception:
                    pass

    by_horizon = {}
    for h, per_anchor in per_anchor_by_h.items():
        variants = sorted({
            v for a in per_anchor
            for v in (a.get("rank", {}).get("ic", {}) or {}).keys()
        })
        summary = pbc._summarize(per_anchor, variants)
        by_horizon[str(h)] = {"per_anchor": per_anchor, "summary": summary}
    return {
        "ok": True,
        "version": "premc_width_calibration_sweep:v1",
        "region": region,
        "symbols": symbols,
        "anchors": anchors,
        "horizons": [int(h) for h in horizons],
        "variant_specs": specs,
        "n_llm_calls_made": 0,
        "totals": totals,
        "by_horizon": by_horizon,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=_default_symbols_arg())
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--driver-mults", default=",".join(str(x) for x in DEFAULT_DRIVER_MULTS))
    ap.add_argument("--seat-mults", default=",".join(str(x) for x in DEFAULT_SEAT_MULTS))
    ap.add_argument("--combo-mults", default=",".join(str(x) for x in DEFAULT_COMBO_MULTS))
    ap.add_argument("--no-exit-mult", action="store_true")
    ap.add_argument("--progress-path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = run(
        symbols=[s.upper() for s in _csv(args.symbols)],
        anchors=_csv(args.anchors, DEFAULT_ANCHORS),
        region=args.region,
        horizons=_int_csv(args.horizons, DEFAULT_HORIZONS),
        driver_mults=_float_csv(args.driver_mults, DEFAULT_DRIVER_MULTS),
        seat_mults=_float_csv(args.seat_mults, DEFAULT_SEAT_MULTS),
        combo_mults=_float_csv(args.combo_mults, DEFAULT_COMBO_MULTS),
        include_exit_mult=not args.no_exit_mult,
        progress_path=args.progress_path,
    )
    print(json.dumps(res, indent=2, sort_keys=True, default=str)
          if args.json else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
