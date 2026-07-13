# app/engines/expectations/llm_rank_overlay.py
"""Ship-dark LLM rank overlays for the expectations engine.

This module deliberately does not alter published distributions. It exposes the
conservative, deterministic regime gate proven in the E1.1 bridge eval so callers
can journal or evaluate an LLM rank overlay separately from fair-value pricing.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from . import common


RAW_PROXY_MODEL_VERSION = "analyst_proxy_rank_overlay:v1"
POD_PROXY_MODEL_VERSION = "analyst_pod_proxy_rank_overlay:v1"
POD_SUBSTRATE_PROXY_MODEL_VERSION = "analyst_pod_substrate_proxy_rank_overlay:v1"
POD_SUBSTRATE_TRUST_REGIME_MODEL_VERSION = (
    "analyst_pod_substrate_trust_regime_lambda075_overlay:v1"
)
REGIME_GATE_MODEL_VERSION = "analyst_proxy_regime_overlay:v1"
OBJECT_TYPE = "rank_overlay"


DEFAULT_REGIME_GATE_PARAMS = {
    "haircut": 0.50,
    "rescue": 0.25,
    "tilt": 1.00,
}


SECTOR_EXPOSURES = {
    "Technology": {"duration": 1.00, "inflation_beneficiary": 0.00},
    "Communication Services": {"duration": 0.80, "inflation_beneficiary": 0.00},
    "Consumer Cyclical": {"duration": 0.65, "inflation_beneficiary": 0.00},
    "Industrials": {"duration": 0.30, "inflation_beneficiary": 0.10},
    "Healthcare": {"duration": 0.15, "inflation_beneficiary": 0.20},
    "Consumer Defensive": {"duration": 0.05, "inflation_beneficiary": 0.25},
    "Basic Materials": {"duration": 0.10, "inflation_beneficiary": 0.45},
    "Energy": {"duration": 0.00, "inflation_beneficiary": 1.00},
    "Utilities": {"duration": 0.35, "inflation_beneficiary": 0.00},
    "Real Estate": {"duration": 0.85, "inflation_beneficiary": 0.00},
    "Financial Services": {"duration": 0.00, "inflation_beneficiary": 0.15},
    "Financials": {"duration": 0.00, "inflation_beneficiary": 0.15},
}


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def sector_exposure(sector: str | None) -> dict[str, float]:
    return SECTOR_EXPOSURES.get(str(sector or ""), {
        "duration": 0.25,
        "inflation_beneficiary": 0.0,
    })


def regime_gate(conn, anchor: Any, region: str = "us") -> dict:
    """Return a PIT macro gate in [0, 1].

    The gate is high when inflation/rate pressure coincides with market
    extension. It uses only dated inputs through ``regime_conditioner`` and
    returns neutral on missing data or errors.
    """
    try:
        from . import regime_conditioner as rc
        rt = rc.regime_temperature(conn, as_of=anchor, region=region)
        if rt.get("ok"):
            comps = rt.get("components") or {}
            policy = ((comps.get("policy_gap") or {}).get("norm") or 0.0)
            rate = ((comps.get("rate_impulse") or {}).get("norm") or 0.0)
            ext = ((comps.get("market_extension") or {}).get("norm") or 0.0)
            raw = max(0.0, 0.55 * float(policy) + 0.35 * float(rate)
                      + 0.10 * float(ext))
            gate = _clamp(raw * max(0.0, float(ext)))
            damping = max(0.0, float(rt.get("damping_temperature", 0.0) or 0.0))
            return {
                "gate": round(max(gate, damping), 4),
                "source": "regime_conditioner",
                "regime_temperature": rt,
            }
        return {
            "gate": 0.0,
            "source": "regime_conditioner_neutral",
            "regime_temperature": rt,
        }
    except Exception as e:
        return {"gate": 0.0, "source": "error_neutral", "error": str(e)}


def apply_regime_gate(raw_proxy: float | None, sector: str | None,
                      gate: float, params: dict[str, float] | None = None,
                      ) -> float | None:
    """Apply the conservative sector/regime transform to a raw LLM rank proxy."""
    if raw_proxy is None:
        return None
    p = dict(DEFAULT_REGIME_GATE_PARAMS)
    p.update(params or {})
    x = float(raw_proxy)
    exp = sector_exposure(sector)
    duration = exp["duration"]
    beneficiary = exp["inflation_beneficiary"]
    adjusted = x
    if x > 0:
        adjusted -= float(gate) * duration * p["haircut"] * x
    elif x < 0:
        adjusted += float(gate) * beneficiary * p["rescue"] * abs(x)
    adjusted += float(gate) * p["tilt"] * (beneficiary - duration)
    return adjusted


def rank_overlay(raw_proxy: float | None, sector: str | None, *,
                 conn=None, anchor: Any = None, region: str = "us",
                 params: dict[str, float] | None = None) -> dict:
    """Return a journalable, ship-dark LLM rank overlay payload."""
    gate_info = regime_gate(conn, anchor, region) if conn is not None else {
        "gate": 0.0,
        "source": "no_connection_neutral",
    }
    gate = float(gate_info.get("gate") or 0.0)
    adjusted = apply_regime_gate(raw_proxy, sector, gate, params=params)
    return {
        "ok": adjusted is not None,
        "model_version": "llm_rank_overlay:regime_gate:v1",
        "raw_proxy": raw_proxy,
        "adjusted_proxy": adjusted,
        "sector": sector,
        "sector_exposure": sector_exposure(sector),
        "regime_gate": gate_info,
        "params": dict(DEFAULT_REGIME_GATE_PARAMS if params is None else params),
        "ship_dark": True,
    }


def _rank_percentiles(values: list[float | None]) -> list[float | None]:
    """Return ascending rank percentiles with average ties; higher is better."""
    indexed: list[tuple[float, int]] = []
    for i, v in enumerate(values):
        if v is None:
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if fv == fv:
            indexed.append((fv, i))
    out: list[float | None] = [None] * len(values)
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
        avg_pos = (j + k) / 2.0
        pct = avg_pos / float(n - 1)
        for m in range(j, k + 1):
            out[indexed[m][1]] = pct
        j = k + 1
    return out


def attach_rank_percentiles(overlays: list[dict[str, Any]],
                            *,
                            signal_key: str = "raw_proxy",
                            sector_key: str = "sector") -> list[dict[str, Any]]:
    """Attach cross-sectional and sector rank percentiles to overlay records."""
    rows = [dict(o) for o in overlays]
    all_pct = _rank_percentiles([o.get(signal_key) for o in rows])
    for o, pct in zip(rows, all_pct):
        o["rank_percentile"] = pct

    by_sector: dict[str, list[int]] = {}
    for i, o in enumerate(rows):
        sector = str(o.get(sector_key) or "UNKNOWN")
        by_sector.setdefault(sector, []).append(i)
    for idxs in by_sector.values():
        pcts = _rank_percentiles([rows[i].get(signal_key) for i in idxs])
        for i, pct in zip(idxs, pcts):
            rows[i]["sector_rank_percentile"] = pct
    return rows


def build_rank_overlay_payload(record: dict[str, Any], *,
                               horizon_days: int,
                               model_version: str = RAW_PROXY_MODEL_VERSION,
                               signal_key: str = "raw_proxy",
                               overlay_family: str = "analyst_proxy",
                               signal_name: str | None = None) -> dict[str, Any]:
    """Build the immutable, forecast-only payload stored in forecast_ledger."""
    payload = {
        "ok": record.get(signal_key) is not None,
        "overlay_family": overlay_family,
        "signal_name": signal_name or signal_key,
        "raw_signal": record.get(signal_key),
        "rank_percentile": record.get("rank_percentile"),
        "sector_rank_percentile": record.get("sector_rank_percentile"),
        "sector": record.get("sector"),
        "horizon_days": int(horizon_days),
        "model_version": model_version,
        "source_model_version": record.get("source_model_version"),
        "source_contract_hash": record.get("source_contract_hash"),
        "source_seat_id": record.get("source_seat_id"),
        "source_anchor": record.get("anchor"),
        "source": record.get("source") or "xe_iter_analyst.proxy_scalar",
        "ship_dark": True,
        "does_not_affect_price": True,
    }
    if record.get("adjusted_proxy") is not None:
        payload["adjusted_signal"] = record.get("adjusted_proxy")
    if record.get("regime_gate") is not None:
        payload["regime_gate"] = record.get("regime_gate")
    if record.get("params") is not None:
        payload["params"] = record.get("params")
    return payload


def journal_rank_overlays(conn, overlays: list[dict[str, Any]], *,
                          run_ts: Any,
                          horizon_days: int,
                          region: str = "us",
                          model_version: str = RAW_PROXY_MODEL_VERSION,
                          object_type: str = OBJECT_TYPE,
                          signal_key: str = "raw_proxy",
                          overlay_family: str = "analyst_proxy",
                          signal_name: str | None = None,
                          dry_run: bool = False) -> dict[str, Any]:
    """Journal a same-run cross-section of ship-dark rank overlay rows.

    Percentiles are computed within the supplied cross-section, so callers should
    pass one anchor/region/horizon universe at a time.
    """
    run_dt = common._to_dt(run_ts)
    if run_dt is None:
        raise ValueError(f"invalid run_ts: {run_ts!r}")
    resolve_at = run_dt + timedelta(days=int(horizon_days))
    rows = attach_rank_percentiles(overlays, signal_key=signal_key)
    written = 0
    skipped = 0
    samples: list[dict[str, Any]] = []
    for row in rows:
        sym = str(row.get("symbol") or "").upper()
        if not sym or row.get(signal_key) is None:
            skipped += 1
            continue
        payload = build_rank_overlay_payload(
            row,
            horizon_days=int(horizon_days),
            model_version=model_version,
            signal_key=signal_key,
            overlay_family=overlay_family,
            signal_name=signal_name,
        )
        if len(samples) < 3:
            samples.append({"symbol": sym, "payload": payload})
        if dry_run:
            written += 1
            continue
        ok = common.insert_ledger_row(
            conn,
            symbol=sym,
            region=str(row.get("region") or region),
            run_ts=run_dt,
            model_version=model_version,
            object_type=object_type,
            payload=payload,
            horizon_days=int(horizon_days),
            resolve_at=resolve_at,
            spot_at_publish=row.get("spot"),
        )
        if ok:
            written += 1
        else:
            skipped += 1
    return {
        "ok": True,
        "dry_run": dry_run,
        "model_version": model_version,
        "object_type": object_type,
        "horizon_days": int(horizon_days),
        "n": len(rows),
        "written": written,
        "skipped": skipped,
        "sample": samples,
    }
