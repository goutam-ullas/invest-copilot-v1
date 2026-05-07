"""Deterministic seed for narrative_sensitivity_drivers (Bug 6 — Layer 3).

The Lead Analyst is required to submit 4-8 business-specific drivers on
`finalize_report`. In production it has been observed submitting empty
arrays for 3 retries in a row, then falling through the loop's
force-accept path with `narrative_sensitivity=None`. Layer 1 + Layer 2
of the fix close that hole on the loop side; this module closes it on
the *input* side: pre-extract candidate drivers from the symbol's risk /
opportunity / optionality signals and surface them in the LA briefing.

The agent's job becomes refinement (rename, drop, add scenario_delta
drivers) rather than construction-from-scratch.

Backward compatible: when `risk_factors_engine` and
`opportunities_engine` return None / empty (older symbols, ETFs, or
backfill in progress), this module returns an empty list and the agent
falls back to the existing prompt rules.
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)


# Categorical → $ conversion convention (mirrors
# `analyst_tools._MAGNITUDE_BAND_PCT_OF_PRICE` / `_PROBABILITY_BAND_WEIGHT`
# so the seeded candidates obey the same scale the validator expects).
_MAG_PCT_OF_PRICE: dict[str, float] = {
    "large": 0.10,
    "medium": 0.05,
    "small": 0.02,
}
_PROB_WEIGHT: dict[str, float] = {
    "high": 0.7,
    "medium": 0.4,
    "med": 0.4,
    "low": 0.15,
}

# Maximum candidates to surface to the LA. The validator's ceiling is 8;
# we err on the side of fewer, higher-quality candidates so the LA isn't
# tempted to copy them all wholesale.
_MAX_CANDIDATES = 8

# Minimum |magnitude_dollar| we'll emit. The validator rejects <$0.50;
# anything that converts below that just clutters the briefing.
_MIN_MAGNITUDE_USD = 1.0


def _normalize_band(value: Any) -> str:
    """Lowercase + strip a band string. Empty for missing values."""
    return str(value or "").strip().lower()


def _convert_to_dollar_impact(
    magnitude_band: str,
    probability_band: str,
    current_price: float,
    is_negative: bool,
) -> float | None:
    """Convert categorical bands to a signed dollar impact.

    Returns None when either band is missing or unrecognized — caller
    treats that as "skip this candidate" so we don't ship drivers with
    fabricated magnitudes.
    """
    mag_pct = _MAG_PCT_OF_PRICE.get(_normalize_band(magnitude_band))
    prob_weight = _PROB_WEIGHT.get(_normalize_band(probability_band))
    if mag_pct is None or prob_weight is None:
        return None
    impact = current_price * mag_pct * prob_weight
    if is_negative:
        impact = -impact
    return round(impact, 2)


def _build_name(category_label: str, item: dict) -> str:
    """Build a >=2-word business-specific driver name.

    Strategy: prefer the item's `title` (Haiku writes it that way already
    for risk_factors / opportunities). Fall back to a category + segment
    composite when title is missing or single-word. Truncate aggressively
    so the chart label stays readable.
    """
    title = (item.get("title") or "").strip()
    segment = (item.get("segment_affected") or "").strip()
    horizon = _normalize_band(item.get("time_horizon"))

    # If title is multi-word, use it directly (with optional horizon tag).
    if title and len(title.split()) >= 2:
        if horizon == "near":
            base = title
        elif horizon == "long":
            base = f"{title} (long-term)"
        else:
            base = title
        return base[:80]

    # Otherwise compose: "<Category> risk: <segment>" or "<Category> upside"
    pieces: list[str] = [category_label]
    if title:
        pieces.append(title)
    if segment and segment.lower() not in (p.lower() for p in pieces):
        pieces.append(f"({segment})")
    composed = " ".join(p for p in pieces if p)
    return composed[:80] if len(composed.split()) >= 2 else f"{composed} risk"


def _build_mechanism(item: dict, fallback_category: str) -> str:
    """Build a >=20-char mechanism string.

    Prefer the Haiku-extracted `description`; pad with category and
    severity hints when the description is too short. Returns a string
    that always satisfies the validator's >=20-char requirement when the
    underlying item has any signal at all.
    """
    desc = (item.get("description") or "").strip()
    sev = _normalize_band(item.get("severity") or item.get("severity_band"))
    horizon = _normalize_band(item.get("time_horizon"))
    peer = (item.get("peer_analog") or "").strip()

    if len(desc) >= 20:
        suffix_bits: list[str] = []
        if sev:
            suffix_bits.append(f"severity={sev}")
        if horizon:
            suffix_bits.append(f"horizon={horizon}")
        if peer:
            suffix_bits.append(f"analog={peer}")
        if suffix_bits:
            return f"{desc} ({'; '.join(suffix_bits)})"
        return desc

    # Synthesize when description is empty / too short.
    parts: list[str] = []
    if desc:
        parts.append(desc)
    parts.append(f"{fallback_category} signal")
    if sev:
        parts.append(f"severity={sev}")
    if horizon:
        parts.append(f"time horizon={horizon}")
    if peer:
        parts.append(f"peer analog: {peer}")
    synthesized = "; ".join(parts)
    if len(synthesized) < 20:
        synthesized = synthesized + " (refine before submit)"
    return synthesized


# Friendly category labels for naming. Keys mirror the dict keys returned
# by `risk_factors_engine.get_latest_risks` and
# `opportunities_engine.get_latest_opportunities`.
_RISK_LABEL: dict[str, str] = {
    "technology_risk": "Technology",
    "regulatory_risk": "Regulatory",
    "competitive_risk": "Competitive",
    "supply_chain_risk": "Supply chain",
    "macro_risk": "Macro",
    "operational_risk": "Operational",
}
_OPP_LABEL: dict[str, str] = {
    "technology_opportunity": "Technology",
    "regulatory_tailwind": "Regulatory",
    "market_expansion": "Market expansion",
    "demand_tailwind": "Demand",
    "competitive_advantage": "Competitive",
}


def _flatten_items(
    bucket: dict | None,
    label_map: dict[str, str],
) -> list[tuple[str, dict]]:
    """Walk the multi-category dict produced by risk/opportunity engines
    and yield (category_label, item) pairs. Skips non-list buckets."""
    if not isinstance(bucket, dict):
        return []
    out: list[tuple[str, dict]] = []
    for key, label in label_map.items():
        items = bucket.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict):
                out.append((label, item))
    return out


def _materiality_score(item: dict) -> tuple[int, int]:
    """Sort key — higher is more material. Returns (mag_rank, prob_rank)."""
    mag = _normalize_band(item.get("magnitude_band"))
    prob = _normalize_band(item.get("probability_band"))
    mag_rank = {"large": 3, "medium": 2, "small": 1}.get(mag, 0)
    prob_rank = {"high": 3, "medium": 2, "med": 2, "low": 1}.get(prob, 0)
    return (mag_rank, prob_rank)


def _seed_from_optionality(
    scenarios: dict | None,
) -> list[dict]:
    """Pull candidate upside drivers from per-scenario optionality.evidence.

    The scenario-pipeline payload (Phase 7.6) carries per-scenario
    `optionality.evidence[]` where each evidence item already has a
    `value_per_share` ($ direct) and a textual mechanism. Convert them
    1:1 into candidate drivers.
    """
    if not isinstance(scenarios, dict):
        return []
    seen_names: set[str] = set()
    out: list[dict] = []
    for scen_name, scen_body in scenarios.items():
        if not isinstance(scen_body, dict):
            continue
        opt = scen_body.get("optionality")
        if not isinstance(opt, dict):
            continue
        evidence = opt.get("evidence")
        if not isinstance(evidence, list):
            continue
        for ev in evidence:
            if not isinstance(ev, dict):
                continue
            try:
                vps = float(ev.get("value_per_share"))
            except (TypeError, ValueError):
                continue
            if abs(vps) < _MIN_MAGNITUDE_USD:
                continue
            mech = (ev.get("mechanism") or ev.get("description") or "").strip()
            if len(mech) < 20:
                continue
            name = (ev.get("name") or ev.get("title") or "Optionality value").strip()
            if len(name.split()) < 2:
                name = f"Optionality: {name}"
            nkey = name.lower()
            if nkey in seen_names:
                continue
            seen_names.add(nkey)
            out.append({
                "name": name[:80],
                "mechanism": mech,
                "magnitude_dollar": round(vps, 2),
                "direction": "up" if vps > 0 else "down",
                "source": "optionality",
                "probability_band": _normalize_band(ev.get("probability_band")) or None,
                "evidence": (ev.get("evidence") or scen_name).strip()[:120],
            })
    return out


def compute_candidate_drivers(
    symbol: str,
    *,
    current_price: float | None,
    scenarios: dict | None = None,
    risks: dict | None = None,
    opportunities: dict | None = None,
) -> list[dict]:
    """Build deterministic candidate `narrative_sensitivity_drivers` for
    the LA's briefing.

    Args:
        symbol: ticker
        current_price: spot used for band → $ conversion. When None the
            risk/opportunity-band candidates are skipped (we won't ship
            fabricated dollar magnitudes); only optionality candidates
            survive (they carry their own value_per_share).
        scenarios: per-scenario assumptions dict (shape from
            `propose_scenarios` / `_handle_run_scenario_valuation`).
            Optional — when present, optionality.evidence pulls upside
            candidates with $ magnitudes already attached.
        risks: pre-fetched risks dict (skips DB read). When None,
            attempts a fresh `risk_factors_engine.get_latest_risks` call.
        opportunities: pre-fetched opportunities dict. Same convention.

    Returns:
        List of candidate driver dicts (max 8). Each has `name`,
        `mechanism`, `magnitude_dollar`, `direction`, `source`,
        `probability_band`, `evidence`. Returns [] when no source has
        usable data — caller should treat empty as "agent constructs
        from scratch using the prompt rules". Output is sorted by
        |magnitude_dollar| descending and balanced upside/downside
        when both are available.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return []

    # Lazy-load when caller didn't pre-fetch. Wrapped in try so engine
    # outages can't break the LA briefing.
    if risks is None:
        try:
            from .risk_factors_engine import get_latest_risks
            risks = get_latest_risks(sym)
        except Exception as e:
            log.debug("compute_candidate_drivers(%s): risks fetch failed: %s", sym, e)
            risks = None
    if opportunities is None:
        try:
            from .opportunities_engine import get_latest_opportunities
            opportunities = get_latest_opportunities(sym)
        except Exception as e:
            log.debug(
                "compute_candidate_drivers(%s): opportunities fetch failed: %s",
                sym, e,
            )
            opportunities = None

    candidates: list[dict] = []

    # --- Source A: risk_factors_engine ---
    if current_price and current_price > 0:
        risk_items = _flatten_items(risks, _RISK_LABEL)
        # Materiality-rank within risks so we don't blow the candidate
        # budget on small/low items when LARGE/HIGH ones exist.
        risk_items.sort(key=lambda p: _materiality_score(p[1]), reverse=True)
        seen_names: set[str] = set()
        for label, item in risk_items:
            mag_dollar = _convert_to_dollar_impact(
                magnitude_band=item.get("magnitude_band"),
                probability_band=item.get("probability_band"),
                current_price=current_price,
                is_negative=True,
            )
            if mag_dollar is None or abs(mag_dollar) < _MIN_MAGNITUDE_USD:
                continue
            name = _build_name(label, item)
            if len(name.split()) < 2:
                continue
            nkey = name.lower()
            if nkey in seen_names:
                continue
            seen_names.add(nkey)
            mech = _build_mechanism(item, fallback_category=label)
            candidates.append({
                "name": name,
                "mechanism": mech,
                "magnitude_dollar": mag_dollar,
                "direction": "down",
                "source": "risk_factor",
                "probability_band": _normalize_band(item.get("probability_band")) or None,
                "evidence": (item.get("peer_analog") or "")[:120] or None,
            })

        # --- Source B: opportunities_engine ---
        opp_items = _flatten_items(opportunities, _OPP_LABEL)
        opp_items.sort(key=lambda p: _materiality_score(p[1]), reverse=True)
        for label, item in opp_items:
            mag_dollar = _convert_to_dollar_impact(
                magnitude_band=item.get("magnitude_band"),
                probability_band=item.get("probability_band"),
                current_price=current_price,
                is_negative=False,
            )
            if mag_dollar is None or abs(mag_dollar) < _MIN_MAGNITUDE_USD:
                continue
            name = _build_name(label, item)
            if len(name.split()) < 2:
                continue
            nkey = name.lower()
            if nkey in seen_names:
                continue
            seen_names.add(nkey)
            mech = _build_mechanism(item, fallback_category=label)
            candidates.append({
                "name": name,
                "mechanism": mech,
                "magnitude_dollar": mag_dollar,
                "direction": "up",
                "source": "opportunity",
                "probability_band": _normalize_band(item.get("probability_band")) or None,
                "evidence": (item.get("peer_analog") or "")[:120] or None,
            })

    # --- Source C: optionality.evidence (per-scenario) ---
    if scenarios:
        opt_candidates = _seed_from_optionality(scenarios)
        # Drop optionality candidates that duplicate names already pulled
        # from risk / opportunity buckets.
        existing_names = {c["name"].lower() for c in candidates}
        for c in opt_candidates:
            if c["name"].lower() in existing_names:
                continue
            candidates.append(c)

    if not candidates:
        return []

    # Balance upside/downside so the LA always has at least one of each
    # if any of each is available. Take the top-N by |magnitude| with a
    # minimum of 1 of each direction when both sides have entries.
    candidates.sort(key=lambda d: -abs(d["magnitude_dollar"]))
    ups = [c for c in candidates if c["direction"] == "up"]
    downs = [c for c in candidates if c["direction"] == "down"]
    selected: list[dict] = []
    if ups and downs:
        selected.append(ups[0])
        selected.append(downs[0])
        # Fill remaining slots from the merged pool, preserving sort order.
        for c in candidates:
            if c in selected:
                continue
            if len(selected) >= _MAX_CANDIDATES:
                break
            selected.append(c)
    else:
        selected = candidates[:_MAX_CANDIDATES]

    # Final sort by |magnitude_dollar| desc — UI consumes this order.
    selected.sort(key=lambda d: -abs(d["magnitude_dollar"]))
    return selected[:_MAX_CANDIDATES]


def render_candidates_block(candidates: list[dict]) -> str:
    """Format candidates into a markdown block for the LA initial message.

    Returns an empty string when the candidate list is empty so callers
    can concatenate unconditionally without producing scaffolding for
    missing data.
    """
    if not candidates:
        return ""

    lines: list[str] = [
        "### NARRATIVE DRIVER CANDIDATES (use these on `finalize_report`)",
        (
            "_These are READY-TO-USE drivers in the exact "
            "`narrative_sensitivity_drivers` schema, pre-extracted from THIS "
            "symbol's risk_factors / opportunities / optionality.evidence with "
            "$-converted magnitudes. **Submit them VERBATIM on `finalize_report` "
            "as your starting point**, then refine or replace any that don't "
            "fit your final thesis. You MUST NOT submit an empty list — "
            "validation will reject and you'll burn a retry. Optionally augment "
            "with scenario_delta drivers from `per_scenario_assumptions` (bear→bull "
            "deltas on growth/margin) for richer coverage._"
        ),
        "",
    ]
    for i, c in enumerate(candidates, start=1):
        sign = "+" if c.get("magnitude_dollar", 0) > 0 else ""
        mag = c.get("magnitude_dollar", 0)
        lines.append(
            f"{i}. {c.get('name', '?')} "
            f"[{c.get('direction', '?')}, {sign}${mag:.2f}, "
            f"source={c.get('source', '?')}"
            + (
                f", prob={c['probability_band']}"
                if c.get("probability_band") else ""
            )
            + "]"
        )
        mech = (c.get("mechanism") or "").strip()
        if mech:
            lines.append(f"   Mechanism: {mech}")
        ev = (c.get("evidence") or "").strip()
        if ev:
            lines.append(f"   Evidence: {ev}")
    return "\n".join(lines)
