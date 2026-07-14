# app/evals/v4_operating_bridge_diagnostics.py
"""Cell-level diagnostics for the V4 operating-model bridge.

The operating bridge failed fixed/LOO promotion. This module explains where the
translation breaks by comparing, per cached SOTA packet:

* calibrated V4 center
* analyst-authored packet center
* analyst-authored method-aware center
* deterministic operating-model center and method prices
* sell-side target center
* realized outcome

No LLM calls and no ledger writes are made.
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from typing import Any

from ..db import get_engine
from . import model_scorecard as scorecard
from . import v4_assumption_valuation as v4
from . import v4_method_bridge_validation as mb
from . import v4_operating_model_bridge as omb
from . import v4_sota_hybrid_validation as hybrid
from .backtest_scoring import coverage_hit, crps_numeric, signed_error_pct
from .rank_ic_probe import _spearman


DEFAULT_REGION = "us"
DEFAULT_ANCHORS = omb.DEFAULT_ANCHORS
DEFAULT_HORIZONS = omb.DEFAULT_HORIZONS
DEFAULT_SOURCES = ("a1", "a2")
DEFAULT_POLICIES = (
    "sector_rules",
    "native_methods",
    "dcf_comps",
    "balanced",
    "repaired_sector_rules",
    "repaired_dcf_comps",
    "repaired_balanced",
    "staged_dcf_only",
    "repaired_ev_sales_only",
)


def _csv(value: str | None, default: tuple[str, ...] = ()) -> list[str]:
    if not value:
        return list(default)
    return [x.strip() for x in value.split(",") if x.strip()]


def _int_csv(value: str | None, default: tuple[int, ...]) -> list[int]:
    return [int(x) for x in _csv(value)] if value else list(default)


def _safe_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _json_load(value: Any) -> Any:
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value))
    except Exception:
        return None


def _mean(values: list[float | None]) -> float | None:
    vals = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    return sum(vals) / len(vals) if vals else None


def _median(values: list[float | None]) -> float | None:
    vals = sorted(float(v) for v in values if v is not None and math.isfinite(float(v)))
    if not vals:
        return None
    n = len(vals)
    mid = n // 2
    if n % 2:
        return vals[mid]
    return (vals[mid - 1] + vals[mid]) / 2.0


def _price_return(price: float | None, spot: float | None) -> float | None:
    if price is None or spot in (None, 0):
        return None
    return float(price) / float(spot) - 1.0


def _q_p50(q: dict[str, Any] | None) -> float | None:
    if not isinstance(q, dict):
        return None
    return _safe_float(q.get("p50"))


def _metric_payload(q: dict[str, Any] | None, *, spot: float | None,
                    realized_return: float | None) -> dict[str, Any]:
    p50 = _q_p50(q)
    realized_price = (
        float(spot) * (1.0 + float(realized_return))
        if spot is not None and realized_return is not None else None
    )
    return {
        "p50": p50,
        "implied_return": _price_return(p50, spot),
        "signed_error": signed_error_pct(p50, spot, realized_return),
        "abs_error_pp": (
            abs(signed_error_pct(p50, spot, realized_return)) * 100.0
            if signed_error_pct(p50, spot, realized_return) is not None else None
        ),
        "crps": crps_numeric(q, realized_price),
        "coverage": coverage_hit(
            _safe_float((q or {}).get("p10")),
            _safe_float((q or {}).get("p90")),
            realized_price,
        ),
    }


def _weighted_quantile(points: list[tuple[float, float]], q: float) -> float | None:
    if not points:
        return None
    threshold = max(0.0, min(1.0, float(q)))
    cumulative = 0.0
    for price, probability in sorted(points, key=lambda x: x[0]):
        cumulative += probability
        if cumulative >= threshold:
            return price
    return sorted(points, key=lambda x: x[0])[-1][0]


def _weighted_stats(points: list[tuple[float, float]]) -> dict[str, Any]:
    if not points:
        return {}
    denom = sum(w for _p, w in points)
    if denom <= 0:
        return {}
    normalized = [(p, w / denom) for p, w in points]
    return {
        "mean": sum(p * w for p, w in normalized),
        "p10": _weighted_quantile(normalized, 0.10),
        "p50": _weighted_quantile(normalized, 0.50),
        "p90": _weighted_quantile(normalized, 0.90),
        "n": len(normalized),
    }


def _authored_method_stats(packet: dict[str, Any]) -> dict[str, Any]:
    scenarios = v4.normalize_probabilities(packet.get("scenarios") or [])
    out: dict[str, list[tuple[float, float]]] = defaultdict(list)
    direct: list[tuple[float, float]] = []
    for scenario in scenarios:
        prob = float(scenario.get("probability") or 0.0)
        direct_price = _safe_float(scenario.get("price"))
        if direct_price is not None and direct_price > 0:
            direct.append((direct_price, prob))
        by_method = scenario.get("price_by_method")
        if not isinstance(by_method, dict):
            continue
        for method, price in by_method.items():
            p = _safe_float(price)
            if p is not None and p > 0:
                out[str(method)].append((p, prob))
    stats = {method: _weighted_stats(points) for method, points in sorted(out.items())}
    if direct:
        stats["direct"] = _weighted_stats(direct)
    return stats


def _operating_method_stats(priced_scenarios: list[dict[str, Any]] | None) -> dict[str, Any]:
    out: dict[str, list[tuple[float, float]]] = defaultdict(list)
    if not isinstance(priced_scenarios, list):
        return {}
    for scenario in priced_scenarios:
        if not isinstance(scenario, dict):
            continue
        prob = _safe_float(scenario.get("probability")) or 0.0
        method_prices = scenario.get("method_prices")
        if not isinstance(method_prices, dict):
            continue
        for method, price in method_prices.items():
            p = _safe_float(price)
            if p is not None and p > 0:
                out[str(method)].append((p, prob))
    return {method: _weighted_stats(points) for method, points in sorted(out.items())}


def _load_street_map(
    rows: list[dict[str, Any]],
    context: dict[tuple[str, str], dict[str, Any]],
    horizons: list[int],
) -> dict[tuple[str, str, int], dict[str, float]]:
    out: dict[tuple[str, str, int], dict[str, float]] = {}
    for row in rows:
        symbol = str(row.get("symbol") or "").upper()
        anchor = str(row.get("anchor"))[:10]
        spot = (context.get((symbol, anchor)) or {}).get("spot")
        if spot is None:
            continue
        for horizon in horizons:
            low = scorecard._scale_target_to_horizon(spot, row.get("target_low"), int(horizon))
            mean = scorecard._scale_target_to_horizon(spot, row.get("target_mean"), int(horizon))
            high = scorecard._scale_target_to_horizon(spot, row.get("target_high"), int(horizon))
            out[(symbol, anchor, int(horizon))] = {
                "p10": low,
                "p50": mean,
                "p90": high,
            }
    return out


def _summarize_rows(rows: list[dict[str, Any]], *, group_keys: tuple[str, ...]) -> list[dict[str, Any]]:
    grouped: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[tuple(row.get(k) for k in group_keys)].append(row)
    out = []
    for key, vals in sorted(grouped.items(), key=lambda item: tuple(str(x) for x in item[0])):
        rank_pairs = [
            (r.get("operating_implied_return"), r.get("realized_return"))
            for r in vals
            if r.get("operating_implied_return") is not None
            and r.get("realized_return") is not None
        ]
        row = {k: v for k, v in zip(group_keys, key)}
        row.update({
            "n": len(vals),
            "mean_abs_error_pp": _mean([r.get("operating_abs_error_pp") for r in vals]),
            "median_abs_error_pp": _median([r.get("operating_abs_error_pp") for r in vals]),
            "mean_signed_error_pp": (
                _mean([r.get("operating_signed_error") for r in vals]) * 100.0
                if _mean([r.get("operating_signed_error") for r in vals]) is not None else None
            ),
            "mean_crps": _mean([r.get("operating_crps") for r in vals]),
            "coverage": _mean([
                1.0 if r.get("operating_coverage") is True else 0.0
                for r in vals if r.get("operating_coverage") is not None
            ]),
            "rank_ic": (
                _spearman(
                    [p[0] for p in rank_pairs],
                    [p[1] for p in rank_pairs],
                )
                if len(rank_pairs) >= 2 else None
            ),
            "mean_delta_vs_calibrated_return": _mean([
                r.get("operating_minus_calibrated_return") for r in vals
            ]),
            "mean_delta_vs_authored_return": _mean([
                r.get("operating_minus_authored_return") for r in vals
            ]),
            "mean_delta_vs_street_return": _mean([
                r.get("operating_minus_street_return") for r in vals
            ]),
        })
        out.append(row)
    return out


def _summarize_method_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[(row.get("horizon"), row.get("source"), row.get("method"))].append(row)
    out = []
    for (horizon, source, method), vals in sorted(grouped.items()):
        out.append({
            "horizon": horizon,
            "source": source,
            "method": method,
            "n": len(vals),
            "mean_abs_error_pp": _mean([v.get("abs_error_pp") for v in vals]),
            "median_abs_error_pp": _median([v.get("abs_error_pp") for v in vals]),
            "mean_signed_error_pp": (
                _mean([v.get("signed_error") for v in vals]) * 100.0
                if _mean([v.get("signed_error") for v in vals]) is not None else None
            ),
            "mean_delta_vs_authored_comps_return": _mean([
                v.get("minus_authored_comps_return") for v in vals
            ]),
            "mean_delta_vs_authored_dcf_return": _mean([
                v.get("minus_authored_dcf_return") for v in vals
            ]),
        })
    return out


def run(
    *,
    anchors: list[str],
    horizons: list[int],
    region: str = DEFAULT_REGION,
    sources_filter: list[str] | None = None,
    policies: list[str] | None = None,
    top_n: int = 25,
) -> dict[str, Any]:
    sources_filter = sources_filter or list(DEFAULT_SOURCES)
    policies = policies or list(DEFAULT_POLICIES)
    with get_engine().connect() as conn:
        sources = hybrid._load_source_rows(
            conn, anchors=anchors, horizons=horizons, region=region)
        packets = mb._load_packet_rows(
            conn, anchors=anchors, horizons=horizons, region=region)
        symbols = hybrid._symbols_from_sources(sources)
        context = scorecard._load_context_meta(
            conn, symbols=symbols, anchors=anchors, region=region)
        sell_side_rows = hybrid._load_sell_side_rows(
            conn, symbols=symbols, anchors=anchors, region=region)
        street = _load_street_map(sell_side_rows, context, horizons)
        snapshots = omb._build_operating_snapshots(
            conn, sources=sources, context=context, anchors=anchors)

    diagnostics: list[dict[str, Any]] = []
    method_rows: list[dict[str, Any]] = []
    cal_rows = sources.get("calibrated") or {}
    for key, cal_row in sorted(cal_rows.items()):
        symbol, anchor, horizon = key
        meta = context.get((symbol, anchor)) or {}
        spot = _safe_float(cal_row.get("spot_at_publish")) or _safe_float(meta.get("spot"))
        realized_return = _safe_float(meta.get(f"realized_{int(horizon)}d"))
        if spot is None:
            continue
        cal_q = hybrid._q(cal_row)
        calibrated = _metric_payload(cal_q, spot=spot, realized_return=realized_return)
        street_q = street.get(key)
        street_metrics = _metric_payload(street_q, spot=spot, realized_return=realized_return)
        for source in sources_filter:
            packet_row = (packets.get(source) or {}).get(key)
            if not packet_row:
                continue
            packet = _json_load(packet_row.get("packet_json"))
            if not isinstance(packet, dict):
                continue
            authored = v4.price_assumption_packet(
                packet,
                spot=spot,
                street_target=((packet.get("street_implied") or {}).get("target_mean")
                               if isinstance(packet.get("street_implied"), dict) else None),
            )
            authored_q = authored.get("quantiles") if authored.get("ok") else None
            authored_metrics = _metric_payload(
                authored_q, spot=spot, realized_return=realized_return)
            authored_dcf_comps = mb._method_quantiles(
                packet_row=packet_row, spot=spot, policy="dcf_comps")
            authored_method_metrics = _metric_payload(
                (authored_dcf_comps or {}).get("quantiles"),
                spot=spot,
                realized_return=realized_return,
            )
            authored_methods = _authored_method_stats(packet)
            for policy in policies:
                snapshot = snapshots.get((symbol, anchor))
                if not snapshot:
                    continue
                operating = omb.operating_quantiles(
                    packet_row=packet_row,
                    snapshot=snapshot,
                    policy=policy,
                )
                if not operating:
                    continue
                operating_q = operating.get("quantiles") or {}
                operating_metrics = _metric_payload(
                    operating_q, spot=spot, realized_return=realized_return)
                operating_methods = _operating_method_stats(
                    operating.get("priced_scenarios"))
                diagnostics.append({
                    "symbol": symbol,
                    "anchor": anchor,
                    "horizon": int(horizon),
                    "sector": meta.get("sector") or snapshot.get("sector") or "UNKNOWN",
                    "source": source,
                    "policy": policy,
                    "spot": spot,
                    "realized_return": realized_return,
                    "realized_price": (
                        spot * (1.0 + realized_return)
                        if realized_return is not None else None
                    ),
                    "calibrated_p50": calibrated.get("p50"),
                    "calibrated_implied_return": calibrated.get("implied_return"),
                    "authored_p50": authored_metrics.get("p50"),
                    "authored_implied_return": authored_metrics.get("implied_return"),
                    "authored_method_p50": authored_method_metrics.get("p50"),
                    "authored_method_implied_return": authored_method_metrics.get("implied_return"),
                    "street_p50": street_metrics.get("p50"),
                    "street_implied_return": street_metrics.get("implied_return"),
                    "operating_p50": operating_metrics.get("p50"),
                    "operating_implied_return": operating_metrics.get("implied_return"),
                    "operating_signed_error": operating_metrics.get("signed_error"),
                    "operating_abs_error_pp": operating_metrics.get("abs_error_pp"),
                    "operating_crps": operating_metrics.get("crps"),
                    "operating_coverage": operating_metrics.get("coverage"),
                    "operating_minus_calibrated_return": (
                        operating_metrics.get("implied_return") - calibrated.get("implied_return")
                        if operating_metrics.get("implied_return") is not None
                        and calibrated.get("implied_return") is not None else None
                    ),
                    "operating_minus_authored_return": (
                        operating_metrics.get("implied_return") - authored_metrics.get("implied_return")
                        if operating_metrics.get("implied_return") is not None
                        and authored_metrics.get("implied_return") is not None else None
                    ),
                    "operating_minus_authored_method_return": (
                        operating_metrics.get("implied_return") - authored_method_metrics.get("implied_return")
                        if operating_metrics.get("implied_return") is not None
                        and authored_method_metrics.get("implied_return") is not None else None
                    ),
                    "operating_minus_street_return": (
                        operating_metrics.get("implied_return") - street_metrics.get("implied_return")
                        if operating_metrics.get("implied_return") is not None
                        and street_metrics.get("implied_return") is not None else None
                    ),
                    "method_weights": operating.get("method_weights"),
                    "operating_methods": operating_methods,
                    "authored_methods": authored_methods,
                })
                authored_comps_return = _price_return(
                    ((authored_methods.get("comps") or {}).get("p50")),
                    spot,
                )
                authored_dcf_return = _price_return(
                    ((authored_methods.get("dcf") or {}).get("p50")),
                    spot,
                )
                for method, stats in operating_methods.items():
                    method_p50 = _safe_float(stats.get("p50"))
                    method_return = _price_return(method_p50, spot)
                    method_rows.append({
                        "symbol": symbol,
                        "anchor": anchor,
                        "horizon": int(horizon),
                        "sector": meta.get("sector") or snapshot.get("sector") or "UNKNOWN",
                        "source": source,
                        "policy": policy,
                        "method": method,
                        "p50": method_p50,
                        "implied_return": method_return,
                        "signed_error": (
                            method_return - realized_return
                            if method_return is not None and realized_return is not None else None
                        ),
                        "abs_error_pp": (
                            abs(method_return - realized_return) * 100.0
                            if method_return is not None and realized_return is not None else None
                        ),
                        "minus_authored_comps_return": (
                            method_return - authored_comps_return
                            if method_return is not None and authored_comps_return is not None else None
                        ),
                        "minus_authored_dcf_return": (
                            method_return - authored_dcf_return
                            if method_return is not None and authored_dcf_return is not None else None
                        ),
                    })

    top_errors = sorted(
        diagnostics,
        key=lambda r: (
            r.get("operating_abs_error_pp") is None,
            -(r.get("operating_abs_error_pp") or -1.0),
        ),
    )[:max(0, int(top_n))]
    compact_top_errors = [
        {
            k: row.get(k)
            for k in (
                "symbol", "anchor", "horizon", "sector", "source", "policy",
                "spot", "realized_return", "calibrated_implied_return",
                "authored_implied_return", "authored_method_implied_return",
                "street_implied_return", "operating_implied_return",
                "operating_abs_error_pp", "operating_crps",
                "operating_minus_calibrated_return",
                "operating_minus_authored_return",
                "operating_minus_street_return",
            )
        }
        for row in top_errors
    ]
    return {
        "ok": True,
        "version": "v4_operating_bridge_diagnostics:v1",
        "region": region,
        "anchors": anchors,
        "horizons": horizons,
        "sources": sources_filter,
        "policies": policies,
        "source_counts": {k: len(v) for k, v in sources.items()},
        "packet_counts": {k: len(v) for k, v in packets.items()},
        "coverage": {
            "operating_snapshot_cells": len(snapshots),
            "diagnostic_rows": len(diagnostics),
            "method_rows": len(method_rows),
        },
        "by_source_policy_horizon": _summarize_rows(
            diagnostics, group_keys=("horizon", "source", "policy")),
        "by_sector_horizon": _summarize_rows(
            diagnostics, group_keys=("horizon", "sector")),
        "by_anchor_horizon": _summarize_rows(
            diagnostics, group_keys=("horizon", "anchor")),
        "by_operating_method": _summarize_method_rows(method_rows),
        "top_error_cells": compact_top_errors,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--sources", default=",".join(DEFAULT_SOURCES))
    ap.add_argument("--policies", default=",".join(DEFAULT_POLICIES))
    ap.add_argument("--top-n", type=int, default=25)
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args()
    res = run(
        anchors=_csv(args.anchors, DEFAULT_ANCHORS),
        horizons=_int_csv(args.horizons, DEFAULT_HORIZONS),
        region=args.region,
        sources_filter=_csv(args.sources, DEFAULT_SOURCES),
        policies=_csv(args.policies, DEFAULT_POLICIES),
        top_n=args.top_n,
    )
    text_out = json.dumps(res, indent=2, sort_keys=True, default=str)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            fh.write(text_out + "\n")
    print(text_out)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
