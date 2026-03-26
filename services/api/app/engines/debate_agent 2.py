from __future__ import annotations

import json
import logging
import os
from typing import Any

from ..integrations.openai_llm import call_openai_json

log = logging.getLogger(__name__)

ANALYST_USE_DEBATE = os.getenv("ANALYST_USE_DEBATE", "1").lower() in ("1", "true", "yes")
DEBATE_ACTIVE_COVERAGE_ONLY = os.getenv("DEBATE_ACTIVE_COVERAGE_ONLY", "1").lower() in ("1", "true", "yes")
DEBATE_MODEL = os.getenv("DEBATE_MODEL", "")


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


def is_debate_eligible(symbol: str, coverage_tier: str | None) -> bool:
    """Returns True if debate is enabled and the symbol is in active_coverage."""
    if not ANALYST_USE_DEBATE:
        return False
    if DEBATE_ACTIVE_COVERAGE_ONLY and coverage_tier != "active_coverage":
        return False
    return True


def argue_bull_case(
    symbol: str,
    evidence_context: str,
    facts_context: str,
    model: str | None = None,
) -> dict[str, Any]:
    """
    First debate leg: bull analyst makes the strongest long case.
    Returns dict with narrative, key_arguments, conviction_score, etc.
    On parse failure returns a minimal fallback dict. Never raises.
    """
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
    """
    Second debate leg: bear analyst rebuts the bull case.
    Returns dict with narrative, key_risks, conviction_score, etc.
    On parse failure returns a minimal fallback dict. Never raises.
    """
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
    """
    Third debate leg: investment committee chair delivers a balanced verdict.
    Returns dict with net_view, conviction, net_thesis, probability_bull, etc.
    On parse failure returns a HOLD fallback. Never raises.
    """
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
        return {
            "net_view": "HOLD",
            "conviction": 60,
            "net_thesis": f"Adjudication unavailable: {e}",
            "probability_bull": 0.5,
            "action": "HOLD",
        }


def run_debate(
    symbol: str,
    evidence_context: str,
    facts_context: str,
    model: str | None = None,
) -> dict[str, Any]:
    """
    Orchestrate all three debate legs sequentially: bull → bear → adjudicator.
    Returns a merged dict compatible with the existing analyst output shape.
    Never raises.
    """
    try:
        eff_model = model or DEBATE_MODEL or None
        bull = argue_bull_case(symbol, evidence_context, facts_context, eff_model)
        bear = argue_bear_case(symbol, evidence_context, facts_context, bull, eff_model)
        adjudication = adjudicate(symbol, bull, bear, evidence_context, eff_model)
        return {
            # Fields expected by existing analyst pipeline:
            "analyst_view": adjudication.get("net_view", "HOLD"),
            "conviction": adjudication.get("conviction", 60),
            "upside_pct": adjudication.get("target_upside_pct", 0.10),
            "primary_risk": adjudication.get("primary_risk", ""),
            "net_thesis": adjudication.get("net_thesis", ""),
            "action": adjudication.get("action", "HOLD"),
            # Debate-specific metadata:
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
