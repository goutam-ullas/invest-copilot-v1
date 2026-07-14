# app/evals/v4_sota_analyst_packets.py
"""Collect SOTA analyst-authored V4 assumption packets.

This harness is the paid bridge after the deterministic V4 packet generator:
frontier LLM analyst seats author auditable price-target assumption packets,
then the existing deterministic V4 pricer journals scoreable ship-dark rows.

The default CLI path is zero-LLM and dry-run. Paid calls require --run-llm and
--yes so a smoke test cannot accidentally spend credits.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import tempfile
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import bindparam, text

from ..db import get_engine
from ..engines.expectations import common
from ..llm.registry import infer_provider_from_model, resolve_llm
from . import rank_ic_iterate as ri
from . import v4_assumption_valuation as v4
from . import v4_packet_generator as gen


SOURCE_VERSION = "v4_sota_analyst_packets:v1"
MODEL_VERSION_A1 = "assumption_priced_targets_v4_sota_a1:v1"
MODEL_VERSION_A2 = "assumption_priced_targets_v4_sota_a2:v1"
MODEL_VERSION_BLEND = "assumption_priced_targets_v4_sota_blend:v1"


def _apply_variant(model_version: str, variant_tag: str | None) -> str:
    """Suffix a model_version with a variant tag so a re-collect writes to a
    distinct lineage instead of clobbering the cached baseline (e.g. schema-v2
    pilot rows land as ..._a1_schema2:v1 alongside the schema-v1 ..._a1:v1)."""
    if not variant_tag:
        return model_version
    tag = str(variant_tag).strip().strip("_")
    if not tag:
        return model_version
    if model_version.endswith(":v1"):
        return f"{model_version[:-3]}_{tag}:v1"
    return f"{model_version}_{tag}"
DEFAULT_REGION = gen.DEFAULT_REGION
DEFAULT_SYMBOLS = gen.DEFAULT_SYMBOLS
DEFAULT_ANCHORS = gen.DEFAULT_ANCHORS
DEFAULT_HORIZONS = gen.DEFAULT_HORIZONS
DEFAULT_METHOD_WEIGHTS = {
    "dcf": 0.40,
    "comps": 0.25,
    "scenario_mixture": 0.20,
    "street_implied": 0.15,
}


PACKET_SCHEMA_HINT = {
    "thesis": "string; concise point-in-time investment thesis",
    "evidence_refs": "list of {source, ref, quote, why_it_matters}",
    "packets": (
        "list of {horizon_days, drivers, method_weights, scenarios, catalysts, "
        "falsifiers, confidence}; scenarios include probability and either "
        "price or price_by_method"
    ),
    "scenario_paths": (
        "STRONGLY PREFERRED (schema v2): each scenario should carry an explicit "
        "5-year operating model instead of a single CAGR — drivers.revenue_path "
        "(list of 5 YoY revenue growth rates), drivers.ebit_margin_path (list of "
        "5 EBIT-margin levels), drivers.fcf_margin_path (list of 5 FCF-margin "
        "levels), an exit_method (one of dcf/dcf_pathed/ev_ebitda/ev_sales/eps/"
        "pe), a terminal_multiple, and optional guardrail_flags "
        "(high_growth_subscription/margin_at_risk/cyclical_peak/capital_intensive/"
        "regulated) so the deterministic engine prices YOUR trajectory, not an "
        "inferred one"
    ),
}


def _csv(value: str | None) -> list[str]:
    return [x.strip().upper() for x in str(value or "").split(",") if x.strip()]


def _csv_dates(value: str | None) -> list[str]:
    return [x.strip() for x in str(value or "").split(",") if x.strip()]


def _csv_ints(value: str | None) -> list[int]:
    return [int(x) for x in _csv_dates(value)]


def _safe_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _safe_json(value: Any) -> Any:
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value))
    except Exception:
        return value


def _compact_json(value: Any, *, max_chars: int = 18000) -> str:
    text = json.dumps(value, sort_keys=True, default=str)
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "...[truncated]"


def _write_progress(path: str | None, payload: dict[str, Any]) -> None:
    if not path:
        return
    try:
        directory = os.path.dirname(path) or "."
        os.makedirs(directory, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", dir=directory, prefix=".progress-", delete=False
        ) as fh:
            json.dump(payload, fh, sort_keys=True, default=str)
            fh.write("\n")
            tmp = fh.name
        os.replace(tmp, path)
    except Exception:
        pass


def _estimate_tokens(text: str) -> int:
    return max(1, int(math.ceil(len(text or "") / 4.0)))


def _pricing_per_million(provider: str, model: str) -> tuple[float, float]:
    """Return conservative input/output USD per 1M token estimates."""
    p = str(provider or "").lower()
    m = str(model or "").lower()
    if p == "anthropic":
        if "fable" in m:
            return 10.0, 50.0
        if "opus" in m:
            return 5.0, 25.0
        if "sonnet" in m:
            return 2.0, 10.0
        if "haiku" in m:
            return 0.80, 4.0
        return 5.0, 25.0
    if "gpt-5.6-sol" in m:
        return 5.0, 30.0
    if "gpt-5.6-terra" in m:
        return 2.5, 15.0
    if "gpt-5.6-lite" in m:
        return 0.45, 3.60
    if "gpt-5.5" in m:
        return 1.75, 14.0
    if "mini" in m or "lite" in m:
        return 0.45, 3.60
    return 1.75, 14.0


def estimate_call_cost_usd(
    *,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int = 3500,
) -> dict[str, Any]:
    in_per_m, out_per_m = _pricing_per_million(provider, model)
    cost = (float(input_tokens) * in_per_m + float(output_tokens) * out_per_m) / 1_000_000.0
    return {
        "provider": provider,
        "model": model,
        "input_tokens": int(input_tokens),
        "output_tokens_estimate": int(output_tokens),
        "input_usd_per_million": in_per_m,
        "output_usd_per_million": out_per_m,
        "estimated_usd": cost,
    }


def _seat_spec(
    *,
    seat_id: str,
    default_provider: str,
    model_override: str | None = None,
    provider_override: str | None = None,
    variant_tag: str | None = None,
) -> dict[str, Any]:
    use_case = f"v4_sota_analyst_{seat_id}"
    resolved = resolve_llm(
        use_case,
        default_tier="deep",
        default_provider=default_provider,
    )
    model = str(model_override or resolved.model)
    provider = str(provider_override or resolved.provider)
    if model_override and not provider_override:
        provider = infer_provider_from_model(model, provider)
    return {
        "seat_id": seat_id,
        "provider": provider,
        "model": model,
        "source": resolved.source,
        "key_available": resolved.key_available,
        "model_version": _apply_variant(
            MODEL_VERSION_A1 if seat_id == "a1" else MODEL_VERSION_A2, variant_tag),
    }


def _call_llm_json(*, provider: str, model: str, system: str, user: str) -> dict[str, Any]:
    if provider == "anthropic":
        from ..integrations.openai_llm import _call_claude

        return _call_claude(system, user, PACKET_SCHEMA_HINT, model)
    if provider == "openai":
        from ..integrations.openai_llm import _call_openai

        return _call_openai(system, user, PACKET_SCHEMA_HINT, model)
    raise RuntimeError(f"unknown provider: {provider}")


def _load_pack_summary(conn, *, symbol: str, anchor: str, region: str) -> dict[str, Any]:
    try:
        from ..engines.quant_briefing import build_pack

        pack = build_pack(symbol, region, blind=True, as_of=anchor, conn=conn)
        if not isinstance(pack, dict) or not pack.get("ok"):
            return {}
        # build_pack(blind) returns fundamentals under `evidence`, but VERIFIED
        # 2026-07-14 that the STRUCTURED fields (fundamentals / growth_margin_history
        # / consensus_growth / guidance_track_record / segments) are NOT point-in-time
        # — they are byte-identical across as_of dates (e.g. NVDA rev_cagr_5y and
        # ebitda margin as-of-2022 equal their 2024 levels), i.e. they LEAK the future.
        # Only `snippets` respect as_of (dated <= anchor). Until build_pack computes
        # PIT structured evidence, feed ONLY the date-safe snippets + static name/sector.
        ev = pack.get("evidence") or {}
        snippets = [
            {k: (str(s.get(k))[:280] if k == "text" else s.get(k))
             for k in ("source", "section", "published_at", "title", "text")
             if s.get(k) is not None}
            for s in (ev.get("snippets") or [])[:8] if isinstance(s, dict)
        ]
        from . import pit_fundamentals as pitf
        out = {
            "name": ev.get("name"),
            "sector": ev.get("sector"),
            "pit_fundamentals": pitf.pit_fundamentals(conn, symbol=symbol, anchor=anchor),
            "news_snippets": snippets,   # PIT-safe; SOTA seat is price-aware
            "content_hash": pack.get("content_hash"),
        }
        return {k: v for k, v in out.items() if v not in (None, {}, [])}
    except Exception:
        return {}


def _substrate_summary(substrate: dict[str, Any] | None) -> dict[str, Any]:
    sub = substrate or {}
    arts = sub.get("artifact_inputs") or {}
    macro = arts.get("macro") if isinstance(arts, dict) else None
    industries = arts.get("industries") if isinstance(arts, dict) else []
    return {
        "version": sub.get("version"),
        "as_of": sub.get("as_of"),
        "combined_gate": sub.get("combined_gate"),
        "segment_mix": sub.get("segment_mix"),
        "exposure": sub.get("exposure"),
        "macro_brief": (macro or {}).get("brief") if isinstance(macro, dict) else None,
        "industry_briefs": [
            art.get("brief")
            for art in (industries or [])
            if isinstance(art, dict) and isinstance(art.get("brief"), dict)
        ][:5],
        "vintages": gen._substrate_vintages(substrate),
    }


def _segment_pit_context(conn, *, symbol: str, anchor: str,
                         sector: str | None) -> list[dict[str, Any]]:
    """Leak-proof PIT product-segment mix for the analyst prompt (or [])."""
    try:
        from . import v4_fundamental_anchor_validation as fa
        from . import v4_operating_model_bridge as omb

        snap = fa._fundamental_snapshot(
            conn, symbol=symbol, anchor=anchor, sector=sector)
        if not snap:
            return []
        revenue = float(snap["revenue"])
        ebitda = _safe_float(snap.get("ebitda"))
        ebit_margin = (
            ebitda / revenue if ebitda is not None and revenue > 0 else 0.18)
        segs = omb._segment_pit_snapshot(
            conn,
            symbol=symbol,
            anchor=anchor,
            total_revenue=revenue,
            default_ebit_margin=ebit_margin,
        )
        return [
            {
                "name": s["name"],
                "revenue_share": round(float(s["fraction"]), 4),
                "operating_margin": round(float(s["ebit_margin"]), 4),
            }
            for s in segs
        ]
    except Exception:
        return []


def _cell_research_context(
    conn,
    *,
    symbol: str,
    anchor: str,
    region: str,
    allow_price_context: bool,
    include_rank_prior: bool,
) -> dict[str, Any] | None:
    ctx = gen._load_context(conn, symbol=symbol, anchor=anchor, region=region)
    sell_side = gen._load_latest_sell_side(
        conn, symbol=symbol, anchor=anchor, region=region)
    if not ctx or not sell_side:
        return None
    spot = _safe_float(ctx.get("spot"))
    if spot is None or spot <= 0:
        return None
    sector = gen._sector_from_context(ctx)
    try:
        substrate = gen.substrate_lib.substrate_for_symbol(
            conn, symbol, sector=sector, as_of=anchor, region=region)
    except Exception:
        substrate = None
    rank_prior = None
    if include_rank_prior:
        try:
            rank_prior = gen._load_pod_row(
                conn,
                symbol=symbol,
                anchor=anchor,
                region=region,
                pod_hash=gen.DEFAULT_POD_HASH,
            )
        except Exception:
            rank_prior = None
    return {
        "symbol": symbol.upper(),
        "anchor": str(anchor)[:10],
        "region": region,
        "sector": sector,
        "spot": float(spot),
        "price_context_allowed": bool(allow_price_context),
        "sell_side": {
            "run_ts": str(sell_side.get("run_ts")) if sell_side.get("run_ts") else None,
            "target_low": sell_side.get("target_low") if allow_price_context else None,
            "target_mean": sell_side.get("target_mean") if allow_price_context else None,
            "target_high": sell_side.get("target_high") if allow_price_context else None,
            "source": sell_side.get("source"),
        },
        "pack": _load_pack_summary(conn, symbol=symbol, anchor=anchor, region=region),
        "segments": _segment_pit_context(
            conn, symbol=symbol, anchor=anchor, sector=sector),
        "substrate": _substrate_summary(substrate),
        "substrate_raw": substrate,
        "rank_prior": {
            "contract_hash": rank_prior.get("contract_hash"),
            "proxy_scalar": rank_prior.get("proxy_scalar"),
        } if isinstance(rank_prior, dict) else None,
    }


def _system_prompt(*, allow_price_context: bool) -> str:
    if allow_price_context:
        price_rule = (
            "You may use anchor-date spot and sell-side low/mean/high targets "
            "because this is a Street-aware price-target experiment. Those data "
            "are point-in-time only. Never infer or use any post-anchor outcome."
        )
    else:
        price_rule = (
            "You are price-blind: do not use spot, valuation, fair value, target "
            "price, upside, or market-cap information."
        )
    return f"""You are a state-of-the-art buy-side equity analyst operating in a
point-in-time blind backtest. {price_rule}

Your job is to author auditable assumptions for deterministic valuation tools,
not to write prose. Return only JSON matching the schema hint.

For each requested horizon, produce a packet with:
- drivers using only these keys: {", ".join(v4.SUPPORTED_DRIVERS)}
- method_weights using only these keys: {", ".join(v4.SUPPORTED_METHODS)}
- scenarios with probabilities summing roughly to 1.0
- each scenario must include either an absolute price or price_by_method
- evidence_refs tied to supplied PIT inputs

STRONGLY PREFERRED — author an explicit operating model per scenario so the
deterministic engine prices YOUR trajectory rather than re-inflating a single
CAGR:
- scenario.drivers.revenue_path: list of 5 YoY revenue growth rates (decimals)
- scenario.drivers.ebit_margin_path: list of 5 EBIT-margin levels (decimals)
- scenario.drivers.fcf_margin_path: list of 5 FCF-margin levels (decimals)
- scenario.exit_method: one of {", ".join(v4.SUPPORTED_EXIT_METHODS)}
- scenario.drivers.terminal_multiple and drivers.terminal_growth
- scenario.guardrail_flags: any true among {", ".join(v4.SUPPORTED_GUARDRAIL_FLAGS)}
Paths must be genuinely year-specific (front-loaded, decelerating, or
inflecting) — do NOT just restate the same growth rate five times.

SUM-OF-PARTS — when the context supplies a `segments` breakdown (a
multi-segment company), author a per-segment operating model instead of one
blended company path. Add scenario.segments: a list of
{{name (match the supplied segment names), revenue_path (5 YoY growth rates),
ebit_margin_path (5 levels), fcf_margin_path (5 levels, optional),
exit_method, terminal_multiple, terminal_growth}}. Give a high-growth,
high-multiple segment (e.g. Cloud/Software) a different trajectory and exit
from a mature, low-multiple one (e.g. legacy hardware/retail) — that
divergence is the entire point of segment modelling.

Be bold only when evidence supports it. Avoid future knowledge, realized returns,
or facts after the anchor date."""


def _user_prompt(context: dict[str, Any], *, horizons: list[int]) -> str:
    request = {
        "task": "author_v4_assumption_packets",
        "horizons": horizons,
        "required_packet_keys": list(v4.REQUIRED_PACKET_KEYS),
        "supported_drivers": list(v4.SUPPORTED_DRIVERS),
        "supported_methods": list(v4.SUPPORTED_METHODS),
        "supported_exit_methods": list(v4.SUPPORTED_EXIT_METHODS),
        "supported_guardrail_flags": list(v4.SUPPORTED_GUARDRAIL_FLAGS),
        "scenario_shape": {
            "name": "bear|base|bull or named catalyst scenario",
            "probability": "float > 0",
            "drivers": {
                "revenue_path": "list of 5 YoY revenue growth rates (decimals)",
                "ebit_margin_path": "list of 5 EBIT-margin levels (decimals)",
                "fcf_margin_path": "list of 5 FCF-margin levels (decimals)",
                "terminal_growth": "decimal",
                "terminal_multiple": "exit multiple for exit_method",
            },
            "exit_method": "one of supported_exit_methods",
            "guardrail_flags": {"high_growth_subscription": "bool, etc."},
            "segments": (
                "for multi-segment names: list of {name, revenue_path, "
                "ebit_margin_path, fcf_margin_path, exit_method, "
                "terminal_multiple, terminal_growth} — one per supplied segment"
            ),
            "price_by_method": {
                "dcf": "absolute price",
                "comps": "absolute price",
                "scenario_mixture": "absolute price",
                "street_implied": "absolute price if street-aware",
            },
        },
        "context": context,
    }
    return _compact_json(request)


def _evidence_refs(raw_refs: Any, context: dict[str, Any]) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    ss = context.get("sell_side") or {}
    if ss.get("run_ts"):
        refs.append({
            "source": "sell_side_ratings",
            "run_ts": ss.get("run_ts"),
            "fields": ["target_low", "target_mean", "target_high"],
        })
    for art_id in (((context.get("substrate") or {}).get("vintages") or {}).get("artifact_ids") or []):
        refs.append({"source": "research_artifacts", "artifact_id": art_id})
    if isinstance(raw_refs, list):
        for ref in raw_refs[:12]:
            if isinstance(ref, dict):
                refs.append(ref)
            elif ref:
                refs.append({"source": "llm_evidence_ref", "ref": str(ref)[:300]})
    return refs or [{"source": "v4_sota_analyst_packets", "ref": "no_specific_ref"}]


def _as_packet_items(raw: dict[str, Any]) -> list[dict[str, Any]]:
    packets = raw.get("packets")
    if isinstance(packets, list):
        return [p for p in packets if isinstance(p, dict)]
    if isinstance(raw.get("horizons"), list):
        return [p for p in raw["horizons"] if isinstance(p, dict)]
    if isinstance(raw.get("packet"), dict):
        return [raw["packet"]]
    return [raw]


def _choose_item(items: list[dict[str, Any]], horizon: int) -> dict[str, Any]:
    for item in items:
        hz = _safe_float(item.get("horizon_days") or item.get("horizon"))
        if hz is not None and int(hz) == int(horizon):
            return item
    return items[0] if items else {}


def _normalize_method_weights(value: Any) -> dict[str, float]:
    if not isinstance(value, dict):
        return dict(DEFAULT_METHOD_WEIGHTS)
    normalized = v4.normalize_method_weights(value)
    return normalized or dict(DEFAULT_METHOD_WEIGHTS)


def _normalize_drivers(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    return {
        key: driver
        for key, driver in value.items()
        if key in v4.SUPPORTED_DRIVERS
    }


def _normalize_probability(value: Any, fallback: float) -> float:
    prob = _safe_float(value)
    if prob is None:
        return fallback
    if prob > 1.0 and prob <= 100.0:
        prob /= 100.0
    return max(0.001, min(0.999, prob))


def _scenario_price(scenario: dict[str, Any], *, spot: float) -> float | None:
    for key in ("price", "target_price", "fair_value", "value"):
        price = _safe_float(scenario.get(key))
        if price is not None and price > 0:
            return price
    for key in ("return", "implied_return", "target_return", "return_pct"):
        ret = _safe_float(scenario.get(key))
        if ret is None:
            continue
        if abs(ret) > 1.5:
            ret /= 100.0
        return max(0.01 * float(spot), float(spot) * (1.0 + ret))
    return None


def _normalize_scenarios(value: Any, *, spot: float) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        raw = []
        for name, scenario in value.items():
            if isinstance(scenario, dict):
                raw.append({"name": name, **scenario})
        value = raw
    if not isinstance(value, list):
        return []
    defaults = [0.20, 0.55, 0.25]
    out: list[dict[str, Any]] = []
    for idx, scenario in enumerate(value[:8]):
        if not isinstance(scenario, dict):
            continue
        clean: dict[str, Any] = {
            "name": str(scenario.get("name") or f"scenario_{idx + 1}")[:80],
            "probability": _normalize_probability(
                scenario.get("probability"), defaults[min(idx, len(defaults) - 1)]),
        }
        # Schema v2: preserve the analyst's per-scenario operating model so the
        # deterministic bridge can price the authored trajectory directly.
        scen_drivers = _normalize_drivers(scenario.get("drivers"))
        if scen_drivers:
            clean["drivers"] = scen_drivers
        exit_method = v4.normalize_exit_method(scenario.get("exit_method"))
        if exit_method:
            clean["exit_method"] = exit_method
        flags = v4.normalize_guardrail_flags(scenario.get("guardrail_flags"))
        if flags:
            clean["guardrail_flags"] = flags
        segments = v4.normalize_segments(scenario.get("segments"))
        if segments:
            clean["segments"] = segments
        by_method = scenario.get("price_by_method")
        if isinstance(by_method, dict):
            clean_methods = {}
            for method, price in by_method.items():
                if method in v4.SUPPORTED_METHODS:
                    p = _safe_float(price)
                    if p is not None and p > 0:
                        clean_methods[method] = p
            if clean_methods:
                clean["price_by_method"] = clean_methods
        price = _scenario_price(scenario, spot=spot)
        if price is not None:
            clean["price"] = price
        # Keep a scenario if it can be priced directly OR carries an authored
        # operating model (schema v2 paths) the operating bridge can price.
        has_operating_model = bool(clean.get("segments")) or (
            isinstance(clean.get("drivers"), dict) and any(
                k in clean["drivers"]
                for k in ("revenue_path", "ebit_margin_path", "fcf_margin_path")
            )
        )
        if "price" in clean or "price_by_method" in clean or has_operating_model:
            out.append(clean)
    return v4.normalize_probabilities(out)


def normalize_llm_packets(
    raw: dict[str, Any],
    *,
    context: dict[str, Any],
    horizons: list[int],
    seat: dict[str, Any],
) -> list[dict[str, Any]]:
    """Normalize one seat's structured output into V4 packets."""
    raw = raw if isinstance(raw, dict) else {}
    items = _as_packet_items(raw)
    evidence = _evidence_refs(raw.get("evidence_refs"), context)
    spot = float(context["spot"])
    packets: list[dict[str, Any]] = []
    for horizon in horizons:
        item = _choose_item(items, int(horizon))
        drivers = _normalize_drivers(item.get("drivers") or raw.get("drivers"))
        scenarios = _normalize_scenarios(
            item.get("scenarios") or raw.get("scenarios"), spot=spot)
        packet = {
            "symbol": context["symbol"],
            "anchor": context["anchor"],
            "horizon_days": int(horizon),
            "sector": context.get("sector"),
            "drivers": drivers,
            "method_weights": _normalize_method_weights(
                item.get("method_weights") or raw.get("method_weights")),
            "scenarios": scenarios,
            "substrate_vintages": ((context.get("substrate") or {}).get("vintages") or {}),
            "evidence_refs": _evidence_refs(item.get("evidence_refs"), context) or evidence,
            "analyst_packet": {
                "seat_id": seat.get("seat_id"),
                "provider": seat.get("provider"),
                "model": seat.get("model"),
                "source": SOURCE_VERSION,
                "price_context_allowed": context.get("price_context_allowed"),
                "thesis": raw.get("thesis") or item.get("thesis"),
                "catalysts": item.get("catalysts") or raw.get("catalysts") or [],
                "falsifiers": item.get("falsifiers") or raw.get("falsifiers") or [],
                "confidence": item.get("confidence") or raw.get("confidence"),
            },
            "street_implied": context.get("sell_side"),
        }
        packets.append(packet)
    return packets


def _stub_response(context: dict[str, Any], *, horizons: list[int],
                   seat_id: str) -> dict[str, Any]:
    """Deterministic schema fixture for zero-LLM smoke tests."""
    spot = float(context["spot"])
    ss = context.get("sell_side") or {}
    low = _safe_float(ss.get("target_low")) or spot * 0.90
    mean = _safe_float(ss.get("target_mean")) or spot * 1.05
    high = _safe_float(ss.get("target_high")) or spot * 1.25
    sign = 1.0 if seat_id == "a1" else -1.0
    packets = []
    for horizon in horizons:
        q10 = gen._scale_target_to_horizon(spot, low, horizon) or spot * 0.90
        q50 = gen._scale_target_to_horizon(spot, mean, horizon) or spot * 1.05
        q90 = gen._scale_target_to_horizon(spot, high, horizon) or spot * 1.25
        tilt = sign * (0.01 if int(horizon) <= 180 else 0.015)
        packets.append({
            "horizon_days": int(horizon),
            "drivers": {
                "revenue_cagr": {"base": 0.08 + tilt, "bear": 0.03, "bull": 0.14},
                "eps_cagr": {"base": 0.10 + tilt, "bear": 0.02, "bull": 0.18},
                "ebit_margin": {"base": 0.20 + 0.5 * tilt},
                "wacc": {"base": 0.095 - 0.2 * tilt},
                "terminal_growth": {"base": 0.025},
            },
            "method_weights": DEFAULT_METHOD_WEIGHTS,
            # Schema v2: explicit decelerating operating paths + exit method so
            # the deterministic path bridge is exercised even in the zero-LLM
            # stub / smoke path.
            "scenarios": [
                {
                    "name": "bear", "probability": 0.20,
                    "price": q10 * (1.0 + tilt),
                    "exit_method": "dcf_pathed",
                    "drivers": {
                        "revenue_path": [0.02, 0.02, 0.015, 0.01, 0.01],
                        "ebit_margin_path": [0.15, 0.15, 0.16, 0.16, 0.16],
                        "fcf_margin_path": [0.07, 0.07, 0.08, 0.08, 0.08],
                        "terminal_growth": 0.02,
                    },
                },
                {
                    "name": "base", "probability": 0.55,
                    "price": q50 * (1.0 + tilt),
                    "exit_method": "ev_ebitda",
                    "drivers": {
                        "revenue_path": [0.12 + tilt, 0.10, 0.08, 0.07, 0.06],
                        "ebit_margin_path": [0.20, 0.21, 0.22, 0.23, 0.23],
                        "fcf_margin_path": [0.11, 0.12, 0.13, 0.13, 0.13],
                        "terminal_growth": 0.025,
                        "terminal_multiple": 14.0,
                    },
                    # Schema v3: a two-part sum-of-parts (a high-growth software
                    # part + a mature part). Segment names are matched loosely
                    # to the PIT segment mix, so unmatched names simply fall
                    # back to the consolidated path.
                    "segments": [
                        {
                            "name": "Cloud",
                            "revenue_path": [0.28, 0.24, 0.20, 0.16, 0.13],
                            "ebit_margin_path": [0.24, 0.27, 0.29, 0.31, 0.32],
                            "exit_method": "ev_sales",
                            "terminal_multiple": 8.0,
                        },
                        {
                            "name": "Core",
                            "revenue_path": [0.06, 0.05, 0.05, 0.04, 0.04],
                            "ebit_margin_path": [0.30, 0.30, 0.31, 0.31, 0.31],
                            "exit_method": "ev_ebitda",
                            "terminal_multiple": 12.0,
                        },
                    ],
                },
                {
                    "name": "bull", "probability": 0.25,
                    "price": q90 * (1.0 + tilt),
                    "exit_method": "ev_sales",
                    "guardrail_flags": {"high_growth_subscription": True},
                    "drivers": {
                        "revenue_path": [0.22 + tilt, 0.18, 0.15, 0.12, 0.10],
                        "ebit_margin_path": [0.24, 0.26, 0.28, 0.29, 0.30],
                        "fcf_margin_path": [0.14, 0.16, 0.18, 0.19, 0.20],
                        "terminal_growth": 0.03,
                    },
                },
            ],
            "catalysts": ["stub_catalyst"],
            "falsifiers": ["stub_falsifier"],
            "confidence": 0.55,
        })
    return {
        "thesis": f"stub {seat_id} PIT packet",
        "evidence_refs": [{"source": "stub", "ref": "unit"}],
        "packets": packets,
    }


def _blend_packet(
    *,
    symbol: str,
    anchor: str,
    horizon: int,
    context: dict[str, Any],
    priced_packets: list[dict[str, Any]],
) -> dict[str, Any] | None:
    ok = [p for p in priced_packets if (p.get("priced") or {}).get("ok")]
    if not ok:
        return None
    quantiles = []
    hashes = []
    for row in ok:
        priced = row["priced"]
        qs = priced.get("quantiles") or {}
        p10 = _safe_float(qs.get("p10"))
        p50 = _safe_float(qs.get("p50"))
        p90 = _safe_float(qs.get("p90"))
        if p10 is None or p50 is None or p90 is None:
            continue
        quantiles.append((p10, p50, p90))
        hashes.append(row.get("packet_hash"))
    if not quantiles:
        return None
    n = float(len(quantiles))
    avg = tuple(sum(q[i] for q in quantiles) / n for i in range(3))
    return {
        "symbol": symbol.upper(),
        "anchor": str(anchor)[:10],
        "horizon_days": int(horizon),
        "sector": context.get("sector"),
        "drivers": {
            "eps_cagr": {
                "blend": "equal_weight_a1_a2",
                "source_packet_hashes": hashes,
            }
        },
        "method_weights": {"scenario_mixture": 1.0},
        "scenarios": [
            {"name": "bear_blend", "probability": 0.20, "price": avg[0]},
            {"name": "base_blend", "probability": 0.60, "price": avg[1]},
            {"name": "bull_blend", "probability": 0.20, "price": avg[2]},
        ],
        "substrate_vintages": ((context.get("substrate") or {}).get("vintages") or {}),
        "evidence_refs": _evidence_refs([], context),
        "analyst_packet": {
            "seat_id": "blend",
            "source": SOURCE_VERSION,
            "blend": "equal_weight_a1_a2_priced_quantiles",
            "source_packet_hashes": hashes,
            "price_context_allowed": context.get("price_context_allowed"),
        },
        "street_implied": context.get("sell_side"),
    }


def _journal_packet(conn, *, packet: dict[str, Any], context: dict[str, Any],
                    region: str, model_version: str, dry_run: bool) -> dict[str, Any]:
    street_target = (context.get("sell_side") or {}).get("target_mean")
    res = v4.journal_assumption_priced_target(
        conn,
        packet,
        spot=float(context["spot"]),
        region=region,
        street_target=street_target,
        model_version=model_version,
        source_model_version=SOURCE_VERSION,
        run_ts=context["anchor"],
        dry_run=dry_run,
    )
    if res.get("ok") and "priced" not in res:
        res["priced"] = v4.price_assumption_packet(
            packet, spot=float(context["spot"]), street_target=street_target)
    return res


def _cell_has_existing_ledgers(
    conn,
    *,
    symbol: str,
    anchor: str,
    region: str,
    horizons: list[int],
    model_versions: list[str] | None = None,
) -> bool:
    start = common._to_dt(anchor)
    if start is None:
        return False
    end = start + timedelta(days=1)
    model_versions = model_versions or [
        MODEL_VERSION_A1, MODEL_VERSION_A2, MODEL_VERSION_BLEND]
    stmt = text("""
            SELECT model_version, horizon_days
              FROM forecast_ledger
             WHERE symbol=:symbol
               AND region=:region
               AND object_type=:object_type
               AND model_version IN :model_versions
               AND horizon_days IN :horizons
               AND run_ts >= :start
               AND run_ts < :end
    """).bindparams(
        bindparam("model_versions", expanding=True),
        bindparam("horizons", expanding=True),
    )
    rows = conn.execute(stmt, {
        "symbol": symbol.upper(),
        "region": region,
        "object_type": v4.OBJECT_TYPE,
        "model_versions": model_versions,
        "horizons": [int(h) for h in horizons],
        "start": start,
        "end": end,
    }).fetchall()
    seen = {
        (str(row[0]), int(row[1]))
        for row in rows
        if row[0] is not None and row[1] is not None
    }
    required = {
        (model_version, int(horizon))
        for model_version in model_versions
        for horizon in horizons
    }
    return required.issubset(seen)


def run(
    *,
    symbols: list[str],
    anchors: list[str],
    horizons: list[int] | None = None,
    region: str = DEFAULT_REGION,
    dry_run: bool = True,
    run_llm: bool = False,
    allow_price_context: bool = True,
    include_rank_prior: bool = False,
    write_blend: bool = True,
    max_cells: int | None = None,
    a1_provider: str | None = None,
    a1_model: str | None = None,
    a2_provider: str | None = None,
    a2_model: str | None = None,
    progress_path: str | None = None,
    skip_existing: bool = True,
    variant_tag: str | None = None,
) -> dict[str, Any]:
    horizons = horizons or list(DEFAULT_HORIZONS)
    seats = [
        _seat_spec(
            seat_id="a1",
            default_provider="anthropic",
            provider_override=a1_provider,
            model_override=a1_model,
            variant_tag=variant_tag,
        ),
        _seat_spec(
            seat_id="a2",
            default_provider="openai",
            provider_override=a2_provider,
            model_override=a2_model,
            variant_tag=variant_tag,
        ),
    ]
    blend_version = _apply_variant(MODEL_VERSION_BLEND, variant_tag)
    out: dict[str, Any] = {
        "ok": True,
        "version": SOURCE_VERSION,
        "dry_run": dry_run,
        "run_llm": run_llm,
        "price_context_allowed": allow_price_context,
        "include_rank_prior": include_rank_prior,
        "skip_existing": skip_existing,
        "region": region,
        "symbols": symbols,
        "anchors": anchors,
        "horizons": horizons,
        "seats": seats,
        "totals": {
            "cells": 0,
            "skipped": 0,
            "existing_skipped": 0,
            "llm_calls": 0,
            "seat_packets": 0,
            "blend_packets": 0,
            "ledger_written": 0,
            "invalid": 0,
            "errors": 0,
        },
        "estimated_cost": {
            "calls": [],
            "total_usd": 0.0,
            "note": "Official-list-price estimate; excludes prompt-cache/batch discounts.",
        },
        "per_anchor": {},
        "progress": {
            "started_at": datetime.now(timezone.utc).isoformat(),
            "current_anchor": None,
            "current_symbol": None,
            "current_seat": None,
            "cells_done": 0,
            "cells_total": (
                min(len(symbols) * len(anchors), int(max_cells))
                if max_cells is not None else len(symbols) * len(anchors)
            ),
        },
    }
    _write_progress(progress_path, out)
    with get_engine().connect() as conn:
        ri.ensure_cache_tables(conn)
        seen_cells = 0
        for anchor in anchors:
            out["progress"]["current_anchor"] = anchor
            anchor_out = {
                "cells": 0,
                "skipped": 0,
                "existing_skipped": 0,
                "llm_calls": 0,
                "seat_packets": 0,
                "blend_packets": 0,
                "ledger_written": 0,
                "invalid": 0,
                "errors": 0,
                "samples": [],
            }
            for symbol in symbols:
                if max_cells is not None and seen_cells >= int(max_cells):
                    continue
                out["progress"]["current_symbol"] = symbol.upper()
                out["progress"]["current_seat"] = None
                _write_progress(progress_path, out)
                seen_cells += 1
                out["totals"]["cells"] += 1
                anchor_out["cells"] += 1
                if skip_existing and not dry_run and _cell_has_existing_ledgers(
                    conn,
                    symbol=symbol,
                    anchor=anchor,
                    region=region,
                    horizons=[int(h) for h in horizons],
                    model_versions=[s["model_version"] for s in seats] + [blend_version],
                ):
                    out["totals"]["skipped"] += 1
                    out["totals"]["existing_skipped"] += 1
                    anchor_out["skipped"] += 1
                    anchor_out["existing_skipped"] += 1
                    out["progress"]["cells_done"] += 1
                    _write_progress(progress_path, out)
                    continue
                context = _cell_research_context(
                    conn,
                    symbol=symbol,
                    anchor=anchor,
                    region=region,
                    allow_price_context=allow_price_context,
                    include_rank_prior=include_rank_prior,
                )
                if not context:
                    out["totals"]["skipped"] += 1
                    anchor_out["skipped"] += 1
                    out["progress"]["cells_done"] += 1
                    _write_progress(progress_path, out)
                    continue
                system = _system_prompt(allow_price_context=allow_price_context)
                user = _user_prompt(context, horizons=horizons)
                prompt_tokens = _estimate_tokens(system) + _estimate_tokens(user)
                cell_priced: dict[int, list[dict[str, Any]]] = {
                    int(h): [] for h in horizons
                }
                for seat in seats:
                    out["progress"]["current_seat"] = seat["seat_id"]
                    _write_progress(progress_path, out)
                    estimate = estimate_call_cost_usd(
                        provider=seat["provider"],
                        model=seat["model"],
                        input_tokens=prompt_tokens,
                    )
                    out["estimated_cost"]["calls"].append({
                        "symbol": symbol.upper(),
                        "anchor": anchor,
                        "seat_id": seat["seat_id"],
                        **estimate,
                    })
                    out["estimated_cost"]["total_usd"] += estimate["estimated_usd"]
                    try:
                        if run_llm:
                            raw = _call_llm_json(
                                provider=seat["provider"],
                                model=seat["model"],
                                system=system,
                                user=user,
                            )
                            out["totals"]["llm_calls"] += 1
                            anchor_out["llm_calls"] += 1
                        else:
                            raw = _stub_response(
                                context, horizons=horizons, seat_id=seat["seat_id"])
                        packets = normalize_llm_packets(
                            raw, context=context, horizons=horizons, seat=seat)
                        for packet in packets:
                            hz = int(packet["horizon_days"])
                            res = _journal_packet(
                                conn,
                                packet=packet,
                                context=context,
                                region=region,
                                model_version=seat["model_version"],
                                dry_run=dry_run,
                            )
                            out["totals"]["seat_packets"] += 1
                            anchor_out["seat_packets"] += 1
                            if res.get("ledger_written"):
                                out["totals"]["ledger_written"] += 1
                                anchor_out["ledger_written"] += 1
                            if not res.get("ok"):
                                out["totals"]["invalid"] += 1
                                anchor_out["invalid"] += 1
                            cell_priced.setdefault(hz, []).append({
                                "packet": packet,
                                "priced": res.get("priced"),
                                "packet_hash": res.get("packet_hash"),
                                "model_version": seat["model_version"],
                            })
                            if len(anchor_out["samples"]) < 5:
                                anchor_out["samples"].append({
                                    "symbol": symbol.upper(),
                                    "horizon": hz,
                                    "seat_id": seat["seat_id"],
                                    "packet_hash": res.get("packet_hash"),
                                    "ok": res.get("ok"),
                                    "ledger_written": res.get("ledger_written"),
                                    "implied_return": (
                                        (res.get("priced") or {}).get("implied_return")
                                    ),
                                    "errors": res.get("errors"),
                                })
                    except Exception as exc:  # noqa: BLE001
                        out["totals"]["errors"] += 1
                        anchor_out["errors"] += 1
                        if len(anchor_out["samples"]) < 5:
                            anchor_out["samples"].append({
                                "symbol": symbol.upper(),
                                "seat_id": seat["seat_id"],
                                "error": str(exc)[:500],
                            })
                    finally:
                        _write_progress(progress_path, out)
                if write_blend:
                    for horizon in horizons:
                        blend = _blend_packet(
                            symbol=symbol,
                            anchor=anchor,
                            horizon=int(horizon),
                            context=context,
                            priced_packets=cell_priced.get(int(horizon), []),
                        )
                        if not blend:
                            continue
                        res = _journal_packet(
                            conn,
                            packet=blend,
                            context=context,
                            region=region,
                            model_version=blend_version,
                            dry_run=dry_run,
                        )
                        out["totals"]["blend_packets"] += 1
                        anchor_out["blend_packets"] += 1
                        if res.get("ledger_written"):
                            out["totals"]["ledger_written"] += 1
                            anchor_out["ledger_written"] += 1
                        if not res.get("ok"):
                            out["totals"]["invalid"] += 1
                            anchor_out["invalid"] += 1
                out["progress"]["cells_done"] += 1
                out["progress"]["current_seat"] = None
                _write_progress(progress_path, out)
            out["per_anchor"][anchor] = anchor_out
            _write_progress(progress_path, out)
        if not dry_run:
            conn.commit()
    out["progress"]["finished_at"] = datetime.now(timezone.utc).isoformat()
    out["progress"]["current_anchor"] = None
    out["progress"]["current_symbol"] = None
    out["progress"]["current_seat"] = None
    out["estimated_cost"]["total_usd"] = round(
        float(out["estimated_cost"]["total_usd"]), 4)
    _write_progress(progress_path, out)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=DEFAULT_SYMBOLS)
    ap.add_argument("--anchors", default=DEFAULT_ANCHORS)
    ap.add_argument("--horizons", default=",".join(str(x) for x in DEFAULT_HORIZONS))
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--run-llm", action="store_true",
                    help="Make paid A1/A2 LLM calls. Requires --yes.")
    ap.add_argument("--yes", action="store_true",
                    help="Allow paid calls and write ledger/audit rows.")
    ap.add_argument("--price-blind", action="store_true",
                    help="Do not show price/Street context to the analyst seats.")
    ap.add_argument("--include-rank-prior", action="store_true")
    ap.add_argument("--no-blend", action="store_true")
    ap.add_argument("--max-cells", type=int, default=None)
    ap.add_argument("--a1-provider", default=None)
    ap.add_argument("--a1-model", default=os.getenv("V4_SOTA_A1_MODEL"))
    ap.add_argument("--a2-provider", default=None)
    ap.add_argument("--a2-model", default=os.getenv("V4_SOTA_A2_MODEL"))
    ap.add_argument("--progress-path", default=None)
    ap.add_argument("--no-skip-existing", action="store_true",
                    help="Recollect even when A1/A2/blend ledger rows already exist.")
    ap.add_argument("--variant-tag", default=None,
                    help="Suffix seat model_versions (e.g. 'schema2') so a re-collect "
                         "writes a distinct lineage instead of clobbering the baseline.")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.run_llm and not args.yes:
        print(json.dumps({
            "ok": False,
            "error": "refusing_paid_llm_without_yes",
            "hint": "rerun with --run-llm --yes after dry-run review",
        }, indent=2))
        return 2

    res = run(
        symbols=_csv(args.symbols),
        anchors=_csv_dates(args.anchors),
        horizons=_csv_ints(args.horizons),
        region=args.region,
        dry_run=not args.yes,
        run_llm=args.run_llm,
        allow_price_context=not args.price_blind,
        include_rank_prior=args.include_rank_prior,
        write_blend=not args.no_blend,
        max_cells=args.max_cells,
        a1_provider=args.a1_provider,
        a1_model=args.a1_model,
        a2_provider=args.a2_provider,
        a2_model=args.a2_model,
        progress_path=args.progress_path,
        skip_existing=not args.no_skip_existing,
        variant_tag=args.variant_tag,
    )
    print(json.dumps(res, indent=2, sort_keys=True, default=str)
          if args.json else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
