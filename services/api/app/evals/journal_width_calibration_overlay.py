# app/evals/journal_width_calibration_overlay.py
"""Journal ship-dark width-calibrated price quantiles.

Zero LLM calls. This journals the current best price-bridge diagnostic:

    width_only_mult_0.75

The source distribution is the cached production notch-layer replay. The overlay
keeps p50 fixed and scales p10/p90 width around p50. Rows are written as
scoreable ``price_quantiles`` under a separate ship-dark model version, so the
resolver can score CRPS without affecting live prices.
"""
from __future__ import annotations

import argparse
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import common
from . import kernel_confirm as kc
from . import rank_ic_iterate as ri
from . import v3_pod_bridge_diagnostic as diag


MODEL_VERSION = "price_width_calibration_notch_width075:v1"
OBJECT_TYPE = "price_quantiles"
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
DEFAULT_WIDTH_MULT = 0.75


def _csv(value: str | None, default: tuple[str, ...]) -> list[str]:
    if not value:
        return list(default)
    return [x.strip() for x in value.split(",") if x.strip()]


def _default_symbols_arg() -> str:
    if isinstance(DEFAULT_SYMBOLS, str):
        return DEFAULT_SYMBOLS
    return ",".join(DEFAULT_SYMBOLS)


def _horizons(value: str | None) -> list[int]:
    return [int(x) for x in _csv(value, tuple(str(x) for x in DEFAULT_HORIZONS))]


def _quantiles_from_result(res: dict | None) -> dict | None:
    if not isinstance(res, dict):
        return None
    q = res.get("fair_value") or {}
    if not (q.get("p10") and q.get("p50") and q.get("p90")):
        return None
    return {"p10": q["p10"], "p50": q["p50"], "p90": q["p90"]}


def _payload(*, source_q: dict, calibrated_q: dict, horizon: int,
             width_mult: float, source_contract_hash: str,
             source_model_version: str) -> dict[str, Any]:
    return {
        "quantiles": calibrated_q,
        "basis": "ship_dark_width_calibration",
        "calibration": {
            "kind": "width_only",
            "width_mult": float(width_mult),
            "center_source": "notch_p50",
            "source_distribution": "notch_layer_cached_kernel_replay",
        },
        "source_quantiles": source_q,
        "source_contract_hash": source_contract_hash,
        "source_model_version": source_model_version,
        "horizon_days": int(horizon),
        "ship_dark": True,
        "does_not_affect_price": True,
    }


def _journal_row(conn, *, symbol: str, region: str, run_ts: Any,
                 horizon: int, spot: float | None, payload: dict,
                 model_version: str, dry_run: bool) -> bool:
    run_dt = common._to_dt(run_ts)
    if run_dt is None:
        return False
    if dry_run:
        return True
    resolve_at = run_dt + timedelta(days=int(horizon))
    with conn.begin_nested():
        if common.ledger_row_exists(
            conn,
            symbol=symbol,
            region=region,
            model_version=model_version,
            object_type=OBJECT_TYPE,
            horizon_days=int(horizon),
            since=common._day_start(run_dt),
        ):
            return False
        snap = common.consensus_snapshot(conn, symbol, region, run_dt)
        return common.insert_ledger_row(
            conn,
            symbol=symbol,
            region=region,
            run_ts=run_dt,
            model_version=model_version,
            object_type=OBJECT_TYPE,
            payload=payload,
            horizon_days=int(horizon),
            resolve_at=resolve_at,
            consensus_snapshot_json=snap or None,
            spot_at_publish=spot,
        )


def _notch_result(conn, *, sym: str, anchor: str, region: str, horizon: int):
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
        horizon_days_override=int(horizon))


def run(*, symbols: list[str], anchors: list[str],
        region: str = DEFAULT_REGION,
        horizons: list[int] | None = None,
        width_mult: float = DEFAULT_WIDTH_MULT,
        model_version: str = MODEL_VERSION,
        dry_run: bool = True,
        progress_path: str | None = None) -> dict[str, Any]:
    horizons = horizons or list(DEFAULT_HORIZONS)
    out: dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "model_version": model_version,
        "object_type": OBJECT_TYPE,
        "region": region,
        "symbols": symbols,
        "anchors": anchors,
        "horizons": horizons,
        "width_mult": float(width_mult),
        "totals": {"cells": 0, "written": 0, "skipped": 0, "errors": 0},
        "per_anchor": {},
    }
    with get_engine().connect() as conn:
        ri.ensure_cache_tables(conn)
        anchors_done = 0
        for anchor in anchors:
            anchor_out = {"cells": 0, "written": 0, "skipped": 0,
                          "errors": 0, "samples": []}
            for sym in symbols:
                anchor_out["cells"] += 1
                out["totals"]["cells"] += 1
                for horizon in horizons:
                    try:
                        notch_res = _notch_result(
                            conn, sym=sym, anchor=anchor, region=region,
                            horizon=int(horizon))
                    except Exception:
                        notch_res = None
                        anchor_out["errors"] += 1
                        out["totals"]["errors"] += 1
                    source_q = _quantiles_from_result(notch_res)
                    if not source_q:
                        anchor_out["skipped"] += 1
                        out["totals"]["skipped"] += 1
                        continue
                    calibrated_q = common.scale_quantile_width(
                        source_q, width_mult, spot=notch_res.get("spot_at_anchor"))
                    if not _quantiles_from_result({"fair_value": calibrated_q}):
                        anchor_out["skipped"] += 1
                        out["totals"]["skipped"] += 1
                        continue
                    payload = _payload(
                        source_q=source_q,
                        calibrated_q=calibrated_q,
                        horizon=int(horizon),
                        width_mult=float(width_mult),
                        source_contract_hash=ri.NOTCH_LAYER_CONTRACT_HASH,
                        source_model_version="kernel_confirm:notch_layer",
                    )
                    try:
                        ok = _journal_row(
                            conn,
                            symbol=sym,
                            region=region,
                            run_ts=anchor,
                            horizon=int(horizon),
                            spot=notch_res.get("spot_at_anchor"),
                            payload=payload,
                            model_version=model_version,
                            dry_run=dry_run,
                        )
                    except Exception:
                        ok = False
                        anchor_out["errors"] += 1
                        out["totals"]["errors"] += 1
                    if ok:
                        anchor_out["written"] += 1
                        out["totals"]["written"] += 1
                        if len(anchor_out["samples"]) < 3:
                            anchor_out["samples"].append({
                                "symbol": sym,
                                "horizon": int(horizon),
                                "payload": payload,
                            })
                    else:
                        anchor_out["skipped"] += 1
                        out["totals"]["skipped"] += 1
            out["per_anchor"][anchor] = anchor_out
            anchors_done += 1
            if progress_path:
                try:
                    Path(progress_path).write_text(json.dumps({
                        "ok": True,
                        "version": "journal_width_calibration_overlay:progress:v1",
                        "model_version": model_version,
                        "current_anchor": anchor,
                        "anchors_done": anchors_done,
                        "anchors_total": len(anchors),
                        "totals": out["totals"],
                    }, indent=2, sort_keys=True))
                except Exception:
                    pass
        if not dry_run:
            conn.commit()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=_default_symbols_arg())
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--width-mult", type=float, default=DEFAULT_WIDTH_MULT)
    ap.add_argument("--model-version", default=MODEL_VERSION)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--progress-path")
    ap.add_argument("--yes", action="store_true",
                    help="Write rows. Without this, the command dry-runs.")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = run(
        symbols=[s.upper() for s in _csv(args.symbols, ())],
        anchors=_csv(args.anchors, DEFAULT_ANCHORS),
        region=args.region,
        horizons=_horizons(args.horizons),
        width_mult=args.width_mult,
        model_version=args.model_version,
        dry_run=args.dry_run or not args.yes,
        progress_path=args.progress_path,
    )
    print(json.dumps(res, indent=2, sort_keys=True, default=str)
          if args.json else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
