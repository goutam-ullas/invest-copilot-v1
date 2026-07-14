# app/evals/v4_sota_schema_pilot_compare.py
"""Paired comparator for the scoped schema-v2 pilot.

After a schema-v2 A1 re-collect (written to a distinct lineage via the collector's
--variant-tag, e.g. `assumption_priced_targets_v4_sota_a1_schema2:v1`), this
harness reads the cached schema-v1 A1 rows and the new schema-v2 A1 rows on the
SAME pilot cells and asks the two questions the pilot was greenlit to answer:

  1. WITHIN-SECTOR RANK — does authoring explicit 5yr operating paths give A1's
     priced center better within-sector discrimination in the hard sectors
     (Technology / Industrials / Consumer Cyclical) where both models ranked
     poorly? (per-sector within-IC, v1 vs v2)
  2. UPSIDE DE-BIAS — does it lift the center on winners, reducing the
     upside-conservatism Workstream B surfaced? Measured as the upside miss rate
     (fraction of cells whose realized price exceeds the model p90) and the mean
     signed error on realized winners.

Zero-LLM (reads already-collected priced rows). No writes.
"""
from __future__ import annotations

import argparse
import json
import logging
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from . import model_scorecard as scorecard
from . import v4_assumption_valuation as v4
from . import v4_sota_robustness as rob

log = logging.getLogger(__name__)

DEFAULT_REGION = "us"
BASELINE_MODEL = "assumption_priced_targets_v4_sota_a1:v1"
PILOT_MODEL = "assumption_priced_targets_v4_sota_a1_schema2:v1"


def _load_priced(conn, *, model_version, anchors, horizons, region, symbols):
    anchor_col = ("date(run_ts)" if conn.engine.dialect.name == "sqlite"
                  else "run_ts::date")
    a_sql, a_p = scorecard._table_filter_sql(anchor_col, anchors, "a")
    h_sql, h_p = scorecard._table_filter_sql("horizon_days", horizons, "h")
    s_sql, s_p = scorecard._table_filter_sql("UPPER(symbol)", symbols, "s")
    rows = conn.execute(text(f"""
        SELECT symbol, region, run_ts, model_version, object_type, payload_json,
               horizon_days, spot_at_publish
          FROM forecast_ledger
         WHERE region=:region AND object_type=:ot AND model_version=:mv
           {a_sql} {h_sql} {s_sql}
    """), {"region": region, "ot": v4.OBJECT_TYPE, "mv": model_version,
           **a_p, **h_p, **s_p}).mappings().all()
    return [dict(r) for r in rows]


def _upside_stats(metric_rows: list[dict[str, Any]], horizon: int) -> dict[str, Any]:
    rows = [r for r in metric_rows if int(r.get("horizon") or 0) == int(horizon)]
    miss_over, miss_under, n = 0, 0, 0
    winner_signed = []  # signed error (p50/spot-1 - realized) on realized winners
    for r in rows:
        q = r.get("quantiles") or {}
        y = r.get("realized_price")
        p90, p10 = q.get("p90"), q.get("p10")
        rr = r.get("realized_return")
        if y is None or p90 is None or p10 is None:
            continue
        n += 1
        if y > p90:
            miss_over += 1
        elif y < p10:
            miss_under += 1
        if rr is not None and rr > 0.0 and r.get("signed_error") is not None:
            winner_signed.append(float(r["signed_error"]))
    return {
        "n": n,
        "upside_miss_rate": (miss_over / n) if n else None,      # realized > p90
        "downside_miss_rate": (miss_under / n) if n else None,   # realized < p10
        "winner_mean_signed_error": (sum(winner_signed) / len(winner_signed))
        if winner_signed else None,
    }


def _compare(v1_metric, v2_metric, horizon: int) -> dict[str, Any]:
    return {
        "overall": {
            "v1": rob._slice(v1_metric, horizon),
            "v2": rob._slice(v2_metric, horizon),
        },
        "per_sector_within_ic": {
            "v1": rob._per_sector_within_ic(v1_metric, horizon),
            "v2": rob._per_sector_within_ic(v2_metric, horizon),
        },
        "upside": {
            "v1": _upside_stats(v1_metric, horizon),
            "v2": _upside_stats(v2_metric, horizon),
        },
    }


def run(*, anchors, horizons, symbols, region: str = DEFAULT_REGION,
        baseline_model: str = BASELINE_MODEL, pilot_model: str = PILOT_MODEL,
        conn=None) -> dict[str, Any]:
    own = conn is None
    if own:
        conn = get_engine().connect()
    try:
        context = scorecard._load_context_meta(
            conn, symbols=symbols, anchors=anchors, region=region)
        v1_rows = _load_priced(conn, model_version=baseline_model, anchors=anchors,
                               horizons=horizons, region=region, symbols=symbols)
        v2_rows = _load_priced(conn, model_version=pilot_model, anchors=anchors,
                               horizons=horizons, region=region, symbols=symbols)
    finally:
        if own:
            conn.close()

    v1_metric = scorecard._quantile_metric_rows(
        scorecard._canonical_rows(v1_rows, context, include_source_notch=False))
    v2_metric = scorecard._quantile_metric_rows(
        scorecard._canonical_rows(v2_rows, context, include_source_notch=False))

    return {
        "ok": True,
        "version": "v4_sota_schema_pilot_compare:v1",
        "n_llm_calls_made": 0,
        "baseline_model": baseline_model,
        "pilot_model": pilot_model,
        "v1_rows": len(v1_rows),
        "v2_rows": len(v2_rows),
        "by_horizon": {str(h): _compare(v1_metric, v2_metric, int(h)) for h in horizons},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", required=True)
    ap.add_argument("--anchors", required=True)
    ap.add_argument("--horizons", default="180,365")
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--baseline-model", default=BASELINE_MODEL)
    ap.add_argument("--pilot-model", default=PILOT_MODEL)
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)
    res = run(
        symbols=[s.strip().upper() for s in args.symbols.split(",") if s.strip()],
        anchors=[a.strip() for a in args.anchors.split(",") if a.strip()],
        horizons=[int(x) for x in args.horizons.split(",") if x.strip()],
        region=args.region, baseline_model=args.baseline_model,
        pilot_model=args.pilot_model)
    out = json.dumps(res, indent=2, sort_keys=True, default=str)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            fh.write(out + "\n")
    print(out)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
