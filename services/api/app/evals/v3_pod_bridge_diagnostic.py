# app/evals/v3_pod_bridge_diagnostic.py
"""Cached diagnostics for the E1.1 Step-3 V3 pod bridge.

Zero LLM calls. Reads cached xe_iter_analyst rows for:
  - V3 A1/A2 pod
  - production notch layer
  - original single iter_analyst baseline

Then scores bridge-only ranking surfaces against realized 180d/365d returns.
"""
from __future__ import annotations

import argparse
import json
import math
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import llm_rank_overlay as rank_overlay
from ..engines.expectations import shared_research_substrate as substrate
from . import rank_ic_iterate as ri
from .rank_ic_probe import _sign_test, _spearman


DEFAULT_REGION = "us"
DEFAULT_BASELINE_HASH = (
    "fc3a012a8470fd1dcd30885ac8b21573fb26af66a47485bf8d5a8a594c5429b7"
)
DEFAULT_SYMBOLS = (
    "AAPL,AMAT,AMD,AMZN,AVGO,CAT,COP,COST,CRM,CVX,DE,DIS,GOOGL,HD,"
    "INTC,JNJ,LLY,META,MRK,MSFT,MU,NFLX,NVDA,NOW,OXY,PEP,PFE,PG,UNH,XOM"
)
DEFAULT_ANCHORS = "2021-01-04,2022-01-03,2023-01-03"
DEFAULT_HORIZONS = (180, 365)


def _csv(v: str | None) -> list[str]:
    return [x.strip().upper() for x in str(v or "").split(",") if x.strip()]


def _csv_dates(v: str | None) -> list[str]:
    return [x.strip() for x in str(v or "").split(",") if x.strip()]


def _json_load(v: Any) -> Any:
    if v is None or isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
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


def _sector_from_context(ctx: dict) -> str:
    def find(obj: Any) -> str | None:
        if isinstance(obj, dict):
            for k in ("sector", "gics_sector", "sector_name", "fmp_sector"):
                if obj.get(k):
                    return str(obj[k])
            for val in obj.values():
                got = find(val)
                if got:
                    return got
        elif isinstance(obj, list):
            for val in obj:
                got = find(val)
                if got:
                    return got
        return None

    return (find(ctx.get("inversion")) or find(ctx.get("prior_growth"))
            or "UNKNOWN")


def _seat_proxy(payload: dict | None) -> float | None:
    if not isinstance(payload, dict):
        return None
    if isinstance(payload.get("seats"), list):
        return ri._notch_layer_proxy_scalar(payload)
    return ri._proxy_scalar(payload, "notches")


def _p_exceed(payload: dict | None) -> float | None:
    vals: list[float] = []
    if not isinstance(payload, dict):
        return None
    seats = payload.get("seats") if isinstance(payload.get("seats"), list) else [payload]
    for seat in seats or []:
        if not isinstance(seat, dict) or seat.get("abstained"):
            continue
        if seat.get("seat_kind") not in (None, "llm"):
            continue
        for val in (seat.get("p_exceed") or {}).values():
            fv = _safe_float(val)
            if fv is not None:
                vals.append(fv - 0.5)
    return sum(vals) / len(vals) if vals else None


def _load_payloads(conn, *, symbol: str, region: str, anchor: str,
                   hashes: dict[str, str]) -> dict[str, Any]:
    rows = conn.execute(text("""
        SELECT contract_hash, seat_output_json, proxy_scalar
          FROM xe_iter_analyst
         WHERE symbol=:s AND region=:r AND anchor=:a
           AND contract_hash = ANY(:hashes)
    """), {
        "s": symbol,
        "r": region,
        "a": anchor,
        "hashes": list(hashes.values()),
    }).mappings().all()
    by_hash = {r["contract_hash"]: r for r in rows}
    out: dict[str, Any] = {}
    for name, h in hashes.items():
        row = by_hash.get(h)
        payload = _json_load(row["seat_output_json"]) if row else None
        out[f"{name}_payload"] = payload
        out[f"{name}_proxy_db"] = _safe_float(row["proxy_scalar"] if row else None)
        out[f"{name}_proxy"] = _seat_proxy(payload)
        out[f"{name}_p_exceed"] = _p_exceed(payload)
    return out


def _load_rows(conn, *, symbols: list[str], anchors: list[str], region: str,
               baseline_hash: str, pod_hash: str) -> list[dict[str, Any]]:
    hashes = {
        "pod": pod_hash,
        "notch": ri.NOTCH_LAYER_CONTRACT_HASH,
        "iter": baseline_hash,
    }
    rows: list[dict[str, Any]] = []
    for anchor in anchors:
        gate = rank_overlay.regime_gate(conn, anchor, region)
        gate_value = _safe_float(gate.get("gate")) or 0.0
        for sym in symbols:
            ctx = ri._read_context(conn, sym, region, anchor)
            if not ctx:
                continue
            loaded = _load_payloads(
                conn, symbol=sym, region=region, anchor=anchor, hashes=hashes)
            row = {
                "symbol": sym,
                "anchor": anchor,
                "sector": _sector_from_context(ctx),
                "realized_180": _safe_float(ctx.get("realized_180d")),
                "realized_365": _safe_float(ctx.get("realized_365d")),
                "regime_gate": gate_value,
                **{k: v for k, v in loaded.items() if not k.endswith("_payload")},
            }
            row["pod_regime_gate"] = rank_overlay.apply_regime_gate(
                row.get("pod_proxy"), row.get("sector"), gate_value)
            sub = substrate.substrate_for_symbol(
                conn, sym, sector=row.get("sector"), as_of=anchor, region=region)
            row["substrate"] = sub
            row["pod_substrate_gate"] = substrate.apply_substrate_overlay(
                row.get("pod_proxy"), sub)
            rows.append(row)
    return rows


def _zscore(xs: list[float | None]) -> list[float | None]:
    vals = [float(x) for x in xs if x is not None]
    if len(vals) < 2:
        return [None] * len(xs)
    mean = sum(vals) / len(vals)
    sd = math.sqrt(sum((x - mean) ** 2 for x in vals) / len(vals))
    if sd <= 0:
        return [None] * len(xs)
    return [None if x is None else (float(x) - mean) / sd for x in xs]


def _attach_anchor_transforms(rows: list[dict[str, Any]]) -> None:
    signals = (
        "pod_proxy", "notch_proxy", "iter_proxy", "pod_p_exceed",
        "notch_p_exceed", "iter_p_exceed", "pod_regime_gate",
        "pod_substrate_gate",
    )
    for anchor in sorted({r["anchor"] for r in rows}):
        ar = [r for r in rows if r["anchor"] == anchor]
        for sig in signals:
            z = _zscore([r.get(sig) for r in ar])
            for row, zv in zip(ar, z):
                row[f"{sig}_z"] = zv
        for row in ar:
            row["pod_minus_notch"] = (
                row["pod_proxy_z"] - row["notch_proxy_z"]
                if row.get("pod_proxy_z") is not None
                and row.get("notch_proxy_z") is not None else None
            )
            row["pod_minus_iter"] = (
                row["pod_proxy_z"] - row["iter_proxy_z"]
                if row.get("pod_proxy_z") is not None
                and row.get("iter_proxy_z") is not None else None
            )
            row["blend_pod_notch_25"] = (
                0.25 * row["pod_proxy_z"] + 0.75 * row["notch_proxy_z"]
                if row.get("pod_proxy_z") is not None
                and row.get("notch_proxy_z") is not None else None
            )
            row["blend_pod_notch_50"] = (
                0.50 * row["pod_proxy_z"] + 0.50 * row["notch_proxy_z"]
                if row.get("pod_proxy_z") is not None
                and row.get("notch_proxy_z") is not None else None
            )
            row["blend_pod_iter_notch"] = (
                0.20 * row["pod_proxy_z"] + 0.40 * row["iter_proxy_z"]
                + 0.40 * row["notch_proxy_z"]
                if row.get("pod_proxy_z") is not None
                and row.get("iter_proxy_z") is not None
                and row.get("notch_proxy_z") is not None else None
            )


def _sector_neutral_pairs(rows: list[dict[str, Any]], signal: str,
                          realized_key: str) -> list[tuple[float, float]]:
    by_sector: dict[str, list[dict]] = {}
    for row in rows:
        if row.get(signal) is None or row.get(realized_key) is None:
            continue
        by_sector.setdefault(str(row.get("sector") or "UNKNOWN"), []).append(row)
    out: list[tuple[float, float]] = []
    for sector_rows in by_sector.values():
        if len(sector_rows) < 2:
            continue
        sx = [float(r[signal]) for r in sector_rows]
        sy = [float(r[realized_key]) for r in sector_rows]
        mx, my = sum(sx) / len(sx), sum(sy) / len(sy)
        out.extend((x - mx, y - my) for x, y in zip(sx, sy))
    return out


def _ic(rows: list[dict[str, Any]], signal: str, realized_key: str) -> float | None:
    pairs = [
        (float(r[signal]), float(r[realized_key]))
        for r in rows if r.get(signal) is not None and r.get(realized_key) is not None
    ]
    if len(pairs) < 2:
        return None
    return _spearman([p[0] for p in pairs], [p[1] for p in pairs])


def _sn_ic(rows: list[dict[str, Any]], signal: str,
           realized_key: str) -> float | None:
    pairs = _sector_neutral_pairs(rows, signal, realized_key)
    if len(pairs) < 2:
        return None
    return _spearman([p[0] for p in pairs], [p[1] for p in pairs])


def _score(rows: list[dict[str, Any]], signal: str, horizon: int) -> dict:
    realized_key = f"realized_{horizon}"
    per_anchor = []
    for anchor in sorted({r["anchor"] for r in rows}):
        ar = [r for r in rows if r["anchor"] == anchor]
        per_anchor.append({
            "anchor": anchor,
            "n": len([r for r in ar if r.get(signal) is not None]),
            "rank_ic": _ic(ar, signal, realized_key),
            "sector_neutral_ic": _sn_ic(ar, signal, realized_key),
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


def _diagnose_2022(rows: list[dict[str, Any]], horizon: int) -> dict:
    ar = [r for r in rows if r["anchor"] == "2022-01-03"]
    key = f"realized_{horizon}"
    pod_ranked = sorted(
        [r for r in ar if r.get("pod_proxy") is not None and r.get(key) is not None],
        key=lambda r: float(r["pod_proxy"]),
        reverse=True,
    )
    return {
        "top_pod": [
            {"symbol": r["symbol"], "sector": r["sector"],
             "pod_proxy": r.get("pod_proxy"), "notch_proxy": r.get("notch_proxy"),
             "iter_proxy": r.get("iter_proxy"), "realized": r.get(key)}
            for r in pod_ranked[:10]
        ],
        "bottom_pod": [
            {"symbol": r["symbol"], "sector": r["sector"],
             "pod_proxy": r.get("pod_proxy"), "notch_proxy": r.get("notch_proxy"),
             "iter_proxy": r.get("iter_proxy"), "realized": r.get(key)}
            for r in pod_ranked[-10:]
        ],
    }


def run(*, symbols: list[str], anchors: list[str], region: str = DEFAULT_REGION,
        baseline_hash: str = DEFAULT_BASELINE_HASH,
        pod_hash: str = ri.ANALYST_POD_CONTRACT_HASH,
        horizons: tuple[int, ...] = DEFAULT_HORIZONS) -> dict:
    with get_engine().connect() as conn:
        baseline_full = ri._resolve_hash(conn, baseline_hash, region) or baseline_hash
        pod_full = ri._resolve_hash(conn, pod_hash, region) or pod_hash
        rows = _load_rows(
            conn, symbols=symbols, anchors=anchors, region=region,
            baseline_hash=baseline_full, pod_hash=pod_full)
    _attach_anchor_transforms(rows)

    signals = [
        "pod_proxy", "notch_proxy", "iter_proxy",
        "pod_regime_gate", "pod_minus_notch", "pod_minus_iter",
        "pod_substrate_gate",
        "blend_pod_notch_25", "blend_pod_notch_50",
        "blend_pod_iter_notch", "pod_p_exceed", "notch_p_exceed",
        "iter_p_exceed",
    ]
    by_horizon = {}
    for horizon in horizons:
        scores = {sig: _score(rows, sig, int(horizon)) for sig in signals}
        ranked = sorted(
            scores.items(),
            key=lambda kv: (
                kv[1]["pooled_rank_ic"] is not None,
                kv[1]["pooled_rank_ic"] if kv[1]["pooled_rank_ic"] is not None else -9,
                kv[1]["pooled_sector_neutral_ic"]
                if kv[1]["pooled_sector_neutral_ic"] is not None else -9,
            ),
            reverse=True,
        )
        by_horizon[str(horizon)] = {
            "scores": scores,
            "ranking": [
                {
                    "signal": sig,
                    "pooled_rank_ic": sc["pooled_rank_ic"],
                    "pooled_sector_neutral_ic": sc["pooled_sector_neutral_ic"],
                    "sign_test": sc["sign_test"],
                    "sector_neutral_sign_test": sc["sector_neutral_sign_test"],
                }
                for sig, sc in ranked
            ],
            "diagnose_2022": _diagnose_2022(rows, int(horizon)),
        }
    return {
        "ok": True,
        "n_rows": len(rows),
        "symbols": symbols,
        "anchors": anchors,
        "baseline_hash": baseline_hash,
        "pod_hash": pod_full,
        "notch_hash": ri.NOTCH_LAYER_CONTRACT_HASH,
        "by_horizon": by_horizon,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=DEFAULT_SYMBOLS)
    ap.add_argument("--anchors", default=DEFAULT_ANCHORS)
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--baseline-hash", default=DEFAULT_BASELINE_HASH)
    ap.add_argument("--pod-hash", default=ri.ANALYST_POD_CONTRACT_HASH)
    ap.add_argument("--horizons", default="180,365")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = run(
        symbols=_csv(args.symbols),
        anchors=_csv_dates(args.anchors),
        region=args.region,
        baseline_hash=args.baseline_hash,
        pod_hash=args.pod_hash,
        horizons=tuple(int(x) for x in _csv_dates(args.horizons)),
    )
    print(json.dumps(res, indent=2, sort_keys=True) if args.json else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
