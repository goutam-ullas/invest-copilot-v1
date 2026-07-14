# app/evals/v4_factor_baseline.py
"""Phase 1b: PIT quant-factor baselines + the honest 'vs factor models' scorecard.

We have never checked whether a plain quant factor already matches our LLM model
at *within-sector* selection. If it does, the LLM edge re-frames. This builds
unambiguously point-in-time, price-only factors (no fundamentals => no leakage):

  - momentum: 12-1 total return (close ~30d before anchor / close ~365d before),
  - low_vol : negative trailing 6-month daily-return volatility,
  - composite: within-anchor z-scored mean of the two.

Each is a rank-only signal (no distribution), scored on pooled + within-sector IC
against realized 180d/365d returns, then compared to the A+B champion and Street
through the `forecast_significance` harness (bootstrap CIs, paired diff CI,
min-detectable-effect). Zero LLM.
"""
from __future__ import annotations

import argparse
import json
import logging
import math
from datetime import timedelta
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import common
from . import forecast_significance as fs
from . import model_scorecard as scorecard
from . import v4_sota_hybrid_validation as hyb
from . import v4_sota_sector_neutral_repair as snr
from . import v4_sota_width_calibration as wc

log = logging.getLogger(__name__)

DEFAULT_REGION = "us"
DEFAULT_ANCHORS = ("2022-01-03", "2023-01-03", "2024-01-02", "2025-01-02")
DEFAULT_HORIZONS = (180, 365)


def _price_asof(conn, symbol: str, region: str, day) -> float | None:
    row = conn.execute(text("""
        SELECT close FROM market_price_daily
         WHERE symbol=:s AND region=:r AND ts <= :d AND close IS NOT NULL
         ORDER BY ts DESC LIMIT 1
    """), {"s": symbol.upper(), "r": region, "d": day}).fetchone()
    return float(row[0]) if row and row[0] is not None else None


def _pit_momentum(conn, symbol, region, anchor) -> float | None:
    a = common._to_dt(anchor)
    if a is None:
        return None
    p_recent = _price_asof(conn, symbol, region, a - timedelta(days=30))
    p_old = _price_asof(conn, symbol, region, a - timedelta(days=365))
    if not p_recent or not p_old or p_old <= 0:
        return None
    return p_recent / p_old - 1.0


def _pit_lowvol(conn, symbol, region, anchor) -> float | None:
    a = common._to_dt(anchor)
    if a is None:
        return None
    rows = conn.execute(text("""
        SELECT close FROM market_price_daily
         WHERE symbol=:s AND region=:r AND ts >= :lo AND ts < :hi AND close IS NOT NULL
         ORDER BY ts
    """), {"s": symbol.upper(), "r": region,
           "lo": a - timedelta(days=210), "hi": a - timedelta(days=1)}).fetchall()
    closes = [float(r[0]) for r in rows if r[0] is not None]
    if len(closes) < 20:
        return None
    rets = [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes))
            if closes[i - 1] > 0]
    if len(rets) < 10:
        return None
    m = sum(rets) / len(rets)
    vol = math.sqrt(sum((x - m) ** 2 for x in rets) / len(rets))
    return -vol  # low-vol anomaly: lower vol -> higher expected rank


def _zscore_within_anchor(cells: list[dict[str, Any]], key: str, out_key: str) -> None:
    by_anchor: dict[str, list[dict[str, Any]]] = {}
    for c in cells:
        by_anchor.setdefault(c["anchor"], []).append(c)
    for group in by_anchor.values():
        vals = [c[key] for c in group if c.get(key) is not None]
        if len(vals) < 2:
            for c in group:
                c[out_key] = 0.0
            continue
        m = sum(vals) / len(vals)
        sd = math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals)) or 1.0
        for c in group:
            c[out_key] = ((c[key] - m) / sd) if c.get(key) is not None else None


def _factor_metric_rows(conn, *, anchors, horizons, region, context) -> dict[str, list[dict]]:
    """Build rank-only metric rows for momentum/low_vol/composite per horizon."""
    syms = sorted({k[0] for k in context})
    cells = []
    for sym in syms:
        for anc in anchors:
            meta = context.get((sym, anc))
            if not meta:
                continue
            cells.append({
                "symbol": sym, "anchor": anc, "sector": meta.get("sector") or "UNKNOWN",
                "momentum": _pit_momentum(conn, sym, region, anc),
                "low_vol": _pit_lowvol(conn, sym, region, anc),
                "meta": meta,
            })
    _zscore_within_anchor(cells, "momentum", "z_mom")
    _zscore_within_anchor(cells, "low_vol", "z_lv")
    for c in cells:
        zs = [z for z in (c.get("z_mom"), c.get("z_lv")) if z is not None]
        c["composite"] = (sum(zs) / len(zs)) if zs else None

    out: dict[str, list[dict]] = {"momentum": [], "low_vol": [], "composite": []}
    for signal in out:
        for c in cells:
            sig = c.get(signal)
            if sig is None:
                continue
            for h in horizons:
                rr = c["meta"].get(f"realized_{int(h)}d")
                if rr is None:
                    continue
                out[signal].append({
                    "symbol": c["symbol"], "anchor": c["anchor"], "horizon": int(h),
                    "sector": c["sector"], "implied_return": float(sig),
                    "realized_return": float(rr), "crps": None,
                })
    return out


def _model_metric_rows(conn, *, anchors, horizons, region):
    src = hyb._load_source_rows(conn, anchors=anchors, horizons=horizons, region=region)
    syms = hyb._symbols_from_sources(src)
    context = scorecard._load_context_meta(conn, symbols=syms, anchors=anchors, region=region)
    sell = hyb._load_sell_side_rows(conn, symbols=syms, anchors=anchors, region=region)
    cells = snr._assemble_cells(src, context)
    sm = snr._sector_means(cells, aliases=tuple(hyb.SOURCE_MODELS))
    ab = hyb._candidate_metric_rows(wc._rows_for_width(
        cells, sm, left_mult={180: 1.10, 365: 1.10}, right_mult={180: 1.10, 365: 1.85},
        region=region, model_version="ab"), context=context)
    street = scorecard._quantile_metric_rows([
        r for r in scorecard._canonical_sell_side_target_rows(sell, context, horizons=horizons)
        if r.get("model_version") == scorecard.SELL_SIDE_TARGET_MODEL])
    return ab, street, context


def _by_h(rows, h):
    return [r for r in rows if int(r.get("horizon") or 0) == int(h)]


def run(*, anchors, horizons, region: str = DEFAULT_REGION, n_boot: int = 2000,
        conn=None) -> dict[str, Any]:
    own = conn is None
    if own:
        conn = get_engine().connect()
    try:
        ab, street, context = _model_metric_rows(
            conn, anchors=anchors, horizons=horizons, region=region)
        factors = _factor_metric_rows(
            conn, anchors=anchors, horizons=horizons, region=region, context=context)
    finally:
        if own:
            conn.close()

    result: dict[str, Any] = {
        "ok": True, "version": "v4_factor_baseline:v1", "n_llm_calls_made": 0,
        "anchors": anchors, "horizons": horizons, "by_horizon": {},
    }
    for h in horizons:
        hs = str(h)
        ab_h = _by_h(ab, h)
        models = {
            "A+B champion": ab_h,
            "Street": _by_h(street, h),
            "momentum": _by_h(factors["momentum"], h),
            "low_vol": _by_h(factors["low_vol"], h),
            "composite": _by_h(factors["composite"], h),
        }
        cis = {name: {m: fs.bootstrap_ci(rows, m, n_boot=n_boot)
                      for m in ("pooled_ic", "sn_ic")}
               for name, rows in models.items()}
        # champion also gets a CRPS CI
        cis["A+B champion"]["mean_crps"] = fs.bootstrap_ci(ab_h, "mean_crps", n_boot=n_boot)
        vs = {name: fs.compare(ab_h, rows, label_a="A+B champion", label_b=name, n_boot=n_boot)
              for name, rows in models.items() if name != "A+B champion"}
        result["by_horizon"][hs] = {"ci": cis, "champion_vs": vs}
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--n-boot", type=int, default=2000)
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)
    res = run(anchors=[a.strip() for a in args.anchors.split(",") if a.strip()],
              horizons=[int(x) for x in args.horizons.split(",") if x.strip()],
              region=args.region, n_boot=args.n_boot)
    out = json.dumps(res, indent=2, sort_keys=True, default=str)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            fh.write(out + "\n")
    print(out)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
