# app/evals/rank_center_overlay_validation.py
"""Validate the LLM-proxy CENTER-CONDITIONING repair of the rank bridge.

Diagnosis (2026-07-14, cached E1.1 grid, zero LLM):
  - raw notch-sum proxy ranks: 180d rank-IC 0.222, 365d 0.197
  - the priced published fair-value LEVEL ranks ~0 (spine dominates, rank-less)
  - the analyst-over-spine delta recovers only ~0.10/0.07 — the kernel's
    notch→fair-value inversion (driver-leverage re-weighting + MC) loses ~half
    the rank, and the finalize (winsor/κ/gap-cap) is NOT the culprit (delta_raw
    0.119 ≈ delta_final 0.102).

Repair: instead of trusting the kernel's rank, CONDITION the published median on
the proxy — translate the kernel's already-calibrated quantiles by a small,
cross-sectionally-z-scored, proxy-driven amount (width preserved). The published
distribution then inherits the proxy's rank while keeping the kernel's coverage.

This harness replays the cached seats (zero LLM), sweeps the tilt strength λ, and
scores pooled rank-IC + CRPS + coverage + |bias|, with leave-one-anchor-out
selection so λ is never chosen on the evaluated fold. The engine is untouched —
this is a harness-side overlay, exactly like the κ-convergence transform.
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
import math
from typing import Any

from . import backtest_scoring as bs
from . import bridge_ablation_confirm as ba
from . import kernel_confirm as kc
from . import rank_ic_iterate as iterate
from .rank_ic_probe import _spearman
from ..db import get_engine

log = logging.getLogger(__name__)

DEFAULT_REGION = "us"
DEFAULT_HORIZONS = (180, 365)
DEFAULT_LAMBDAS = (0.0, 0.02, 0.05, 0.08, 0.12, 0.18, 0.25)


def _std(xs: list[float]) -> float | None:
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    v = sum((x - m) ** 2 for x in xs) / len(xs)
    return math.sqrt(v) if v > 0 else None


def _proxy_z_by_anchor(rows: list[dict]) -> None:
    """Attach cross-sectional z-scored proxy within each anchor (in place)."""
    by_anchor: dict[str, list[dict]] = {}
    for r in rows:
        by_anchor.setdefault(r["anchor"], []).append(r)
    for group in by_anchor.values():
        vals = [r["proxy"] for r in group if r.get("proxy") is not None]
        if len(vals) < 2:
            for r in group:
                r["proxy_z"] = 0.0
            continue
        mean = sum(vals) / len(vals)
        sd = _std(vals) or 1.0
        for r in group:
            p = r.get("proxy")
            r["proxy_z"] = (p - mean) / sd if p is not None else 0.0


def _translate(q: dict, delta: float) -> dict:
    """Shift every quantile by delta (width preserved), positivity-clamped."""
    return {k: max(0.01, float(v) + delta) for k, v in q.items()
            if isinstance(v, (int, float))}


def _collect(contract_hash: str, *, region: str, horizons: tuple[int, ...],
             symbols: list[str] | None, anchors: list[str] | None,
             conn=None) -> dict[int, list[dict]]:
    from ..engines.expectations import forecast_seats, prior_assembler
    from ..engines.expectations import forecast_aggregator

    own = conn is None
    if own:
        conn = get_engine().connect()
    rows_by_h: dict[int, list[dict]] = {int(h): [] for h in horizons}
    try:
        iterate.ensure_cache_tables(conn)
        full_hash = iterate._resolve_hash(conn, contract_hash, region)
        if full_hash is None:
            raise ValueError(f"no_or_ambiguous_hash:{contract_hash}")
        all_cells = kc._distinct_cells(conn, full_hash, region)
        sym_set = {s.strip().upper() for s in symbols} if symbols else None
        anc_set = {a.strip() for a in anchors} if anchors else None
        cells = [
            (s, a) for s, a in all_cells
            if (sym_set is None or s in sym_set)
            and (anc_set is None or a in anc_set)
        ]
        for sym, anchor in cells:
            cached = kc._cached_seat_output(conn, sym, region, anchor, full_hash)
            if cached is None or cached.get("abstained"):
                continue
            pd = prior_assembler.build_distribution(
                sym, region, conn=conn, seed=12345, anchor_date=anchor,
                anchor_pit=True) or {}
            prior = pd.get("prior") or {}
            if not pd.get("invertible") or not prior.get("invertible"):
                continue
            spot = pd.get("spot") or prior.get("spot")
            sector = pd.get("sector") or prior.get("sector")
            if not spot or spot <= 0:
                continue
            proxy = iterate._proxy_scalar(cached, "notches")
            if proxy is None:
                continue
            det = forecast_seats.run_seats_for_symbol(
                sym, region, conn=conn, as_of=anchor, run_llm=False)
            analyst_seats = list(det.get("seats") or []) + [copy.deepcopy(cached)]
            for horizon in horizons:
                horizon = int(horizon)
                realized = ba._realized_from_context(
                    conn, sym, region, anchor, horizon)
                if realized is None:
                    continue
                agg = forecast_aggregator.aggregate(
                    sym, region, prior, analyst_seats, conn=conn,
                    horizon_days=horizon, n=None, seed=12345)
                if not agg.get("ok") or not agg.get("invertible"):
                    continue
                raw_q = (agg.get("fair_value") or {}).get("quantiles") or {}
                final_q = ba._finalize_quantiles(
                    conn, sector, horizon, anchor, region, raw_q, float(spot))
                if not final_q.get("p50"):
                    continue
                rows_by_h[horizon].append({
                    "symbol": sym,
                    "anchor": anchor,
                    "sector": sector,
                    "spot": float(spot),
                    "proxy": float(proxy),
                    "realized_ret": float(realized),
                    "final_q": final_q,
                })
        return rows_by_h
    finally:
        if own:
            conn.close()


def _score(rows: list[dict], lam: float) -> dict:
    """Score the published distribution after the λ proxy-tilt overlay."""
    by_anchor: dict[str, list[tuple[float, float]]] = {}
    crps_vals: list[float] = []
    cov_hits: list[float] = []
    signed: list[float] = []
    for r in rows:
        spot = r["spot"]
        delta = spot * lam * r.get("proxy_z", 0.0)
        q = _translate(r["final_q"], delta) if lam else dict(r["final_q"])
        p50 = q.get("p50")
        if p50 is None:
            continue
        signal = p50 / spot - 1.0
        realized_ret = r["realized_ret"]
        realized_price = spot * (1.0 + realized_ret)
        by_anchor.setdefault(r["anchor"], []).append((signal, realized_ret))
        c = bs.crps_numeric(q, realized_price)
        if c is not None:
            crps_vals.append(c / spot)  # normalise CRPS to spot for comparability
        hit = bs.coverage_hit(q.get("p10"), q.get("p90"), realized_price)
        if hit is not None:
            cov_hits.append(float(hit))
        signed.append(signal - realized_ret)
    # pooled rank-IC = mean of per-anchor Spearman
    ics = []
    for pairs in by_anchor.values():
        if len(pairs) >= 3:
            ic = _spearman([p[0] for p in pairs], [p[1] for p in pairs])
            if ic is not None:
                ics.append(ic)
    return {
        "lambda": lam,
        "n": len(rows),
        "rank_ic": (sum(ics) / len(ics)) if ics else None,
        "crps_norm": (sum(crps_vals) / len(crps_vals)) if crps_vals else None,
        "coverage": (sum(cov_hits) / len(cov_hits)) if cov_hits else None,
        "abs_bias": (abs(sum(signed) / len(signed)) if signed else None),
    }


def _loo(rows: list[dict], lambdas: tuple[float, ...]) -> dict:
    """Leave-one-anchor-out: select λ (max rank-IC) on other anchors, eval held-out."""
    anchors = sorted({r["anchor"] for r in rows})
    held_ics: list[float] = []
    held_crps: list[float] = []
    picks: dict[str, float] = {}
    for held in anchors:
        train = [r for r in rows if r["anchor"] != held]
        test = [r for r in rows if r["anchor"] == held]
        if not train or len(test) < 3:
            continue
        best_lam, best_ic = 0.0, -9.0
        for lam in lambdas:
            s = _score(train, lam)
            if s["rank_ic"] is not None and s["rank_ic"] > best_ic:
                best_ic, best_lam = s["rank_ic"], lam
        ts = _score(test, best_lam)
        picks[held] = best_lam
        if ts["rank_ic"] is not None:
            held_ics.append(ts["rank_ic"])
        if ts["crps_norm"] is not None:
            held_crps.append(ts["crps_norm"])
    return {
        "held_out_rank_ic": (sum(held_ics) / len(held_ics)) if held_ics else None,
        "held_out_crps_norm": (sum(held_crps) / len(held_crps)) if held_crps else None,
        "selected_lambdas": picks,
    }


def run(contract_hash: str, *, region: str = DEFAULT_REGION,
        horizons: tuple[int, ...] = DEFAULT_HORIZONS,
        lambdas: tuple[float, ...] = DEFAULT_LAMBDAS,
        symbols: list[str] | None = None, anchors: list[str] | None = None,
        conn=None) -> dict:
    rows_by_h = _collect(
        contract_hash, region=region, horizons=horizons,
        symbols=symbols, anchors=anchors, conn=conn)
    by_horizon = {}
    for horizon, rows in sorted(rows_by_h.items()):
        if not rows:
            by_horizon[str(horizon)] = {"n_cells": 0}
            continue
        _proxy_z_by_anchor(rows)
        sweep = [_score(rows, lam) for lam in lambdas]
        baseline = next(s for s in sweep if s["lambda"] == 0.0)
        best = max(
            (s for s in sweep if s["rank_ic"] is not None),
            key=lambda s: s["rank_ic"], default=baseline)
        by_horizon[str(horizon)] = {
            "n_cells": len(rows),
            "baseline": baseline,
            "best_fixed": best,
            "sweep": sweep,
            "loo": _loo(rows, lambdas),
        }
    return {
        "ok": True,
        "version": "rank_center_overlay_validation:v1",
        "contract_hash": contract_hash,
        "region": region,
        "horizons": [int(h) for h in horizons],
        "lambdas": list(lambdas),
        "n_llm_calls_made": 0,
        "by_horizon": by_horizon,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--contract-hash", required=True)
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--horizons", default="180,365")
    ap.add_argument("--lambdas", default=",".join(str(x) for x in DEFAULT_LAMBDAS))
    ap.add_argument("--symbols")
    ap.add_argument("--anchors")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    res = run(
        args.contract_hash,
        region=args.region,
        horizons=tuple(int(x) for x in args.horizons.split(",") if x.strip()),
        lambdas=tuple(float(x) for x in args.lambdas.split(",") if x.strip()),
        symbols=[s for s in (args.symbols or "").split(",") if s.strip()] or None,
        anchors=[a for a in (args.anchors or "").split(",") if a.strip()] or None,
    )
    print(json.dumps(res, indent=2, default=str) if args.json else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
