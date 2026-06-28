"""Agentic Research Planner — decides what data to assemble for each user query.

Uses a lightweight LLM call (~200 tokens) to create a ResearchPlan that tells
the pipeline orchestrator which symbols and signals to fetch before the main
analysis LLM runs.
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

PLANNER_ENABLED = os.getenv("RESEARCH_PLANNER_ENABLED", "1").lower() in ("1", "true", "yes")
PLANNER_MODEL = os.getenv("RESEARCH_PLANNER_MODEL", "claude-3-5-haiku-latest")
PLANNER_TIMEOUT = float(os.getenv("RESEARCH_PLANNER_TIMEOUT", "10"))

# Simple LRU cache for identical questions within 5 min
_plan_cache: dict[str, tuple[float, "ResearchPlan"]] = {}
_CACHE_TTL = 300  # 5 min

VALID_SIGNALS = {
    "consensus", "valuation", "technical", "risk", "sentiment",
    "sell_side", "forensic", "capital_allocation", "insider",
    "institutional", "portfolio",
    # Phase 4c (real-economy depth program): forward sector demand/supply +
    # cross-sector value chain — request for forward-demand questions
    # ("is auto demand rolling over?", "who benefits from the AI power buildout?").
    "real_economy",
}

VALID_FRAMINGS = {
    "buy_decision", "sell_decision", "risk_review", "earnings_reaction",
    "portfolio_review", "rebalance", "comparison", "general_research",
    "idea_generation",
}

VALID_DEPTHS = {"quick", "full"}


@dataclass
class ResearchPlan:
    symbols: list[str] = field(default_factory=list)
    signals: list[str] = field(default_factory=list)
    peers: list[str] = field(default_factory=list)
    depth: str = "full"
    framing: str = "general_research"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _load_prompt() -> str:
    """Load the planner system prompt."""
    prompt_path = Path(__file__).parent / "prompts" / "research_planner.txt"
    if prompt_path.exists():
        return prompt_path.read_text()
    # Inline fallback
    return (
        "You are a research planner. Given a user question, return JSON with: "
        "symbols (list), signals (list of categories), peers (list), depth (quick/full), "
        "framing (buy_decision/sell_decision/risk_review/portfolio_review/general_research). "
        "Max 6 signal categories. JSON only, no markdown."
    )


def _cache_key(question: str, symbols_hint: list[str] | None) -> str:
    return f"{question.strip().lower()}|{','.join(sorted(symbols_hint or []))}"


def _parse_plan(raw: str) -> ResearchPlan:
    """Parse LLM response into a validated ResearchPlan."""
    # Strip markdown code fences if present
    text = raw.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        lines = [l for l in lines if not l.strip().startswith("```")]
        text = "\n".join(lines)

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        log.warning("research planner returned non-JSON: %s", text[:200])
        return ResearchPlan()

    plan = ResearchPlan(
        symbols=[s.upper() for s in data.get("symbols", []) if isinstance(s, str)][:10],
        signals=[s for s in data.get("signals", []) if s in VALID_SIGNALS][:6],
        peers=[s.upper() for s in data.get("peers", []) if isinstance(s, str)][:3],
        depth=data.get("depth", "full") if data.get("depth") in VALID_DEPTHS else "full",
        framing=data.get("framing", "general_research") if data.get("framing") in VALID_FRAMINGS else "general_research",
    )
    return plan


def plan_research(
    question: str,
    symbols_hint: list[str] | None = None,
    user_holdings: list[str] | None = None,
    account_type: str | None = None,
    tax_residence: str | None = None,
) -> ResearchPlan:
    """Create a research plan for a user question.

    Args:
        question: The user's natural language question
        symbols_hint: Symbols already extracted from the question (optional)
        user_holdings: List of symbols the user holds (for context)
        account_type: User's account type (e.g., '401k', 'isa', 'taxable')
        tax_residence: User's tax residence country code (e.g., 'US', 'GB')

    Returns:
        ResearchPlan with symbols, signals, peers, depth, framing
    """
    if not PLANNER_ENABLED:
        # Fallback: return a generic full plan
        return ResearchPlan(
            symbols=symbols_hint or [],
            signals=["consensus", "valuation", "technical", "sell_side"],
            depth="full",
            framing="general_research",
        )

    # Check cache
    ckey = _cache_key(question, symbols_hint)
    if ckey in _plan_cache:
        ts, cached_plan = _plan_cache[ckey]
        if time.time() - ts < _CACHE_TTL:
            log.debug("research planner cache hit")
            return cached_plan

    # Build user message
    parts = [f"User question: {question}"]
    if symbols_hint:
        parts.append(f"Symbols mentioned: {', '.join(symbols_hint)}")
    if user_holdings:
        parts.append(f"User holds: {', '.join(user_holdings[:20])}")
    if account_type:
        try:
            from .account_type_utils import ACCOUNT_TYPE_LABELS, get_tax_classification, _residence_region
            label = ACCOUNT_TYPE_LABELS.get(account_type, account_type)
            residence = tax_residence or "US"
            cls = get_tax_classification(account_type, residence, "US")
            region = _residence_region(residence)
            parts.append(f"Account type: {label} ({cls.replace('_', '-')})")
            if cls in ("tax_deferred", "tax_free"):
                parts.append("Note: Tax-loss harvesting is NOT relevant for this account. Deprioritize tax_harvest signal.")
            if region == "UK":
                parts.append("UK tax rules: Consider Section 104 pooling and bed-and-breakfast rule.")
        except Exception:
            parts.append(f"Account type: {account_type}")
    user_msg = "\n".join(parts)

    system_prompt = _load_prompt()

    try:
        plan = _call_llm(system_prompt, user_msg)
    except Exception as e:
        log.warning("research planner LLM call failed: %s", e)
        plan = ResearchPlan(
            symbols=symbols_hint or [],
            signals=["consensus", "valuation", "technical", "sell_side"],
            depth="full",
            framing="general_research",
        )

    # Cache
    _plan_cache[ckey] = (time.time(), plan)

    # Evict old entries
    cutoff = time.time() - _CACHE_TTL
    stale = [k for k, (t, _) in _plan_cache.items() if t < cutoff]
    for k in stale:
        _plan_cache.pop(k, None)

    return plan


def _call_llm(system_prompt: str, user_msg: str) -> ResearchPlan:
    """Call the LLM to generate a research plan."""
    # Try Anthropic first (preferred for haiku)
    anthropic_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if anthropic_key:
        return _call_anthropic(system_prompt, user_msg, anthropic_key)

    # Fallback to OpenAI
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if openai_key:
        return _call_openai(system_prompt, user_msg, openai_key)

    log.warning("no LLM keys available for research planner")
    return ResearchPlan()


def _call_anthropic(system_prompt: str, user_msg: str, api_key: str) -> ResearchPlan:
    """Call Anthropic Claude for research planning."""
    import anthropic

    client = anthropic.Anthropic(api_key=api_key, timeout=PLANNER_TIMEOUT)
    response = client.messages.create(
        model=PLANNER_MODEL,
        max_tokens=300,
        system=system_prompt,
        messages=[{"role": "user", "content": user_msg}],
    )
    raw = response.content[0].text if response.content else ""
    return _parse_plan(raw)


def _call_openai(system_prompt: str, user_msg: str, api_key: str) -> ResearchPlan:
    """Call OpenAI for research planning (fallback)."""
    import openai

    client = openai.OpenAI(api_key=api_key, timeout=PLANNER_TIMEOUT)
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        max_tokens=300,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_msg},
        ],
    )
    raw = response.choices[0].message.content or ""
    return _parse_plan(raw)
