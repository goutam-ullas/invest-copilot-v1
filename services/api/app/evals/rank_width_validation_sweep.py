# app/evals/rank_width_validation_sweep.py
"""Leave-one-anchor-out validation for price bridge candidates.

This combines the two promising bridge families:

  1. width-only calibration of cached notch-layer distributions
  2. rank-center p50 shifts using cached rank signals

Everything is cached-only and makes zero LLM calls. The LOO conditional-width
selector is anchor-aware: it fits rules on all-but-one anchors and evaluates the
held-out anchor, avoiding the in-sample/flexible-rule optimism in the first
conditional_width_sweep.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

from . import conditional_width_sweep as cws
from . import price_bridge_calibration as pbc
from . import rank_center_bridge_sweep as rcb
from . import v3_pod_bridge_diagnostic as diag


DEFAULT_REGION = "us"
DEFAULT_CONTRACT_HASH = "analyst_pod_substrate_v3_49c89d153f18ea244946bb1e195f6720"
DEFAULT_ANCHORS = cws.DEFAULT_ANCHORS
DEFAULT_SYMBOLS = diag.DEFAULT_SYMBOLS
DEFAULT_HORIZONS = (180, 365)
DEFAULT_WIDTH_MULTS = (0.50, 0.65, 0.75, 0.85, 1.00, 1.15)
DEFAULT_BUCKET_KINDS = ("global", "regime", "gap", "width", "regime_gap")
DEFAULT_RANK_SPECS = (
    "notch_p_exceed:0.20",
    "notch_p_exceed:0.30",
    "notch_proxy:0.20",
    "notch_proxy:0.30",
    "analyst_p_exceed:0.15",
    "analyst_p_exceed:0.20",
)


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


def _parse_rank_specs(value: str | None) -> tuple[tuple[str, float], ...]:
    specs = _csv(value, DEFAULT_RANK_SPECS)
    out = []
    for spec in specs:
        signal, lam = spec.split(":", 1)
        out.append((signal, float(lam)))
    return tuple(out)


def _variant_rows(anchor_rows: list[dict], *, rank_specs: tuple[tuple[str, float], ...],
                  width_mult: float | None = None) -> dict[str, dict[str, dict]]:
    signals = tuple(sorted({s for s, _ in rank_specs}))
    rows = [dict(r) for r in anchor_rows]
    rcb._attach_anchor_zscores(rows, signals)
    ret_scale = rcb._p50_return_scale(rows)

    out: dict[str, dict[str, dict]] = {
        "notch": {r["symbol"]: r["notch"] for r in rows},
    }
    if width_mult is not None:
        out[f"width_only_{width_mult:.2f}"] = {
            r["symbol"]: cws._with_width(r["notch"], width_mult) for r in rows
        }
    for signal, lam in rank_specs:
        key = f"{signal}_lam_{lam:.2f}"
        out[key] = {
            r["symbol"]: rcb._center_bridge(
                r["notch"], r.get(f"{signal}_z"), lam, ret_scale)
            for r in rows
        }
        if width_mult is not None:
            out[f"{key}_width_{width_mult:.2f}"] = {
                r["symbol"]: cws._with_width(out[key][r["symbol"]], width_mult)
                for r in rows
            }
    return out


def _score_candidate_rows(rows_by_anchor: dict[str, list[dict]],
                          candidate_by_anchor: dict[str, dict[str, dict]],
                          horizon: int) -> dict:
    per_anchor = []
    for anchor, variants in sorted(candidate_by_anchor.items()):
        per_anchor.append(pbc._aggregate_anchor(anchor, variants, horizon))
    variants = sorted({
        v for a in per_anchor for v in (a.get("rank", {}).get("ic", {}) or {})
    })
    return {
        "per_anchor": per_anchor,
        "summary": pbc._summarize(per_anchor, variants),
    }


def _score_width_bucket_mult(train_rows_by_anchor: dict[str, list[dict]],
                             bucket: str, bucket_value: str, mult: float,
                             horizon: int) -> float | None:
    candidate = {}
    for anchor, rows in train_rows_by_anchor.items():
        selected = [r for r in rows if cws._bucket_value(r, bucket) == bucket_value]
        if not selected:
            continue
        candidate[anchor] = {
            f"m_{mult:.2f}": {
                r["symbol"]: cws._with_width(r["notch"], mult)
                for r in selected
            }
        }
    if not candidate:
        return None
    score = _score_candidate_rows(train_rows_by_anchor, candidate, horizon)
    vals = [
        a.get("score", {}).get("metrics", {}).get(f"m_{mult:.2f}", {}).get("crps_mean")
        for a in score["per_anchor"]
    ]
    xs = [float(v) for v in vals if isinstance(v, (int, float)) and math.isfinite(float(v))]
    return sum(xs) / len(xs) if xs else None


def _fit_width_rule_loo(train_rows_by_anchor: dict[str, list[dict]],
                        bucket: str, width_mults: tuple[float, ...],
                        horizon: int) -> dict:
    values = sorted({
        cws._bucket_value(r, bucket)
        for rows in train_rows_by_anchor.values() for r in rows
    })
    mult_by_bucket = {}
    for value in values:
        best = None
        for mult in width_mults:
            crps = _score_width_bucket_mult(
                train_rows_by_anchor, bucket, value, mult, horizon)
            if crps is None:
                continue
            cand = {"mult": float(mult), "crps_mean": crps}
            if best is None or cand["crps_mean"] < best["crps_mean"]:
                best = cand
        if best:
            mult_by_bucket[value] = best["mult"]
    return {"bucket": bucket, "mult_by_bucket": mult_by_bucket}


def _score_loo_width(rows_by_anchor: dict[str, list[dict]],
                     bucket_kinds: tuple[str, ...],
                     width_mults: tuple[float, ...],
                     horizon: int) -> dict:
    anchors = sorted(rows_by_anchor)
    per_anchor_by_bucket = {b: [] for b in bucket_kinds}
    folds_by_bucket = {b: [] for b in bucket_kinds}
    for heldout in anchors:
        train = {a: rows for a, rows in rows_by_anchor.items() if a != heldout}
        test_rows = rows_by_anchor[heldout]
        for bucket in bucket_kinds:
            rule = _fit_width_rule_loo(train, bucket, width_mults, horizon)
            variant = cws._variant_name(bucket, rule["mult_by_bucket"])
            variants = {
                variant: {
                    r["symbol"]: cws._with_width(
                        r["notch"],
                        rule["mult_by_bucket"].get(cws._bucket_value(r, bucket), 1.0),
                    )
                    for r in test_rows
                }
            }
            per_anchor_by_bucket[bucket].append(
                pbc._aggregate_anchor(heldout, variants, horizon))
            folds_by_bucket[bucket].append({
                "heldout_anchor": heldout,
                "variant": variant,
                "rule": rule,
                "n": len(test_rows),
            })
    out = {}
    for bucket, per_anchor in per_anchor_by_bucket.items():
        variants = sorted({
            v for a in per_anchor for v in (a.get("rank", {}).get("ic", {}) or {})
        })
        out[bucket] = {
            "folds": folds_by_bucket[bucket],
            "summary": pbc._summarize(per_anchor, variants),
        }
    return out


def _best_metric(summary: dict, *, prefer: str = "crps") -> tuple[str | None, dict]:
    variants = summary.get("variants") or {}
    if not variants:
        return None, {}
    if prefer == "rank":
        ranked = sorted(
            variants.items(),
            key=lambda kv: (
                kv[1].get("pooled_rank_ic") is None,
                -(kv[1].get("pooled_rank_ic") or -9),
            ),
        )
    else:
        ranked = sorted(
            variants.items(),
            key=lambda kv: (
                kv[1].get("crps_mean") is None,
                kv[1].get("crps_mean") or 1e18,
            ),
        )
    return ranked[0] if ranked else (None, {})


def run(*, contract_hash: str = DEFAULT_CONTRACT_HASH,
        symbols: list[str] | None = None,
        anchors: list[str] | None = None,
        region: str = DEFAULT_REGION,
        horizons: tuple[int, ...] = DEFAULT_HORIZONS,
        width_mults: tuple[float, ...] = DEFAULT_WIDTH_MULTS,
        bucket_kinds: tuple[str, ...] = DEFAULT_BUCKET_KINDS,
        rank_specs: tuple[tuple[str, float], ...] = tuple(
            (s.split(":")[0], float(s.split(":")[1])) for s in DEFAULT_RANK_SPECS),
        progress_path: str | None = None) -> dict[str, Any]:
    anchors = anchors or list(DEFAULT_ANCHORS)
    rows_by_h = rcb._collect_rows(
        contract_hash,
        symbols=symbols,
        anchors=anchors,
        horizons=horizons,
        region=region,
        progress_path=progress_path,
    )

    by_horizon = {}
    for h, rows in sorted(rows_by_h.items()):
        for row in rows:
            row["regime"] = cws._regime_bucket(row["anchor"])
            row["gap_bucket"] = cws._gap_bucket(row["notch"])
            row["width_bucket"] = cws._width_bucket(row["notch"])
        rows_by_anchor: dict[str, list[dict]] = {}
        for row in rows:
            if row.get("notch") is not None:
                rows_by_anchor.setdefault(row["anchor"], []).append(row)

        fixed_candidates = {
            anchor: _variant_rows(
                anchor_rows, rank_specs=rank_specs, width_mult=0.75)
            for anchor, anchor_rows in rows_by_anchor.items()
        }
        fixed_score = _score_candidate_rows(rows_by_anchor, fixed_candidates, int(h))
        loo_width = _score_loo_width(
            rows_by_anchor, bucket_kinds, width_mults, int(h))

        by_horizon[str(h)] = {
            "n_cells": len(rows),
            "fixed_candidates": fixed_score,
            "loo_width_rules": loo_width,
            "best_fixed_by_crps": _best_metric(fixed_score["summary"], prefer="crps"),
            "best_fixed_by_rank": _best_metric(fixed_score["summary"], prefer="rank"),
            "best_loo_width_by_crps": {
                bucket: _best_metric(score["summary"], prefer="crps")
                for bucket, score in loo_width.items()
            },
        }
    return {
        "ok": True,
        "version": "rank_width_validation_sweep:v1",
        "contract_hash": contract_hash,
        "region": region,
        "horizons": [int(h) for h in horizons],
        "rank_specs": [{"signal": s, "lambda": l} for s, l in rank_specs],
        "width_mults": [float(m) for m in width_mults],
        "bucket_kinds": list(bucket_kinds),
        "n_llm_calls_made": 0,
        "by_horizon": by_horizon,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--contract-hash", default=DEFAULT_CONTRACT_HASH)
    ap.add_argument("--symbols", default=None)
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--horizons", default=",".join(str(h) for h in DEFAULT_HORIZONS))
    ap.add_argument("--width-mults", default=",".join(str(x) for x in DEFAULT_WIDTH_MULTS))
    ap.add_argument("--bucket-kinds", default=",".join(DEFAULT_BUCKET_KINDS))
    ap.add_argument("--rank-specs", default=",".join(DEFAULT_RANK_SPECS))
    ap.add_argument("--progress-path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = run(
        contract_hash=args.contract_hash,
        symbols=[s.upper() for s in _csv(args.symbols)] if args.symbols else None,
        anchors=_csv(args.anchors, DEFAULT_ANCHORS),
        region=args.region,
        horizons=_int_csv(args.horizons, DEFAULT_HORIZONS),
        width_mults=_float_csv(args.width_mults, DEFAULT_WIDTH_MULTS),
        bucket_kinds=tuple(_csv(args.bucket_kinds, DEFAULT_BUCKET_KINDS)),
        rank_specs=_parse_rank_specs(args.rank_specs),
        progress_path=args.progress_path,
    )
    print(json.dumps(res, indent=2, sort_keys=True, default=str)
          if args.json else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
