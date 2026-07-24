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
  - `p_beat_to_scenario_probs` — the engine's calibrated P(beat) -> a
    {bull,base,bear} distribution.
  - `quantiles_to_target_range` — engine `{low,base,high}` quantiles -> the LA
    `{target_base,target_low,target_high,expected,probabilities}` shape the
    frontend reads (fixes the key-shape mismatch).
  - `anchor_to_overrides` — the anchor -> the LA `_preloaded_overrides` dict so
    LA's own DCF is steered toward the engine's number.
  - `anchor_prompt_section` — the "valuation is FIXED by the engine" prompt block.
  - `hard_anchor_verdict` — overwrite the finalized verdict's targets + view +
    conviction with the engine's, so the persisted hybrid row carries the
    engine's valuation and calibrated headline verbatim.

No DB, no LLM, no raising — every function is deterministic and total.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

log = logging.getLogger(__name__)

# Fixed middle mass for the p_beat -> {bull,base,bear} map. The remaining mass is
# split bull/bear by the engine's calibrated P(beat). A deterministic prior the
# LA may then adjust with stated reason.
_BASE_MASS = 0.40


def _num(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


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
    checklist = _as_dict(row.get("checklist_json")) or _as_dict(row.get("thesis_json")).get("checklist") or {}
    tr = _as_dict(row.get("target_range"))
    stress = _as_dict(checklist.get("stress_summary"))

    p10 = _num(tr.get("low")) if tr.get("low") is not None else _num(stress.get("fair_value_p10"))
    p50 = _num(tr.get("base")) if tr.get("base") is not None else _num(stress.get("fair_value_p50"))
    p90 = _num(tr.get("high")) if tr.get("high") is not None else _num(stress.get("fair_value_p90"))
    if p50 is None:
        return None  # no central fair value -> unusable anchor

    drivers = _as_dict(checklist.get("driver_posteriors"))
    return {
        "p10": p10,
        "p50": p50,
        "p90": p90,
        "p_beat_sector_pct": _num(checklist.get("p_beat_sector_pct")),
        "view": (row.get("view") or "").upper() or None,
        "conviction": _num(row.get("conviction")),
        "variant_perception": checklist.get("variant_perception") or row.get("thesis"),
        "implied_growth": _num(drivers.get("g0")) if drivers.get("g0") is not None else _num(drivers.get("implied_cagr")),
        "terminal_margin": _num(drivers.get("mstar")) if drivers.get("mstar") is not None else _num(drivers.get("terminal_margin")),
        "wacc": _num(drivers.get("wacc")),
        "run_ts": row.get("run_ts"),
        "model_version": row.get("model_version"),
    }


def p_beat_to_scenario_probs(p_beat_sector_pct: float | None) -> dict:
    """Engine calibrated P(beat sector) (0-100) -> {bull,base,bear} summing to 1.

    base is a fixed middle mass; the rest is split bull/bear by P(beat). A None or
    out-of-range input falls back to a symmetric {0.30,0.40,0.30}."""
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
    """Engine quantiles + P(beat) -> the LA target_range shape the frontend reads:
    {target_base,target_low,target_high,expected,probabilities}. `expected` is the
    probability-weighted blend of the p10/p50/p90 ladder."""
    a = anchor or {}
    p10, p50, p90 = _num(a.get("p10")), _num(a.get("p50")), _num(a.get("p90"))
    probs = p_beat_to_scenario_probs(a.get("p_beat_sector_pct"))
    lo = p10 if p10 is not None else p50
    hi = p90 if p90 is not None else p50
    expected = None
    if p50 is not None:
        expected = round(probs["bull"] * (hi if hi is not None else p50)
                         + probs["base"] * p50
                         + probs["bear"] * (lo if lo is not None else p50), 4)
    return {
        "target_base": p50,
        "target_low": lo,
        "target_high": hi,
        "expected": expected,
        "probabilities": probs,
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

    probs = p_beat_to_scenario_probs(a.get("p_beat_sector_pct"))
    out["scenario_probabilities"] = {
        "value": probs,
        "rationale": "Engine-calibrated P(beat sector) mapped to a bull/base/bear prior",
        "recorded_at": now,
        "source": "engine_anchor",
    }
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
    """Overwrite a finalized LA verdict's valuation + calibrated headline with the
    engine's, IN PLACE (also returned). The narrative (cases/scorecard/catalysts/
    risks/falsifier) is untouched — only the number and the view/conviction are
    the engine's, so the hybrid row is single-source-of-truth on valuation."""
    if not isinstance(verdict, dict) or not anchor:
        return verdict
    tr = quantiles_to_target_range(anchor)
    verdict["target_low"] = tr["target_low"]
    verdict["target_base"] = tr["target_base"]
    verdict["target_high"] = tr["target_high"]
    if tr["expected"] is not None:
        verdict["expected_price"] = tr["expected"]
    verdict["scenario_probabilities"] = tr["probabilities"]
    if anchor.get("view"):
        verdict["view"] = anchor["view"]
        verdict["analyst_view"] = anchor["view"]
    if _num(anchor.get("conviction")) is not None:
        verdict["conviction_score"] = anchor["conviction"]
        verdict["conviction"] = anchor["conviction"]
    verdict["_hybrid"] = True
    verdict["_hybrid_engine_anchor_run_ts"] = anchor.get("run_ts")
    return verdict
