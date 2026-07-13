# app/evals/substrate_overlay_validation.py
"""Broadened validation for substrate-gated LLM rank overlays.

Zero LLM calls. Reads cached xe_iter_analyst proxy rows and compares:
  - raw proxy
  - coarse regime-gated proxy
  - shared-substrate-gated proxy

on the broad 9-anchor E1.1 cache.
"""
from __future__ import annotations

import argparse
import json
import math
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import llm_rank_overlay as overlay
from ..engines.expectations import shared_research_substrate as substrate
from . import rank_ic_iterate as ri
from .rank_ic_probe import _sign_test, _spearman


DEFAULT_REGION = "us"
DEFAULT_CONTRACT_HASH = (
    "fc3a012a8470fd1dcd30885ac8b21573fb26af66a47485bf8d5a8a594c5429b7"
)
DEFAULT_ANCHORS = (
    "2017-01-03,2018-01-02,2019-01-02,2020-01-02,2021-01-04,"
    "2022-01-03,2023-01-03,2024-01-02,2025-01-02"
)
DEFAULT_HORIZONS = (180, 365)


def _csv_dates(v: str | None) -> list[str]:
    return [x.strip() for x in str(v or "").split(",") if x.strip()]


def _safe_float(v: Any) -> float | None:
    try:
        if v is None:
            return None
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _find_sector(obj: Any) -> str | None:
    if isinstance(obj, dict):
        for key in ("sector", "gics_sector", "sector_name", "fmp_sector"):
            if obj.get(key):
                return str(obj[key])
        for val in obj.values():
            got = _find_sector(val)
            if got:
                return got
    if isinstance(obj, list):
        for val in obj:
            got = _find_sector(val)
            if got:
                return got
    return None


def _load_rows(conn, *, contract_hash: str, region: str,
               anchors: list[str]) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT a.symbol, a.region, a.anchor, a.proxy_scalar,
               c.realized_180d, c.realized_365d, c.inversion_json,
               c.prior_growth_json
          FROM xe_iter_analyst a
          JOIN xe_iter_context c
            ON a.symbol=c.symbol AND a.region=c.region AND a.anchor=c.anchor
         WHERE a.region=:region
           AND a.contract_hash=:contract_hash
           AND a.anchor = ANY(:anchors)
           AND a.proxy_scalar IS NOT NULL
         ORDER BY a.anchor, a.symbol
    """), {
        "region": region,
        "contract_hash": contract_hash,
        "anchors": anchors,
    }).mappings().all()
    out: list[dict[str, Any]] = []
    gate_by_anchor: dict[str, dict[str, Any]] = {}
    for r in rows:
        inv = ri._json_load(r["inversion_json"]) or {}
        prior = ri._json_load(r["prior_growth_json"]) or {}
        sector = _find_sector(inv) or _find_sector(prior) or "UNKNOWN"
        anchor = str(r["anchor"])
        if anchor not in gate_by_anchor:
            gate_by_anchor[anchor] = overlay.regime_gate(conn, anchor, region)
        raw = _safe_float(r["proxy_scalar"])
        coarse = overlay.apply_regime_gate(
            raw, sector, _safe_float(gate_by_anchor[anchor].get("gate")) or 0.0)
        sub = substrate.substrate_for_symbol(
            conn, str(r["symbol"]), sector=sector, as_of=anchor, region=region)
        out.append({
            "symbol": str(r["symbol"]),
            "anchor": anchor,
            "sector": sector,
            "raw_proxy": raw,
            "coarse_gate": coarse,
            "substrate_gate": substrate.apply_substrate_overlay(raw, sub),
            "realized_180": _safe_float(r["realized_180d"]),
            "realized_365": _safe_float(r["realized_365d"]),
            "substrate": sub,
        })
    return out


def _rank_ic(rows: list[dict[str, Any]], signal: str,
             realized_key: str) -> float | None:
    pairs = [
        (float(r[signal]), float(r[realized_key]))
        for r in rows
        if r.get(signal) is not None and r.get(realized_key) is not None
    ]
    if len(pairs) < 2:
        return None
    return _spearman([p[0] for p in pairs], [p[1] for p in pairs])


def _sector_neutral_ic(rows: list[dict[str, Any]], signal: str,
                       realized_key: str) -> float | None:
    by_sector: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row.get(signal) is None or row.get(realized_key) is None:
            continue
        by_sector.setdefault(str(row.get("sector") or "UNKNOWN"), []).append(row)
    pairs: list[tuple[float, float]] = []
    for sector_rows in by_sector.values():
        if len(sector_rows) < 2:
            continue
        xs = [float(r[signal]) for r in sector_rows]
        ys = [float(r[realized_key]) for r in sector_rows]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        pairs.extend((x - mx, y - my) for x, y in zip(xs, ys))
    if len(pairs) < 2:
        return None
    return _spearman([p[0] for p in pairs], [p[1] for p in pairs])


def _score(rows: list[dict[str, Any]], signal: str, horizon: int) -> dict:
    realized_key = f"realized_{int(horizon)}"
    per_anchor = []
    for anchor in sorted({r["anchor"] for r in rows}):
        ar = [r for r in rows if r["anchor"] == anchor]
        per_anchor.append({
            "anchor": anchor,
            "n": len([r for r in ar if r.get(signal) is not None
                      and r.get(realized_key) is not None]),
            "rank_ic": _rank_ic(ar, signal, realized_key),
            "sector_neutral_ic": _sector_neutral_ic(ar, signal, realized_key),
        })
    return {
        "pooled_rank_ic": _mean([a["rank_ic"] for a in per_anchor]),
        "pooled_sector_neutral_ic": _mean(
            [a["sector_neutral_ic"] for a in per_anchor]),
        "sign_test": _sign_test([a["rank_ic"] for a in per_anchor]),
        "sector_neutral_sign_test": _sign_test(
            [a["sector_neutral_ic"] for a in per_anchor]),
        "per_anchor": per_anchor,
    }


def _mean(vals: list[Any]) -> float | None:
    xs = [float(v) for v in vals if isinstance(v, (int, float))]
    return sum(xs) / len(xs) if xs else None


def run(*, contract_hash: str = DEFAULT_CONTRACT_HASH,
        region: str = DEFAULT_REGION,
        anchors: list[str] | None = None,
        horizons: tuple[int, ...] = DEFAULT_HORIZONS) -> dict:
    anchors = anchors or _csv_dates(DEFAULT_ANCHORS)
    with get_engine().connect() as conn:
        ri.ensure_cache_tables(conn)
        full_hash = ri._resolve_hash(conn, contract_hash, region) or contract_hash
        rows = _load_rows(
            conn, contract_hash=full_hash, region=region, anchors=anchors)
    signals = ("raw_proxy", "coarse_gate", "substrate_gate")
    by_horizon = {}
    for h in horizons:
        scores = {sig: _score(rows, sig, int(h)) for sig in signals}
        by_horizon[str(h)] = {
            "scores": scores,
            "ranking": sorted([
                {
                    "signal": sig,
                    "pooled_rank_ic": score["pooled_rank_ic"],
                    "pooled_sector_neutral_ic": score["pooled_sector_neutral_ic"],
                    "sign_test": score["sign_test"],
                    "sector_neutral_sign_test":
                        score["sector_neutral_sign_test"],
                }
                for sig, score in scores.items()
            ], key=lambda x: (
                x["pooled_rank_ic"] is not None,
                x["pooled_rank_ic"] if x["pooled_rank_ic"] is not None else -9,
                x["pooled_sector_neutral_ic"]
                if x["pooled_sector_neutral_ic"] is not None else -9,
            ), reverse=True),
        }
    substrate_rows = [r for r in rows if (r.get("substrate") or {}).get(
        "segment_mix", {}).get("ok")]
    return {
        "ok": True,
        "contract_hash": full_hash,
        "n_rows": len(rows),
        "n_with_segment_mix": len(substrate_rows),
        "anchors": anchors,
        "by_horizon": by_horizon,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--contract-hash", default=DEFAULT_CONTRACT_HASH)
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--anchors", default=DEFAULT_ANCHORS)
    ap.add_argument("--horizons", default="180,365")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = run(
        contract_hash=args.contract_hash,
        region=args.region,
        anchors=_csv_dates(args.anchors),
        horizons=tuple(int(x) for x in _csv_dates(args.horizons)),
    )
    print(json.dumps(res, indent=2, sort_keys=True) if args.json else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
