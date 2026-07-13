# app/evals/v4_packet_generator.py
"""Generate and journal first-pass V4 assumption-priced target packets.

This is the first executable bridge from measured V3 rank signal to scoreable V4
price rows. It is intentionally conservative and deterministic:

  Street target spread + cached analyst-pod proxy + PIT shared substrate
      -> typed V4 assumption packet
      -> deterministic scenario-mixture pricing
      -> ship-dark forecast_ledger price_quantiles row

No LLM calls are made here. The output is a baseline for the next SOTA analyst
collector, not the final V4 desk.
"""
from __future__ import annotations

import argparse
import json
import math
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import shared_research_substrate as substrate_lib
from . import model_scorecard as scorecard
from . import rank_ic_iterate as ri
from . import v3_pod_bridge_diagnostic as diag
from . import v4_assumption_valuation as v4


MODEL_VERSION = "assumption_priced_targets_v4_street_pod_heuristic:v1"
RANK_TILT_MODEL_VERSION = "assumption_priced_targets_v4_street_pod_rank_tilt:v1"
BRIDGE_STREET_POD_HEURISTIC = "street_pod_heuristic"
BRIDGE_SECTOR_RANK_TILT = "sector_rank_tilt"
DEFAULT_BRIDGE_MODE = BRIDGE_STREET_POD_HEURISTIC
DEFAULT_REGION = "us"
DEFAULT_SYMBOLS = diag.DEFAULT_SYMBOLS
DEFAULT_ANCHORS = "2022-01-03,2023-01-03,2024-01-02"
DEFAULT_HORIZONS = (180, 365)
DEFAULT_POD_HASH = ri.ANALYST_POD_SUBSTRATE_CONTRACT_HASH
DEFAULT_RANK_GLOBAL_WEIGHT = 0.35
DEFAULT_RANK_SECTOR_WEIGHT = 0.65
DEFAULT_RANK_TILT_180 = 0.08
DEFAULT_RANK_TILT_365 = 0.10
DEFAULT_CENTER_SHIFT_180 = 0.0
DEFAULT_CENTER_SHIFT_365 = 0.0
DEFAULT_WIDTH_MULT_180 = 1.0
DEFAULT_WIDTH_MULT_365 = 1.0


def _csv(value: str | None) -> list[str]:
    return [x.strip().upper() for x in str(value or "").split(",") if x.strip()]


def _csv_dates(value: str | None) -> list[str]:
    return [x.strip() for x in str(value or "").split(",") if x.strip()]


def _csv_ints(value: str | None) -> list[int]:
    return [int(x) for x in _csv_dates(value)]


def _safe_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def default_model_version(bridge_mode: str | None) -> str:
    if bridge_mode == BRIDGE_SECTOR_RANK_TILT:
        return RANK_TILT_MODEL_VERSION
    return MODEL_VERSION


def _centered_ranks(values: list[tuple[str, float | None]]) -> dict[str, float]:
    finite = [
        (key, float(value))
        for key, value in values
        if _safe_float(value) is not None
    ]
    if not finite:
        return {}
    if len(finite) == 1:
        return {finite[0][0]: 0.0}

    ordered = sorted(finite, key=lambda x: x[1])
    out: dict[str, float] = {}
    i = 0
    while i < len(ordered):
        j = i + 1
        while j < len(ordered) and ordered[j][1] == ordered[i][1]:
            j += 1
        avg_rank = (i + j - 1) / 2.0
        pct = avg_rank / float(len(ordered) - 1)
        centered = 2.0 * pct - 1.0
        for k in range(i, j):
            out[ordered[k][0]] = centered
        i = j
    return out


def _scale_target_to_horizon(
    spot: float | None,
    target: float | None,
    horizon: int,
    *,
    target_horizon_days: int = 365,
) -> float | None:
    sp = _safe_float(spot)
    tg = _safe_float(target)
    if sp in (None, 0) or tg is None:
        return None
    ret = (tg / sp - 1.0) * float(horizon) / float(target_horizon_days)
    return sp * (1.0 + ret)


def _sector_from_context(ctx: dict[str, Any]) -> str:
    inv = ri._json_load(ctx.get("inversion_json")) or {}
    prior = ri._json_load(ctx.get("prior_growth_json")) or {}
    return scorecard._find_sector(inv) or scorecard._find_sector(prior) or "UNKNOWN"


def _load_context(conn, *, symbol: str, anchor: str,
                  region: str) -> dict[str, Any] | None:
    row = conn.execute(text("""
        SELECT symbol, region, anchor, spot, inversion_json, prior_growth_json
          FROM xe_iter_context
         WHERE symbol=:symbol AND region=:region AND anchor=:anchor
         LIMIT 1
    """), {
        "symbol": symbol.upper(),
        "region": region,
        "anchor": anchor,
    }).mappings().first()
    return dict(row) if row else None


def _load_latest_sell_side(conn, *, symbol: str, anchor: str,
                           region: str) -> dict[str, Any] | None:
    row = conn.execute(text("""
        SELECT symbol, region, run_ts, target_low, target_mean, target_high,
               source
          FROM sell_side_ratings
         WHERE UPPER(symbol)=UPPER(:symbol)
           AND region=:region
           AND run_ts <= :anchor
           AND target_mean IS NOT NULL
           AND target_mean > 0
         ORDER BY run_ts DESC, id DESC
         LIMIT 1
    """), {
        "symbol": symbol,
        "region": region,
        "anchor": anchor,
    }).mappings().first()
    return dict(row) if row else None


def _load_pod_row(conn, *, symbol: str, anchor: str, region: str,
                  pod_hash: str) -> dict[str, Any] | None:
    full_hash = ri._resolve_hash(conn, pod_hash, region) or pod_hash
    row = conn.execute(text("""
        SELECT symbol, region, anchor, contract_hash, seat_output_json,
               proxy_scalar
          FROM xe_iter_analyst
         WHERE symbol=:symbol
           AND region=:region
           AND anchor=:anchor
           AND contract_hash=:contract_hash
         LIMIT 1
    """), {
        "symbol": symbol.upper(),
        "region": region,
        "anchor": anchor,
        "contract_hash": full_hash,
    }).mappings().first()
    return dict(row) if row else None


def _substrate_vintages(substrate: dict[str, Any] | None) -> dict[str, Any]:
    sub = substrate or {}
    artifacts = sub.get("artifact_inputs") or {}
    macro = artifacts.get("macro") if isinstance(artifacts, dict) else None
    industries = artifacts.get("industries") if isinstance(artifacts, dict) else []
    return {
        "version": sub.get("version"),
        "as_of": sub.get("as_of"),
        "artifact_ids": artifacts.get("artifact_ids") if isinstance(artifacts, dict) else [],
        "macro": {
            "id": macro.get("id"),
            "scope_key": macro.get("scope_key"),
            "vintage_date": macro.get("vintage_date"),
            "content_hash": macro.get("content_hash"),
        } if isinstance(macro, dict) else None,
        "industries": [
            {
                "id": art.get("id"),
                "scope_key": art.get("scope_key"),
                "vintage_date": art.get("vintage_date"),
                "content_hash": art.get("content_hash"),
            }
            for art in (industries or []) if isinstance(art, dict)
        ],
        "segment_period_end": (sub.get("segment_mix") or {}).get("period_end"),
        "combined_gate": sub.get("combined_gate"),
    }


def _evidence_refs(*, sell_side: dict[str, Any], pod: dict[str, Any],
                   substrate: dict[str, Any] | None) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = [{
        "source": "sell_side_ratings",
        "run_ts": str(sell_side.get("run_ts")) if sell_side.get("run_ts") else None,
        "vendor": sell_side.get("source"),
        "fields": ["target_low", "target_mean", "target_high"],
    }, {
        "source": "xe_iter_analyst",
        "contract_hash": pod.get("contract_hash"),
        "fields": ["proxy_scalar", "seat_output_json"],
    }]
    artifact_ids = ((substrate or {}).get("artifact_inputs") or {}).get("artifact_ids") or []
    for artifact_id in artifact_ids:
        refs.append({"source": "research_artifacts", "artifact_id": artifact_id})
    return refs


def build_packet(
    *,
    symbol: str,
    anchor: str,
    horizon: int,
    spot: float,
    sector: str,
    sell_side: dict[str, Any],
    pod: dict[str, Any],
    substrate: dict[str, Any] | None,
    bridge_mode: str = DEFAULT_BRIDGE_MODE,
    global_rank_center: float | None = None,
    sector_rank_center: float | None = None,
    rank_blend: float | None = None,
    rank_tilt_return: float | None = None,
    rank_global_weight: float | None = None,
    rank_sector_weight: float | None = None,
    rank_tilt_scale: float | None = None,
    center_shift_return: float = 0.0,
    width_mult: float = 1.0,
) -> dict[str, Any] | None:
    """Build one typed V4 packet from one overlap cell."""
    q10 = _scale_target_to_horizon(spot, sell_side.get("target_low"), horizon)
    q50 = _scale_target_to_horizon(spot, sell_side.get("target_mean"), horizon)
    q90 = _scale_target_to_horizon(spot, sell_side.get("target_high"), horizon)
    if q50 is None:
        return None
    if q10 is None or q90 is None or q10 >= q90:
        spread = max(0.12 * float(spot), abs(float(q50) - float(spot)) * 0.6)
        q10, q90 = max(0.01 * float(spot), q50 - spread), q50 + spread

    raw_proxy = _safe_float(pod.get("proxy_scalar"))
    adjusted_proxy = substrate_lib.apply_substrate_overlay(
        raw_proxy, substrate or {}) if raw_proxy is not None else None
    signal = _safe_float(adjusted_proxy)
    strength = math.tanh((signal or 0.0) / 4.0)
    # Conservative bridge: a full-strength pod signal moves the Street center by
    # only ~8 percentage points before PIT calibration judges it.
    base_return_delta = 0.08 * strength
    rank_tilt = _safe_float(rank_tilt_return) or 0.0
    if bridge_mode == BRIDGE_SECTOR_RANK_TILT:
        return_delta = _clamp(base_return_delta + rank_tilt, -0.18, 0.18)
    else:
        return_delta = base_return_delta
        rank_tilt = 0.0
    driver_strength = _clamp(strength + rank_tilt / 0.08, -2.0, 2.0)

    bear_prob = _clamp(0.25 - 0.08 * strength, 0.10, 0.45)
    bull_prob = _clamp(0.25 + 0.08 * strength, 0.10, 0.45)
    base_prob = max(0.10, 1.0 - bear_prob - bull_prob)

    bear_price = max(0.01 * float(spot), q10 * (1.0 + 0.35 * return_delta))
    base_price = max(0.01 * float(spot), q50 * (1.0 + 0.75 * return_delta))
    bull_price = max(0.01 * float(spot), q90 * (1.0 + 1.10 * return_delta))
    shift = 1.0 + (_safe_float(center_shift_return) or 0.0)
    width = max(0.05, _safe_float(width_mult) or 1.0)
    bear_price *= shift
    base_price *= shift
    bull_price *= shift
    bear_price = max(0.01 * float(spot), base_price + width * (bear_price - base_price))
    bull_price = max(0.01 * float(spot), base_price + width * (bull_price - base_price))
    prices = sorted([bear_price, base_price, bull_price])
    street_return_12m = float(sell_side["target_mean"]) / float(spot) - 1.0

    return {
        "symbol": symbol.upper(),
        "anchor": str(anchor)[:10],
        "horizon_days": int(horizon),
        "sector": sector,
        "drivers": {
            "revenue_cagr": {
                "street_baseline": street_return_12m,
                "dawo_delta": 0.04 * driver_strength,
                "bear": street_return_12m - 0.04 + 0.02 * driver_strength,
                "base": street_return_12m + 0.04 * driver_strength,
                "bull": street_return_12m + 0.06 + 0.06 * driver_strength,
            },
            "ebit_margin": {
                "street_baseline": 0.0,
                "dawo_delta": 0.015 * driver_strength,
                "bear": -0.015 + 0.005 * driver_strength,
                "base": 0.015 * driver_strength,
                "bull": 0.02 + 0.02 * driver_strength,
            },
            "terminal_multiple": {
                "street_baseline": 1.0,
                "dawo_delta": 0.08 * driver_strength,
                "base": 1.0 + 0.08 * driver_strength,
            },
            "wacc": {
                "street_baseline": 0.10,
                "dawo_delta": -0.006 * driver_strength,
                "base": 0.10 - 0.006 * driver_strength,
            },
        },
        "street_implied": {
            "target_low": sell_side.get("target_low"),
            "target_mean": sell_side.get("target_mean"),
            "target_high": sell_side.get("target_high"),
            "street_return_12m": street_return_12m,
            "horizon_scaled_quantiles": {"p10": q10, "p50": q50, "p90": q90},
        },
        "dawo_delta": {
            "raw_proxy": raw_proxy,
            "substrate_adjusted_proxy": adjusted_proxy,
            "strength": strength,
            "base_return_delta": base_return_delta,
            "return_delta": return_delta,
            "rank_tilt_return": rank_tilt,
            "global_rank_center": global_rank_center,
            "sector_rank_center": sector_rank_center,
            "rank_blend": rank_blend,
            "rank_global_weight": rank_global_weight,
            "rank_sector_weight": rank_sector_weight,
            "rank_tilt_scale": rank_tilt_scale,
            "center_shift_return": _safe_float(center_shift_return) or 0.0,
            "width_mult": width,
            "bridge": bridge_mode,
        },
        "method_weights": {
            "street_implied": 0.45,
            "scenario_mixture": 0.25,
            "dcf": 0.20,
            "comps": 0.10,
        },
        "scenarios": [
            {"name": "bear", "probability": bear_prob, "price": prices[0]},
            {"name": "base", "probability": base_prob, "price": prices[1]},
            {"name": "bull", "probability": bull_prob, "price": prices[2]},
        ],
        "substrate_vintages": _substrate_vintages(substrate),
        "evidence_refs": _evidence_refs(
            sell_side=sell_side, pod=pod, substrate=substrate),
    }


def _cell_packet(conn, *, symbol: str, anchor: str, horizon: int,
                 region: str, pod_hash: str) -> dict[str, Any] | None:
    inputs = _cell_inputs(
        conn, symbol=symbol, anchor=anchor, horizon=horizon, region=region,
        pod_hash=pod_hash)
    if not inputs:
        return None
    return build_packet(**inputs)


def _cell_inputs(conn, *, symbol: str, anchor: str, horizon: int,
                 region: str, pod_hash: str) -> dict[str, Any] | None:
    ctx = _load_context(conn, symbol=symbol, anchor=anchor, region=region)
    sell_side = _load_latest_sell_side(
        conn, symbol=symbol, anchor=anchor, region=region)
    pod = _load_pod_row(
        conn, symbol=symbol, anchor=anchor, region=region, pod_hash=pod_hash)
    if not ctx or not sell_side or not pod:
        return None
    spot = _safe_float(ctx.get("spot"))
    if spot is None or spot <= 0:
        return None
    sector = _sector_from_context(ctx)
    try:
        sub = substrate_lib.substrate_for_symbol(
            conn, symbol, sector=sector, as_of=anchor, region=region)
    except Exception:
        sub = None
    return {
        "symbol": symbol,
        "anchor": anchor,
        "horizon": int(horizon),
        "spot": float(spot),
        "sector": sector,
        "sell_side": sell_side,
        "pod": pod,
        "substrate": sub,
    }


def _rank_specs(
    inputs: list[dict[str, Any]],
    *,
    horizon: int,
    global_weight: float = DEFAULT_RANK_GLOBAL_WEIGHT,
    sector_weight: float = DEFAULT_RANK_SECTOR_WEIGHT,
    tilt_180: float = DEFAULT_RANK_TILT_180,
    tilt_365: float = DEFAULT_RANK_TILT_365,
) -> dict[str, dict[str, float]]:
    raw: list[tuple[str, float | None]] = []
    by_sector: dict[str, list[tuple[str, float | None]]] = {}
    for inp in inputs:
        raw_proxy = _safe_float(inp["pod"].get("proxy_scalar"))
        adjusted = (
            substrate_lib.apply_substrate_overlay(raw_proxy, inp.get("substrate") or {})
            if raw_proxy is not None else None
        )
        sym = str(inp["symbol"]).upper()
        raw.append((sym, adjusted))
        by_sector.setdefault(
            str(inp.get("sector") or "UNKNOWN"), []).append((sym, adjusted))

    global_ranks = _centered_ranks(raw)
    sector_ranks: dict[str, float] = {}
    for sector_values in by_sector.values():
        ranks = _centered_ranks(sector_values)
        if len(ranks) < 2:
            continue
        sector_ranks.update(ranks)

    denom = float(global_weight) + float(sector_weight)
    if denom <= 0:
        global_weight = DEFAULT_RANK_GLOBAL_WEIGHT
        sector_weight = DEFAULT_RANK_SECTOR_WEIGHT
        denom = global_weight + sector_weight
    gw = float(global_weight) / denom
    sw = float(sector_weight) / denom
    tilt_scale = float(tilt_180) if int(horizon) <= 180 else float(tilt_365)
    out: dict[str, dict[str, float]] = {}
    for inp in inputs:
        sym = str(inp["symbol"]).upper()
        global_center = global_ranks.get(sym, 0.0)
        sector_center = sector_ranks.get(sym, global_center)
        blend = gw * global_center + sw * sector_center
        out[sym] = {
            "global_rank_center": global_center,
            "sector_rank_center": sector_center,
            "rank_blend": blend,
            "rank_tilt_return": tilt_scale * blend,
            "rank_global_weight": gw,
            "rank_sector_weight": sw,
            "rank_tilt_scale": tilt_scale,
        }
    return out


def run(
    *,
    symbols: list[str],
    anchors: list[str],
    horizons: list[int] | None = None,
    region: str = DEFAULT_REGION,
    pod_hash: str = DEFAULT_POD_HASH,
    model_version: str | None = None,
    bridge_mode: str = DEFAULT_BRIDGE_MODE,
    rank_global_weight: float = DEFAULT_RANK_GLOBAL_WEIGHT,
    rank_sector_weight: float = DEFAULT_RANK_SECTOR_WEIGHT,
    rank_tilt_180: float = DEFAULT_RANK_TILT_180,
    rank_tilt_365: float = DEFAULT_RANK_TILT_365,
    center_shift_180: float = DEFAULT_CENTER_SHIFT_180,
    center_shift_365: float = DEFAULT_CENTER_SHIFT_365,
    width_mult_180: float = DEFAULT_WIDTH_MULT_180,
    width_mult_365: float = DEFAULT_WIDTH_MULT_365,
    dry_run: bool = True,
) -> dict[str, Any]:
    horizons = horizons or list(DEFAULT_HORIZONS)
    model_version = model_version or default_model_version(bridge_mode)
    out: dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "model_version": model_version,
        "bridge_mode": bridge_mode,
        "rank_tilt_params": {
            "global_weight": rank_global_weight,
            "sector_weight": rank_sector_weight,
            "tilt_180": rank_tilt_180,
            "tilt_365": rank_tilt_365,
            "center_shift_180": center_shift_180,
            "center_shift_365": center_shift_365,
            "width_mult_180": width_mult_180,
            "width_mult_365": width_mult_365,
        },
        "source_pod_hash": pod_hash,
        "region": region,
        "symbols": symbols,
        "anchors": anchors,
        "horizons": horizons,
        "totals": {"cells": 0, "packets": 0, "written": 0, "skipped": 0, "errors": 0},
        "per_anchor": {},
    }
    with get_engine().connect() as conn:
        ri.ensure_cache_tables(conn)
        full_hash = ri._resolve_hash(conn, pod_hash, region) or pod_hash
        out["source_pod_hash"] = full_hash
        for anchor in anchors:
            anchor_out = {"cells": 0, "packets": 0, "written": 0, "skipped": 0,
                          "errors": 0, "samples": []}
            for horizon in horizons:
                loaded_inputs: list[dict[str, Any]] = []
                for symbol in symbols:
                    out["totals"]["cells"] += 1
                    anchor_out["cells"] += 1
                    inputs = _cell_inputs(
                        conn,
                        symbol=symbol.upper(),
                        anchor=anchor,
                        horizon=int(horizon),
                        region=region,
                        pod_hash=full_hash,
                    )
                    if not inputs:
                        out["totals"]["skipped"] += 1
                        anchor_out["skipped"] += 1
                        continue
                    loaded_inputs.append(inputs)

                specs = (
                    _rank_specs(
                        loaded_inputs,
                        horizon=int(horizon),
                        global_weight=rank_global_weight,
                        sector_weight=rank_sector_weight,
                        tilt_180=rank_tilt_180,
                        tilt_365=rank_tilt_365,
                    )
                    if bridge_mode == BRIDGE_SECTOR_RANK_TILT else {}
                )
                for inputs in loaded_inputs:
                    try:
                        spec = specs.get(str(inputs["symbol"]).upper(), {})
                        packet = build_packet(
                            **inputs,
                            bridge_mode=bridge_mode,
                            center_shift_return=(
                                center_shift_180 if int(horizon) <= 180
                                else center_shift_365
                            ),
                            width_mult=(
                                width_mult_180 if int(horizon) <= 180
                                else width_mult_365
                            ),
                            **spec,
                        )
                        if not packet:
                            out["totals"]["skipped"] += 1
                            anchor_out["skipped"] += 1
                            continue
                        res = v4.journal_assumption_priced_target(
                            conn,
                            packet,
                            spot=float(inputs["spot"]),
                            region=region,
                            street_target=inputs["sell_side"].get("target_mean"),
                            model_version=model_version,
                            source_model_version=f"v4_packet_generator:{bridge_mode}:v1",
                            dry_run=dry_run,
                        )
                        anchor_out["packets"] += 1
                        out["totals"]["packets"] += 1
                        if res.get("ledger_written"):
                            anchor_out["written"] += 1
                            out["totals"]["written"] += 1
                        else:
                            anchor_out["skipped"] += 1
                            out["totals"]["skipped"] += 1
                        if len(anchor_out["samples"]) < 3:
                            anchor_out["samples"].append({
                                "symbol": str(inputs["symbol"]).upper(),
                                "horizon": int(horizon),
                                "packet_hash": res.get("packet_hash"),
                                "implied_return": (res.get("priced") or {}).get("implied_return"),
                                "rank_blend": packet.get("dawo_delta", {}).get("rank_blend"),
                            })
                    except Exception as exc:  # noqa: BLE001
                        out["totals"]["errors"] += 1
                        anchor_out["errors"] += 1
                        if len(anchor_out["samples"]) < 3:
                            anchor_out["samples"].append({
                                "symbol": str(inputs.get("symbol") or "").upper(),
                                "horizon": int(horizon),
                                "error": str(exc),
                            })
            out["per_anchor"][anchor] = anchor_out
        if not dry_run:
            conn.commit()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=DEFAULT_SYMBOLS)
    ap.add_argument("--anchors", default=DEFAULT_ANCHORS)
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--pod-hash", default=DEFAULT_POD_HASH)
    ap.add_argument("--bridge-mode", default=DEFAULT_BRIDGE_MODE,
                    choices=[BRIDGE_STREET_POD_HEURISTIC, BRIDGE_SECTOR_RANK_TILT])
    ap.add_argument("--model-version", default=None)
    ap.add_argument("--rank-global-weight", type=float, default=DEFAULT_RANK_GLOBAL_WEIGHT)
    ap.add_argument("--rank-sector-weight", type=float, default=DEFAULT_RANK_SECTOR_WEIGHT)
    ap.add_argument("--rank-tilt-180", type=float, default=DEFAULT_RANK_TILT_180)
    ap.add_argument("--rank-tilt-365", type=float, default=DEFAULT_RANK_TILT_365)
    ap.add_argument("--center-shift-180", type=float, default=DEFAULT_CENTER_SHIFT_180)
    ap.add_argument("--center-shift-365", type=float, default=DEFAULT_CENTER_SHIFT_365)
    ap.add_argument("--width-mult-180", type=float, default=DEFAULT_WIDTH_MULT_180)
    ap.add_argument("--width-mult-365", type=float, default=DEFAULT_WIDTH_MULT_365)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true",
                    help="Write rows. Without this, the command dry-runs.")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = run(
        symbols=_csv(args.symbols),
        anchors=_csv_dates(args.anchors),
        horizons=_csv_ints(args.horizons),
        region=args.region,
        pod_hash=args.pod_hash,
        model_version=args.model_version,
        bridge_mode=args.bridge_mode,
        rank_global_weight=args.rank_global_weight,
        rank_sector_weight=args.rank_sector_weight,
        rank_tilt_180=args.rank_tilt_180,
        rank_tilt_365=args.rank_tilt_365,
        center_shift_180=args.center_shift_180,
        center_shift_365=args.center_shift_365,
        width_mult_180=args.width_mult_180,
        width_mult_365=args.width_mult_365,
        dry_run=args.dry_run or not args.yes,
    )
    print(json.dumps(res, indent=2, sort_keys=True, default=str)
          if args.json else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
