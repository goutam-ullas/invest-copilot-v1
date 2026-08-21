# app/engines/hybrid_valuation.py
"""Hybrid research — pure valuation glue between the expectations engine and the
Lead Analyst narrative loop.

The HYBRID architecture (2026-07-24): research at scale is the expectations
engine (thin: valuation + calibrated conviction + variant_perception); the
LA-grade narrative is generated ONLY for symbols surfaced in depth, RE-ROOTED on
the engine's valuation so there is one number (the engine's) and the narrative
is LA-rich. This module holds the pure, side-effect-free glue:

  - `engine_anchor_from_row`  — extract the anchor {p10/p50/p90, p_beat, view,
    conviction, implied drivers} from a thin `expectations_engine:v1`
    `analyst_research` row.
  - `quantiles_to_target_range` — engine `{low,base,high}` quantiles -> the LA
    `{target_base,target_low,target_high,expected}` shape the frontend reads.
  - `anchor_to_overrides` — the anchor -> the LA `_preloaded_overrides` dict so
    LA's own DCF is steered toward the engine's number.
  - `anchor_prompt_section` — the "valuation is FIXED by the engine" prompt block.
  - `hard_anchor_verdict` — overwrite the finalized verdict's targets and, when
    spot is bound, its absolute view. The engine's relative P(beat sector) and
    conviction remain separate metadata and never overwrite absolute fields.

No DB, no LLM, no raising — every function is deterministic and total.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timezone

log = logging.getLogger(__name__)

# Retained only for reading historical hybrid artifacts. New hybrid construction
# never maps a relative P(beat sector) probability into absolute scenario odds.
_BASE_MASS = 0.40
_ABSOLUTE_VIEW_BAND = 0.05
_SUPPORTED_ABSOLUTE_HORIZON_YEARS = 1.0


def _num(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _as_dict(v) -> dict:
    if isinstance(v, dict):
        return v
    if isinstance(v, str) and v.strip():
        try:
            import json
            out = json.loads(v)
            return out if isinstance(out, dict) else {}
        except Exception:
            return {}
    return {}


def engine_anchor_from_row(row: dict) -> dict | None:
    """Build the anchor from a thin expectations_engine:v1 analyst_research row.

    Returns None when the row lacks a usable fair-value ladder (so the caller
    falls back to a plain LA run). Reads defensively — the engine's persisted
    shape carries the ladder in BOTH `target_range={low,base,high}` and
    `checklist.stress_summary.fair_value_p*`.
    """
    row = row or {}
    checklist = (_as_dict(row.get("checklist_json")) or _as_dict(row.get("checklist"))
                 or _as_dict(row.get("thesis_json")).get("checklist") or {})
    tr = _as_dict(row.get("target_range"))
    stress = _as_dict(checklist.get("stress_summary"))

    p10 = _num(tr.get("low")) if tr.get("low") is not None else _num(stress.get("fair_value_p10"))
    p50 = _num(tr.get("base")) if tr.get("base") is not None else _num(stress.get("fair_value_p50"))
    p90 = _num(tr.get("high")) if tr.get("high") is not None else _num(stress.get("fair_value_p90"))
    if p50 is None:
        return None  # no central fair value -> unusable anchor

    drivers = _as_dict(checklist.get("driver_posteriors"))
    price_snapshot = _as_dict(row.get("price_snapshot"))
    spot = _num(price_snapshot.get("price"))
    if spot is None:
        spot = _num(row.get("spot"))
    # A fair-value gap is not an absolute total-return forecast: it has no
    # holding-period wealth convention and may omit carry. Only an explicitly
    # typed absolute-return distribution may control the hybrid's absolute view.
    # The current Expectations Engine does not publish one, so this normally
    # fails closed into an unpublishable neutral/zero-conviction hybrid abstention.
    absolute_dist = _as_dict(checklist.get("absolute_return_distribution"))
    absolute_return = None
    absolute_view = None
    absolute_horizon = _num(absolute_dist.get("horizon_years"))
    absolute_p10 = _num(absolute_dist.get("p10"))
    absolute_p50 = _num(absolute_dist.get("p50"))
    absolute_p90 = _num(absolute_dist.get("p90"))
    absolute_dist_valid = bool(
        absolute_dist.get("convention") == "annual_total_return"
        and absolute_horizon is not None
        and math.isclose(
            absolute_horizon, _SUPPORTED_ABSOLUTE_HORIZON_YEARS,
            rel_tol=0.0, abs_tol=1e-9,
        )
        and None not in (absolute_p10, absolute_p50, absolute_p90)
        and absolute_p10 <= absolute_p50 <= absolute_p90
    )
    if absolute_dist_valid:
        absolute_return = absolute_p50
        if absolute_return is not None:
            if absolute_return >= _ABSOLUTE_VIEW_BAND:
                absolute_view = "POSITIVE"
            elif absolute_return <= -_ABSOLUTE_VIEW_BAND:
                absolute_view = "NEGATIVE"
            else:
                absolute_view = "NEUTRAL"
    return {
        "p10": p10,
        "p50": p50,
        "p90": p90,
        "p_beat_sector_pct": _num(checklist.get("p_beat_sector_pct")),
        "relative_view": (row.get("view") or "").upper() or None,
        "relative_conviction": _num(row.get("conviction")),
        "absolute_view": absolute_view,
        "absolute_return": absolute_return,
        "absolute_return_distribution": absolute_dist or None,
        "absolute_return_distribution_valid": absolute_dist_valid,
        "fair_value_gap": ((p50 / spot) - 1.0) if spot and spot > 0 else None,
        "spot": spot,
        "variant_perception": checklist.get("variant_perception") or row.get("thesis"),
        "implied_growth": _num(drivers.get("g0")) if drivers.get("g0") is not None else _num(drivers.get("implied_cagr")),
        "terminal_margin": _num(drivers.get("mstar")) if drivers.get("mstar") is not None else _num(drivers.get("terminal_margin")),
        "wacc": _num(drivers.get("wacc")),
        "run_ts": row.get("run_ts"),
        "model_version": row.get("model_version"),
    }


def anchor_supports_hybrid(anchor: dict | None) -> bool:
    """Return whether an anchor can produce a publishable hybrid verdict."""
    return bool(anchor and anchor.get("absolute_return_distribution_valid") is True)


def p_beat_to_scenario_probs(p_beat_sector_pct: float | None) -> dict:
    """Historical compatibility helper; not used by current hybrid construction.

    Mapping a relative P(beat sector) forecast into absolute bull/base/bear odds is
    a category error. Existing artifacts may still need to be decoded, so the pure
    helper remains available while all construction call sites are prohibited."""
    pb = _num(p_beat_sector_pct)
    if pb is None:
        pb = 50.0
    pb = max(5.0, min(95.0, pb)) / 100.0
    rest = 1.0 - _BASE_MASS
    bull = round(rest * pb, 4)
    bear = round(rest * (1.0 - pb), 4)
    base = round(1.0 - bull - bear, 4)
    return {"bull": bull, "base": base, "bear": bear}


def quantiles_to_target_range(anchor: dict) -> dict:
    """Engine quantiles -> the LA target-range shape the frontend reads.

    Three quantiles do not identify a distribution mean, so `expected` uses the
    calibrated median rather than inventing absolute scenario probabilities from
    the engine's relative P(beat sector) forecast."""
    a = anchor or {}
    p10, p50, p90 = _num(a.get("p10")), _num(a.get("p50")), _num(a.get("p90"))
    lo = p10 if p10 is not None else p50
    hi = p90 if p90 is not None else p50
    return {
        "target_base": p50,
        "target_low": lo,
        "target_high": hi,
        "expected": p50,
    }


def anchor_to_overrides(anchor: dict) -> dict[str, dict]:
    """Anchor -> the LA `_preloaded_overrides` dict ({field:{value,rationale,...}})
    so LA's run_custom_dcf + scenario prior are steered toward the engine's
    number. Only emits fields the engine actually supplied."""
    a = anchor or {}
    now = datetime.now(timezone.utc).isoformat()
    out: dict[str, dict] = {}

    def _emit(field, value, rationale):
        v = _num(value)
        if v is None:
            return
        out[field] = {"value": v, "rationale": rationale[:500], "recorded_at": now,
                      "source": "engine_anchor"}

    _emit("growth_base", a.get("implied_growth"), "Expectations engine implied initial growth")
    _emit("margin_y5", a.get("terminal_margin"), "Expectations engine steady-state margin")
    _emit("wacc_override", a.get("wacc"), "Expectations engine WACC (held fixed)")

    return out


def anchor_prompt_section(anchor: dict) -> str:
    """The prompt block that LOCKS the valuation to the engine so the loop
    narrates around the number instead of authoring a competing DCF."""
    a = anchor or {}
    p10, p50, p90 = a.get("p10"), a.get("p50"), a.get("p90")
    if _num(p50) is None:
        return ""
    def _px(x):
        n = _num(x)
        return f"${n:,.2f}" if n is not None else "n/a"
    vp = (a.get("variant_perception") or "").strip()
    return (
        "## VALUATION IS FIXED BY THE EXPECTATIONS ENGINE — DO NOT RE-DERIVE IT\n"
        "The fair value for this name is set by Dawo's calibrated reverse-DCF "
        "expectations engine and is NOT yours to change:\n"
        f"  fair value  p10={_px(p10)}  p50={_px(p50)}  p90={_px(p90)}\n"
        + (f"  what the market misses: {vp}\n" if vp else "")
        + "Your job is the NARRATIVE around this number — the bull/bear/base cases, "
        "the 6-dimension scorecard, catalysts, primary risk, and the falsifier. "
        "Do NOT author a different price target; anchor your scenarios to the p10/"
        "p50/p90 ladder above.\n\n"
    )


def hard_anchor_verdict(verdict: dict, anchor: dict) -> dict:
    """Apply an engine anchor, abstaining unless absolute semantics are complete.

    A valid absolute-return distribution binds the absolute view and fair-value
    ladder. Without one, publishable targets are suppressed and the hybrid is
    neutralized; the fair-value ladder remains diagnostic only. Relative
    view/conviction stay attached under explicit relative names."""
    if not isinstance(verdict, dict) or not anchor:
        return verdict
    tr = quantiles_to_target_range(anchor)
    if not anchor.get("absolute_return_distribution_valid"):
        verdict["engine_fair_value_ladder"] = tr
        verdict["analyst_view_before_hybrid_abstain"] = verdict.get("view")
        verdict["analyst_conviction_before_hybrid_abstain"] = verdict.get("conviction_score")
        verdict["target_low"] = None
        verdict["target_base"] = None
        verdict["target_high"] = None
        verdict["expected_price"] = None
        verdict["view"] = "NEUTRAL"
        verdict["analyst_view"] = "NEUTRAL"
        verdict["conviction_score"] = 0
        verdict["conviction"] = 0
        verdict["relative_view"] = anchor.get("relative_view")
        verdict["relative_conviction"] = anchor.get("relative_conviction")
        verdict["p_beat_sector_pct"] = anchor.get("p_beat_sector_pct")
        verdict["_hybrid"] = True
        verdict["_hybrid_semantic_abstain"] = "missing_valid_absolute_return_distribution"
        verdict["_hybrid_engine_anchor_run_ts"] = anchor.get("run_ts")
        return verdict
    verdict["target_low"] = tr["target_low"]
    verdict["target_base"] = tr["target_base"]
    verdict["target_high"] = tr["target_high"]
    if tr["expected"] is not None:
        verdict["expected_price"] = tr["expected"]
    if anchor.get("absolute_view"):
        verdict["view"] = anchor["absolute_view"]
        verdict["analyst_view"] = anchor["absolute_view"]
    verdict["relative_view"] = anchor.get("relative_view")
    verdict["relative_conviction"] = anchor.get("relative_conviction")
    verdict["p_beat_sector_pct"] = anchor.get("p_beat_sector_pct")
    verdict["_hybrid"] = True
    verdict["_hybrid_engine_anchor_run_ts"] = anchor.get("run_ts")
    return verdict
