# app/evals/bridge_overlay_portfolio.py
"""Product-shaped cached overlay test for E1.1 rank signals.

This is not a trading strategy and makes zero LLM calls. It asks whether cached
rank signals are useful as a long-horizon rank/conviction overlay by scoring
per-anchor top/bottom bucket spreads and sector-neutral bucket spreads.
"""
from __future__ import annotations

import argparse
import json
import math
from typing import Any

from . import bridge_composite_sweep as sweep
from .rank_ic_probe import _sign_test

DEFAULT_REGION = "us"
DEFAULT_HORIZONS = (180, 365)
DEFAULT_SIGNALS = (
    "analyst_proxy",
    "analyst_p_exceed",
    "analyst_delta_final",
    "notch_p_exceed",
    "notch_proxy",
)


def _mean(vals: list[Any]) -> float | None:
    xs = [float(v) for v in vals if isinstance(v, (int, float)) and not math.isnan(float(v))]
    return sum(xs) / len(xs) if xs else None


def _bucket_spread(rows: list[dict], signal: str, q: float = 0.2) -> dict:
    xs = [r for r in rows if r.get(signal) is not None and r.get("realized") is not None]
    xs.sort(key=lambda r: float(r[signal]))
    n = len(xs)
    k = max(1, int(math.floor(n * q))) if n else 0
    if n < 2 * k or k == 0:
        return {"n": n, "n_each": 0, "ok": False}
    bottom = xs[:k]
    top = xs[-k:]
    top_ret = _mean([r["realized"] for r in top])
    bottom_ret = _mean([r["realized"] for r in bottom])
    all_ret = _mean([r["realized"] for r in xs])
    return {
        "ok": True,
        "n": n,
        "n_each": k,
        "top_mean_return": top_ret,
        "bottom_mean_return": bottom_ret,
        "long_short_spread": None if top_ret is None or bottom_ret is None else top_ret - bottom_ret,
        "top_minus_universe": None if top_ret is None or all_ret is None else top_ret - all_ret,
        "bottom_minus_universe": None if bottom_ret is None or all_ret is None else bottom_ret - all_ret,
        "top_hit_rate_positive": _mean([1.0 if r["realized"] > 0 else 0.0 for r in top]),
        "bottom_hit_rate_positive": _mean([1.0 if r["realized"] > 0 else 0.0 for r in bottom]),
        "top_worst_return": min([float(r["realized"]) for r in top], default=None),
        "bottom_best_return": max([float(r["realized"]) for r in bottom], default=None),
        "top_symbols": [
            {"symbol": r["symbol"], "sector": r.get("sector"), "signal": r.get(signal), "realized": r.get("realized")}
            for r in reversed(top[-10:])
        ],
        "bottom_symbols": [
            {"symbol": r["symbol"], "sector": r.get("sector"), "signal": r.get(signal), "realized": r.get("realized")}
            for r in bottom[:10]
        ],
    }


def _sector_neutral_bucket_spread(rows: list[dict], signal: str, q: float = 0.2) -> dict:
    selected_top = []
    selected_bottom = []
    by_sector: dict[str, list[dict]] = {}
    for row in rows:
        if row.get(signal) is None or row.get("realized") is None:
            continue
        by_sector.setdefault(str(row.get("sector") or "UNKNOWN"), []).append(row)
    sector_details = []
    for sector, sector_rows in sorted(by_sector.items()):
        sector_rows.sort(key=lambda r: float(r[signal]))
        n = len(sector_rows)
        k = max(1, int(math.floor(n * q))) if n >= 5 else 0
        if not k or n < 2 * k:
            continue
        bottom = sector_rows[:k]
        top = sector_rows[-k:]
        selected_top.extend(top)
        selected_bottom.extend(bottom)
        tr = _mean([r["realized"] for r in top])
        br = _mean([r["realized"] for r in bottom])
        sector_details.append({
            "sector": sector,
            "n": n,
            "n_each": k,
            "top_mean_return": tr,
            "bottom_mean_return": br,
            "long_short_spread": None if tr is None or br is None else tr - br,
        })
    top_ret = _mean([r["realized"] for r in selected_top])
    bottom_ret = _mean([r["realized"] for r in selected_bottom])
    return {
        "ok": bool(selected_top and selected_bottom),
        "n_top": len(selected_top),
        "n_bottom": len(selected_bottom),
        "top_mean_return": top_ret,
        "bottom_mean_return": bottom_ret,
        "long_short_spread": None if top_ret is None or bottom_ret is None else top_ret - bottom_ret,
        "top_hit_rate_positive": _mean([1.0 if r["realized"] > 0 else 0.0 for r in selected_top]),
        "bottom_hit_rate_positive": _mean([1.0 if r["realized"] > 0 else 0.0 for r in selected_bottom]),
        "top_worst_return": min([float(r["realized"]) for r in selected_top], default=None),
        "sector_details": sector_details,
    }


def _by_anchor(rows: list[dict], signal: str, q: float) -> dict:
    anchors = sorted({r["anchor"] for r in rows})
    per = []
    for anchor in anchors:
        ar = [r for r in rows if r["anchor"] == anchor]
        b = _bucket_spread(ar, signal, q=q)
        sb = _sector_neutral_bucket_spread(ar, signal, q=q)
        per.append({
            "anchor": anchor,
            "n": b.get("n", len(ar)),
            "rank_ic": sweep._rank_ic(ar, signal),
            "sector_neutral_ic": sweep._sector_neutral_ic(ar, signal),
            "bucket": b,
            "sector_neutral_bucket": sb,
        })
    return {
        "pooled_rank_ic": _mean([p["rank_ic"] for p in per]),
        "pooled_sector_neutral_ic": _mean([p["sector_neutral_ic"] for p in per]),
        "mean_long_short_spread": _mean([(p["bucket"] or {}).get("long_short_spread") for p in per]),
        "mean_top_minus_universe": _mean([(p["bucket"] or {}).get("top_minus_universe") for p in per]),
        "mean_sector_neutral_spread": _mean([(p["sector_neutral_bucket"] or {}).get("long_short_spread") for p in per]),
        "spread_sign_test": _sign_test([(p["bucket"] or {}).get("long_short_spread") for p in per]),
        "sector_neutral_spread_sign_test": _sign_test([(p["sector_neutral_bucket"] or {}).get("long_short_spread") for p in per]),
        "rank_ic_sign_test": _sign_test([p["rank_ic"] for p in per]),
        "sector_neutral_ic_sign_test": _sign_test([p["sector_neutral_ic"] for p in per]),
        "per_anchor": per,
    }


def _parse_csv(v: str | None) -> list[str] | None:
    if not v:
        return None
    return [x.strip() for x in v.split(",") if x.strip()]


def run(contract_hash: str, *, region: str = DEFAULT_REGION,
        horizons: tuple[int, ...] = DEFAULT_HORIZONS,
        symbols: list[str] | None = None,
        anchors: list[str] | None = None,
        q: float = 0.2,
        signals: tuple[str, ...] = DEFAULT_SIGNALS) -> dict:
    rows_by_h = sweep._collect_rows(
        contract_hash, region=region, horizons=horizons, symbols=symbols,
        anchors=anchors, conn=None)
    by_h = {}
    for h, rows in sorted(rows_by_h.items()):
        by_h[str(h)] = {
            "n_cells": len(rows),
            "bucket_quantile": q,
            "signals": {
                sig: _by_anchor(rows, sig, q)
                for sig in signals
                if any(r.get(sig) is not None for r in rows)
            },
        }
    return {
        "ok": True,
        "version": "bridge_overlay_portfolio:v1",
        "contract_hash": contract_hash,
        "region": region,
        "horizons": [int(h) for h in horizons],
        "n_llm_calls_made": 0,
        "by_horizon": by_h,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--contract-hash", required=True)
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--horizons", default="180,365")
    ap.add_argument("--symbols")
    ap.add_argument("--anchors")
    ap.add_argument("--q", type=float, default=0.2)
    ap.add_argument("--signals", default=",".join(DEFAULT_SIGNALS))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    res = run(
        args.contract_hash,
        region=args.region,
        horizons=tuple(int(x) for x in (_parse_csv(args.horizons) or DEFAULT_HORIZONS)),
        symbols=_parse_csv(args.symbols),
        anchors=_parse_csv(args.anchors),
        q=args.q,
        signals=tuple(_parse_csv(args.signals) or DEFAULT_SIGNALS),
    )
    if args.json:
        print(json.dumps(res, indent=2, default=str))
    else:
        print(json.dumps({
            "ok": res.get("ok"),
            "by_horizon": {
                h: {
                    sig: {
                        "rank_ic": sv.get("pooled_rank_ic"),
                        "spread": sv.get("mean_long_short_spread"),
                        "sn_spread": sv.get("mean_sector_neutral_spread"),
                    }
                    for sig, sv in hv.get("signals", {}).items()
                }
                for h, hv in res.get("by_horizon", {}).items()
            },
        }, indent=2, default=str))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
