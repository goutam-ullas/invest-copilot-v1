# app/evals/journal_trust_shrink_overlay.py
"""Journal cached trust-shrunk V3 pod rank overlays.

Zero LLM calls. This writes the frozen ship-dark bridge candidate:

    trust_pod_regime_gate_lambda_0.75

as a separate forecast_ledger rank_overlay model version. It does not alter
headline price distributions.
"""
from __future__ import annotations

import argparse
import json
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import llm_rank_overlay as overlay
from . import rank_ic_iterate as ri
from . import trust_shrink_overlay_sweep as trust
from . import v3_pod_bridge_diagnostic as diag


DEFAULT_REGION = "us"
DEFAULT_SYMBOLS = diag.DEFAULT_SYMBOLS
DEFAULT_ANCHORS = (
    "2017-01-03",
    "2018-01-02",
    "2019-01-02",
    "2020-01-02",
    "2021-01-04",
    "2022-01-03",
    "2023-01-03",
    "2024-01-02",
    "2025-01-02",
)
DEFAULT_HORIZONS = (180, 365)
DEFAULT_SIGNAL = "trust_pod_regime_gate_lambda_0.75"
DEFAULT_CANDIDATE = "pod_regime_gate"
DEFAULT_LAMBDA = 0.75


def _csv(value: str | None, default: tuple[str, ...]) -> list[str]:
    if not value:
        return list(default)
    return [x.strip() for x in value.split(",") if x.strip()]


def _horizons(value: str | None) -> list[int]:
    return [int(x) for x in _csv(value, tuple(str(x) for x in DEFAULT_HORIZONS))]


def _spot_by_cell(conn, *, region: str,
                  symbols: list[str], anchors: list[str]) -> dict[tuple[str, str], Any]:
    rows = conn.execute(text("""
        SELECT symbol, anchor, spot
          FROM xe_iter_context
         WHERE region = :region
           AND symbol = ANY(:symbols)
           AND anchor = ANY(:anchors)
    """), {
        "region": region,
        "symbols": symbols,
        "anchors": anchors,
    }).mappings().all()
    return {(str(r["symbol"]), str(r["anchor"])): r["spot"] for r in rows}


def _rows_for_trust_signal(conn, *, symbols: list[str], anchors: list[str],
                           region: str, baseline_hash: str,
                           pod_hash: str, signal_key: str) -> list[dict[str, Any]]:
    baseline_full = ri._resolve_hash(conn, baseline_hash, region) or baseline_hash
    pod_full = ri._resolve_hash(conn, pod_hash, region) or pod_hash
    rows = diag._load_rows(
        conn,
        symbols=symbols,
        anchors=anchors,
        region=region,
        baseline_hash=baseline_full,
        pod_hash=pod_full,
    )
    diag._attach_anchor_transforms(rows)
    trust._attach_trust_scores(
        rows, (DEFAULT_CANDIDATE,), (DEFAULT_LAMBDA,))
    spot_map = _spot_by_cell(conn, region=region, symbols=symbols, anchors=anchors)

    out = []
    for row in rows:
        if row.get(signal_key) is None:
            continue
        out.append({
            "symbol": row["symbol"],
            "region": region,
            "anchor": row["anchor"],
            "sector": row.get("sector"),
            "trust_score": row.get(signal_key),
            "spot": spot_map.get((row["symbol"], row["anchor"])),
            "source_contract_hash": pod_full,
            "source_model_version": "xe_iter_analyst",
            "source_seat_id": "analyst_pod_substrate_trust_regime_lambda075",
            "source": "trust_shrink_overlay_sweep",
            "params": {
                "formula": "notch_z + lambda * (pod_regime_gate_z - notch_z)",
                "lambda": DEFAULT_LAMBDA,
                "candidate": DEFAULT_CANDIDATE,
                "notch_anchor": ri.NOTCH_LAYER_CONTRACT_HASH,
            },
        })
    return out


def run(*, symbols: list[str], anchors: list[str],
        region: str = DEFAULT_REGION,
        baseline_hash: str = diag.DEFAULT_BASELINE_HASH,
        pod_hash: str = ri.ANALYST_POD_SUBSTRATE_CONTRACT_HASH,
        horizons: list[int] | None = None,
        dry_run: bool = True,
        model_version: str = overlay.POD_SUBSTRATE_TRUST_REGIME_MODEL_VERSION,
        signal_key: str = "trust_score") -> dict[str, Any]:
    horizons = horizons or list(DEFAULT_HORIZONS)
    out: dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "region": region,
        "symbols": symbols,
        "anchors": anchors,
        "horizons": horizons,
        "model_version": model_version,
        "object_type": overlay.OBJECT_TYPE,
        "signal_name": DEFAULT_SIGNAL,
        "overlay_family": "analyst_pod_substrate_trust",
        "totals": {"loaded": 0, "written": 0, "skipped": 0},
        "per_anchor": {},
    }
    with get_engine().connect() as conn:
        ri.ensure_cache_tables(conn)
        rows = _rows_for_trust_signal(
            conn,
            symbols=symbols,
            anchors=anchors,
            region=region,
            baseline_hash=baseline_hash,
            pod_hash=pod_hash,
            signal_key=DEFAULT_SIGNAL,
        )
        out["totals"]["loaded"] = len(rows)
        for anchor in anchors:
            anchor_rows = [r for r in rows if r.get("anchor") == anchor]
            anchor_out = {"loaded": len(anchor_rows), "horizons": {}}
            for horizon in horizons:
                res = overlay.journal_rank_overlays(
                    conn,
                    anchor_rows,
                    run_ts=anchor,
                    horizon_days=int(horizon),
                    region=region,
                    model_version=model_version,
                    overlay_family="analyst_pod_substrate_trust",
                    signal_name=DEFAULT_SIGNAL,
                    signal_key=signal_key,
                    dry_run=dry_run,
                )
                anchor_out["horizons"][str(horizon)] = {
                    "n": res["n"],
                    "written": res["written"],
                    "skipped": res["skipped"],
                    "sample": res["sample"][:1],
                }
                out["totals"]["written"] += int(res["written"])
                out["totals"]["skipped"] += int(res["skipped"])
            out["per_anchor"][anchor] = anchor_out
        if not dry_run:
            conn.commit()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=DEFAULT_SYMBOLS)
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--baseline-hash", default=diag.DEFAULT_BASELINE_HASH)
    ap.add_argument("--pod-hash", default=ri.ANALYST_POD_SUBSTRATE_CONTRACT_HASH)
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true",
                    help="Write rows. Without this, the command dry-runs.")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = run(
        symbols=[s.upper() for s in _csv(args.symbols, ())],
        anchors=_csv(args.anchors, DEFAULT_ANCHORS),
        region=args.region,
        baseline_hash=args.baseline_hash,
        pod_hash=args.pod_hash,
        horizons=_horizons(args.horizons),
        dry_run=args.dry_run or not args.yes,
    )
    print(json.dumps(res, indent=2, sort_keys=True, default=str)
          if args.json else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
