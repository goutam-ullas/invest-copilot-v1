# app/evals/v4_sota_robustness.py
"""Workstream D: falsify / robustify the A+B ship-dark champion.

Before any paid work we must know the A+B gains are not an artifact of a few
sectors, one anchor, or the tiny 30-name panel. This zero-LLM harness compares
three models on the cached panel — the ORIGINAL priced champion (A1 full center,
symmetric 1.10 width), the A+B champion (Workstream-A blend/lambda=0.25/365-only
center + Workstream-B 365d upside x1.85 width), and Street (sell-side target
spread) — and slices every metric three ways:

  1. Per-anchor subsample stability (does the 365d gain hold each year?).
  2. Leave-one-SECTOR-out (drop each sector; does A+B still beat the original,
     or is the sector-neutral lift carried by one or two sectors?).
  3. Per-sector within-sector IC (where the SN gain actually comes from).

Plus a sector-neutral Street baseline (only pooled Street overlap was journaled
before). Metrics are computed with the same model_scorecard primitives as the
leaderboard, so everything is apples-to-apples. No writes, no LLM.
"""
from __future__ import annotations

import argparse
import json
import logging
from typing import Any

from ..db import get_engine
from . import model_scorecard as scorecard
from . import v4_sota_hybrid_validation as hyb
from . import v4_sota_sector_neutral_repair as snr
from . import v4_sota_width_calibration as wc

log = logging.getLogger(__name__)

DEFAULT_REGION = "us"
DEFAULT_ANCHORS = ("2022-01-03", "2023-01-03", "2024-01-02", "2025-01-02")
DEFAULT_HORIZONS = (180, 365)


def _mean(xs) -> float | None:
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _slice(mrows: list[dict[str, Any]], horizon: int) -> dict[str, Any]:
    rows = [r for r in mrows if int(r.get("horizon") or 0) == int(horizon)]
    return {
        "n": len(rows),
        "sn_ic": scorecard._sector_neutral_ic(rows),
        "pooled_ic": scorecard._rank_ic_by_anchor(rows).get("pooled_rank_ic"),
        "crps": _mean([r.get("crps") for r in rows]),
        "coverage": _mean([r.get("coverage") for r in rows]),
    }


def _per_sector_within_ic(mrows: list[dict[str, Any]], horizon: int) -> dict[str, Any]:
    rows = [r for r in mrows if int(r.get("horizon") or 0) == int(horizon)]
    by_sector: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_sector.setdefault(str(r.get("sector") or "UNKNOWN"), []).append(r)
    out = {}
    for sector, sr in sorted(by_sector.items()):
        # pooled-over-anchors within-sector Spearman for this sector alone
        ic = scorecard._rank_ic_by_anchor(sr).get("pooled_rank_ic")
        out[sector] = {"n": len(sr), "within_ic": ic}
    return out


def _loso(orig: list[dict[str, Any]], ab: list[dict[str, Any]],
          horizon: int) -> list[dict[str, Any]]:
    sectors = sorted({str(r.get("sector") or "UNKNOWN")
                      for r in orig if int(r.get("horizon") or 0) == int(horizon)})
    out = []
    for drop in sectors:
        o = _slice([r for r in orig if str(r.get("sector")) != drop], horizon)
        a = _slice([r for r in ab if str(r.get("sector")) != drop], horizon)
        out.append({
            "dropped_sector": drop,
            "orig_sn_ic": o["sn_ic"],
            "ab_sn_ic": a["sn_ic"],
            "sn_ic_delta": (a["sn_ic"] - o["sn_ic"])
            if (a["sn_ic"] is not None and o["sn_ic"] is not None) else None,
            "ab_crps": a["crps"],
            "orig_crps": o["crps"],
            "ab_coverage": a["coverage"],
        })
    return out


def run(*, anchors, horizons, region: str = DEFAULT_REGION, conn=None) -> dict[str, Any]:
    own = conn is None
    if own:
        conn = get_engine().connect()
    try:
        sources = hyb._load_source_rows(
            conn, anchors=anchors, horizons=horizons, region=region)
        symbols = hyb._symbols_from_sources(sources)
        context = scorecard._load_context_meta(
            conn, symbols=symbols, anchors=anchors, region=region)
        sell_side = hyb._load_sell_side_rows(
            conn, symbols=symbols, anchors=anchors, region=region)
    finally:
        if own:
            conn.close()

    cells = snr._assemble_cells(sources, context)
    sector_means = snr._sector_means(cells, aliases=tuple(hyb.SOURCE_MODELS))

    # Models
    orig_rows = snr._passthrough_rows(
        cells, alias="a1", region=region, model_version="d_orig", width_mult=1.10)
    ab_rows = wc._rows_for_width(
        cells, sector_means, left_mult={180: 1.10, 365: 1.10},
        right_mult={180: 1.10, 365: 1.85}, region=region, model_version="d_ab")
    orig_m = hyb._candidate_metric_rows(orig_rows, context=context)
    ab_m = hyb._candidate_metric_rows(ab_rows, context=context)

    # Street (sell-side target spread) canonical -> metric rows
    street_canon = [
        r for r in scorecard._canonical_sell_side_target_rows(
            sell_side, context, horizons=horizons)
        if r.get("model_version") == scorecard.SELL_SIDE_TARGET_MODEL
    ]
    street_m = scorecard._quantile_metric_rows(street_canon)

    result: dict[str, Any] = {
        "ok": True,
        "version": "v4_sota_robustness:v1",
        "region": region,
        "anchors": anchors,
        "horizons": horizons,
        "n_llm_calls_made": 0,
        "n_cells": len(cells),
        "overall": {},
        "per_anchor": {},
        "leave_one_sector_out": {},
        "per_sector_within_ic": {},
        "street_baseline": {},
    }

    for horizon in horizons:
        h = str(horizon)
        result["overall"][h] = {
            "original_champion": _slice(orig_m, horizon),
            "ab_champion": _slice(ab_m, horizon),
            "street": _slice(street_m, horizon),
        }
        result["per_anchor"][h] = {}
        for anchor in anchors:
            oa = [r for r in orig_m if str(r.get("anchor"))[:10] == anchor]
            aa = [r for r in ab_m if str(r.get("anchor"))[:10] == anchor]
            result["per_anchor"][h][anchor] = {
                "original_champion": _slice(oa, horizon),
                "ab_champion": _slice(aa, horizon),
            }
        result["leave_one_sector_out"][h] = _loso(orig_m, ab_m, horizon)
        result["per_sector_within_ic"][h] = {
            "original_champion": _per_sector_within_ic(orig_m, horizon),
            "ab_champion": _per_sector_within_ic(ab_m, horizon),
        }

    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)
    res = run(
        anchors=[a.strip() for a in args.anchors.split(",") if a.strip()],
        horizons=[int(x) for x in args.horizons.split(",") if x.strip()],
        region=args.region,
    )
    out = json.dumps(res, indent=2, sort_keys=True, default=str)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            fh.write(out + "\n")
    print(out)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
