# app/evals/conditional_width_sweep.py
"""Cached conditional width sweep for notch-layer price distributions.

Tests whether a simple rule map can beat the global width_only_0.75 diagnostic.
No LLM calls: cached notch-layer seats are replayed through the deterministic
kernel, then p10/p90 are rescaled around the existing p50.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ..engines.expectations import common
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
DEFAULT_WIDTH_MULTS = (0.50, 0.65, 0.75, 0.85, 1.00, 1.15)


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


def _regime_bucket(anchor: str) -> str:
    if anchor in {"2019-01-02", "2020-01-02"}:
        return "covid"
    if anchor == "2021-01-04":
        return "reopen_liquidity"
    if anchor == "2022-01-03":
        return "rate_shock"
    return "ai_post_2022"


def _gap_bucket(res: dict) -> str:
    try:
        u = abs(float(res.get("upside_pct")))
    except (TypeError, ValueError):
        return "gap_unknown"
    if u < 0.15:
        return "gap_near"
    if u < 0.50:
        return "gap_mid"
    return "gap_far"


def _width_bucket(res: dict) -> str:
    q = (res.get("fair_value") or {})
    spot = res.get("spot_at_anchor")
    try:
        w = (float(q["p90"]) - float(q["p10"])) / float(spot)
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return "width_unknown"
    if w < 0.50:
        return "width_narrow"
    if w < 1.00:
        return "width_mid"
    return "width_wide"


def _with_width(res: dict, mult: float) -> dict:
    q = common.scale_quantile_width(
        res.get("fair_value") or {}, float(mult), spot=res.get("spot_at_anchor"))
    return pbc._with_quantiles(res, q)


def _bucket_value(row: dict, bucket: str) -> str:
    if bucket == "global":
        return "all"
    if bucket == "regime":
        return row["regime"]
    if bucket == "sector":
        return str(row.get("sector") or "UNKNOWN")
    if bucket == "gap":
        return row["gap_bucket"]
    if bucket == "width":
        return row["width_bucket"]
    if bucket == "regime_gap":
        return f"{row['regime']}|{row['gap_bucket']}"
    if bucket == "regime_width":
        return f"{row['regime']}|{row['width_bucket']}"
    return "all"


def _variant_name(bucket: str, mult_by_bucket: dict[str, float]) -> str:
    parts = [f"{k}:{v:.2f}" for k, v in sorted(mult_by_bucket.items())]
    return f"conditional_{bucket}__" + "__".join(parts)


def _best_bucket_rule(rows: list[dict], bucket: str,
                      width_mults: tuple[float, ...], horizon: int) -> dict:
    by_bucket: dict[str, list[dict]] = {}
    for row in rows:
        by_bucket.setdefault(_bucket_value(row, bucket), []).append(row)
    mult_by_bucket = {}
    bucket_scores = {}
    for b, br in sorted(by_bucket.items()):
        best = None
        for mult in width_mults:
            rows_by_variant = {
                f"m_{mult:.2f}": {
                    r["symbol"]: _with_width(r["notch"], mult)
                    for r in br
                }
            }
            score = pbc._aggregate_anchor(
                br[0]["anchor"], rows_by_variant, horizon
            )["score"]["metrics"][f"m_{mult:.2f}"]
            cand = {"mult": float(mult), **score}
            key = cand.get("crps_mean")
            if best is None or (key is not None and key < best["crps_mean"]):
                best = cand
        if best:
            mult_by_bucket[b] = best["mult"]
            bucket_scores[b] = best
    return {
        "bucket": bucket,
        "mult_by_bucket": mult_by_bucket,
        "bucket_scores": bucket_scores,
    }


def _score_rule(rows_by_anchor: dict[str, list[dict]], rule: dict,
                horizon: int) -> dict:
    bucket = rule["bucket"]
    mult_by_bucket = rule["mult_by_bucket"]
    variant = _variant_name(bucket, mult_by_bucket)
    per_anchor = []
    for anchor, rows in sorted(rows_by_anchor.items()):
        rows_by_variant = {
            variant: {
                r["symbol"]: _with_width(
                    r["notch"],
                    mult_by_bucket.get(_bucket_value(r, bucket), 1.0),
                )
                for r in rows
            }
        }
        per_anchor.append(pbc._aggregate_anchor(anchor, rows_by_variant, horizon))
    variants = sorted({
        v for a in per_anchor for v in (a.get("rank", {}).get("ic", {}) or {})
    })
    summary = pbc._summarize(per_anchor, variants)
    return {"variant": variant, "rule": rule, "summary": summary}


def _collect_notch_rows(*, symbols: list[str], anchors: list[str],
                        horizons: tuple[int, ...], region: str,
                        progress_path: str | None) -> dict[int, dict[str, list[dict]]]:
    from ..db import get_engine
    from .pit_backtest import run_engine_pit

    out: dict[int, dict[str, list[dict]]] = {int(h): {} for h in horizons}
    with get_engine().connect() as conn:
        ri.ensure_cache_tables(conn)
        total = len(symbols) * len(anchors)
        done = 0
        for anchor in anchors:
            for sym in symbols:
                cell = kc._confirm_cell(
                    conn, sym, anchor, region, ri.NOTCH_LAYER_CONTRACT_HASH,
                    run_engine_pit, horizons=horizons, include_notch=True)
                done += 1
                if cell.get("status") != "confirmed":
                    continue
                for h in horizons:
                    hres = ((cell.get("by_horizon") or {}).get(int(h)) or {})
                    # When confirming the notch-layer hash directly,
                    # kernel_confirm returns that priced arm as "analyst"
                    # and intentionally leaves the separate "notch" arm empty.
                    notch = hres.get("notch") or hres.get("analyst")
                    if not notch or not kc._extract_score_row(notch, horizon=int(h)):
                        continue
                    out[int(h)].setdefault(anchor, []).append({
                        "symbol": sym,
                        "anchor": anchor,
                        "horizon": int(h),
                        "sector": notch.get("sector"),
                        "regime": _regime_bucket(anchor),
                        "gap_bucket": _gap_bucket(notch),
                        "width_bucket": _width_bucket(notch),
                        "notch": notch,
                    })
                if progress_path:
                    try:
                        Path(progress_path).write_text(json.dumps({
                            "ok": True,
                            "version": "conditional_width_sweep:collect_progress:v1",
                            "cells_done": done,
                            "cells_total": total,
                            "current_symbol": sym,
                            "current_anchor": anchor,
                        }, indent=2, sort_keys=True))
                    except Exception:
                        pass
    return out


def run(*, symbols: list[str], anchors: list[str],
        region: str = DEFAULT_REGION,
        horizons: tuple[int, ...] = DEFAULT_HORIZONS,
        width_mults: tuple[float, ...] = DEFAULT_WIDTH_MULTS,
        bucket_kinds: tuple[str, ...] = ("global", "regime", "gap", "width", "regime_gap"),
        progress_path: str | None = None) -> dict[str, Any]:
    rows_by_h = _collect_notch_rows(
        symbols=symbols, anchors=anchors, horizons=horizons, region=region,
        progress_path=progress_path)
    by_horizon = {}
    for h, rows_by_anchor in sorted(rows_by_h.items()):
        all_rows = [r for rows in rows_by_anchor.values() for r in rows]
        per_anchor = []
        for anchor, rows in sorted(rows_by_anchor.items()):
            rows_by_variant = {
                "notch": {r["symbol"]: r["notch"] for r in rows},
                **{
                    f"width_only_{m:.2f}": {
                        r["symbol"]: _with_width(r["notch"], m) for r in rows
                    }
                    for m in width_mults
                },
            }
            per_anchor.append(pbc._aggregate_anchor(anchor, rows_by_variant, h))
        variants = sorted({
            v for a in per_anchor for v in (a.get("rank", {}).get("ic", {}) or {})
        })
        unconditional = pbc._summarize(per_anchor, variants)
        rules = [
            _score_rule(rows_by_anchor, _best_bucket_rule(
                all_rows, bucket, width_mults, h), h)
            for bucket in bucket_kinds
        ]
        rules.sort(key=lambda r: (
            ((r["summary"].get("variants") or {}).get(r["variant"]) or {}).get("crps_mean")
            is None,
            ((r["summary"].get("variants") or {}).get(r["variant"]) or {}).get("crps_mean")
            or 1e18,
        ))
        by_horizon[str(h)] = {
            "n_cells": len(all_rows),
            "unconditional": unconditional,
            "conditional_rules": rules,
        }
    return {
        "ok": True,
        "version": "conditional_width_sweep:v1",
        "region": region,
        "horizons": [int(h) for h in horizons],
        "width_mults": [float(m) for m in width_mults],
        "n_llm_calls_made": 0,
        "by_horizon": by_horizon,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=_default_symbols_arg())
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--horizons", default=",".join(str(h) for h in DEFAULT_HORIZONS))
    ap.add_argument("--width-mults", default=",".join(str(x) for x in DEFAULT_WIDTH_MULTS))
    ap.add_argument("--bucket-kinds", default="global,regime,gap,width,regime_gap")
    ap.add_argument("--progress-path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = run(
        symbols=[s.upper() for s in _csv(args.symbols)],
        anchors=_csv(args.anchors, DEFAULT_ANCHORS),
        region=args.region,
        horizons=_int_csv(args.horizons, DEFAULT_HORIZONS),
        width_mults=_float_csv(args.width_mults, DEFAULT_WIDTH_MULTS),
        bucket_kinds=tuple(_csv(args.bucket_kinds)),
        progress_path=args.progress_path,
    )
    print(json.dumps(res, indent=2, sort_keys=True, default=str)
          if args.json else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
