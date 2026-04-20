"""
Adversarial Multi-Analyst Debate Agent

Three LLM analysts reason over a pre-computed quant briefing:
  1. Bull Analyst (Haiku)  — argues the investment case
  2. Bear Analyst (Haiku)  — challenges every assumption
  3. Arbitrator   (Sonnet) — synthesizes verdict with structured scores

Each receives the SAME deterministic quant data. The LLM adds reasoning
about WHY methods agree/disagree, connects filings to numbers, and
identifies qualitative factors quant can't capture.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from ..integrations.openai_llm import call_openai_json, _call_claude, _is_claude, LLMError
from ..core.config import settings

log = logging.getLogger(__name__)

# ── Sector-aware context (shared across all debate agents) ──────────────
_SECTOR_AWARE_NOTE = (
    "SECTOR-AWARE ANALYSIS (IMPORTANT):\n"
    "- Utilities, REITs, and financials normally operate with high leverage — high ROE "
    "combined with low operating margins is sector-appropriate, NOT an accounting red flag.\n"
    "- The 'ebitda_margin' metric in the briefing is actually Operating Income / Revenue "
    "(EBIT proxy, not true EBITDA). For capital-intensive sectors (utilities, industrials, "
    "energy), true EBITDA margin is significantly higher due to large D&A.\n"
    "- Before flagging leverage or margin inconsistencies as risks, compare against "
    "sector norms rather than cross-sector averages.\n"
    "- A utility with 6% operating margin and 40% ROE is using normal regulated leverage, "
    "not hiding risk.\n\n"
)

# ── Feature flags ────────────────────────────────────────────────────────
ANALYST_USE_DEBATE = os.getenv("ANALYST_USE_DEBATE", "1").lower() in ("1", "true", "yes")
ANALYST_ADVERSARIAL_DEBATE = os.getenv("ANALYST_ADVERSARIAL_DEBATE", "0").lower() in ("1", "true", "yes")
DEBATE_ACTIVE_COVERAGE_ONLY = os.getenv("DEBATE_ACTIVE_COVERAGE_ONLY", "0").lower() in ("1", "true", "yes")

# ── Model selection (per-agent) ──────────────────────────────────────────
DEBATE_BULL_MODEL = os.getenv("DEBATE_BULL_MODEL", "claude-haiku-4-5")
DEBATE_BEAR_MODEL = os.getenv("DEBATE_BEAR_MODEL", "claude-haiku-4-5")
DEBATE_ARBITRATOR_MODEL = os.getenv("DEBATE_ARBITRATOR_MODEL", "claude-sonnet-4-20250514")
# Legacy model for old debate path
DEBATE_MODEL = os.getenv("DEBATE_MODEL", "")


def is_debate_eligible(symbol: str, coverage_tier: str | None) -> bool:
    """Returns True if debate is enabled and the symbol is in active_coverage."""
    if not ANALYST_USE_DEBATE:
        return False
    if DEBATE_ACTIVE_COVERAGE_ONLY and coverage_tier != "active_coverage":
        return False
    return True


# ── Shared LLM call helper ──────────────────────────────────────────────

def _call_llm(system: str, user: str, schema_hint: dict[str, Any],
              model: str | None = None) -> dict[str, Any]:
    """Call LLM with model override. Falls back to call_openai_json if model not specified."""
    if model and _is_claude(model) and settings.ANTHROPIC_API_KEY:
        return _call_claude(system, user, schema_hint, model)
    if model and not _is_claude(model) and settings.OPENAI_API_KEY:
        from ..integrations.openai_llm import _call_openai
        return _call_openai(system, user, schema_hint, model)
    # Default routing
    return call_openai_json(system=system, user=user, schema_hint=schema_hint)


# ═══════════════════════════════════════════════════════════════════════
# NEW: Adversarial Debate with Quant Briefing
# ═══════════════════════════════════════════════════════════════════════

_BULL_V2_SCHEMA: dict[str, Any] = {
    "thesis": "3-4 sentence bull investment thesis citing specific numbers",
    "key_arguments": ["specific argument with data point from the quant briefing"],
    "conviction_score": "0-100 integer: how confident in the bull case",
    "target_upside_pct": "0.0-1.0 float: target upside as decimal",
    "preferred_valuation_method": "string: which valuation method best supports your case",
    "dispersion_interpretation": "string: why the valuation method disagreement tilts bullish",
    "catalysts": ["specific catalyst with timing"],
    "risks_acknowledged": ["honest risk the bull must concede"],
}

_BEAR_V2_SCHEMA: dict[str, Any] = {
    "thesis": "3-4 sentence bear thesis citing specific numbers",
    "key_risks": ["specific risk with data point from the quant briefing"],
    "conviction_score": "0-100 integer: how confident in the bear case",
    "downside_target_pct": "-1.0 to 0.0 float: target downside as decimal",
    "bull_arguments_rebutted": ["which bull argument is weakest and why"],
    "quality_concerns": ["specific forensic or quality red flag from briefing"],
    "dispersion_interpretation": "string: why the valuation method disagreement signals risk",
}

_ARBITRATOR_V2_SCHEMA: dict[str, Any] = {
    "view": "BUY or HOLD or SELL",
    "conviction_score": "0-100 integer: final conviction after weighing both cases",
    "quality_adjustment": "-15 to +15 integer: adjust quant quality score for qualitative factors",
    "preferred_valuation_method": "string: which valuation method to trust most and why",
    "dispersion_interpretation": "string: definitive explanation of why methods disagree",
    "thesis": "4-6 sentence balanced investment assessment",
    "bull_cases": [{"title": "3-6 word title", "body": "2-3 sentence case"}],
    "bear_cases": [{"title": "3-6 word title", "body": "2-3 sentence case"}],
    "catalysts": ["specific catalyst with timing"],
    "risks": ["risk with mechanism and magnitude"],
    "monitoring": {"falsifier": "single condition that invalidates thesis",
                   "watch_triggers": ["metric + threshold"]},
    "probability_bull": "0.0-1.0 float: probability the bull case prevails",
    "target_upside_pct": "float: net expected upside/downside as decimal",
    "primary_risk": "string: single biggest thesis risk",
    "scenario_triggers": {"bull": "If [METRIC]...", "base": "Current trajectory...",
                          "bear": "If [METRIC] falls..."},
    "why_now": "string: specific catalyst or timing factor making this actionable now",
    "explanation_short": "string: one-line summary of the view (10-15 words)",
}


def argue_bull_case_v2(
    symbol: str,
    quant_context: str,
    evidence_context: str,
) -> dict[str, Any]:
    """Bull analyst: argues the investment case using quant briefing + filings."""
    system = (
        f"You are a senior buy-side equity analyst arguing the BULL case for {symbol}.\n\n"
        "You have received a comprehensive quantitative briefing with valuation targets from "
        "multiple methods, forensic quality scores, consensus estimates, technical signals, "
        "insider activity, and filing sentiment.\n\n"
        f"{_SECTOR_AWARE_NOTE}"
        "Your job:\n"
        "1. Identify which valuation methods SUPPORT the bull case and WHY they're the most "
        "appropriate for this company's situation\n"
        "2. Explain qualitative factors the quant can't capture: moat strength, management "
        "quality, product cycle positioning, competitive dynamics\n"
        "3. Interpret the valuation dispersion — if methods disagree, explain why the "
        "bullish interpretation is correct\n"
        "4. Connect specific SEC filing evidence to your thesis\n"
        "5. Acknowledge the 1-2 risks you can't dismiss\n\n"
        "Be specific. Every claim must cite a number from the briefing or a fact from filings. "
        "Do not hedge — argue the strongest possible case."
    )
    user = f"{quant_context}\n\n--- SEC FILING EVIDENCE ---\n{evidence_context}"
    try:
        result = _call_llm(system, user, _BULL_V2_SCHEMA, model=DEBATE_BULL_MODEL)
        if not isinstance(result, dict):
            raise ValueError("non-dict LLM response")
        return result
    except Exception as e:
        log.warning("argue_bull_case_v2(%s) failed: %s", symbol, e)
        return {
            "thesis": f"Bull analysis unavailable: {e}",
            "key_arguments": [],
            "conviction_score": 50,
            "target_upside_pct": 0.0,
            "catalysts": [],
            "risks_acknowledged": [],
        }


def argue_bear_case_v2(
    symbol: str,
    quant_context: str,
    evidence_context: str,
    bull_case: dict[str, Any],
) -> dict[str, Any]:
    """Bear analyst: challenges the bull case using the same quant data."""
    system = (
        f"You are a short-seller analyst arguing the BEAR case for {symbol}.\n\n"
        "You have the same quantitative briefing as the bull analyst, plus their full argument. "
        "Your job is to find the STRONGEST counter-arguments.\n\n"
        f"{_SECTOR_AWARE_NOTE}"
        "Focus on:\n"
        "1. Which valuation methods the bull is IGNORING and why they matter — if DCF says 30%% "
        "upside but comps say fair value, the market is pricing in execution risk\n"
        "2. Forensic/quality red flags: Beneish M-score, accruals quality, cash conversion — "
        "these are in the briefing, use them\n"
        "3. What the valuation dispersion ACTUALLY reveals about uncertainty and risk\n"
        "4. Where the quant briefing itself shows warning signs the bull downplayed\n"
        "5. Specific rebuttals to each bull argument with data\n\n"
        "Be specific. Every counter-argument must cite a number. Challenge every assumption."
    )
    user = (
        f"{quant_context}\n\n--- SEC FILING EVIDENCE ---\n{evidence_context}"
        f"\n\n--- BULL CASE TO REBUT ---\n{json.dumps(bull_case, default=str)}"
    )
    try:
        result = _call_llm(system, user, _BEAR_V2_SCHEMA, model=DEBATE_BEAR_MODEL)
        if not isinstance(result, dict):
            raise ValueError("non-dict LLM response")
        return result
    except Exception as e:
        log.warning("argue_bear_case_v2(%s) failed: %s", symbol, e)
        return {
            "thesis": f"Bear analysis unavailable: {e}",
            "key_risks": [],
            "conviction_score": 50,
            "downside_target_pct": 0.0,
            "bull_arguments_rebutted": [],
            "quality_concerns": [],
        }


def adjudicate_v2(
    symbol: str,
    quant_context: str,
    bull_case: dict[str, Any],
    bear_case: dict[str, Any],
) -> dict[str, Any]:
    """Arbitrator: synthesizes both cases into a final verdict with structured scores."""
    system = (
        f"You are an investment committee chair reviewing a bull/bear debate on {symbol}.\n\n"
        "You have the full quantitative briefing and both analyst arguments. "
        "You are NOT obligated to side with either — the truth often lies in between.\n\n"
        f"{_SECTOR_AWARE_NOTE}"
        "Your job:\n"
        "1. ADJUDICATE: weigh both arguments against the quant data. Which analyst made "
        "stronger use of the evidence? Where did each cherry-pick or ignore inconvenient data?\n"
        "2. QUALITY ADJUSTMENT: Output a quality_adjustment (-15 to +15) that captures "
        "qualitative factors the quant scores miss. Positive if filings reveal hidden value "
        "(strong management, improving competitive position); negative if they reveal hidden risk "
        "(deteriorating moat, accounting concerns, management credibility issues).\n"
        "3. DISPERSION: Definitively explain WHY the valuation methods disagree and which "
        "to trust most for this specific company.\n"
        "4. VERDICT: Output a clear BUY/HOLD/SELL with conviction score, thesis, structured "
        "bull/bear cases, catalysts, risks, and monitoring conditions.\n\n"
        "Your conviction_score will be blended 50/50 with the quant conviction. "
        "Your quality_adjustment will modify the quant quality score. "
        "Make both count — they directly influence the final recommendation."
    )
    user = (
        f"{quant_context}\n\n"
        f"--- BULL ANALYST CASE ---\n{json.dumps(bull_case, default=str)}\n\n"
        f"--- BEAR ANALYST CASE ---\n{json.dumps(bear_case, default=str)}"
    )
    try:
        result = _call_llm(system, user, _ARBITRATOR_V2_SCHEMA, model=DEBATE_ARBITRATOR_MODEL)
        if not isinstance(result, dict):
            raise ValueError("non-dict LLM response")
        return result
    except Exception as e:
        log.warning("adjudicate_v2(%s) failed: %s", symbol, e)
        # Phase 7.8d — sanitize the error before it reaches the user-facing
        # thesis field. Prior behavior embedded the raw exception repr
        # (including Anthropic credit-exhaustion details, billing URLs,
        # request_ids) directly into the thesis, which then rendered in the
        # symbol research UI. The `adjudication_failed` flag and
        # `_error_detail` are preserved for ops/logs; only a neutral
        # message reaches users.
        return {
            "view": "HOLD",
            "conviction_score": 50,
            "quality_adjustment": 0,
            "thesis": "Analysis temporarily unavailable. Please try again shortly.",
            "probability_bull": 0.5,
            "target_upside_pct": 0.0,
            "primary_risk": "analysis_failure",
            "explanation_short": "Analysis temporarily unavailable.",
            "bull_cases": [],
            "bear_cases": [],
            "adjudication_failed": True,
            "_error_detail": str(e)[:300],
        }


def run_adversarial_debate(
    symbol: str,
    quant_context: str,
    evidence_context: str,
) -> dict[str, Any]:
    """
    Orchestrate the adversarial debate: bull → bear → arbitrator.

    Returns a dict with the AnalystVerdict shape expected by blend_analyst_verdict().
    Never raises.
    """
    try:
        bull = argue_bull_case_v2(symbol, quant_context, evidence_context)
        bear = argue_bear_case_v2(symbol, quant_context, evidence_context, bull)
        verdict = adjudicate_v2(symbol, quant_context, bull, bear)

        # Map arbitrator view to pipeline-compatible format
        view_map = {"BUY": "POSITIVE", "SELL": "NEGATIVE", "HOLD": "NEUTRAL"}
        analyst_view = view_map.get(str(verdict.get("view", "HOLD")).upper(), "NEUTRAL")

        return {
            # Core verdict fields
            "analyst_view": analyst_view,
            "conviction_score": int(verdict.get("conviction_score") or 50),
            "quality_adjustment": int(verdict.get("quality_adjustment") or 0),
            "target_upside_pct": float(verdict.get("target_upside_pct") or 0.0),
            "probability_bull": float(verdict.get("probability_bull") or 0.5),
            "preferred_valuation_method": verdict.get("preferred_valuation_method"),
            "dispersion_interpretation": verdict.get("dispersion_interpretation"),
            # Narrative fields
            "thesis": verdict.get("thesis", ""),
            "bull_cases": verdict.get("bull_cases", []),
            "bear_cases": verdict.get("bear_cases", []),
            "catalysts": verdict.get("catalysts", []),
            "risks": verdict.get("risks", []),
            "monitoring": verdict.get("monitoring"),
            "scenario_triggers": verdict.get("scenario_triggers"),
            "why_now": verdict.get("why_now"),
            "explanation_short": verdict.get("explanation_short", ""),
            "primary_risk": verdict.get("primary_risk", ""),
            # Full debate metadata
            "debate": {
                "bull": bull,
                "bear": bear,
                "adjudication": verdict,
                "probability_bull": float(verdict.get("probability_bull") or 0.5),
            },
        }
    except Exception as e:
        log.exception("run_adversarial_debate(%s) failed: %s", symbol, e)
        return {
            "analyst_view": "NEUTRAL",
            "conviction_score": 50,
            "quality_adjustment": 0,
            "thesis": "",
            "explanation_short": "Debate failed — defaulting to NEUTRAL.",
            "bull_cases": [],
            "bear_cases": [],
            "debate": None,
        }


# ── Single-pass fallback for non-active-coverage symbols ────────────────

_SINGLE_PASS_SCHEMA: dict[str, Any] = {
    "view": "BUY or HOLD or SELL",
    "conviction_score": "0-100 integer",
    "quality_adjustment": "-15 to +15 integer",
    "thesis": "3-4 sentence investment assessment",
    "risks": ["key risk with mechanism"],
    "explanation_short": "one-line summary (10-15 words)",
    "why_now": "catalyst or timing factor (or null if none)",
    "target_upside_pct": "float: expected upside/downside as decimal",
}


def run_single_pass_analysis(
    symbol: str,
    quant_context: str,
    evidence_context: str,
) -> dict[str, Any]:
    """
    Lightweight single-pass analysis for non-active-coverage symbols.
    One Haiku call with quant briefing → simplified verdict.
    Never raises.
    """
    system = (
        f"You are a senior equity analyst producing a quick assessment of {symbol}.\n\n"
        "You have a comprehensive quantitative briefing. Produce a balanced assessment:\n"
        "- State your view (BUY/HOLD/SELL) with a conviction score\n"
        "- Provide a quality_adjustment (-15 to +15) for factors quant misses\n"
        "- Write a concise thesis (3-4 sentences) grounded in the numbers\n"
        "- List 2-3 key risks\n"
        "Be specific. Cite numbers from the briefing."
    )
    user = f"{quant_context}\n\n--- SEC FILING EVIDENCE ---\n{evidence_context}"
    try:
        result = _call_llm(system, user, _SINGLE_PASS_SCHEMA, model=DEBATE_BULL_MODEL)
        if not isinstance(result, dict):
            raise ValueError("non-dict LLM response")

        view_map = {"BUY": "POSITIVE", "SELL": "NEGATIVE", "HOLD": "NEUTRAL"}
        analyst_view = view_map.get(str(result.get("view", "HOLD")).upper(), "NEUTRAL")

        return {
            "analyst_view": analyst_view,
            "conviction_score": int(result.get("conviction_score") or 50),
            "quality_adjustment": int(result.get("quality_adjustment") or 0),
            "target_upside_pct": float(result.get("target_upside_pct") or 0.0),
            "thesis": result.get("thesis", ""),
            "risks": result.get("risks", []),
            "explanation_short": result.get("explanation_short", ""),
            "why_now": result.get("why_now"),
            "debate": None,
        }
    except Exception as e:
        log.warning("run_single_pass_analysis(%s) failed: %s", symbol, e)
        return {
            "analyst_view": "NEUTRAL",
            "conviction_score": 50,
            "quality_adjustment": 0,
            "thesis": "",
            "explanation_short": "Analysis unavailable.",
            "debate": None,
        }


# ═══════════════════════════════════════════════════════════════════════
# LEGACY: Original debate functions (used when ANALYST_ADVERSARIAL_DEBATE=0)
# ═══════════════════════════════════════════════════════════════════════

_BULL_SCHEMA: dict[str, Any] = {
    "narrative": "2-3 sentence bull thesis",
    "key_arguments": ["Specific argument with supporting data point"],
    "conviction_score": 78,
    "target_upside_pct": 0.35,
    "key_risks_acknowledged": ["one honest risk the bull must concede"],
}

_BEAR_SCHEMA: dict[str, Any] = {
    "narrative": "2-3 sentence bear thesis",
    "key_risks": ["Specific risk with supporting data point"],
    "conviction_score": 55,
    "downside_target_pct": -0.25,
    "bull_arguments_rebutted": ["which bull argument is weakest and why"],
}

_ADJUDICATION_SCHEMA: dict[str, Any] = {
    "net_view": "BUY",
    "conviction": 68,
    "net_thesis": "2-3 sentence balanced assessment",
    "key_disagreements": ["where bull and bear differ most"],
    "probability_bull": 0.62,
    "why_bull_wins": "explanation if BUY/HOLD",
    "why_bear_wins": None,
    "action": "BUY",
    "target_upside_pct": 0.22,
    "primary_risk": "the one risk that most threatens the thesis",
}


def argue_bull_case(
    symbol: str,
    evidence_context: str,
    facts_context: str,
    model: str | None = None,
) -> dict[str, Any]:
    """Legacy bull case — used when ANALYST_ADVERSARIAL_DEBATE=0."""
    system = (
        f"You are a buy-side equity analyst arguing the bull case for {symbol}.\n"
        "Your job: make the strongest possible investment thesis using the provided evidence.\n"
        "Focus on: growth opportunities, competitive advantages, margin expansion potential,\n"
        "valuation support, and near-term catalysts.\n"
        "Be specific. Use numbers from the evidence. Do not hedge."
    )
    user = f"{evidence_context}\n\n{facts_context}"
    try:
        result = call_openai_json(system=system, user=user, schema_hint=_BULL_SCHEMA)
        if not isinstance(result, dict):
            raise ValueError("non-dict LLM response")
        return result
    except Exception as e:
        log.warning("argue_bull_case(%s) failed: %s", symbol, e)
        return {"narrative": str(e), "key_arguments": [], "conviction_score": 60}


def argue_bear_case(
    symbol: str,
    evidence_context: str,
    facts_context: str,
    bull_case: dict[str, Any],
    model: str | None = None,
) -> dict[str, Any]:
    """Legacy bear case — used when ANALYST_ADVERSARIAL_DEBATE=0."""
    system = (
        f"You are a short-seller analyst arguing the bear case for {symbol}.\n"
        "You have reviewed the bull case but your job is to find the strongest counter-arguments.\n"
        "Focus on: earnings risk to consensus, forensic accounting concerns, competitive threats,\n"
        "valuation richness, overoptimistic assumptions in the bull case, and downside catalysts.\n"
        "Be specific. Use numbers. Challenge every bull assumption you can."
    )
    user = (
        f"{evidence_context}\n\n{facts_context}"
        f"\n\nBull case to rebut:\n{json.dumps(bull_case)}"
    )
    try:
        result = call_openai_json(system=system, user=user, schema_hint=_BEAR_SCHEMA)
        if not isinstance(result, dict):
            raise ValueError("non-dict LLM response")
        return result
    except Exception as e:
        log.warning("argue_bear_case(%s) failed: %s", symbol, e)
        return {"narrative": str(e), "key_risks": [], "conviction_score": 55}


def adjudicate(
    symbol: str,
    bull_case: dict[str, Any],
    bear_case: dict[str, Any],
    evidence_context: str,
    model: str | None = None,
) -> dict[str, Any]:
    """Legacy adjudication — used when ANALYST_ADVERSARIAL_DEBATE=0."""
    system = (
        f"You are an investment committee chair reviewing a bull/bear debate on {symbol}.\n"
        "Your job: make a balanced, final investment assessment.\n"
        "Weigh the strength of both arguments against the evidence.\n"
        "You are not obligated to side with either — the truth may lie in between.\n"
        "Output a clear recommendation with your reasoning."
    )
    user = (
        f"{evidence_context}\n\n"
        f"Bull case:\n{json.dumps(bull_case)}\n\n"
        f"Bear case:\n{json.dumps(bear_case)}"
    )
    try:
        result = call_openai_json(system=system, user=user, schema_hint=_ADJUDICATION_SCHEMA)
        if not isinstance(result, dict):
            raise ValueError("non-dict LLM response")
        return result
    except Exception as e:
        log.warning("adjudicate(%s) failed: %s", symbol, e)
        # Phase 7.8d — sanitize error before it reaches net_thesis (user-facing).
        return {
            "net_view": "HOLD",
            "conviction": 60,
            "net_thesis": "Analysis temporarily unavailable. Please try again shortly.",
            "probability_bull": 0.5,
            "action": "HOLD",
            "adjudication_failed": True,
            "_error_detail": str(e)[:300],
        }


def run_debate(
    symbol: str,
    evidence_context: str,
    facts_context: str,
    model: str | None = None,
) -> dict[str, Any]:
    """
    Legacy debate orchestration — used when ANALYST_ADVERSARIAL_DEBATE=0.
    Bull → bear → adjudicator. Returns analyst-pipeline-compatible dict.
    Never raises.
    """
    try:
        eff_model = model or DEBATE_MODEL or None
        bull = argue_bull_case(symbol, evidence_context, facts_context, eff_model)
        bear = argue_bear_case(symbol, evidence_context, facts_context, bull, eff_model)
        adjudication = adjudicate(symbol, bull, bear, evidence_context, eff_model)
        return {
            "analyst_view": adjudication.get("net_view", "HOLD"),
            "conviction": adjudication.get("conviction", 60),
            "upside_pct": adjudication.get("target_upside_pct", 0.10),
            "primary_risk": adjudication.get("primary_risk", ""),
            "net_thesis": adjudication.get("net_thesis", ""),
            "action": adjudication.get("action", "HOLD"),
            "debate": {
                "bull": bull,
                "bear": bear,
                "adjudication": adjudication,
                "probability_bull": adjudication.get("probability_bull", 0.5),
            },
        }
    except Exception as e:
        log.exception("run_debate(%s) failed: %s", symbol, e)
        return {
            "analyst_view": "HOLD",
            "conviction": 60,
            "net_thesis": "",
            "action": "HOLD",
            "debate": None,
        }
