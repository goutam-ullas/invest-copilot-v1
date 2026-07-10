# app/evals/bridge_ablation_confirm.py
"""Cached-seat bridge ablations for E1.1.

This harness answers a narrower question than kernel_confirm:

  Given already-paid cached analyst/notch seats, which bridge from raw seat
  evidence to a ranking signal best predicts realized returns?

It makes zero LLM calls. It replays cached seats through the real prior,
aggregator, DCF distribution, and final transforms, then scores several ranking
surfaces:

  - final_upside: current production final p50/spot - 1
  - raw_upside: pre-final-transform DCF p50/spot - 1
  - delta_*: arm signal minus deterministic spine signal
  - llm_only_*: cached LLM seats without deterministic dilution
  - p_exceed: aggregate driver probability channel
  - blend_*: convex blends of final_upside and delta_final

Output is JSON: per-horizon pooled rank-ICs, per-anchor rank-ICs, sign tests,
and lightweight metadata. This is HARNESS-ONLY and never writes DB rows.
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
import math
from typing import Any

from sqlalchemy import text

from . import kernel_confirm as kc
from . import rank_ic_iterate as iterate
from .rank_ic_probe import _spearman, _sign_test

log = logging.getLogger(__name__)

DEFAULT_HORIZONS = (180, 365)
DEFAULT_REGION = "us"


def _mean(vals: list[Any]) -> float | None:
    xs = [float(v) for v in vals if isinstance(v, (int, float, bool))]
    return sum(xs) / len(xs) if xs else None


def _upside(q: dict | None, spot: float | None) -> float | None:
    if not q or q.get("p50") is None or not spot or spot <= 0:
        return None
    try:
        return round(float(q["p50"]) / float(spot) - 1.0, 6)
    except (TypeError, ValueError):
        return None


def _safe_float(v: Any) -> float | None:
    try:
        if v is None:
            return None
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _finalize_quantiles(conn, sector: str | None, horizon: int, anchor: str,
                        region: str, raw_q: dict, spot: float | None) -> dict:
    from . import pit_backtest
    from ..engines.expectations import interval_calibration as ic
    from ..engines.expectations import expectations_pipeline as xp

    use_asof = pit_backtest._pit_asof_calibration_enabled()
    if use_asof:
        cal_map = ic.load_map_asof(
            sector, horizon, conn=conn, as_of=anchor, region=region)
    else:
        cal_map = ic.load_map(sector, horizon, conn=conn)
    q = ic.widen_quantiles(raw_q or {}, cal_map=cal_map)
    q = xp._winsor_final_quantiles(q, spot)
    q = xp._apply_convergence_kappa(q, spot, {})
    q = xp._apply_gap_cap(q, spot, {})
    q = xp._apply_width_scale(q, spot, {})
    return q


def _p_exceed_score(p_exceed: dict | None) -> float | None:
    """Driver-probability ranking surface: mean centered P(exceed prior).

    Positive means the aggregate seat layer thinks drivers are more likely to
    beat their prior than miss it. Missing drivers are omitted, not synthesized.
    """
    vals = []
    for v in (p_exceed or {}).values():
        fv = _safe_float(v)
        if fv is not None:
            vals.append(fv - 0.5)
    return (sum(vals) / len(vals)) if vals else None


def _seat_proxy(seats: list[dict], *, llm_only: bool = False) -> float | None:
    total = 0.0
    seen = False
    for seat in seats:
        if not isinstance(seat, dict) or seat.get("abstained"):
            continue
        if llm_only and seat.get("seat_kind") != "llm":
            continue
        for notch in seat.get("notches") or []:
            try:
                total += float(notch.get("delta_sigma") or 0)
                seen = True
            except (TypeError, ValueError):
                continue
    return total if seen else None


def _realized_from_context(conn, sym: str, region: str, anchor: str,
                           horizon: int) -> float | None:
    col = "realized_365d" if int(horizon) == 365 else f"realized_{int(horizon)}d"
    try:
        with conn.begin_nested():
            row = conn.execute(text(f"""
                SELECT {col} AS realized
                  FROM xe_iter_context
                 WHERE symbol=:s AND region=:r AND anchor=:a
            """), {"s": sym, "r": region, "a": anchor}).fetchone()
    except Exception:
        return None
    return _safe_float(row._mapping["realized"]) if row else None


def _price_arm(conn, sym: str, region: str, anchor: str, prior: dict,
               sector: str | None, spot: float | None, seats: list[dict],
               horizon: int) -> dict:
    from ..engines.expectations import forecast_aggregator

    agg = forecast_aggregator.aggregate(
        sym, region, prior, seats, conn=conn, horizon_days=horizon,
        n=None, seed=12345)
    if not agg.get("ok") or not agg.get("invertible"):
        return {"ok": False, "reason": agg.get("reason") or agg.get("error")}
    raw_q = (agg.get("fair_value") or {}).get("quantiles") or {}
    final_q = _finalize_quantiles(conn, sector, horizon, anchor, region, raw_q, spot)
    return {
        "ok": True,
        "raw_upside": _upside(raw_q, spot),
        "final_upside": _upside(final_q, spot),
        "p_exceed": _p_exceed_score(agg.get("p_exceed")),
        "proxy_all": _seat_proxy(seats, llm_only=False),
        "proxy_llm": _seat_proxy(seats, llm_only=True),
        "n_seats": len(seats),
        "n_llm_seats": sum(1 for s in seats if s.get("seat_kind") == "llm"),
    }


def _rank_ic(rows: list[dict], signal_key: str) -> float | None:
    pairs = [
        (r.get(signal_key), r.get("realized"))
        for r in rows
        if r.get(signal_key) is not None and r.get("realized") is not None
    ]
    if len(pairs) < 2:
        return None
    return _spearman([float(p[0]) for p in pairs], [float(p[1]) for p in pairs])


def _anchor_metrics(rows: list[dict], signal_keys: list[str]) -> dict:
    return {
        "anchor": rows[0]["anchor"] if rows else None,
        "n": len(rows),
        "ic": {k: _rank_ic(rows, k) for k in signal_keys},
    }


def _summarize(horizon_rows: list[dict], signal_keys: list[str]) -> dict:
    by_anchor: dict[str, list[dict]] = {}
    for row in horizon_rows:
        by_anchor.setdefault(row["anchor"], []).append(row)
    per_anchor = [
        _anchor_metrics(rows, signal_keys)
        for _anchor, rows in sorted(by_anchor.items())
    ]
    pooled = {k: _mean([a["ic"].get(k) for a in per_anchor])
              for k in signal_keys}
    sign_tests = {k: _sign_test([a["ic"].get(k) for a in per_anchor])
                  for k in signal_keys}
    return {
        "n_cells": len(horizon_rows),
        "pooled_rank_ic": pooled,
        "sign_test_positive_ic": sign_tests,
        "per_anchor": per_anchor,
    }


def _blend(a: float | None, b: float | None, w_delta: float) -> float | None:
    if a is None or b is None:
        return None
    return (1.0 - w_delta) * float(a) + w_delta * float(b)


def run_bridge_ablation(contract_hash: str, *, region: str = DEFAULT_REGION,
                        horizons: tuple[int, ...] = DEFAULT_HORIZONS,
                        symbols: list[str] | None = None,
                        anchors: list[str] | None = None,
                        include_notch: bool = True,
                        conn=None) -> dict:
    """Run cached-seat bridge ablations. Makes zero LLM calls."""
    from ..db import get_engine
    from ..engines.expectations import prior_assembler, forecast_seats

    own = conn is None
    if own:
        conn = get_engine().connect()

    try:
        iterate.ensure_cache_tables(conn)
        full_hash = iterate._resolve_hash(conn, contract_hash, region)
        if full_hash is None:
            return {"ok": False, "reason": f"no_or_ambiguous_hash:{contract_hash}"}

        all_cells = kc._distinct_cells(conn, full_hash, region)
        sym_set = {s.strip().upper() for s in symbols} if symbols else None
        anc_set = {a.strip() for a in anchors} if anchors else None
        cells = [
            (s, a) for s, a in all_cells
            if (sym_set is None or s in sym_set)
            and (anc_set is None or a in anc_set)
        ]

        rows_by_horizon: dict[int, list[dict]] = {int(h): [] for h in horizons}
        skipped: list[dict] = []

        for sym, anchor in cells:
            try:
                cached = kc._cached_seat_output(conn, sym, region, anchor, full_hash)
                if cached is None or cached.get("abstained"):
                    skipped.append({"symbol": sym, "anchor": anchor,
                                    "reason": "missing_or_abstained_analyst"})
                    continue

                pd = prior_assembler.build_distribution(
                    sym, region, conn=conn, seed=12345, anchor_date=anchor,
                    anchor_pit=True) or {}
                prior = (pd.get("prior") or {})
                if not pd.get("invertible") or not prior.get("invertible"):
                    skipped.append({"symbol": sym, "anchor": anchor,
                                    "reason": "prior_not_invertible"})
                    continue
                spot = pd.get("spot") or prior.get("spot")
                sector = pd.get("sector") or prior.get("sector")

                det_res = forecast_seats.run_seats_for_symbol(
                    sym, region, conn=conn, as_of=anchor, run_llm=False)
                det_seats = list(det_res.get("seats") or [])
                analyst_seats = det_seats + [copy.deepcopy(cached)]
                analyst_llm_only = [copy.deepcopy(cached)]

                notch_seats = None
                notch_llm_only = None
                if include_notch:
                    notch_payload = kc._cached_seat_output(
                        conn, sym, region, anchor, iterate.NOTCH_LAYER_CONTRACT_HASH)
                    if notch_payload is not None:
                        notch_llm_only = [
                            copy.deepcopy(s)
                            for s in (notch_payload.get("seats") or [])
                            if isinstance(s, dict) and s.get("seat_kind") == "llm"
                        ]
                        notch_seats = det_seats + notch_llm_only

                for h in horizons:
                    h = int(h)
                    realized = _realized_from_context(conn, sym, region, anchor, h)
                    if realized is None:
                        continue
                    spine = _price_arm(
                        conn, sym, region, anchor, prior, sector, spot, det_seats, h)
                    analyst = _price_arm(
                        conn, sym, region, anchor, prior, sector, spot,
                        analyst_seats, h)
                    analyst_lo = _price_arm(
                        conn, sym, region, anchor, prior, sector, spot,
                        analyst_llm_only, h)
                    if not (spine.get("ok") and analyst.get("ok")
                            and analyst_lo.get("ok")):
                        continue

                    row = {
                        "symbol": sym, "anchor": anchor, "horizon": h,
                        "realized": realized,
                        "spine_final": spine.get("final_upside"),
                        "spine_raw": spine.get("raw_upside"),
                        "analyst_final": analyst.get("final_upside"),
                        "analyst_raw": analyst.get("raw_upside"),
                        "analyst_delta_final": (
                            analyst.get("final_upside") - spine.get("final_upside")
                            if analyst.get("final_upside") is not None
                            and spine.get("final_upside") is not None else None),
                        "analyst_delta_raw": (
                            analyst.get("raw_upside") - spine.get("raw_upside")
                            if analyst.get("raw_upside") is not None
                            and spine.get("raw_upside") is not None else None),
                        "analyst_llm_only_final": analyst_lo.get("final_upside"),
                        "analyst_llm_only_raw": analyst_lo.get("raw_upside"),
                        "analyst_p_exceed": analyst.get("p_exceed"),
                        "analyst_proxy_cached": iterate._proxy_scalar(
                            cached, "notches"),
                        "analyst_proxy_composed": analyst.get("proxy_llm"),
                    }
                    for w in (0.25, 0.50, 0.75, 1.00):
                        row[f"analyst_blend_final_delta_{w:.2f}"] = _blend(
                            row["analyst_final"], row["analyst_delta_final"], w)

                    if notch_seats is not None and notch_llm_only is not None:
                        notch = _price_arm(
                            conn, sym, region, anchor, prior, sector, spot,
                            notch_seats, h)
                        notch_lo = _price_arm(
                            conn, sym, region, anchor, prior, sector, spot,
                            notch_llm_only, h)
                        if notch.get("ok") and notch_lo.get("ok"):
                            row.update({
                                "notch_final": notch.get("final_upside"),
                                "notch_raw": notch.get("raw_upside"),
                                "notch_delta_final": (
                                    notch.get("final_upside")
                                    - spine.get("final_upside")
                                    if notch.get("final_upside") is not None
                                    and spine.get("final_upside") is not None
                                    else None),
                                "notch_delta_raw": (
                                    notch.get("raw_upside")
                                    - spine.get("raw_upside")
                                    if notch.get("raw_upside") is not None
                                    and spine.get("raw_upside") is not None
                                    else None),
                                "notch_llm_only_final": notch_lo.get("final_upside"),
                                "notch_llm_only_raw": notch_lo.get("raw_upside"),
                                "notch_p_exceed": notch.get("p_exceed"),
                                "notch_proxy": notch.get("proxy_llm"),
                            })
                    rows_by_horizon[h].append(row)
            except Exception as e:
                log.warning("bridge ablation cell failed %s@%s: %s", sym, anchor, e)
                skipped.append({"symbol": sym, "anchor": anchor, "reason": str(e)})

        signal_keys = [
            "spine_final", "analyst_final", "analyst_raw",
            "analyst_delta_final", "analyst_delta_raw",
            "analyst_llm_only_final", "analyst_llm_only_raw",
            "analyst_p_exceed", "analyst_proxy_cached",
            "analyst_blend_final_delta_0.25",
            "analyst_blend_final_delta_0.50",
            "analyst_blend_final_delta_0.75",
            "analyst_blend_final_delta_1.00",
        ]
        if include_notch:
            signal_keys.extend([
                "notch_final", "notch_raw", "notch_delta_final",
                "notch_delta_raw", "notch_llm_only_final",
                "notch_llm_only_raw", "notch_p_exceed", "notch_proxy",
            ])
        by_horizon = {
            str(h): _summarize(rows, signal_keys)
            for h, rows in sorted(rows_by_horizon.items())
        }

        return {
            "ok": True,
            "version": "bridge_ablation_confirm:v1",
            "contract_hash": full_hash,
            "region": region,
            "horizons": [int(h) for h in horizons],
            "n_llm_calls_made": 0,
            "n_cells": len(cells),
            "n_skipped": len(skipped),
            "skipped": skipped[:200],
            "by_horizon": by_horizon,
        }
    finally:
        if own and conn is not None:
            conn.close()


def _parse_csv(v: str | None) -> list[str] | None:
    if not v:
        return None
    return [x.strip() for x in v.split(",") if x.strip()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--contract-hash", required=True)
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--horizons", default="180,365")
    ap.add_argument("--symbols")
    ap.add_argument("--anchors")
    ap.add_argument("--no-notch", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    horizons = tuple(int(x) for x in _parse_csv(args.horizons) or DEFAULT_HORIZONS)
    res = run_bridge_ablation(
        args.contract_hash,
        region=args.region,
        horizons=horizons,
        symbols=_parse_csv(args.symbols),
        anchors=_parse_csv(args.anchors),
        include_notch=not args.no_notch,
    )
    if args.json:
        print(json.dumps(res, indent=2, default=str))
    else:
        print(json.dumps({
            "ok": res.get("ok"),
            "n_cells": res.get("n_cells"),
            "n_skipped": res.get("n_skipped"),
            "by_horizon": {
                h: v.get("pooled_rank_ic")
                for h, v in (res.get("by_horizon") or {}).items()
            },
        }, indent=2, default=str))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
