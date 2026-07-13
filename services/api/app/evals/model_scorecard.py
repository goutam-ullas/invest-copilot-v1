# app/evals/model_scorecard.py
"""Unified scorecard for forecast model iterations.

Scores forecast_ledger price_quantiles rows across four categories:

  1. Distribution quality
  2. Calibration
  3. Ranking
  4. Economic usefulness

The first supported source is the ship-dark rank/width bridge ledger. It also
materializes a synthetic `notch_source` baseline from each row's
`payload_json.source_quantiles`, giving an apples-to-apples comparator on the
same symbol/anchor/horizon universe.
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from . import conditional_width_sweep as cws
from . import rank_ic_iterate as ri
from .backtest_scoring import (
    avg_pinball,
    coverage_hit,
    crps_numeric,
    interval_score,
    piecewise_cdf,
    pinball_loss,
    signed_error_pct,
)
from .rank_ic_probe import _sign_test, _spearman
from .substrate_overlay_validation import _find_sector


DEFAULT_REGION = "us"
DEFAULT_OBJECT_TYPE = "price_quantiles"
DEFAULT_MODELS = (
    "price_rank_width_notch_bridge_v1",
    "price_rank_width_notch_bridge_v2",
)
DEFAULT_RANK_OVERLAY_MODELS = (
    "analyst_pod_substrate_proxy_rank_overlay:v1",
    "analyst_pod_substrate_trust_regime_lambda075_overlay:v1",
)
SELL_SIDE_TARGET_MODEL = "sell_side_target_spread"
SELL_SIDE_TARGET_MEAN_MODEL = "sell_side_target_mean"
SELL_SIDE_MODELS = (SELL_SIDE_TARGET_MODEL, SELL_SIDE_TARGET_MEAN_MODEL)
SELL_SIDE_DISAGREEMENT_SUFFIX = "_minus_sell_side_rank"
DEFAULT_ANCHORS = (
    "2019-01-02", "2020-01-02", "2021-01-04",
    "2022-01-03", "2023-01-03", "2024-01-02",
)
DEFAULT_HORIZONS = (180, 365)


def _csv(value: str | None, default: tuple[str, ...] = ()) -> list[str]:
    if not value:
        return list(default)
    return [x.strip() for x in value.split(",") if x.strip()]


def _int_csv(value: str | None, default: tuple[int, ...]) -> list[int]:
    return [int(x) for x in _csv(value)] if value else list(default)


def _json_load(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(str(v))
    except Exception:
        return None


def _safe_float(v: Any) -> float | None:
    try:
        if v is None:
            return None
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _mean(vals: list[float | None]) -> float | None:
    clean = [float(v) for v in vals if v is not None and math.isfinite(float(v))]
    return sum(clean) / len(clean) if clean else None


def _stdev(vals: list[float | None]) -> float | None:
    clean = [float(v) for v in vals if v is not None and math.isfinite(float(v))]
    if len(clean) < 2:
        return None
    m = sum(clean) / len(clean)
    return math.sqrt(sum((x - m) ** 2 for x in clean) / (len(clean) - 1))


def _ratio_delta(value: float | None, baseline: float | None) -> float | None:
    if value is None or baseline in (None, 0):
        return None
    return float(value) / float(baseline) - 1.0


def _table_filter_sql(column: str, values: list[Any], prefix: str) -> tuple[str, dict]:
    if not values:
        return "", {}
    params = {f"{prefix}{i}": v for i, v in enumerate(values)}
    keys = ", ".join(f":{k}" for k in params)
    return f" AND {column} IN ({keys})", params


def _load_context_meta(conn, *, symbols: list[str], anchors: list[str],
                       region: str) -> dict[tuple[str, str], dict[str, Any]]:
    if not symbols or not anchors:
        return {}
    sym_sql, sym_params = _table_filter_sql("symbol", symbols, "s")
    anc_sql, anc_params = _table_filter_sql("anchor", anchors, "a")
    rows = conn.execute(text(f"""
        SELECT symbol, anchor, spot, realized_180d, realized_365d,
               inversion_json, prior_growth_json
          FROM xe_iter_context
         WHERE region=:region {sym_sql} {anc_sql}
    """), {"region": region, **sym_params, **anc_params}).mappings().all()
    out = {}
    for r in rows:
        inv = _json_load(r["inversion_json"]) or {}
        prior = _json_load(r["prior_growth_json"]) or {}
        sector = _find_sector(inv) or _find_sector(prior) or "UNKNOWN"
        out[(str(r["symbol"]).upper(), str(r["anchor"])[:10])] = {
            "spot": _safe_float(r["spot"]),
            "realized_180d": _safe_float(r["realized_180d"]),
            "realized_365d": _safe_float(r["realized_365d"]),
            "sector": sector,
        }
    return out


def _load_ledger_rows(conn, *, model_versions: list[str], anchors: list[str],
                      horizons: list[int], region: str,
                      object_type: str = DEFAULT_OBJECT_TYPE) -> list[dict[str, Any]]:
    model_sql, model_params = _table_filter_sql("model_version", model_versions, "m")
    anc_sql, anc_params = _table_filter_sql("run_ts::date", anchors, "a")
    # SQLite does not understand run_ts::date, but production is Postgres. Tests
    # call lower-level pure functions; if this ever needs SQLite e2e, add a
    # dialect branch here.
    hz_sql, hz_params = _table_filter_sql("horizon_days", horizons, "h")
    rows = conn.execute(text(f"""
        SELECT symbol, region, run_ts, model_version, object_type, payload_json,
               horizon_days, spot_at_publish
          FROM forecast_ledger
         WHERE region=:region
           AND object_type=:object_type
           {model_sql} {anc_sql} {hz_sql}
         ORDER BY run_ts, horizon_days, model_version, symbol
    """), {
        "region": region,
        "object_type": object_type,
        **model_params,
        **anc_params,
        **hz_params,
    }).mappings().all()
    return [dict(r) for r in rows]


def _load_sell_side_target_rows(conn, *, symbols: list[str], anchors: list[str],
                                region: str) -> list[dict[str, Any]]:
    if not symbols or not anchors:
        return []
    rows = conn.execute(text("""
        WITH cells AS (
            SELECT s.symbol, a.anchor
              FROM unnest(:symbols) AS s(symbol)
             CROSS JOIN unnest(:anchors) AS a(anchor)
        ),
        latest AS (
            SELECT DISTINCT ON (c.symbol, c.anchor)
                   c.symbol,
                   c.anchor,
                   s.run_ts,
                   s.target_low,
                   s.target_mean,
                   s.target_high,
                   s.source
              FROM cells c
              JOIN sell_side_ratings s
                ON UPPER(s.symbol) = UPPER(c.symbol)
               AND s.region = :region
               AND s.run_ts <= c.anchor::timestamptz
               AND s.target_mean IS NOT NULL
             ORDER BY c.symbol, c.anchor, s.run_ts DESC
        )
        SELECT * FROM latest ORDER BY anchor, symbol
    """), {
        "symbols": symbols,
        "anchors": anchors,
        "region": region,
    }).mappings().all()
    return [dict(r) for r in rows]


def _canonical_rows(ledger_rows: list[dict[str, Any]],
                    context: dict[tuple[str, str], dict[str, Any]],
                    *, include_source_notch: bool = True) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen_notch: set[tuple[str, str, int]] = set()
    for r in ledger_rows:
        payload = _json_load(r.get("payload_json")) or {}
        symbol = str(r.get("symbol") or "").upper()
        anchor = str(r.get("run_ts"))[:10]
        horizon = int(r.get("horizon_days") or 0)
        meta = context.get((symbol, anchor), {})
        spot = _safe_float(r.get("spot_at_publish")) or meta.get("spot")
        realized_ret = meta.get(f"realized_{horizon}d")
        realized_price = None
        if spot is not None and realized_ret is not None:
            realized_price = float(spot) * (1.0 + float(realized_ret))
        base = {
            "symbol": symbol,
            "anchor": anchor,
            "horizon": horizon,
            "sector": meta.get("sector") or "UNKNOWN",
            "regime": cws._regime_bucket(anchor),
            "spot": spot,
            "realized_return": realized_ret,
            "realized_price": realized_price,
        }

        def add_row(model_version: str, quantiles: dict | None,
                    source_model_version: str | None = None) -> None:
            if not isinstance(quantiles, dict):
                return
            p50 = _safe_float(quantiles.get("p50"))
            implied = None
            if p50 is not None and spot not in (None, 0):
                implied = p50 / float(spot) - 1.0
            out.append({
                **base,
                "model_version": model_version,
                "source_model_version": source_model_version,
                "quantiles": {
                    k: _safe_float(quantiles.get(k))
                    for k in ("p10", "p25", "p50", "p75", "p90")
                    if quantiles.get(k) is not None
                },
                "implied_return": implied,
            })

        add_row(str(r.get("model_version")), payload.get("quantiles"))
        if include_source_notch:
            key = (symbol, anchor, horizon)
            if key not in seen_notch:
                seen_notch.add(key)
                add_row("notch_source", payload.get("source_quantiles"),
                        source_model_version=str(r.get("model_version")))
    return out


def _canonical_rank_overlay_rows(ledger_rows: list[dict[str, Any]],
                                 context: dict[tuple[str, str], dict[str, Any]]
                                 ) -> list[dict[str, Any]]:
    """Convert rank-only overlays into scorecard rows.

    Rank overlays do not publish a price distribution, so distribution and
    calibration metrics should stay empty. Their raw signal is still valid for
    rank-IC and top/bottom portfolio diagnostics.
    """
    out: list[dict[str, Any]] = []
    for r in ledger_rows:
        payload = _json_load(r.get("payload_json")) or {}
        symbol = str(r.get("symbol") or "").upper()
        anchor = str(r.get("run_ts"))[:10]
        horizon = int(r.get("horizon_days") or payload.get("horizon_days") or 0)
        meta = context.get((symbol, anchor), {})
        spot = _safe_float(r.get("spot_at_publish")) or meta.get("spot")
        realized_ret = meta.get(f"realized_{horizon}d")
        realized_price = None
        if spot is not None and realized_ret is not None:
            realized_price = float(spot) * (1.0 + float(realized_ret))
        signal = (
            _safe_float(payload.get("raw_signal"))
            if payload.get("raw_signal") is not None
            else _safe_float(payload.get("adjusted_signal"))
        )
        if signal is None:
            continue
        out.append({
            "symbol": symbol,
            "anchor": anchor,
            "horizon": horizon,
            "sector": (
                payload.get("sector")
                or meta.get("sector")
                or "UNKNOWN"
            ),
            "regime": cws._regime_bucket(anchor),
            "spot": spot,
            "realized_return": realized_ret,
            "realized_price": realized_price,
            "model_version": str(r.get("model_version")),
            "source_model_version": payload.get("source_model_version"),
            "forecast_kind": "rank_overlay",
            "quantiles": {},
            "implied_return": signal,
        })
    return out


def _scale_target_to_horizon(spot: float | None, target: float | None,
                             horizon: int) -> float | None:
    spot_f = _safe_float(spot)
    target_f = _safe_float(target)
    if spot_f in (None, 0) or target_f is None or target_f <= 0:
        return None
    frac = float(horizon) / 365.0
    return float(spot_f) * (1.0 + (float(target_f) / float(spot_f) - 1.0) * frac)


def _canonical_sell_side_target_rows(target_rows: list[dict[str, Any]],
                                     context: dict[tuple[str, str], dict[str, Any]],
                                     *,
                                     horizons: list[int]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in target_rows:
        symbol = str(r.get("symbol") or "").upper()
        anchor = str(r.get("anchor"))[:10]
        meta = context.get((symbol, anchor), {})
        spot = meta.get("spot")
        if spot is None:
            continue
        for horizon in horizons:
            q10 = _scale_target_to_horizon(spot, r.get("target_low"), horizon)
            q50 = _scale_target_to_horizon(spot, r.get("target_mean"), horizon)
            q90 = _scale_target_to_horizon(spot, r.get("target_high"), horizon)
            if q50 is None:
                continue
            realized_ret = meta.get(f"realized_{int(horizon)}d")
            realized_price = None
            if realized_ret is not None:
                realized_price = float(spot) * (1.0 + float(realized_ret))
            base = {
                "symbol": symbol,
                "anchor": anchor,
                "horizon": int(horizon),
                "sector": meta.get("sector") or "UNKNOWN",
                "regime": cws._regime_bucket(anchor),
                "spot": spot,
                "realized_return": realized_ret,
                "realized_price": realized_price,
                "source_model_version": str(r.get("source") or "sell_side_ratings"),
                "implied_return": q50 / float(spot) - 1.0,
            }
            out.append({
                **base,
                "model_version": SELL_SIDE_TARGET_MEAN_MODEL,
                "forecast_kind": "sell_side_target_mean",
                "quantiles": {"p50": q50},
            })
            if q10 is None or q90 is None or q10 >= q90:
                continue
            out.append({
                **base,
                "model_version": SELL_SIDE_TARGET_MODEL,
                "forecast_kind": "sell_side_target_spread",
                "quantiles": {"p10": q10, "p50": q50, "p90": q90},
            })
    return out


def _quantile_metric_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    metric_rows = []
    for r in rows:
        q = r.get("quantiles") or {}
        y = r.get("realized_price")
        spot = r.get("spot")
        rr = r.get("realized_return")
        p50 = q.get("p50")
        pit = None
        cdf = piecewise_cdf(q)
        if cdf is not None and y is not None:
            try:
                pit = cdf(float(y))
            except Exception:
                pit = None
        metric_rows.append({
            **r,
            "crps": crps_numeric(q, y),
            "pinball": avg_pinball(q, y),
            "pinball_p10": pinball_loss(0.10, q.get("p10"), y),
            "pinball_p50": pinball_loss(0.50, q.get("p50"), y),
            "pinball_p90": pinball_loss(0.90, q.get("p90"), y),
            "interval_score": interval_score(q.get("p10"), q.get("p90"), y),
            "coverage": coverage_hit(q.get("p10"), q.get("p90"), y),
            "signed_error": signed_error_pct(p50, spot, rr),
            "abs_error_pp": (
                abs(signed_error_pct(p50, spot, rr)) * 100.0
                if signed_error_pct(p50, spot, rr) is not None else None
            ),
            "pit": pit,
        })
    return metric_rows


def _cell_key(row: dict[str, Any]) -> tuple[str, str, int]:
    return (
        str(row.get("symbol") or "").upper(),
        str(row.get("anchor") or "")[:10],
        int(row.get("horizon") or 0),
    )


def _rank_percentiles(vals: list[float | None]) -> list[float | None]:
    indexed: list[tuple[float, int]] = []
    for i, v in enumerate(vals):
        fv = _safe_float(v)
        if fv is not None:
            indexed.append((fv, i))
    out: list[float | None] = [None] * len(vals)
    if not indexed:
        return out
    indexed.sort(key=lambda x: x[0])
    if len(indexed) == 1:
        out[indexed[0][1]] = 0.5
        return out
    n = len(indexed)
    j = 0
    while j < n:
        k = j
        while k + 1 < n and indexed[k + 1][0] == indexed[j][0]:
            k += 1
        pct = ((j + k) / 2.0) / float(n - 1)
        for m in range(j, k + 1):
            out[indexed[m][1]] = pct
        j = k + 1
    return out


def _build_sell_side_disagreement_rows(rows: list[dict[str, Any]],
                                       *,
                                       street_model: str = SELL_SIDE_TARGET_MODEL,
                                       min_anchor_n: int = 4) -> list[dict[str, Any]]:
    """Create rank-only rows for Dawo-minus-Street differentiated signal.

    For each model with cells overlapping the sell-side target spread, convert
    both signals into within-anchor rank percentiles and score the difference.
    Positive values mean "Dawo ranks this name higher than Street does."
    """
    by_horizon_anchor_model: dict[tuple[int, str, str], dict[tuple[str, str, int], dict[str, Any]]] = defaultdict(dict)
    for r in rows:
        model = str(r.get("model_version") or "")
        if not model or model.endswith(SELL_SIDE_DISAGREEMENT_SUFFIX):
            continue
        if r.get("implied_return") is None:
            continue
        key = _cell_key(r)
        by_horizon_anchor_model[(key[2], key[1], model)][key] = r

    out: list[dict[str, Any]] = []
    groups = sorted({(h, a) for h, a, _m in by_horizon_anchor_model})
    for horizon, anchor in groups:
        street = by_horizon_anchor_model.get((horizon, anchor, street_model), {})
        if len(street) < min_anchor_n:
            continue
        for h, a, model in sorted(by_horizon_anchor_model):
            if h != horizon or a != anchor or model in SELL_SIDE_MODELS:
                continue
            model_rows = by_horizon_anchor_model[(h, a, model)]
            common = sorted(set(model_rows) & set(street))
            if len(common) < min_anchor_n:
                continue
            left_pcts = _rank_percentiles([
                model_rows[k].get("implied_return") for k in common
            ])
            street_pcts = _rank_percentiles([
                street[k].get("implied_return") for k in common
            ])
            for key, lp, sp in zip(common, left_pcts, street_pcts):
                if lp is None or sp is None:
                    continue
                src = model_rows[key]
                out.append({
                    **src,
                    "model_version": f"{model}{SELL_SIDE_DISAGREEMENT_SUFFIX}",
                    "source_model_version": model,
                    "forecast_kind": "sell_side_rank_disagreement",
                    "quantiles": {},
                    "implied_return": float(lp) - float(sp),
                    "sell_side_rank_percentile": sp,
                    "dawo_rank_percentile": lp,
                })
    return out


def _pit_ks(pits: list[float | None]) -> float | None:
    vals = sorted(float(x) for x in pits if x is not None and math.isfinite(float(x)))
    n = len(vals)
    if n == 0:
        return None
    d = 0.0
    for i, x in enumerate(vals, start=1):
        d = max(d, abs(i / n - x), abs((i - 1) / n - x))
    return d


def _pit_buckets(pits: list[float | None], n_buckets: int = 10) -> list[int]:
    out = [0 for _ in range(n_buckets)]
    for p in pits:
        if p is None:
            continue
        idx = min(n_buckets - 1, max(0, int(float(p) * n_buckets)))
        out[idx] += 1
    return out


def _rank_ic_by_anchor(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_anchor: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_anchor[r["anchor"]].append(r)
    per_anchor = []
    for anchor, ar in sorted(by_anchor.items()):
        pairs = [
            (r.get("implied_return"), r.get("realized_return"))
            for r in ar
            if r.get("implied_return") is not None and r.get("realized_return") is not None
        ]
        ic = _spearman([p[0] for p in pairs], [p[1] for p in pairs]) if len(pairs) >= 2 else None
        per_anchor.append({"anchor": anchor, "n": len(pairs), "rank_ic": ic})
    return {
        "pooled_rank_ic": _mean([x["rank_ic"] for x in per_anchor]),
        "per_anchor": per_anchor,
        "sign_test": _sign_test([x["rank_ic"] for x in per_anchor]),
    }


def _sector_neutral_ic(rows: list[dict[str, Any]]) -> float | None:
    by_anchor: dict[str, list[dict[str, Any]]] = defaultdict(list)
    per_anchor = []
    for r in rows:
        by_anchor[r["anchor"]].append(r)
    for _anchor, ar in sorted(by_anchor.items()):
        by_sector: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in ar:
            if r.get("implied_return") is not None and r.get("realized_return") is not None:
                by_sector[str(r.get("sector") or "UNKNOWN")].append(r)
        residual_pairs = []
        for sr in by_sector.values():
            if len(sr) < 2:
                continue
            mx = _mean([x["implied_return"] for x in sr])
            my = _mean([x["realized_return"] for x in sr])
            if mx is None or my is None:
                continue
            residual_pairs.extend([
                (float(x["implied_return"]) - mx, float(x["realized_return"]) - my)
                for x in sr
            ])
        if len(residual_pairs) >= 2:
            per_anchor.append(_spearman(
                [p[0] for p in residual_pairs], [p[1] for p in residual_pairs]))
    return _mean(per_anchor)


def _bucket_spread(rows: list[dict[str, Any]], *,
                   top_frac: float = 0.20) -> dict[str, Any]:
    by_anchor: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if r.get("implied_return") is not None and r.get("realized_return") is not None:
            by_anchor[r["anchor"]].append(r)
    per_anchor = []
    top_sets: list[set[str]] = []
    for anchor, ar in sorted(by_anchor.items()):
        ar = sorted(ar, key=lambda x: float(x["implied_return"]))
        if len(ar) < 4:
            continue
        k = max(1, int(round(len(ar) * top_frac)))
        bottom = ar[:k]
        top = ar[-k:]
        top_ret = _mean([r["realized_return"] for r in top])
        bot_ret = _mean([r["realized_return"] for r in bottom])
        spread = None if top_ret is None or bot_ret is None else top_ret - bot_ret
        median_realized = _mean([r["realized_return"] for r in ar])
        hit = None
        if median_realized is not None:
            hit = _mean([1.0 if float(r["realized_return"]) > median_realized else 0.0 for r in top])
        top_set = {r["symbol"] for r in top}
        top_sets.append(top_set)
        per_anchor.append({
            "anchor": anchor,
            "n": len(ar),
            "k": k,
            "top_return": top_ret,
            "bottom_return": bot_ret,
            "top_bottom_spread": spread,
            "top_hit_rate_vs_anchor_median": hit,
            "top_symbols": sorted(top_set),
        })
    turnover = None
    if len(top_sets) >= 2:
        changes = []
        for a, b in zip(top_sets, top_sets[1:]):
            denom = len(a | b)
            if denom:
                changes.append(1.0 - len(a & b) / denom)
        turnover = _mean(changes)
    spreads = [x["top_bottom_spread"] for x in per_anchor]
    mean_spread = _mean(spreads)
    sd_spread = _stdev(spreads)
    sharpe_like = None
    if mean_spread is not None and sd_spread not in (None, 0):
        sharpe_like = mean_spread / sd_spread
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    for s in [x for x in spreads if x is not None]:
        equity *= (1.0 + float(s))
        peak = max(peak, equity)
        max_dd = min(max_dd, equity / peak - 1.0)
    return {
        "per_anchor": per_anchor,
        "top_return_mean": _mean([x["top_return"] for x in per_anchor]),
        "bottom_return_mean": _mean([x["bottom_return"] for x in per_anchor]),
        "top_bottom_spread_mean": mean_spread,
        "top_hit_rate_mean": _mean([x["top_hit_rate_vs_anchor_median"] for x in per_anchor]),
        "spread_sharpe_like": sharpe_like,
        "max_drawdown_on_spread_path": max_dd if per_anchor else None,
        "turnover_jaccard": turnover,
    }


def _summarize_model(rows: list[dict[str, Any]], *,
                     baseline_metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    n = len(rows)
    distribution = {
        "n": n,
        "crps_mean": _mean([r["crps"] for r in rows]),
        "pinball_mean": _mean([r["pinball"] for r in rows]),
        "pinball_p10_mean": _mean([r["pinball_p10"] for r in rows]),
        "pinball_p50_mean": _mean([r["pinball_p50"] for r in rows]),
        "pinball_p90_mean": _mean([r["pinball_p90"] for r in rows]),
        "interval_score_mean": _mean([r["interval_score"] for r in rows]),
        "abs_p50_error_pp_mean": _mean([r["abs_error_pp"] for r in rows]),
        "signed_p50_error_pp_mean": (
            _mean([r["signed_error"] for r in rows]) * 100.0
            if _mean([r["signed_error"] for r in rows]) is not None else None
        ),
    }
    if baseline_metrics:
        bdist = baseline_metrics.get("distribution", {})
        distribution["crps_skill_vs_baseline"] = (
            -_ratio_delta(distribution["crps_mean"], bdist.get("crps_mean"))
            if _ratio_delta(distribution["crps_mean"], bdist.get("crps_mean")) is not None
            else None
        )
        distribution["interval_score_delta_vs_baseline"] = _ratio_delta(
            distribution["interval_score_mean"], bdist.get("interval_score_mean"))

    calibration = {
        "coverage_p10_p90": _mean([
            1.0 if r["coverage"] is True else 0.0
            for r in rows if r["coverage"] is not None
        ]),
        "pit_ks": _pit_ks([r["pit"] for r in rows]),
        "pit_buckets_decile": _pit_buckets([r["pit"] for r in rows], 10),
        "coverage_by_regime": {},
        "coverage_by_sector": {},
    }
    for key in ("regime", "sector"):
        by: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            by[str(r.get(key) or "UNKNOWN")].append(r)
        out_key = f"coverage_by_{key}"
        calibration[out_key] = {
            k: _mean([1.0 if x["coverage"] is True else 0.0
                      for x in vals if x["coverage"] is not None])
            for k, vals in sorted(by.items())
        }

    ranking = _rank_ic_by_anchor(rows)
    ranking["sector_neutral_rank_ic"] = _sector_neutral_ic(rows)
    ranking["top_bottom"] = _bucket_spread(rows)

    economic = {
        "long_top_quintile_return_mean": ranking["top_bottom"]["top_return_mean"],
        "long_short_top_bottom_return_mean": ranking["top_bottom"]["top_bottom_spread_mean"],
        "spread_sharpe_like_by_anchor": ranking["top_bottom"]["spread_sharpe_like"],
        "max_drawdown_on_spread_path": ranking["top_bottom"]["max_drawdown_on_spread_path"],
        "turnover_jaccard": ranking["top_bottom"]["turnover_jaccard"],
    }

    return {
        "distribution": distribution,
        "calibration": calibration,
        "ranking": ranking,
        "economic": economic,
    }


def _metric_delta(value: float | None, baseline: float | None) -> float | None:
    if value is None or baseline is None:
        return None
    return float(value) - float(baseline)


def _overlap_panels(metric_rows: list[dict[str, Any]], *,
                    street_model: str = SELL_SIDE_TARGET_MODEL) -> dict[str, Any]:
    by_horizon_model: dict[int, dict[str, dict[tuple[str, str, int], dict[str, Any]]]] = defaultdict(lambda: defaultdict(dict))
    for r in metric_rows:
        by_horizon_model[int(r["horizon"])][str(r["model_version"])][_cell_key(r)] = r

    out: dict[str, Any] = {}
    for horizon, by_model in sorted(by_horizon_model.items()):
        street = by_model.get(street_model, {})
        if not street:
            continue
        models = {}
        for model, keyed in sorted(by_model.items()):
            if model in SELL_SIDE_MODELS:
                continue
            common = sorted(set(keyed) & set(street))
            if not common:
                continue
            model_summary = _summarize_model([keyed[k] for k in common])
            street_summary = _summarize_model([street[k] for k in common])
            m_crps = model_summary["distribution"].get("crps_mean")
            s_crps = street_summary["distribution"].get("crps_mean")
            m_rank = model_summary["ranking"].get("pooled_rank_ic")
            s_rank = street_summary["ranking"].get("pooled_rank_ic")
            m_dist = model_summary["distribution"]
            s_dist = street_summary["distribution"]
            m_cal = model_summary["calibration"]
            s_cal = street_summary["calibration"]
            models[model] = {
                "n_overlap": len(common),
                "anchors": sorted({k[1] for k in common}),
                "model": model_summary,
                "sell_side": street_summary,
                "delta_vs_sell_side": {
                    "crps": _metric_delta(m_crps, s_crps),
                    "crps_pct": _ratio_delta(m_crps, s_crps),
                    "abs_p50_error_pp": _metric_delta(
                        m_dist.get("abs_p50_error_pp_mean"),
                        s_dist.get("abs_p50_error_pp_mean"),
                    ),
                    "signed_p50_error_pp": _metric_delta(
                        m_dist.get("signed_p50_error_pp_mean"),
                        s_dist.get("signed_p50_error_pp_mean"),
                    ),
                    "coverage_p10_p90": _metric_delta(
                        m_cal.get("coverage_p10_p90"),
                        s_cal.get("coverage_p10_p90"),
                    ),
                    "interval_score": _metric_delta(
                        m_dist.get("interval_score_mean"),
                        s_dist.get("interval_score_mean"),
                    ),
                    "rank_ic": _metric_delta(m_rank, s_rank),
                    "top_bottom_spread": _metric_delta(
                        model_summary["economic"].get("long_short_top_bottom_return_mean"),
                        street_summary["economic"].get("long_short_top_bottom_return_mean"),
                    ),
                },
            }
        out[str(horizon)] = {"street_model": street_model, "models": models}
    return out


def score_rows(rows: list[dict[str, Any]], *,
               baseline_model: str = "notch_source") -> dict[str, Any]:
    rows = [*rows, *_build_sell_side_disagreement_rows(rows)]
    metric_rows = _quantile_metric_rows(rows)
    by_horizon_model: dict[int, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for r in metric_rows:
        by_horizon_model[int(r["horizon"])][str(r["model_version"])].append(r)

    by_horizon = {}
    for horizon, by_model in sorted(by_horizon_model.items()):
        baseline_summary = None
        if baseline_model in by_model:
            baseline_summary = _summarize_model(by_model[baseline_model])
        model_summaries = {}
        for model, mr in sorted(by_model.items()):
            base = baseline_summary if model != baseline_model else None
            model_summaries[model] = _summarize_model(mr, baseline_metrics=base)
        by_horizon[str(horizon)] = {
            "models": model_summaries,
            "baseline_model": baseline_model if baseline_model in by_model else None,
        }
    street_overlap = _overlap_panels(
        metric_rows, street_model=SELL_SIDE_TARGET_MODEL)
    street_mean_overlap = _overlap_panels(
        metric_rows, street_model=SELL_SIDE_TARGET_MEAN_MODEL)
    return {
        "ok": True,
        "version": "model_scorecard:v1",
        "n_rows": len(rows),
        "by_horizon": by_horizon,
        "sell_side_overlap": street_overlap,
        "street_overlap_price_target_scorecard": street_overlap,
        "sell_side_mean_overlap": street_mean_overlap,
        "street_mean_price_target_scorecard": street_mean_overlap,
    }


def run(*, model_versions: list[str] | None = None,
        rank_overlay_models: list[str] | None = None,
        anchors: list[str] | None = None,
        horizons: list[int] | None = None,
        region: str = DEFAULT_REGION,
        include_sell_side_targets: bool = True,
        include_source_notch: bool = True,
        baseline_model: str = "notch_source") -> dict[str, Any]:
    model_versions = model_versions or list(DEFAULT_MODELS)
    rank_overlay_models = (
        list(DEFAULT_RANK_OVERLAY_MODELS)
        if rank_overlay_models is None
        else rank_overlay_models
    )
    anchors = anchors or list(DEFAULT_ANCHORS)
    horizons = horizons or list(DEFAULT_HORIZONS)
    with get_engine().connect() as conn:
        ledger_rows = _load_ledger_rows(
            conn,
            model_versions=model_versions,
            anchors=anchors,
            horizons=horizons,
            region=region,
        )
        rank_overlay_rows = _load_ledger_rows(
            conn,
            model_versions=rank_overlay_models,
            anchors=anchors,
            horizons=horizons,
            region=region,
            object_type="rank_overlay",
        ) if rank_overlay_models else []
        symbols = sorted({
            str(r["symbol"]).upper()
            for r in [*ledger_rows, *rank_overlay_rows]
        })
        context = _load_context_meta(
            conn, symbols=symbols, anchors=anchors, region=region)
        sell_side_target_rows = (
            _load_sell_side_target_rows(
                conn, symbols=symbols, anchors=anchors, region=region)
            if include_sell_side_targets else []
        )
    rows = _canonical_rows(
        ledger_rows, context, include_source_notch=include_source_notch)
    rows.extend(_canonical_rank_overlay_rows(rank_overlay_rows, context))
    rows.extend(_canonical_sell_side_target_rows(
        sell_side_target_rows, context, horizons=horizons))
    res = score_rows(rows, baseline_model=baseline_model)
    res.update({
        "region": region,
        "model_versions": model_versions,
        "rank_overlay_models": rank_overlay_models,
        "anchors": anchors,
        "horizons": horizons,
        "include_source_notch": include_source_notch,
        "include_sell_side_targets": include_sell_side_targets,
        "canonical_rows": len(rows),
        "ledger_rows": len(ledger_rows),
        "rank_overlay_rows": len(rank_overlay_rows),
        "sell_side_target_rows": len(sell_side_target_rows),
    })
    return res


def _fmt(v: Any, digits: int = 4) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:.{digits}f}"
    return str(v)


def markdown_summary(scorecard: dict[str, Any]) -> str:
    lines = [
        "# Model Scorecard",
        "",
        f"Rows: ledger={scorecard.get('ledger_rows')}, canonical={scorecard.get('canonical_rows')}",
        f"Rank overlays: {scorecard.get('rank_overlay_rows', 0)}",
        f"Sell-side target vintages: {scorecard.get('sell_side_target_rows', 0)}",
        "",
    ]
    for horizon, hd in sorted(scorecard.get("by_horizon", {}).items()):
        lines += [f"## Horizon {horizon}d", ""]
        lines.append("| Model | N | CRPS | CRPS skill vs baseline | Coverage | Rank IC | Sector-neutral IC | Top-bottom spread |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
        for model, ms in sorted(hd.get("models", {}).items()):
            dist = ms.get("distribution", {})
            cal = ms.get("calibration", {})
            rank = ms.get("ranking", {})
            econ = ms.get("economic", {})
            lines.append(
                f"| {model} | {_fmt(dist.get('n'), 0)} | "
                f"{_fmt(dist.get('crps_mean'), 3)} | "
                f"{_fmt(dist.get('crps_skill_vs_baseline'), 4)} | "
                f"{_fmt(cal.get('coverage_p10_p90'), 3)} | "
                f"{_fmt(rank.get('pooled_rank_ic'), 4)} | "
                f"{_fmt(rank.get('sector_neutral_rank_ic'), 4)} | "
                f"{_fmt(econ.get('long_short_top_bottom_return_mean'), 4)} |"
            )
        lines.append("")
    def append_overlap_section(title: str, overlap: dict[str, Any]) -> None:
        if not overlap:
            return
        lines.extend([f"## {title}", ""])
        lines.append("| Horizon | Model | N | Model CRPS | Street CRPS | CRPS Δ% | Model Abs P50 Err | Street Abs P50 Err | Model Bias | Street Bias | Model Coverage | Street Coverage | Model Interval | Street Interval | Model Rank IC | Street Rank IC | Rank IC Δ | Model Spread | Street Spread |")
        lines.append("|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for horizon, hd in sorted(overlap.items()):
            for model, cmp in sorted((hd.get("models") or {}).items()):
                ms = cmp.get("model", {})
                ss = cmp.get("sell_side", {})
                delta = cmp.get("delta_vs_sell_side", {})
                md = ms.get("distribution", {})
                sd = ss.get("distribution", {})
                mc = ms.get("calibration", {})
                sc = ss.get("calibration", {})
                mr = ms.get("ranking", {})
                sr = ss.get("ranking", {})
                me = ms.get("economic", {})
                se = ss.get("economic", {})
                lines.append(
                    f"| {horizon} | {model} | {_fmt(cmp.get('n_overlap'), 0)} | "
                    f"{_fmt(md.get('crps_mean'), 3)} | {_fmt(sd.get('crps_mean'), 3)} | "
                    f"{_fmt(delta.get('crps_pct'), 4)} | "
                    f"{_fmt(md.get('abs_p50_error_pp_mean'), 2)} | "
                    f"{_fmt(sd.get('abs_p50_error_pp_mean'), 2)} | "
                    f"{_fmt(md.get('signed_p50_error_pp_mean'), 2)} | "
                    f"{_fmt(sd.get('signed_p50_error_pp_mean'), 2)} | "
                    f"{_fmt(mc.get('coverage_p10_p90'), 3)} | "
                    f"{_fmt(sc.get('coverage_p10_p90'), 3)} | "
                    f"{_fmt(md.get('interval_score_mean'), 3)} | "
                    f"{_fmt(sd.get('interval_score_mean'), 3)} | "
                    f"{_fmt(mr.get('pooled_rank_ic'), 4)} | {_fmt(sr.get('pooled_rank_ic'), 4)} | "
                    f"{_fmt(delta.get('rank_ic'), 4)} | "
                    f"{_fmt(me.get('long_short_top_bottom_return_mean'), 4)} | "
                    f"{_fmt(se.get('long_short_top_bottom_return_mean'), 4)} |"
                )
        lines.append("")

    append_overlap_section(
        "Street-Overlap Price-Target Scorecard",
        scorecard.get("street_overlap_price_target_scorecard")
        or scorecard.get("sell_side_overlap")
        or {},
    )
    append_overlap_section(
        "Street-Mean Price-Target Scorecard",
        scorecard.get("street_mean_price_target_scorecard")
        or scorecard.get("sell_side_mean_overlap")
        or {},
    )
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-versions", default=",".join(DEFAULT_MODELS))
    ap.add_argument("--rank-overlay-models", default=",".join(DEFAULT_RANK_OVERLAY_MODELS))
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--baseline-model", default="notch_source")
    ap.add_argument("--no-source-notch", action="store_true")
    ap.add_argument("--no-sell-side-targets", action="store_true")
    ap.add_argument("--json-out")
    ap.add_argument("--md-out")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = run(
        model_versions=_csv(args.model_versions, DEFAULT_MODELS),
        rank_overlay_models=_csv(args.rank_overlay_models, DEFAULT_RANK_OVERLAY_MODELS),
        anchors=_csv(args.anchors, DEFAULT_ANCHORS),
        horizons=_int_csv(args.horizons, DEFAULT_HORIZONS),
        region=args.region,
        include_sell_side_targets=not args.no_sell_side_targets,
        include_source_notch=not args.no_source_notch,
        baseline_model=args.baseline_model,
    )
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(res, indent=2, sort_keys=True, default=str))
    if args.md_out:
        Path(args.md_out).write_text(markdown_summary(res))
    if args.json:
        print(json.dumps(res, indent=2, sort_keys=True, default=str))
    else:
        print(markdown_summary(res))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
