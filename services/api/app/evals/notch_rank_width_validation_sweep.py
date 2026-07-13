# app/evals/notch_rank_width_validation_sweep.py
"""Broad cached validation for notch-only rank-width bridges.

The fixed winner from rank_width_validation_sweep uses only notch-layer signals
(`notch_p_exceed`, `notch_proxy`), so it does not need the smaller analyst-pod
cache. This harness validates the same bridge on every cached notch-layer cell
available for the requested anchors.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from . import conditional_width_sweep as cws
from . import journal_rank_width_overlay as jrw
from . import price_bridge_calibration as pbc
from . import rank_ic_iterate as ri
from . import rank_width_validation_sweep as rwv


DEFAULT_REGION = "us"
DEFAULT_ANCHORS = cws.DEFAULT_ANCHORS
DEFAULT_HORIZONS = (180, 365)
DEFAULT_WIDTH_MULTS = (0.50, 0.65, 0.75, 0.85, 1.00, 1.15)
DEFAULT_BUCKET_KINDS = ("global", "regime", "gap", "width", "regime_gap")
DEFAULT_RANK_SPECS = (
    ("notch_p_exceed", 0.20),
    ("notch_p_exceed", 0.30),
    ("notch_proxy", 0.20),
    ("notch_proxy", 0.30),
)


def _csv(value: str | None, default: tuple[str, ...] = ()) -> list[str]:
    if not value:
        return list(default)
    return [x.strip() for x in value.split(",") if x.strip()]


def _float_csv(value: str | None, default: tuple[float, ...]) -> tuple[float, ...]:
    return tuple(float(x) for x in _csv(value)) if value else tuple(default)


def _int_csv(value: str | None, default: tuple[int, ...]) -> tuple[int, ...]:
    return tuple(int(x) for x in _csv(value)) if value else tuple(default)


def _parse_rank_specs(value: str | None) -> tuple[tuple[str, float], ...]:
    if not value:
        return tuple(DEFAULT_RANK_SPECS)
    out = []
    for chunk in _csv(value):
        signal, lam = chunk.split(":", 1)
        out.append((signal, float(lam)))
    return tuple(out)


def _cached_symbols(conn, *, anchors: list[str], region: str) -> list[str]:
    rows = conn.execute(text("""
        SELECT DISTINCT symbol
          FROM xe_iter_analyst
         WHERE region=:region
           AND contract_hash=:hash
           AND anchor = ANY(:anchors)
         ORDER BY symbol
    """), {
        "region": region,
        "hash": ri.NOTCH_LAYER_CONTRACT_HASH,
        "anchors": anchors,
    }).fetchall()
    return [str(r[0]).upper() for r in rows]


def _score_all(rows_by_anchor: dict[str, list[dict]], *,
               rank_specs: tuple[tuple[str, float], ...],
               width_mult: float,
               horizon: int) -> dict:
    candidates = {
        anchor: rwv._variant_rows(
            rows, rank_specs=rank_specs, width_mult=width_mult)
        for anchor, rows in rows_by_anchor.items()
    }
    return rwv._score_candidate_rows(rows_by_anchor, candidates, horizon)


def run(*, symbols: list[str] | None = None,
        anchors: list[str] | None = None,
        region: str = DEFAULT_REGION,
        horizons: tuple[int, ...] = DEFAULT_HORIZONS,
        width_mults: tuple[float, ...] = DEFAULT_WIDTH_MULTS,
        bucket_kinds: tuple[str, ...] = DEFAULT_BUCKET_KINDS,
        rank_specs: tuple[tuple[str, float], ...] = DEFAULT_RANK_SPECS,
        progress_path: str | None = None) -> dict[str, Any]:
    anchors = anchors or list(DEFAULT_ANCHORS)
    with get_engine().connect() as conn:
        ri.ensure_cache_tables(conn)
        syms = symbols or _cached_symbols(conn, anchors=anchors, region=region)
        rows_by_h = jrw._collect_notch_bridge_rows(
            conn, symbols=syms, anchors=anchors, horizons=list(horizons),
            region=region, progress_path=progress_path)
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
        fixed = _score_all(
            rows_by_anchor, rank_specs=rank_specs, width_mult=0.75,
            horizon=int(h))
        loo_width = rwv._score_loo_width(
            rows_by_anchor, bucket_kinds, width_mults, int(h))
        by_horizon[str(h)] = {
            "n_cells": len(rows),
            "n_anchors": len(rows_by_anchor),
            "fixed_candidates": fixed,
            "best_fixed_by_crps": rwv._best_metric(
                fixed["summary"], prefer="crps"),
            "best_fixed_by_rank": rwv._best_metric(
                fixed["summary"], prefer="rank"),
            "loo_width_rules": loo_width,
            "best_loo_width_by_crps": {
                bucket: rwv._best_metric(score["summary"], prefer="crps")
                for bucket, score in loo_width.items()
            },
        }
    return {
        "ok": True,
        "version": "notch_rank_width_validation_sweep:v1",
        "region": region,
        "anchors": anchors,
        "symbols": symbols,
        "horizons": [int(h) for h in horizons],
        "rank_specs": [{"signal": s, "lambda": l} for s, l in rank_specs],
        "width_mults": [float(m) for m in width_mults],
        "bucket_kinds": list(bucket_kinds),
        "n_llm_calls_made": 0,
        "by_horizon": by_horizon,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols")
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--horizons", default=",".join(str(h) for h in DEFAULT_HORIZONS))
    ap.add_argument("--width-mults", default=",".join(str(x) for x in DEFAULT_WIDTH_MULTS))
    ap.add_argument("--bucket-kinds", default=",".join(DEFAULT_BUCKET_KINDS))
    ap.add_argument("--rank-specs", default=",".join(
        f"{s}:{l:.2f}" for s, l in DEFAULT_RANK_SPECS))
    ap.add_argument("--progress-path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = run(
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
