# app/evals/v4_sota_hybrid_validation.py
"""Validate and journal V4 SOTA/calibrated hybrid price distributions.

This is a zero-LLM bridge after the SOTA analyst packet collect. It reads
already-journaled calibrated V4 + SOTA A1/A2/blend rows, constructs candidate
hybrids in memory, scores them through model_scorecard, and optionally journals
one frozen ship-dark candidate.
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


DEFAULT_REGION = "us"
DEFAULT_ANCHORS = ("2022-01-03", "2023-01-03", "2024-01-02")
DEFAULT_HORIZONS = (180, 365)
CALIBRATED_MODEL = (
    "assumption_priced_targets_v4_street_pod_rank_tilt_balanced_calibrated_fullgrid:v1"
)
SOURCE_MODELS = {
    "calibrated": CALIBRATED_MODEL,
    "a1": sota.MODEL_VERSION_A1,
    "a2": sota.MODEL_VERSION_A2,
    "blend": sota.MODEL_VERSION_BLEND,
}
VALIDATION_PREFIX = "v4_sota_hybrid_validation"
DEFAULT_WRITE_MODEL = "assumption_priced_targets_v4_sota_calibrated_hybrid:v1"


@dataclass(frozen=True)
class HybridCandidate:
    name: str
    center_source_180: str
    center_weight_180: float
    width_source_180: str
    width_mult_180: float
    center_source_365: str
    center_weight_365: float
    width_source_365: str
    width_mult_365: float

    def center_source(self, horizon: int) -> str:
        return self.center_source_180 if int(horizon) <= 180 else self.center_source_365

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


def _q(row: dict[str, Any] | None) -> dict[str, float] | None:
    if not row:
        return None
    payload = _json_load(row.get("payload_json")) or {}
    quantiles = payload.get("quantiles") or {}
    out = {
        k: _safe_float(quantiles.get(k))
        for k in ("p10", "p50", "p90")
        if _safe_float(quantiles.get(k)) is not None
    }
    return out if {"p10", "p50", "p90"}.issubset(out) else None


def _cell_key(row: dict[str, Any]) -> tuple[str, str, int]:
    return (
        str(row.get("symbol") or "").upper(),
        str(row.get("run_ts"))[:10],
        int(row.get("horizon_days") or 0),
    )


def _model_version(name: str) -> str:
    return f"{VALIDATION_PREFIX}:{name}"


def hybrid_quantiles(
    *,
    calibrated: dict[str, float],
    center: dict[str, float],
    width: dict[str, float],
    center_weight: float,
    width_mult: float,
) -> dict[str, float] | None:
    """Blend SOTA center with chosen tail width around the new center."""
    cal_p50 = _safe_float(calibrated.get("p50"))
    src_p50 = _safe_float(center.get("p50"))
    w_p10 = _safe_float(width.get("p10"))
    w_p50 = _safe_float(width.get("p50"))
    w_p90 = _safe_float(width.get("p90"))
    if None in (cal_p50, src_p50, w_p10, w_p50, w_p90):
        return None
    cw = max(0.0, min(1.0, float(center_weight)))
    wm = max(0.05, float(width_mult))
    p50 = float(cal_p50) + cw * (float(src_p50) - float(cal_p50))
    left = max(0.01, float(w_p50) - float(w_p10))
    right = max(0.01, float(w_p90) - float(w_p50))
    p10 = max(0.01, p50 - wm * left)
    p90 = max(p50 + 0.01, p50 + wm * right)
    return {"p10": p10, "p50": p50, "p90": p90}


def default_candidates() -> list[HybridCandidate]:
    out = [
        HybridCandidate(
            "calibrated_passthrough",
            "calibrated", 0.0, "calibrated", 1.0,
            "calibrated", 0.0, "calibrated", 1.0,
        )
    ]
    seen = {out[0].name}

    for source in ("a1", "a2", "blend"):
        for weight in (0.25, 0.50, 0.75, 1.0):
            for width_source in ("calibrated", "source"):
                for width_mult in (0.90, 1.0, 1.10):
                    name = f"same_{source}_cw{weight:.2f}_w{width_source}_m{width_mult:.2f}"
                    if name in seen:
                        continue
                    seen.add(name)
                    out.append(HybridCandidate(
                        name,
                        source, weight, width_source, width_mult,
                        source, weight, width_source, width_mult,
                    ))

    for src365 in ("a1", "a2", "blend"):
        for w365 in (0.25, 0.50, 0.75, 1.0):
            for width365 in ("calibrated", "source"):
                for wm365 in (0.90, 1.0, 1.10):
                    name = f"only365_{src365}{w365:.2f}_w{width365}_m{wm365:.2f}"
                    if name in seen:
                        continue
                    seen.add(name)
                    out.append(HybridCandidate(
                        name,
                        "calibrated", 0.0, "calibrated", 1.0,
                        src365, w365, width365, wm365,
                    ))

    for src180 in ("a1", "blend"):
        for w180 in (0.25, 0.50, 0.75):
            for wm180 in (1.0, 1.10):
                for src365 in ("a1", "a2", "blend"):
                    for w365 in (0.50, 0.75, 1.0):
                        for width365 in ("calibrated", "source"):
                            name = (
                                f"split_180{src180}{w180:.2f}calw{wm180:.2f}"
                                f"_365{src365}{w365:.2f}w{width365}"
                            )
                            if name in seen:
                                continue
                            seen.add(name)
                            out.append(HybridCandidate(
                                name,
                                src180, w180, "calibrated", wm180,
                                src365, w365, width365, 1.0,
                            ))
    return out


def _load_source_rows(
    conn,
    *,
    anchors: list[str],
    horizons: list[int],
    region: str,
) -> dict[str, dict[tuple[str, str, int], dict[str, Any]]]:
    model_versions = list(SOURCE_MODELS.values())
    model_sql, model_params = scorecard._table_filter_sql(
        "model_version", model_versions, "m")
    anchor_col = "date(run_ts)" if conn.engine.dialect.name == "sqlite" else "run_ts::date"
    anc_sql, anc_params = scorecard._table_filter_sql(anchor_col, anchors, "a")
    hz_sql, hz_params = scorecard._table_filter_sql("horizon_days", horizons, "h")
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
        "object_type": v4.OBJECT_TYPE,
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
            by_model[alias][_cell_key(d)] = d
    return by_model


def _load_sell_side_rows(
    conn,
    *,
    symbols: list[str],
    anchors: list[str],
    region: str,
) -> list[dict[str, Any]]:
    if conn.engine.dialect.name != "sqlite":
        return scorecard._load_sell_side_target_rows(
            conn, symbols=symbols, anchors=anchors, region=region)
    if not symbols or not anchors:
        return []
    sym_sql, sym_params = scorecard._table_filter_sql("UPPER(symbol)", symbols, "s")
    anc_sql, anc_params = scorecard._table_filter_sql("date(run_ts)", anchors, "a")
    rows = conn.execute(text(f"""
        SELECT symbol, date(run_ts) AS anchor, run_ts, target_low, target_mean,
               target_high, source
          FROM sell_side_ratings
         WHERE region=:region {sym_sql} {anc_sql}
         ORDER BY anchor, symbol, run_ts DESC
    """), {"region": region, **sym_params, **anc_params}).mappings().all()
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = (str(row["symbol"]).upper(), str(row["anchor"])[:10])
        latest.setdefault(key, dict(row))
    return list(latest.values())


def _symbols_from_sources(
    sources: dict[str, dict[tuple[str, str, int], dict[str, Any]]]
) -> list[str]:
    return sorted({key[0] for rows in sources.values() for key in rows})


def _candidate_rows(
    sources: dict[str, dict[tuple[str, str, int], dict[str, Any]]],
    *,
    candidate: HybridCandidate,
    region: str,
    model_version: str | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cal_rows = sources.get("calibrated") or {}
    version = model_version or _model_version(candidate.name)
    for key, cal_row in sorted(cal_rows.items()):
        _symbol, _anchor, horizon = key
        center_alias = candidate.center_source(horizon)
        width_alias = candidate.width_source(horizon)
        if width_alias == "source":
            width_alias = center_alias
        center_row = sources.get(center_alias, {}).get(key)
        width_row = sources.get(width_alias, {}).get(key)
        cal_q = _q(cal_row)
        center_q = _q(center_row)
        width_q = _q(width_row)
        if not cal_q or not center_q or not width_q:
            continue
        quantiles = hybrid_quantiles(
            calibrated=cal_q,
            center=center_q,
            width=width_q,
            center_weight=candidate.center_weight(horizon),
            width_mult=candidate.width_mult(horizon),
        )
        if not quantiles:
            continue
        payload = {
            "quantiles": quantiles,
            "basis": "v4_sota_calibrated_hybrid",
            "model_version": version,
            "candidate": asdict(candidate),
            "source_models": {
                "calibrated": CALIBRATED_MODEL,
                "center": SOURCE_MODELS[center_alias],
                "width": SOURCE_MODELS[width_alias],
            },
            "source_quantiles": cal_q,
            "center_quantiles": center_q,
            "width_quantiles": width_q,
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


def _score_candidate_rows(
    rows: list[dict[str, Any]],
    *,
    context: dict[tuple[str, str], dict[str, Any]],
    sell_side_rows: list[dict[str, Any]],
    horizons: list[int],
) -> dict[str, Any]:
    canonical = scorecard._canonical_rows(rows, context, include_source_notch=False)
    canonical.extend(scorecard._canonical_sell_side_target_rows(
        sell_side_rows, context, horizons=horizons))
    return scorecard.score_rows(canonical, baseline_model=scorecard.SELL_SIDE_TARGET_MODEL)


def _metric(summary: dict[str, Any], horizon: int, model: str) -> dict[str, Any]:
    ms = ((summary.get("by_horizon") or {}).get(str(horizon), {})
          .get("models", {}).get(model, {}))
    return _metric_from_model_summary(ms)


def _metric_from_model_summary(ms: dict[str, Any]) -> dict[str, Any]:
    dist = ms.get("distribution") or {}
    cal = ms.get("calibration") or {}
    rank = ms.get("ranking") or {}
    econ = ms.get("economic") or {}
    return {
        "n": dist.get("n"),
        "crps": dist.get("crps_mean"),
        "abs_p50": dist.get("abs_p50_error_pp_mean"),
        "coverage": cal.get("coverage_p10_p90"),
        "rank_ic": rank.get("pooled_rank_ic"),
        "sector_neutral_ic": rank.get("sector_neutral_rank_ic"),
        "top_bottom_spread": econ.get("long_short_top_bottom_return_mean"),
    }


def _candidate_metric_rows(
    rows: list[dict[str, Any]],
    *,
    context: dict[tuple[str, str], dict[str, Any]],
) -> list[dict[str, Any]]:
    canonical = scorecard._canonical_rows(rows, context, include_source_notch=False)
    return scorecard._quantile_metric_rows(canonical)


def _metrics_from_metric_rows(
    rows: list[dict[str, Any]],
    *,
    horizons: list[int],
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for horizon in horizons:
        h_rows = [
            r for r in rows
            if int(r.get("horizon") or 0) == int(horizon)
        ]
        summary = scorecard._summarize_model(h_rows) if h_rows else {}
        out[str(horizon)] = _metric_from_model_summary(summary)
    return out


def _fixed_from_metric_rows(
    candidate_metric_rows: dict[str, list[dict[str, Any]]],
    *,
    horizons: list[int],
) -> dict[str, dict[str, Any]]:
    return {
        name: _metrics_from_metric_rows(rows, horizons=horizons)
        for name, rows in candidate_metric_rows.items()
    }


def _objective(metrics: dict[str, dict[str, Any]],
               baseline: dict[str, dict[str, Any]]) -> float:
    score = 0.0
    for horizon in ("180", "365"):
        m = metrics.get(horizon) or {}
        b = baseline.get(horizon) or {}
        crps = _safe_float(m.get("crps"))
        b_crps = _safe_float(b.get("crps"))
        p50 = _safe_float(m.get("abs_p50"))
        b_p50 = _safe_float(b.get("abs_p50"))
        rank = _safe_float(m.get("rank_ic"))
        b_rank = _safe_float(b.get("rank_ic"))
        cov = _safe_float(m.get("coverage"))
        b_cov = _safe_float(b.get("coverage"))
        if crps is not None and b_crps not in (None, 0):
            score += 0.45 * ((b_crps - crps) / b_crps)
        if p50 is not None and b_p50 not in (None, 0):
            score += 0.25 * ((b_p50 - p50) / b_p50)
        if rank is not None and b_rank is not None:
            score += 0.20 * (rank - b_rank)
        if cov is not None and b_cov is not None:
            score += 0.10 * (cov - b_cov)
    return score


def _best_fixed(fixed: dict[str, dict[str, Any]]) -> dict[str, Any]:
    baseline = fixed.get("calibrated_passthrough") or {}
    ranked = []
    for name, metrics in fixed.items():
        ranked.append((_objective(metrics, baseline), name))
    ranked.sort(reverse=True)
    return {
        "name": ranked[0][1] if ranked else None,
        "objective": ranked[0][0] if ranked else None,
        "top": [{"name": name, "objective": obj} for obj, name in ranked[:10]],
    }


def _filter_rows(rows: list[dict[str, Any]], *, anchor: str | None = None,
                 horizon: int | None = None) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        if anchor is not None and str(row.get("run_ts"))[:10] != anchor:
            continue
        if horizon is not None and int(row.get("horizon_days") or 0) != int(horizon):
            continue
        out.append(row)
    return out


def _select_by_train(
    train_scores: dict[str, dict[str, Any]],
    *,
    horizon: int,
    objective: str,
) -> str | None:
    ranked = []
    for name, summary in train_scores.items():
        m = _metric(summary, horizon, _model_version(name))
        if objective == "rank":
            val = _safe_float(m.get("rank_ic"))
            if val is not None:
                ranked.append((-val, name))
        elif objective == "p50":
            val = _safe_float(m.get("abs_p50"))
            if val is not None:
                ranked.append((val, name))
        else:
            val = _safe_float(m.get("crps"))
            if val is not None:
                ranked.append((val, name))
    return sorted(ranked)[0][1] if ranked else None


def _select_by_train_metrics(
    candidate_metric_rows: dict[str, list[dict[str, Any]]],
    *,
    candidates: list[HybridCandidate],
    heldout: str,
    horizon: int,
    objective: str,
) -> str | None:
    ranked = []
    for candidate in candidates:
        rows = [
            row for row in candidate_metric_rows.get(candidate.name, [])
            if (
                str(row.get("anchor"))[:10] != heldout
                and int(row.get("horizon") or 0) == int(horizon)
            )
        ]
        metrics = _metrics_from_metric_rows(rows, horizons=[horizon])[str(horizon)]
        if objective == "rank":
            val = _safe_float(metrics.get("rank_ic"))
            if val is not None:
                ranked.append((-val, candidate.name))
        elif objective == "p50":
            val = _safe_float(metrics.get("abs_p50"))
            if val is not None:
                ranked.append((val, candidate.name))
        else:
            val = _safe_float(metrics.get("crps"))
            if val is not None:
                ranked.append((val, candidate.name))
    return sorted(ranked)[0][1] if ranked else None


def _loo(
    *,
    candidates: list[HybridCandidate],
    candidate_rows: dict[str, list[dict[str, Any]]],
    candidate_metric_rows: dict[str, list[dict[str, Any]]],
    context: dict[tuple[str, str], dict[str, Any]],
    sell_side_rows: list[dict[str, Any]],
    anchors: list[str],
    horizons: list[int],
    objective: str,
) -> dict[str, Any]:
    selected_rows: list[dict[str, Any]] = []
    folds = []
    for heldout in anchors:
        for horizon in horizons:
            picked = _select_by_train_metrics(
                candidate_metric_rows,
                candidates=candidates,
                heldout=heldout,
                horizon=int(horizon),
                objective=objective,
            )
            if not picked:
                continue
            for row in _filter_rows(
                candidate_rows[picked], anchor=heldout, horizon=int(horizon)
            ):
                selected_rows.append({
                    **row,
                    "model_version": f"{VALIDATION_PREFIX}:loo_{objective}",
                })
            folds.append({
                "heldout_anchor": heldout,
                "horizon": int(horizon),
                "selected": picked,
            })
    summary = _score_candidate_rows(
        selected_rows,
        context=context,
        sell_side_rows=sell_side_rows,
        horizons=horizons,
    )
    model = f"{VALIDATION_PREFIX}:loo_{objective}"
    return {
        "folds": folds,
        "metrics": {str(h): _metric(summary, h, model) for h in horizons},
        "selection_engine": "cached_metric_rows",
        "street_overlap": summary.get("street_overlap_price_target_scorecard") or {},
        "street_mean_overlap": summary.get("street_mean_price_target_scorecard") or {},
    }


def _write_rows(
    conn,
    rows: list[dict[str, Any]],
    *,
    model_version: str,
) -> dict[str, Any]:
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
    candidates: list[HybridCandidate] | None = None,
    write_candidate: str | None = None,
    write_best: bool = False,
    write_model_version: str = DEFAULT_WRITE_MODEL,
    dry_run: bool = True,
) -> dict[str, Any]:
    candidates = candidates or default_candidates()
    with get_engine().connect() as conn:
        sources = _load_source_rows(
            conn, anchors=anchors, horizons=horizons, region=region)
        symbols = _symbols_from_sources(sources)
        context = scorecard._load_context_meta(
            conn, symbols=symbols, anchors=anchors, region=region)
        sell_side_rows = _load_sell_side_rows(
            conn, symbols=symbols, anchors=anchors, region=region)

    candidate_rows = {
        c.name: _candidate_rows(sources, candidate=c, region=region)
        for c in candidates
    }
    candidate_metric_rows = {
        name: _candidate_metric_rows(rows, context=context)
        for name, rows in candidate_rows.items()
    }
    fixed = _fixed_from_metric_rows(candidate_metric_rows, horizons=horizons)
    best = _best_fixed(fixed)

    loo = {
        objective: _loo(
            candidates=candidates,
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
        selected_rows = candidate_rows.get(selected_name) or []
        selected_rows = [
            {**row, "model_version": write_model_version}
            for row in selected_rows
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
        "version": "v4_sota_hybrid_validation:v1",
        "region": region,
        "anchors": anchors,
        "horizons": horizons,
        "source_counts": {k: len(v) for k, v in sources.items()},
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
