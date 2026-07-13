# app/evals/v4_method_bridge_validation.py
"""Validate method-aware V4 SOTA price bridges without new LLM calls.

The SOTA analyst packets can include per-scenario ``price_by_method`` values
for DCF, comps, scenario-mixture, and Street-implied pricing. Earlier V4
scorecards mostly consumed the already-priced packet quantiles, which means the
deterministic bridge could not test whether a different method mix would
translate the same analyst assumptions into better price distributions.

This module replays already-cached packets through opt-in method-aware pricing,
builds calibrated/SOTA hybrids, scores them through the existing scorecard, and
can journal one frozen ship-dark candidate.
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import common
from . import model_scorecard as scorecard
from . import v4_assumption_valuation as v4
from . import v4_sota_analyst_packets as sota
from . import v4_sota_hybrid_validation as hybrid


DEFAULT_REGION = "us"
DEFAULT_ANCHORS = ("2022-01-03", "2023-01-03", "2024-01-02", "2025-01-02")
DEFAULT_HORIZONS = (180, 365)
VALIDATION_PREFIX = "v4_method_bridge_validation"
DEFAULT_WRITE_MODEL = "assumption_priced_targets_v4_sota_method_bridge:v1"

SOURCE_MODELS = {
    "a1": sota.MODEL_VERSION_A1,
    "a2": sota.MODEL_VERSION_A2,
}

METHOD_POLICIES: dict[str, dict[str, float] | None] = {
    "native_methods": None,
    "dcf_only": {"dcf": 1.0},
    "comps_only": {"comps": 1.0},
    "dcf_comps": {"dcf": 0.55, "comps": 0.45},
    "balanced_no_street": {"dcf": 0.35, "comps": 0.35, "scenario_mixture": 0.30},
    "street_comps": {"street_implied": 0.45, "comps": 0.35, "dcf": 0.20},
    "scenario_only": {"scenario_mixture": 1.0},
}


@dataclass(frozen=True)
class MethodBridgeCandidate:
    name: str
    source: str
    policy: str
    center_weight_180: float
    width_source_180: str
    width_mult_180: float
    center_weight_365: float
    width_source_365: str
    width_mult_365: float

    def center_weight(self, horizon: int) -> float:
        return self.center_weight_180 if int(horizon) <= 180 else self.center_weight_365

    def width_source(self, horizon: int) -> str:
        return self.width_source_180 if int(horizon) <= 180 else self.width_source_365

    def width_mult(self, horizon: int) -> float:
        return self.width_mult_180 if int(horizon) <= 180 else self.width_mult_365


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


def _cell_key_from_packet(row: dict[str, Any]) -> tuple[str, str, int]:
    return (
        str(row.get("symbol") or "").upper(),
        str(row.get("anchor_date") or "")[:10],
        int(row.get("horizon_days") or 0),
    )


def _model_version(name: str) -> str:
    return f"{VALIDATION_PREFIX}:{name}"


def default_candidates() -> list[MethodBridgeCandidate]:
    out = [
        MethodBridgeCandidate(
            "calibrated_passthrough",
            "a1",
            "native_methods",
            0.0,
            "calibrated",
            1.0,
            0.0,
            "calibrated",
            1.0,
        )
    ]
    seen = {out[0].name}
    for source in ("a1", "a2", "method_blend"):
        for policy in METHOD_POLICIES:
            for weight in (0.50, 0.75, 1.0):
                for width_source in ("calibrated", "method"):
                    for width_mult in (0.90, 1.0, 1.10):
                        name = (
                            f"{source}_{policy}_cw{weight:.2f}"
                            f"_w{width_source}_m{width_mult:.2f}"
                        )
                        if name in seen:
                            continue
                        seen.add(name)
                        out.append(MethodBridgeCandidate(
                            name,
                            source,
                            policy,
                            weight,
                            width_source,
                            width_mult,
                            weight,
                            width_source,
                            width_mult,
                        ))

    for source in ("a1", "a2", "method_blend"):
        for policy in ("dcf_comps", "balanced_no_street", "street_comps"):
            for w365 in (0.75, 1.0):
                name = f"only365_{source}_{policy}_cw{w365:.2f}_wmethod"
                if name in seen:
                    continue
                seen.add(name)
                out.append(MethodBridgeCandidate(
                    name,
                    source,
                    policy,
                    0.0,
                    "calibrated",
                    1.0,
                    w365,
                    "method",
                    1.0,
                ))
    return out


def _load_packet_rows(
    conn,
    *,
    anchors: list[str],
    horizons: list[int],
    region: str,
) -> dict[str, dict[tuple[str, str, int], dict[str, Any]]]:
    model_versions = list(SOURCE_MODELS.values())
    model_sql, model_params = scorecard._table_filter_sql(
        "model_version", model_versions, "m")
    anc_sql, anc_params = scorecard._table_filter_sql("anchor_date", anchors, "a")
    hz_sql, hz_params = scorecard._table_filter_sql("horizon_days", horizons, "h")
    rows = conn.execute(text(f"""
        SELECT id, symbol, region, anchor_date, horizon_days, model_version,
               packet_hash,
               packet_json, priced_json, created_at
          FROM v4_assumption_packets
         WHERE region=:region
           {model_sql} {anc_sql} {hz_sql}
         ORDER BY anchor_date, horizon_days, model_version, symbol, created_at, id
    """), {
        "region": region,
        **model_params,
        **anc_params,
        **hz_params,
    }).mappings().all()
    by_model = {alias: {} for alias in SOURCE_MODELS}
    alias_by_model = {model: alias for alias, model in SOURCE_MODELS.items()}
    for row in rows:
        d = dict(row)
        alias = alias_by_model.get(str(d.get("model_version")))
        if alias:
            by_model[alias][_cell_key_from_packet(d)] = d
    return by_model


def _method_price_coverage(packet: dict[str, Any], weights: dict[str, float] | None) -> float:
    scenarios = v4.normalize_probabilities(packet.get("scenarios") or [])
    if not scenarios:
        return 0.0
    norm_weights = (
        v4.normalize_method_weights(weights)
        if weights is not None else v4.normalize_method_weights(packet.get("method_weights"))
    )
    wanted = {method for method, weight in norm_weights.items() if weight > 0}
    if not wanted:
        return 0.0
    covered = 0
    for scenario in scenarios:
        by_method = scenario.get("price_by_method")
        if not isinstance(by_method, dict):
            continue
        if any(_safe_float(by_method.get(method)) is not None for method in wanted):
            covered += 1
    return covered / len(scenarios)


def _method_quantiles(
    *,
    packet_row: dict[str, Any],
    spot: float,
    policy: str,
) -> dict[str, Any] | None:
    packet = _json_load(packet_row.get("packet_json"))
    if not isinstance(packet, dict):
        return None
    weights = METHOD_POLICIES.get(policy)
    street = packet.get("street_implied") if isinstance(packet.get("street_implied"), dict) else {}
    priced = v4.price_assumption_packet(
        packet,
        spot=spot,
        street_target=(street or {}).get("target_mean"),
        method_weights_override=weights,
        prefer_method_prices=True,
        fallback_to_direct=True,
    )
    if not priced.get("ok"):
        return None
    quantiles = priced.get("quantiles") or {}
    q = {
        key: _safe_float(quantiles.get(key))
        for key in ("p10", "p50", "p90")
    }
    if any(value is None for value in q.values()):
        return None
    return {
        "quantiles": q,
        "method_weights": priced.get("method_weights") or {},
        "coverage": _method_price_coverage(packet, weights),
        "packet_hash": packet_row.get("packet_hash"),
    }


def _blend_method_quantiles(parts: list[dict[str, Any] | None]) -> dict[str, Any] | None:
    ok = [p for p in parts if p and p.get("quantiles")]
    if not ok:
        return None
    n = float(len(ok))
    q = {
        key: sum(float((p.get("quantiles") or {})[key]) for p in ok) / n
        for key in ("p10", "p50", "p90")
    }
    return {
        "quantiles": q,
        "method_weights": {"blend": "equal_weight_available_a1_a2"},
        "coverage": sum(float(p.get("coverage") or 0.0) for p in ok) / n,
        "packet_hash": [p.get("packet_hash") for p in ok],
    }


def _method_source_quantiles(
    *,
    packets: dict[str, dict[tuple[str, str, int], dict[str, Any]]],
    key: tuple[str, str, int],
    spot: float,
    source: str,
    policy: str,
) -> dict[str, Any] | None:
    if source == "method_blend":
        return _blend_method_quantiles([
            _method_quantiles(packet_row=packets.get("a1", {}).get(key) or {},
                              spot=spot, policy=policy),
            _method_quantiles(packet_row=packets.get("a2", {}).get(key) or {},
                              spot=spot, policy=policy),
        ])
    row = packets.get(source, {}).get(key)
    if not row:
        return None
    return _method_quantiles(packet_row=row, spot=spot, policy=policy)


def _candidate_rows(
    sources: dict[str, dict[tuple[str, str, int], dict[str, Any]]],
    packets: dict[str, dict[tuple[str, str, int], dict[str, Any]]],
    *,
    candidate: MethodBridgeCandidate,
    region: str,
    model_version: str | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cal_rows = sources.get("calibrated") or {}
    version = model_version or _model_version(candidate.name)
    for key, cal_row in sorted(cal_rows.items()):
        _symbol, _anchor, horizon = key
        cal_q = hybrid._q(cal_row)
        if not cal_q:
            continue
        method = _method_source_quantiles(
            packets=packets,
            key=key,
            spot=float(cal_row.get("spot_at_publish") or 0.0),
            source=candidate.source,
            policy=candidate.policy,
        )
        if candidate.name == "calibrated_passthrough":
            method_q = {"quantiles": cal_q, "coverage": None, "method_weights": {}}
        else:
            method_q = method
        if not method_q:
            continue
        width_q = cal_q if candidate.width_source(horizon) == "calibrated" else method_q["quantiles"]
        quantiles = hybrid.hybrid_quantiles(
            calibrated=cal_q,
            center=method_q["quantiles"],
            width=width_q,
            center_weight=candidate.center_weight(horizon),
            width_mult=candidate.width_mult(horizon),
        )
        if not quantiles:
            continue
        payload = {
            "quantiles": quantiles,
            "basis": "v4_sota_method_bridge",
            "model_version": version,
            "candidate": asdict(candidate),
            "source_models": {
                "calibrated": hybrid.CALIBRATED_MODEL,
                **SOURCE_MODELS,
            },
            "source_quantiles": cal_q,
            "method_quantiles": method_q.get("quantiles"),
            "method_weights": method_q.get("method_weights") or {},
            "method_price_coverage": method_q.get("coverage"),
            "ship_dark": True,
            "does_not_affect_price": True,
        }
        rows.append({
            "symbol": str(cal_row.get("symbol")).upper(),
            "region": region,
            "run_ts": str(cal_row.get("run_ts"))[:10],
            "model_version": version,
            "object_type": v4.OBJECT_TYPE,
            "payload_json": payload,
            "horizon_days": int(horizon),
            "spot_at_publish": cal_row.get("spot_at_publish"),
        })
    return rows


def _write_rows(conn, rows: list[dict[str, Any]], *, model_version: str) -> dict[str, Any]:
    out = {"rows": len(rows), "written": 0, "skipped": 0}
    for row in rows:
        payload = _json_load(row.get("payload_json")) or {}
        payload["model_version"] = model_version
        wrote = common.insert_ledger_row(
            conn,
            symbol=str(row.get("symbol")).upper(),
            region=str(row.get("region") or DEFAULT_REGION),
            run_ts=row.get("run_ts"),
            model_version=model_version,
            object_type=v4.OBJECT_TYPE,
            payload=payload,
            horizon_days=int(row.get("horizon_days") or 0),
            resolve_at=None,
            consensus_snapshot_json=None,
            spot_at_publish=_safe_float(row.get("spot_at_publish")),
        )
        if wrote:
            out["written"] += 1
        else:
            out["skipped"] += 1
    return out


def run(
    *,
    anchors: list[str],
    horizons: list[int],
    region: str = DEFAULT_REGION,
    candidates: list[MethodBridgeCandidate] | None = None,
    write_candidate: str | None = None,
    write_best: bool = False,
    write_model_version: str = DEFAULT_WRITE_MODEL,
    dry_run: bool = True,
) -> dict[str, Any]:
    candidates = candidates or default_candidates()
    with get_engine().connect() as conn:
        sources = hybrid._load_source_rows(
            conn, anchors=anchors, horizons=horizons, region=region)
        packets = _load_packet_rows(
            conn, anchors=anchors, horizons=horizons, region=region)
        symbols = hybrid._symbols_from_sources(sources)
        context = scorecard._load_context_meta(
            conn, symbols=symbols, anchors=anchors, region=region)
        sell_side_rows = hybrid._load_sell_side_rows(
            conn, symbols=symbols, anchors=anchors, region=region)

    candidate_rows = {
        c.name: _candidate_rows(sources, packets, candidate=c, region=region)
        for c in candidates
    }
    candidate_metric_rows = {
        name: hybrid._candidate_metric_rows(rows, context=context)
        for name, rows in candidate_rows.items()
    }
    fixed = hybrid._fixed_from_metric_rows(candidate_metric_rows, horizons=horizons)
    best = hybrid._best_fixed(fixed)
    loo = {
        objective: hybrid._loo(
            candidates=candidates,  # type: ignore[arg-type]
            candidate_rows=candidate_rows,
            candidate_metric_rows=candidate_metric_rows,
            context=context,
            sell_side_rows=sell_side_rows,
            anchors=anchors,
            horizons=horizons,
            objective=objective,
        )
        for objective in ("crps", "p50", "rank")
    }

    selected_name = write_candidate or (best.get("name") if write_best else None)
    write_result = None
    if selected_name:
        selected_rows = [
            {**row, "model_version": write_model_version}
            for row in (candidate_rows.get(selected_name) or [])
        ]
        if dry_run:
            write_result = {
                "dry_run": True,
                "candidate": selected_name,
                "model_version": write_model_version,
                "rows": len(selected_rows),
                "written": len(selected_rows),
                "skipped": 0,
            }
        else:
            with get_engine().begin() as conn:
                write_result = {
                    "dry_run": False,
                    "candidate": selected_name,
                    "model_version": write_model_version,
                    **_write_rows(conn, selected_rows, model_version=write_model_version),
                }

    return {
        "ok": True,
        "version": "v4_method_bridge_validation:v1",
        "region": region,
        "anchors": anchors,
        "horizons": horizons,
        "source_counts": {k: len(v) for k, v in sources.items()},
        "packet_counts": {k: len(v) for k, v in packets.items()},
        "n_candidates": len(candidates),
        "candidate_rows": {k: len(v) for k, v in candidate_rows.items()},
        "best_fixed": best,
        "fixed": fixed,
        "loo": loo,
        "write": write_result,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--write-candidate", default=None)
    ap.add_argument("--write-best", action="store_true")
    ap.add_argument("--write-model-version", default=DEFAULT_WRITE_MODEL)
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args()
    res = run(
        anchors=_csv(args.anchors, DEFAULT_ANCHORS),
        horizons=_int_csv(args.horizons, DEFAULT_HORIZONS),
        region=args.region,
        write_candidate=args.write_candidate,
        write_best=args.write_best,
        write_model_version=args.write_model_version,
        dry_run=not args.yes,
    )
    text_out = json.dumps(res, indent=2, sort_keys=True, default=str)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            fh.write(text_out + "\n")
    print(text_out)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
