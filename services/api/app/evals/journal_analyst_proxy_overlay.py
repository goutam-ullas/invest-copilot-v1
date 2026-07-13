# app/evals/journal_analyst_proxy_overlay.py
"""Journal cached E1.1 analyst_proxy rows as ship-dark rank overlays.

This makes zero LLM calls and does not alter published price distributions. It
reads cached ``xe_iter_analyst.proxy_scalar`` cross-sections and writes
``forecast_ledger`` rows with object_type=rank_overlay.
"""
from __future__ import annotations

import argparse
import json
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import llm_rank_overlay as overlay
from . import rank_ic_iterate as ri


DEFAULT_REGION = "us"
DEFAULT_HORIZONS = (180, 365)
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


def _csv(value: str | None, default: tuple[str, ...]) -> list[str]:
    if not value:
        return list(default)
    return [x.strip() for x in value.split(",") if x.strip()]


def _horizons(value: str | None) -> list[int]:
    return [int(x) for x in _csv(value, tuple(str(x) for x in DEFAULT_HORIZONS))]


def _json_load(v: Any) -> Any:
    if v is None or isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return None


def _find_sector(obj: Any) -> str | None:
    if isinstance(obj, dict):
        for key in ("sector", "gics_sector", "sector_name", "fmp_sector"):
            val = obj.get(key)
            if val:
                return str(val)
        for val in obj.values():
            found = _find_sector(val)
            if found:
                return found
    if isinstance(obj, list):
        for val in obj:
            found = _find_sector(val)
            if found:
                return found
    return None


def _load_anchor_rows(conn, *, region: str, contract_hash: str,
                      anchor: str, source_seat_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT a.symbol, a.region, a.anchor, a.contract_hash, a.proxy_scalar,
               c.spot, c.inversion_json, c.prior_growth_json
          FROM xe_iter_analyst a
          JOIN xe_iter_context c
            ON a.symbol = c.symbol
           AND a.region = c.region
           AND a.anchor = c.anchor
         WHERE a.region = :region
           AND a.contract_hash = :contract_hash
           AND a.anchor = :anchor
           AND a.proxy_scalar IS NOT NULL
         ORDER BY a.symbol
    """), {
        "region": region,
        "contract_hash": contract_hash,
        "anchor": anchor,
    }).mappings().all()
    out: list[dict[str, Any]] = []
    for row in rows:
        inversion = _json_load(row["inversion_json"]) or {}
        prior = _json_load(row["prior_growth_json"]) or {}
        sector = _find_sector(inversion) or _find_sector(prior) or "UNKNOWN"
        out.append({
            "symbol": row["symbol"],
            "region": row["region"],
            "anchor": row["anchor"],
            "sector": sector,
            "raw_proxy": row["proxy_scalar"],
            "spot": row["spot"],
            "source_contract_hash": row["contract_hash"],
            "source_model_version": "xe_iter_analyst",
            "source_seat_id": source_seat_id,
        })
    return out


def run(*, contract_hash: str, region: str = DEFAULT_REGION,
        anchors: list[str] | None = None, horizons: list[int] | None = None,
        dry_run: bool = True,
        model_version: str = overlay.RAW_PROXY_MODEL_VERSION,
        overlay_family: str = "analyst_proxy",
        signal_name: str = "raw_proxy",
        source_seat_id: str = "analyst_proxy") -> dict[str, Any]:
    anchors = anchors or list(DEFAULT_ANCHORS)
    horizons = horizons or list(DEFAULT_HORIZONS)
    eng = get_engine()
    out: dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "region": region,
        "contract_hash_input": contract_hash,
        "contract_hash": None,
        "anchors": anchors,
        "horizons": horizons,
        "model_version": model_version,
        "overlay_family": overlay_family,
        "signal_name": signal_name,
        "source_seat_id": source_seat_id,
        "object_type": overlay.OBJECT_TYPE,
        "per_anchor": {},
        "totals": {"loaded": 0, "written": 0, "skipped": 0},
    }
    with eng.connect() as conn:
        ri.ensure_cache_tables(conn)
        full_hash = ri._resolve_hash(conn, contract_hash, region)
        if full_hash is None:
            return {
                **out,
                "ok": False,
                "reason": f"no_or_ambiguous_hash:{contract_hash}",
            }
        out["contract_hash"] = full_hash
        for anchor in anchors:
            rows = _load_anchor_rows(
                conn, region=region, contract_hash=full_hash, anchor=anchor,
                source_seat_id=source_seat_id)
            out["totals"]["loaded"] += len(rows)
            anchor_out = {"loaded": len(rows), "horizons": {}}
            for horizon in horizons:
                res = overlay.journal_rank_overlays(
                    conn,
                    rows,
                    run_ts=anchor,
                    horizon_days=int(horizon),
                    region=region,
                    model_version=model_version,
                    overlay_family=overlay_family,
                    signal_name=signal_name,
                    dry_run=dry_run,
                )
                anchor_out["horizons"][str(horizon)] = {
                    "written": res["written"],
                    "skipped": res["skipped"],
                    "n": res["n"],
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
    ap.add_argument("--contract-hash", required=True)
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--anchors", default=",".join(DEFAULT_ANCHORS))
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true",
                    help="Write rows. Without this, the command dry-runs.")
    ap.add_argument("--model-version", default=overlay.RAW_PROXY_MODEL_VERSION)
    ap.add_argument("--overlay-family", default="analyst_proxy")
    ap.add_argument("--signal-name", default="raw_proxy")
    ap.add_argument("--source-seat-id", default="analyst_proxy")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    dry_run = args.dry_run or not args.yes
    res = run(
        contract_hash=args.contract_hash,
        region=args.region,
        anchors=_csv(args.anchors, DEFAULT_ANCHORS),
        horizons=_horizons(args.horizons),
        dry_run=dry_run,
        model_version=args.model_version,
        overlay_family=args.overlay_family,
        signal_name=args.signal_name,
        source_seat_id=args.source_seat_id,
    )
    print(json.dumps(res, indent=2, sort_keys=True) if args.json else res)
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
