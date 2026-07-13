# app/evals/journal_rank_width_overlay.py
"""Journal validated rank-center + width bridge as ship-dark price quantiles.

Zero LLM calls. This writes the fixed E1.1 validation winner:

  180d: notch_p_exceed_lam_0.20_width_0.75
  365d: notch_proxy_lam_0.20_width_0.75

Rows are scoreable ``price_quantiles`` under a separate ship-dark model version
and do not affect live prices.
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
from . import bridge_ablation_confirm as ba
from . import kernel_confirm as kc
from . import rank_ic_iterate as ri
from . import rank_width_validation_sweep as rwv
from . import v3_pod_bridge_diagnostic as diag


MODEL_VERSION = "price_rank_width_notch_bridge_v2"
OBJECT_TYPE = "price_quantiles"
DEFAULT_REGION = "us"
DEFAULT_SYMBOLS = diag.DEFAULT_SYMBOLS
DEFAULT_ANCHORS = (
    "2019-01-02", "2020-01-02", "2021-01-04",
    "2022-01-03", "2023-01-03", "2024-01-02",
)
DEFAULT_HORIZONS = (180, 365)
DEFAULT_CONTRACT_HASH = ri.ANALYST_POD_SUBSTRATE_CONTRACT_HASH
DEFAULT_WIDTH_MULT = 0.75
DEFAULT_HORIZON_BRIDGE = {
    180: ("notch_p_exceed", 0.20),
    365: ("notch_p_exceed", 0.20),
}


def _csv(value: str | None, default: tuple[str, ...]) -> list[str]:
    if not value:
        return list(default)
    return [x.strip() for x in value.split(",") if x.strip()]


def _horizons(value: str | None) -> list[int]:
    return [int(x) for x in _csv(value, tuple(str(x) for x in DEFAULT_HORIZONS))]


def _default_symbols_arg() -> str:
    return DEFAULT_SYMBOLS if isinstance(DEFAULT_SYMBOLS, str) else ",".join(DEFAULT_SYMBOLS)


def _parse_bridge_map(value: str | None) -> dict[int, tuple[str, float]]:
    if not value:
        return dict(DEFAULT_HORIZON_BRIDGE)
    out: dict[int, tuple[str, float]] = {}
    for chunk in _csv(value, ()):
        horizon_raw, signal, lam_raw = chunk.split(":", 2)
        out[int(horizon_raw)] = (signal, float(lam_raw))
    return out


def _quantiles(res: dict | None) -> dict | None:
    q = (res or {}).get("fair_value") or {}
    if not (q.get("p10") and q.get("p50") and q.get("p90")):
        return None
    return {"p10": q["p10"], "p50": q["p50"], "p90": q["p90"]}


def _payload(*, source_q: dict, bridged_q: dict, horizon: int,
             source_contract_hash: str, signal: str, lam: float,
             width_mult: float) -> dict[str, Any]:
    return {
        "quantiles": bridged_q,
        "basis": "ship_dark_rank_width_bridge",
        "bridge": {
            "kind": "rank_center_plus_width",
            "center_signal": signal,
            "center_lambda": float(lam),
            "center_normalization": "same_anchor_zscore",
            "center_scale": "same_anchor_notch_p50_return_sd",
            "width_mult": float(width_mult),
            "source_distribution": "notch_layer_cached_kernel_replay",
        },
        "source_quantiles": source_q,
        "source_contract_hash": source_contract_hash,
        "source_notch_contract_hash": ri.NOTCH_LAYER_CONTRACT_HASH,
        "source_model_version": "rank_width_validation_sweep:v1",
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


def _bridged_by_symbol(rows: list[dict], *, signal: str, lam: float,
                       width_mult: float) -> dict[str, dict]:
    variants = rwv._variant_rows(
        rows, rank_specs=((signal, float(lam)),), width_mult=float(width_mult))
    key = f"{signal}_lam_{lam:.2f}_width_{width_mult:.2f}"
    return variants.get(key) or {}


def _notch_bridge_result(conn, *, sym: str, anchor: str,
                         region: str, horizon: int) -> dict | None:
    from ..engines.expectations import forecast_aggregator, forecast_seats
    from ..engines.expectations import prior_assembler

    cached = kc._cached_seat_output(
        conn, sym, region, anchor, ri.NOTCH_LAYER_CONTRACT_HASH)
    if cached is None:
        return None
    pd = prior_assembler.build_distribution(
        sym, region, conn=conn, seed=12345, anchor_date=anchor,
        anchor_pit=True) or {}
    prior = pd.get("prior") or {}
    if not pd.get("invertible") or not prior.get("invertible"):
        return None
    det_res = forecast_seats.run_seats_for_symbol(
        sym, region, conn=conn, as_of=anchor, run_llm=False)
    if not det_res.get("ok"):
        return None
    notch_llm = [
        s for s in (cached.get("seats") or [])
        if isinstance(s, dict) and s.get("seat_kind") == "llm"
    ]
    seats = list(det_res.get("seats") or []) + notch_llm
    sector = pd.get("sector") or prior.get("sector")
    spot = pd.get("spot") or prior.get("spot")
    agg = forecast_aggregator.aggregate(
        sym, region, prior, seats, conn=conn, horizon_days=int(horizon),
        n=None, seed=12345)
    if not agg.get("ok") or not agg.get("invertible"):
        return None
    raw_q = (agg.get("fair_value") or {}).get("quantiles") or {}
    final_q = ba._finalize_quantiles(
        conn, sector, int(horizon), anchor, region, raw_q, spot)
    try:
        upside = float(final_q["p50"]) / float(spot) - 1.0
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        upside = None
    realized = _realized_return(conn, sym=sym, anchor=anchor, region=region,
                                horizon=int(horizon))
    realized_key = kc._REALIZED_KEY_BY_HORIZON.get(int(horizon), kc.REALIZED_KEY)
    return {
        "symbol": sym,
        "anchor": anchor,
        "horizon": int(horizon),
        "sector": sector,
        "notch": {
            "symbol": sym,
            "anchor_date": anchor,
            "region": region,
            "spot_at_anchor": spot,
            "fair_value": final_q,
            "upside_pct": upside,
            "horizon_days": int(horizon),
            realized_key: realized,
        },
        "notch_proxy": ba._seat_proxy(seats, llm_only=True),
        "notch_p_exceed": ba._p_exceed_score(agg.get("p_exceed")),
    }


def _realized_return(conn, *, sym: str, anchor: str,
                     region: str, horizon: int) -> float | None:
    col = "realized_365d" if int(horizon) == 365 else f"realized_{int(horizon)}d"
    try:
        row = conn.execute(text(f"""
            SELECT {col}
              FROM xe_iter_context
             WHERE symbol=:s AND region=:r AND anchor=:a
             LIMIT 1
        """), {"s": sym, "r": region, "a": anchor}).first()
        if row and row[0] is not None:
            return float(row[0])
    except Exception:
        pass
    try:
        val = ri._cached_realized_from_features(
            conn, sym, region, anchor, horizon=int(horizon))
        return None if val is None else float(val)
    except Exception:
        return None


def _collect_notch_bridge_rows(conn, *, symbols: list[str], anchors: list[str],
                               horizons: list[int], region: str,
                               progress_path: str | None) -> dict[int, list[dict]]:
    rows_by_h: dict[int, list[dict]] = {int(h): [] for h in horizons}
    total = len(symbols) * len(anchors) * len(horizons)
    done = 0
    for anchor in anchors:
        for sym in symbols:
            for horizon in horizons:
                row = _notch_bridge_result(
                    conn, sym=sym, anchor=anchor, region=region,
                    horizon=int(horizon))
                done += 1
                if row is not None:
                    rows_by_h[int(horizon)].append(row)
                if progress_path:
                    try:
                        Path(progress_path).write_text(json.dumps({
                            "ok": True,
                            "version": "journal_rank_width_overlay:collect_progress:v1",
                            "rows_done": done,
                            "rows_total": total,
                            "current_symbol": sym,
                            "current_anchor": anchor,
                            "current_horizon": int(horizon),
                        }, indent=2, sort_keys=True))
                    except Exception:
                        pass
    return rows_by_h


def run(*, symbols: list[str], anchors: list[str],
        region: str = DEFAULT_REGION,
        contract_hash: str = DEFAULT_CONTRACT_HASH,
        horizons: list[int] | None = None,
        horizon_bridge: dict[int, tuple[str, float]] | None = None,
        width_mult: float = DEFAULT_WIDTH_MULT,
        model_version: str = MODEL_VERSION,
        dry_run: bool = True,
        progress_path: str | None = None) -> dict[str, Any]:
    horizons = horizons or list(DEFAULT_HORIZONS)
    horizon_bridge = horizon_bridge or dict(DEFAULT_HORIZON_BRIDGE)
    out: dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "model_version": model_version,
        "object_type": OBJECT_TYPE,
        "region": region,
        "contract_hash_input": contract_hash,
        "contract_hash": None,
        "symbols": symbols,
        "anchors": anchors,
        "horizons": horizons,
        "horizon_bridge": {
            str(h): {"signal": s, "lambda": l}
            for h, (s, l) in horizon_bridge.items()
        },
        "width_mult": float(width_mult),
        "totals": {"rows": 0, "written": 0, "skipped": 0, "errors": 0},
        "per_anchor": {},
    }
    with get_engine().connect() as conn:
        ri.ensure_cache_tables(conn)
        full_hash = ri._resolve_hash(conn, contract_hash, region)
        if full_hash is None:
            return {**out, "ok": False,
                    "reason": f"no_or_ambiguous_hash:{contract_hash}"}
        out["contract_hash"] = full_hash
        rows_by_h = _collect_notch_bridge_rows(
            conn, symbols=symbols, anchors=anchors, horizons=horizons,
            region=region, progress_path=progress_path)
        for anchor in anchors:
            anchor_out = {"rows": 0, "written": 0, "skipped": 0,
                          "errors": 0, "samples": []}
            for horizon in horizons:
                signal, lam = horizon_bridge[int(horizon)]
                anchor_rows = [
                    r for r in rows_by_h.get(int(horizon), [])
                    if r.get("anchor") == anchor and r.get("notch") is not None
                ]
                bridged = _bridged_by_symbol(
                    anchor_rows, signal=signal, lam=float(lam),
                    width_mult=float(width_mult))
                for row in anchor_rows:
                    anchor_out["rows"] += 1
                    out["totals"]["rows"] += 1
                    sym = row["symbol"]
                    source_q = _quantiles(row.get("notch"))
                    bridged_q = _quantiles(bridged.get(sym))
                    if not source_q or not bridged_q:
                        anchor_out["skipped"] += 1
                        out["totals"]["skipped"] += 1
                        continue
                    payload = _payload(
                        source_q=source_q,
                        bridged_q=bridged_q,
                        horizon=int(horizon),
                        source_contract_hash=full_hash,
                        signal=signal,
                        lam=float(lam),
                        width_mult=float(width_mult),
                    )
                    try:
                        ok = _journal_row(
                            conn,
                            symbol=sym,
                            region=region,
                            run_ts=anchor,
                            horizon=int(horizon),
                            spot=(row.get("notch") or {}).get("spot_at_anchor"),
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
            if progress_path:
                try:
                    Path(progress_path).write_text(json.dumps({
                        "ok": True,
                        "version": "journal_rank_width_overlay:progress:v1",
                        "model_version": model_version,
                        "current_anchor": anchor,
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
    ap.add_argument("--contract-hash", default=DEFAULT_CONTRACT_HASH)
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--horizon-bridge",
                    default="180:notch_p_exceed:0.20,365:notch_p_exceed:0.20")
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
        contract_hash=args.contract_hash,
        horizons=_horizons(args.horizons),
        horizon_bridge=_parse_bridge_map(args.horizon_bridge),
        width_mult=float(args.width_mult),
        model_version=args.model_version,
        dry_run=args.dry_run or not args.yes,
        progress_path=args.progress_path,
    )
    print(json.dumps(res, indent=2, sort_keys=True, default=str)
          if args.json else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
