# app/engines/expectations/shared_research_substrate.py
"""Shared research substrate primitives for rank-overlay conditioning.

This is the deterministic, PIT-safe skeleton of the future shared research
substrate. It does not call LLMs. It joins:

  macro/regime conditioner → regime pressure gate
  sector taxonomy/conditioner → sector cycle tilt
  company_segments as-of → segment-mix exposure hints

The output is a versioned, journalable artifact that downstream overlay evals
can consume before the full macro/industry brief cache exists.
"""
from __future__ import annotations

import logging
import json
import re
from typing import Any

from sqlalchemy import text

from . import llm_rank_overlay
from . import research_artifacts
from . import sector_conditioner
from . import sector_taxonomy
from . import value_chain_taxonomy

log = logging.getLogger(__name__)

SUBSTRATE_VERSION = "shared_research_substrate:v0.1"


_SEGMENT_EXPOSURE_RULES: list[tuple[re.Pattern[str], dict[str, float]]] = [
    (re.compile(r"\b(cloud|software|subscription|saas|data center|datacenter|ai|"
                r"semiconductor|gpu|compute|advertis|digital|platform)\b", re.I),
     {"duration": 0.90, "inflation_beneficiary": 0.00,
      "consumer_discretionary": 0.25, "capex_cycle": 0.45}),
    (re.compile(r"\b(oil|gas|energy|upstream|downstream|refining|petroleum|"
                r"commodity|copper|mining|materials)\b", re.I),
     {"duration": 0.05, "inflation_beneficiary": 0.95,
      "consumer_discretionary": 0.05, "capex_cycle": 0.60}),
    (re.compile(r"\b(retail|restaurant|stores|consumer|apparel|travel|hotel|"
                r"booking|commerce|auto)\b", re.I),
     {"duration": 0.35, "inflation_beneficiary": 0.05,
      "consumer_discretionary": 0.85, "capex_cycle": 0.20}),
    (re.compile(r"\b(pharma|drug|health|medical|care|device|diagnostic|"
                r"insurance|benefits)\b", re.I),
     {"duration": 0.15, "inflation_beneficiary": 0.15,
      "consumer_discretionary": 0.05, "capex_cycle": 0.10}),
    (re.compile(r"\b(industrial|equipment|machinery|aerospace|defense|rail|"
                r"logistics|freight|construction)\b", re.I),
     {"duration": 0.30, "inflation_beneficiary": 0.15,
      "consumer_discretionary": 0.20, "capex_cycle": 0.75}),
    (re.compile(r"\b(beverage|food|household|tobacco|grocery|staples)\b", re.I),
     {"duration": 0.10, "inflation_beneficiary": 0.20,
      "consumer_discretionary": 0.05, "capex_cycle": 0.05}),
]

_DEFAULT_EXPOSURE = {
    "duration": 0.25,
    "inflation_beneficiary": 0.0,
    "consumer_discretionary": 0.25,
    "capex_cycle": 0.25,
    "credit_sensitivity": 0.25,
    "fx_sensitivity": 0.25,
    "regulatory_sensitivity": 0.25,
}

_SEGMENT_INDUSTRY_RULES: list[tuple[re.Pattern[str], tuple[str, str]]] = [
    (re.compile(r"\b(cloud|software|subscription|saas|data center|datacenter|ai|"
                r"compute|digital|platform)\b", re.I),
     ("Software & Cloud Infrastructure", "producer")),
    (re.compile(r"\b(semiconductor|gpu|chip|memory|foundry|wafer)\b", re.I),
     ("Semiconductors", "producer")),
    (re.compile(r"\b(advertis|commerce|marketplace|streaming|media)\b", re.I),
     ("Digital Platforms & Media", "platform")),
    (re.compile(r"\b(oil|gas|energy|upstream|downstream|refining|petroleum)\b", re.I),
     ("Energy", "producer")),
    (re.compile(r"\b(copper|mining|materials|chemical|commodity)\b", re.I),
     ("Materials", "producer")),
    (re.compile(r"\b(retail|restaurant|stores|consumer|apparel|travel|hotel|"
                r"booking|auto)\b", re.I),
     ("Consumer Discretionary", "seller")),
    (re.compile(r"\b(pharma|drug|medical|device|diagnostic|biotech)\b", re.I),
     ("Health Care Products", "producer")),
    (re.compile(r"\b(insurance|benefits|managed care|health care)\b", re.I),
     ("Managed Care", "payer")),
    (re.compile(r"\b(industrial|equipment|machinery|aerospace|defense|rail|"
                r"logistics|freight|construction)\b", re.I),
     ("Industrials", "supplier")),
    (re.compile(r"\b(beverage|food|household|tobacco|grocery|staples)\b", re.I),
     ("Consumer Staples", "seller")),
]


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _safe_float(v: Any) -> float | None:
    try:
        if v is None:
            return None
        x = float(v)
        return x if x == x else None
    except (TypeError, ValueError):
        return None


def _safe_json(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(str(v))
    except Exception:
        return None


def _base_sector_exposure(sector: str | None) -> dict[str, float]:
    base = dict(_DEFAULT_EXPOSURE)
    sec = sector_taxonomy.normalize_sector(sector)
    # Reuse the already-evidenced rank-overlay sector exposures, but normalize
    # GICS-ish names back to the FMP-ish aliases that map exists for.
    aliases = {
        "Information Technology": "Technology",
        "Health Care": "Healthcare",
        "Consumer Discretionary": "Consumer Cyclical",
        "Consumer Staples": "Consumer Defensive",
        "Materials": "Basic Materials",
    }
    base.update(llm_rank_overlay.sector_exposure(aliases.get(sec, sec)))
    if sec == "Consumer Discretionary":
        base["consumer_discretionary"] = 0.85
    elif sec == "Consumer Staples":
        base["consumer_discretionary"] = 0.05
    elif sec in {"Industrials", "Materials", "Energy"}:
        base["capex_cycle"] = 0.65 if sec != "Energy" else 0.75
    elif sec == "Health Care":
        base["consumer_discretionary"] = 0.05
        base["capex_cycle"] = 0.10
    return {k: _clamp(float(v)) for k, v in base.items()}


def _fallback_industry_for_segment(segment_name: str | None,
                                   fallback_sector: str | None = None
                                   ) -> dict[str, Any]:
    mapped = value_chain_taxonomy.map_segment(segment_name, fallback_sector)
    return {
        "industry": mapped["industry"],
        "value_chain_role": mapped["value_chain_role"],
        "confidence": mapped["confidence"],
        "source": mapped["source"],
        "exposure": {
            k: float(mapped["exposure"].get(k, _DEFAULT_EXPOSURE.get(k, 0.0)))
            for k in _DEFAULT_EXPOSURE
        },
    }


def _mapped_industry_for_segment(conn, symbol: str, segment_name: str,
                                 fallback_sector: str | None = None
                                 ) -> dict[str, Any]:
    fallback = _fallback_industry_for_segment(segment_name, fallback_sector)
    try:
        if not research_artifacts.table_exists(conn, "segment_industry_map"):
            return fallback
        row = conn.execute(text("""
            SELECT industry, value_chain_role, confidence, exposure_json, source
              FROM segment_industry_map
             WHERE symbol=:s AND segment_name=:seg
             LIMIT 1
        """), {
            "s": str(symbol or "").strip().upper(),
            "seg": str(segment_name or ""),
        }).first()
    except Exception as e:
        log.debug("segment_industry_map lookup failed: %s", e)
        return fallback
    if not row:
        return fallback
    exposure = _safe_json(row[3]) if row[3] is not None else None
    if not isinstance(exposure, dict):
        exposure = fallback["exposure"]
    clean_exposure = {}
    for k in _DEFAULT_EXPOSURE:
        val = _safe_float(exposure.get(k))
        clean_exposure[k] = _clamp(float(_DEFAULT_EXPOSURE[k] if val is None else val))
    confidence = _safe_float(row[2])
    return {
        "industry": str(row[0] or fallback["industry"]),
        "value_chain_role": str(row[1] or fallback["value_chain_role"]),
        "confidence": confidence if confidence is not None else fallback["confidence"],
        "source": str(row[4] or "segment_industry_map"),
        "exposure": clean_exposure,
    }


def segment_exposure(segment_name: str | None,
                     fallback_sector: str | None = None) -> dict[str, float]:
    """Heuristic exposure channels for one segment name."""
    base = _base_sector_exposure(fallback_sector)
    name = str(segment_name or "")
    for rx, exposure in _SEGMENT_EXPOSURE_RULES:
        if rx.search(name):
            out = dict(base)
            out.update(exposure)
            return {k: _clamp(float(v)) for k, v in out.items()}
    return base


def segment_mix_asof(conn, symbol: str, *, as_of: Any,
                     fallback_sector: str | None = None,
                     max_segments: int = 8) -> dict[str, Any]:
    """Read latest company_segments period <= as_of, excluding geo/info rows.

    Returns a PIT-safe mix artifact. Empty/neutral when no historical segment
    row exists before the anchor.
    """
    sym = str(symbol or "").strip().upper()
    if not sym:
        return {"ok": False, "reason": "missing_symbol", "segments": []}
    try:
        row = conn.execute(text("""
            SELECT period_end
              FROM company_segments
             WHERE symbol=:s
               AND period_end <= :as_of
               AND segment_name NOT LIKE 'geo:%'
               AND segment_name NOT LIKE 'info:%'
             GROUP BY period_end
            HAVING count(*) >= 2
             ORDER BY period_end DESC
             LIMIT 1
        """), {"s": sym, "as_of": str(as_of)[:10]}).fetchone()
        if not row:
            return {"ok": False, "reason": "no_segments_asof",
                    "symbol": sym, "segments": []}
        period_end = str(row[0])
        rows = conn.execute(text("""
            SELECT segment_name, revenue
              FROM company_segments
             WHERE symbol=:s AND period_end=:pe
               AND segment_name NOT LIKE 'geo:%'
               AND segment_name NOT LIKE 'info:%'
             ORDER BY revenue DESC NULLS LAST
             LIMIT :lim
        """), {"s": sym, "pe": period_end, "lim": int(max_segments)}).fetchall()
    except Exception as e:
        log.debug("segment_mix_asof(%s@%s) failed: %s", sym, as_of, e)
        return {"ok": False, "reason": str(e), "symbol": sym, "segments": []}

    vals = [(str(r[0]), _safe_float(r[1])) for r in rows]
    total = sum(v for _name, v in vals if v is not None and v > 0)
    if total <= 0:
        return {"ok": False, "reason": "no_positive_segment_revenue",
                "symbol": sym, "period_end": period_end, "segments": []}
    segs = []
    for name, v in vals:
        if v is None or v <= 0:
            continue
        mapped = _mapped_industry_for_segment(conn, sym, name, fallback_sector)
        segs.append({
            "name": name,
            "weight": round(float(v) / total, 4),
            "industry": mapped["industry"],
            "value_chain_role": mapped["value_chain_role"],
            "mapping_confidence": round(float(mapped["confidence"]), 4),
            "mapping_source": mapped["source"],
            "exposure": mapped["exposure"],
        })
    return {"ok": bool(segs), "symbol": sym, "period_end": period_end,
            "segments": segs}


def _artifact_inputs(conn, *, segment_mix: dict[str, Any], as_of: Any,
                     region: str) -> dict[str, Any]:
    try:
        if not research_artifacts.artifact_tables_exist(conn):
            return {"macro": None, "industries": [], "artifact_ids": []}
        macro = research_artifacts.latest_artifact_asof(
            conn, artifact_type="macro_brief", scope_key="desk",
            region=region, as_of=as_of)
        industries = []
        artifact_ids = []
        if macro:
            artifact_ids.append(macro["id"])
        seen = set()
        for seg in segment_mix.get("segments") or []:
            ind = str(seg.get("industry") or "").strip()
            if not ind or ind in seen:
                continue
            seen.add(ind)
            art = research_artifacts.latest_artifact_asof(
                conn, artifact_type="industry_brief", scope_key=ind,
                region=region, as_of=as_of)
            if art:
                industries.append(art)
                artifact_ids.append(art["id"])
        return {"macro": macro, "industries": industries, "artifact_ids": artifact_ids}
    except Exception as e:
        log.debug("artifact input read failed: %s", e)
        return {"macro": None, "industries": [], "artifact_ids": [], "error": str(e)}


def _artifact_gate_adjustment(artifact_inputs: dict[str, Any],
                              exposure: dict[str, float]) -> float:
    macro = artifact_inputs.get("macro") or {}
    brief = macro.get("brief") if isinstance(macro, dict) else None
    channels = brief.get("channel_pressure") if isinstance(brief, dict) else None
    if not isinstance(channels, dict):
        return 0.0
    pressure = 0.0
    weight = 0.0
    for k, v in channels.items():
        if k not in exposure:
            continue
        ev = _safe_float(exposure.get(k))
        pv = _safe_float(v)
        if ev is None or pv is None:
            continue
        pressure += ev * pv
        weight += abs(ev)
    if weight <= 0:
        return 0.0
    return _clamp(pressure / max(1.0, weight), -1.0, 1.0)


def _weighted_exposure(segment_mix: dict[str, Any],
                       sector: str | None) -> dict[str, float]:
    segs = segment_mix.get("segments") or []
    if not segs:
        return _base_sector_exposure(sector)
    keys = set(_DEFAULT_EXPOSURE)
    out = {k: 0.0 for k in keys}
    total_w = 0.0
    for seg in segs:
        w = _safe_float(seg.get("weight")) or 0.0
        if w <= 0:
            continue
        exp = seg.get("exposure") if isinstance(seg.get("exposure"), dict) else None
        if not exp:
            exp = segment_exposure(seg.get("name"), sector)
        total_w += w
        for k in keys:
            out[k] += w * float(exp.get(k, _DEFAULT_EXPOSURE[k]))
    if total_w <= 0:
        return _base_sector_exposure(sector)
    return {k: round(_clamp(v / total_w), 4) for k, v in out.items()}


def substrate_for_symbol(conn, symbol: str, *, sector: str | None,
                         as_of: Any, region: str = "us",
                         industry: str | None = None) -> dict[str, Any]:
    """Build a deterministic PIT substrate artifact for one symbol/anchor."""
    canonical_sector = sector_taxonomy.normalize_sector(sector)
    mix = segment_mix_asof(conn, symbol, as_of=as_of, fallback_sector=canonical_sector)
    exposure = _weighted_exposure(mix, canonical_sector)
    artifacts = _artifact_inputs(conn, segment_mix=mix, as_of=as_of, region=region)

    macro_gate = llm_rank_overlay.regime_gate(conn, as_of, region)
    sector_tilt = sector_conditioner.sector_cycle_tilt(
        conn, canonical_sector, industry=industry, as_of=as_of, region=region)
    gate = _safe_float(macro_gate.get("gate")) or 0.0
    tilt = _safe_float(sector_tilt.get("tilt")) if sector_tilt.get("ok") else None
    # Positive sector tilt means sector is hot/extended; negative means
    # cheap/favored. It should MODULATE macro pressure, not create pressure when
    # the macro gate is quiet.
    sector_multiplier = _clamp(1.0 + 0.35 * (tilt or 0.0), 0.65, 1.35)
    artifact_pressure = _artifact_gate_adjustment(artifacts, exposure)
    artifact_multiplier = _clamp(1.0 + 0.20 * artifact_pressure, 0.80, 1.20)
    combined_gate = _clamp(gate * sector_multiplier * artifact_multiplier)

    return {
        "ok": True,
        "version": SUBSTRATE_VERSION,
        "symbol": str(symbol or "").strip().upper(),
        "region": region,
        "as_of": str(as_of)[:10],
        "sector": canonical_sector,
        "segment_mix": mix,
        "exposure": exposure,
        "macro_gate": macro_gate,
        "sector_tilt": sector_tilt,
        "sector_multiplier": round(sector_multiplier, 4),
        "artifact_inputs": artifacts,
        "artifact_pressure": round(artifact_pressure, 4),
        "artifact_multiplier": round(artifact_multiplier, 4),
        "combined_gate": round(combined_gate, 4),
    }


def apply_substrate_overlay(raw_proxy: float | None,
                            substrate: dict[str, Any],
                            params: dict[str, float] | None = None,
                            ) -> float | None:
    """Apply segment-aware substrate conditioning to a raw rank proxy."""
    if raw_proxy is None:
        return None
    p = dict(llm_rank_overlay.DEFAULT_REGIME_GATE_PARAMS)
    p.update(params or {})
    x = float(raw_proxy)
    exp = substrate.get("exposure") or _DEFAULT_EXPOSURE
    gate = _safe_float(substrate.get("combined_gate")) or 0.0
    duration = float(exp.get("duration", _DEFAULT_EXPOSURE["duration"]))
    beneficiary = float(exp.get(
        "inflation_beneficiary", _DEFAULT_EXPOSURE["inflation_beneficiary"]))
    capex = float(exp.get("capex_cycle", _DEFAULT_EXPOSURE["capex_cycle"]))
    discretionary = float(exp.get(
        "consumer_discretionary", _DEFAULT_EXPOSURE["consumer_discretionary"]))

    adjusted = x
    if x > 0:
        # In hot/rate-shock regimes, optimistic long-duration and discretionary
        # calls get the strongest haircut; capex cyclicals get a smaller one.
        haircut_exposure = _clamp(
            0.70 * duration + 0.20 * discretionary + 0.10 * capex)
        adjusted -= gate * haircut_exposure * p["haircut"] * x
    elif x < 0:
        # Let inflation beneficiaries survive negative model sentiment during
        # commodity/inflation shocks.
        adjusted += gate * beneficiary * p["rescue"] * abs(x)
    adjusted += gate * p["tilt"] * (
        beneficiary - 0.70 * duration - 0.20 * discretionary)
    return adjusted
