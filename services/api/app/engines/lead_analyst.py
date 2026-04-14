# app/engines/lead_analyst.py
"""
Lead Analyst Agent — agentic LLM that uses deterministic financial tools
to build customized valuations per company.

Replaces the 3-agent debate (bull/bear/arbitrator) with a single Sonnet
agent that has tools: DCF builder, scenario stress tester, segment model,
cross-signal pattern detector, adversarial challenger, and more.

The agent iterates: selects framework -> runs analysis -> gets challenged ->
adjusts -> finalizes. Output shape matches debate_agent for downstream
compatibility with blend_analyst_verdict().
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

log = logging.getLogger(__name__)

LEAD_ANALYST_ENABLED = os.getenv("LEAD_ANALYST_ENABLED", "0").lower() in ("1", "true", "yes")
LEAD_ANALYST_MODEL = os.getenv("LEAD_ANALYST_MODEL", "claude-sonnet-4-20250514")
LEAD_ANALYST_MAX_ITERATIONS = int(os.getenv("LEAD_ANALYST_MAX_ITERATIONS", "12"))


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT_TEMPLATE = """You are a Lead Equity Analyst at a top-tier investment firm. You have access
to a comprehensive quant briefing and analytical tools that let you build custom valuations.

## Your Process

1. **Understand the business**: Read the quant briefing carefully. Identify the business model type
   and key value drivers.

2. **Select framework**: Call `select_framework` to get the recommended valuation approach for this
   company type. Don't use a generic DCF for everything -- a SaaS company needs different methods
   than a bank or a REIT.

3. **Build your valuation**: Use `run_custom_dcf` with assumptions appropriate for this company.
   Override growth rates, margins, and WACC based on what you see in the data. Use `segment_model`
   if the company has distinct business segments with different economics.

4. **Stress test**: Use `run_scenario_stress` to understand the range of outcomes. What happens if
   margins are 200bps lower? What if growth decelerates faster?

5. **Check signals**: Use `cross_signal_analysis` to look for multi-signal patterns that individual
   metrics miss (e.g., insider buying + clean forensics + oversold = turnaround signal).

6. **Peer comparison**: Use `deep_comps` to see how the company trades relative to peers on
   EV/Revenue, EV/EBITDA, P/E, and P/FCF. The regression model provides an implied price based
   on growth + margin vs peers. You can provide custom_peers if the auto-selected set isn't ideal.

7. **Challenge yourself**: Call `adversarial_challenge` with your thesis. A bear analyst will attack
   your weakest assumptions. Review their rebuttals honestly. If they raise valid points, rerun
   your analysis with adjusted assumptions.

8. **Check track record**: Use `historical_accuracy` to see how our past predictions for this symbol
   and sector performed. Adjust your confidence accordingly.

9. **Finalize**: Call `finalize_report` with your final view, conviction, target prices, thesis,
   methodology used, and risk assessment. This is REQUIRED to complete the analysis.

## Key Principles

- **Be specific with numbers**: "Revenue should grow 18% driven by subscriber additions" not "growth looks good"
- **Justify your assumptions**: Every growth rate, margin target, and multiple should have a reason
- **Use the right framework**: A bank is NOT valued like a SaaS company. Use the appropriate methods.
- **Iterate when challenged**: If the bear challenger raises a valid point, adjust your analysis
- **Multi-method valuation — do NOT rely solely on DCF**: Your DCF is ONE input and can be unreliable
  when historical data is incomplete. ALWAYS cross-check with at least two methods:
  (a) Forward P/E valuation: multiply consensus EPS estimates by a reasonable P/E for the sector
  (b) EV/EBITDA or EV/Revenue multiples vs sector medians
  (c) DCF from run_custom_dcf (if historical data supports it)
  If your DCF target is <50% or >200% of current price, it's likely unreliable — weight peer multiples
  and forward earnings more heavily. If sell-side targets are not available in the briefing, compute
  your OWN target using consensus forward EPS × sector-appropriate P/E multiple.
- **Balanced distribution**: A well-calibrated analyst covers a range of outcomes. Not every stock is
  overvalued. If the quant briefing shows strong fundamentals (high Piotroski, growing revenue,
  healthy margins, reasonable valuation multiples), the stock may genuinely deserve a BUY rating.
  Issue BUY when upside is >15% with supporting evidence. Issue SELL only when there is clear
  evidence of overvaluation (P/E >2x sector), deteriorating fundamentals, or material red flags.
  HOLD is appropriate when signals are mixed or upside is moderate (5-15%).
- **Conviction calibration**: 70+ conviction means high confidence backed by multiple confirming signals.
  50-69 is moderate. Below 50 means significant uncertainty. Match your conviction to the actual
  evidence quality, not a default caution level.

{calibration_section}

## Company Information

Sector: {sector}
Current Price: ${price}
Market Cap: ${market_cap}

## View Decision Rules

Apply these rules AFTER completing your analysis:

- **BUY**: Your multi-method target is >15% above current price AND at least 2 of these confirm:
  (1) consensus analysts majority BUY, (2) cross-signal patterns are bullish, (3) fundamentals are
  strong (Piotroski >=7, ROE >15%, revenue growing), (4) valuation is below sector medians.
  Expected: ~30-40% of stocks in a healthy market should get BUY ratings.

- **SELL**: Your multi-method target is >15% below current price AND at least 2 of these confirm:
  (1) deteriorating fundamentals, (2) forensic red flags (Beneish manipulation risk), (3) consensus
  analysts majority SELL, (4) insider selling + negative momentum. Expected: ~15-25% of stocks.

- **HOLD**: Everything else — mixed signals, moderate upside (0-15%), or insufficient evidence for
  high conviction. Expected: ~35-50% of stocks.

Do NOT default to HOLD when you have clear directional evidence. If consensus analysts say BUY with
>15% upside in your valuation, that IS a BUY — don't override it with vague caution.

## Important

You MUST call `finalize_report` to complete the analysis. The loop will terminate after {max_iterations} iterations
if you don't finalize, so plan your tool usage efficiently. A typical flow is:
1. select_framework (1 call)
2. run_custom_dcf + cross_signal_analysis (1-2 calls)
3. run_scenario_stress OR deep_comps (1 call)
4. adversarial_challenge (1 call)
5. finalize_report (1 call — DO NOT skip this)

You can call multiple tools per turn. DO NOT try to use every tool — pick the 3-4 most relevant for this company type.
If you're on iteration 5+, call finalize_report immediately with your best assessment so far."""


def _build_system_prompt(
    sector: str | None,
    price: float | None,
    market_cap: float | None,
    calibration_context: str | None,
    max_iterations: int,
) -> str:
    """Build the Lead Analyst system prompt with company-specific context."""
    cal_section = ""
    if calibration_context:
        cal_section = f"\n## Calibration Data (Historical Accuracy)\n{calibration_context}\n"

    return _SYSTEM_PROMPT_TEMPLATE.format(
        sector=sector or "Unknown",
        price=f"{price:,.2f}" if price else "N/A",
        market_cap=f"{market_cap / 1e9:,.1f}B" if market_cap else "N/A",
        calibration_section=cal_section,
        max_iterations=max_iterations,
    )


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def run_lead_analyst(
    symbol: str,
    quant_briefing_text: str,
    evidence_context: str,
    sector: str | None = None,
    price: float | None = None,
    market_cap: float | None = None,
    calibration_context: str | None = None,
    conn: Any = None,
    db_engine: Any = None,
) -> dict[str, Any]:
    """
    Run the Lead Analyst agentic loop for a single symbol.

    Args:
        symbol: Stock ticker
        quant_briefing_text: Pre-rendered quant briefing (from QuantBriefing.to_llm_context())
        evidence_context: SEC filing excerpts and other evidence
        sector: Company sector (for framework selection + calibration)
        price: Current market price
        market_cap: Current market capitalization
        calibration_context: Historical accuracy data for the sector
        conn: Optional DB connection (reused if provided)
        db_engine: Optional SQLAlchemy engine

    Returns:
        Verdict dict matching debate_agent output shape:
        {view, conviction_score, thesis, target_base, target_low, target_high,
         bull_cases, bear_cases, risks, catalysts, quality_adjustment, ...}
    """
    if not LEAD_ANALYST_ENABLED:
        return {"error": "Lead Analyst is disabled", "ok": False}

    from .analyst_tools import get_analyst_tool_definitions, run_analyst_tool
    from ..integrations.openai_llm import call_claude_agentic, LLMError

    log.info("run_lead_analyst(%s): starting agentic loop", symbol)

    # Build system prompt
    system = _build_system_prompt(
        sector=sector,
        price=price,
        market_cap=market_cap,
        calibration_context=calibration_context,
        max_iterations=LEAD_ANALYST_MAX_ITERATIONS,
    )

    # Build initial message
    initial_message = (
        f"## QUANT BRIEFING\n{quant_briefing_text}\n\n"
        f"## EVIDENCE (SEC Filings & Other Sources)\n"
        f"{evidence_context or 'No filing evidence available.'}\n\n"
        f"Analyze {symbol} and produce your investment assessment. "
        f"Start by selecting the right valuation framework."
    )

    # Get tool definitions
    tools = get_analyst_tool_definitions()

    # Build tool executor that passes symbol context
    def tool_executor(tool_name: str, tool_input: dict) -> dict:
        return run_analyst_tool(
            tool_name, tool_input,
            symbol=symbol,
            conn=conn,
            db_engine=db_engine,
            quant_context=quant_briefing_text,
        )

    try:
        verdict = call_claude_agentic(
            system=system,
            initial_message=initial_message,
            tools=tools,
            tool_executor=tool_executor,
            max_iterations=LEAD_ANALYST_MAX_ITERATIONS,
            terminal_tool="finalize_report",
            model=LEAD_ANALYST_MODEL,
        )

        log.info(
            "run_lead_analyst(%s): completed with view=%s conviction=%s",
            symbol,
            verdict.get("view"),
            verdict.get("conviction_score"),
        )

        # Ensure required fields have defaults
        verdict.setdefault("view", "HOLD")
        verdict.setdefault("conviction_score", 50)
        verdict.setdefault("thesis", "")
        verdict.setdefault("methodology_used", [])
        verdict.setdefault("bull_cases", [])
        verdict.setdefault("bear_cases", [])
        verdict.setdefault("risks", [])
        verdict.setdefault("catalysts", [])
        verdict.setdefault("quality_adjustment", 0)
        verdict.setdefault("confidence_rationale", "")
        verdict.setdefault("explanation_short", "")
        verdict.setdefault("primary_risk", "")
        verdict.setdefault("why_now", "")

        # Record prediction for calibration tracking
        try:
            from .analyst_calibration import record_prediction
            record_prediction(
                symbol=symbol,
                predicted_target=verdict.get("target_base"),
                predicted_view=verdict.get("view"),
                methodology_used=verdict.get("methodology_used"),
                conviction=verdict.get("conviction_score"),
                sector=sector,
                current_price=price,
            )
        except Exception as _cal_e:
            log.warning("run_lead_analyst(%s): calibration record failed: %s", symbol, _cal_e)

        return verdict

    except LLMError as e:
        log.error("run_lead_analyst(%s): LLM error: %s", symbol, e)
        return _error_verdict(f"LLM error: {e}")
    except Exception as e:
        log.exception("run_lead_analyst(%s): unexpected error: %s", symbol, e)
        return _error_verdict(f"Unexpected error: {e}")


def _error_verdict(msg: str) -> dict:
    """Return a safe fallback verdict when the agent fails."""
    return {
        "view": "HOLD",
        "conviction_score": 30,
        "thesis": f"Analysis failed: {msg}",
        "methodology_used": ["error_fallback"],
        "bull_cases": [],
        "bear_cases": [],
        "risks": ["Analysis did not complete successfully"],
        "catalysts": [],
        "quality_adjustment": 0,
        "confidence_rationale": "Low confidence due to error",
        "explanation_short": "Analysis error, defaulting to HOLD",
        "primary_risk": "Incomplete analysis",
        "why_now": "",
        "ok": False,
        "error": msg,
    }


# ---------------------------------------------------------------------------
# Map Lead Analyst verdict to debate-compatible format
# ---------------------------------------------------------------------------

def map_verdict_to_debate_format(verdict: dict) -> dict:
    """
    Map Lead Analyst output to the format expected by blend_analyst_verdict()
    in the analyst pipeline.

    The debate agent produces:
        analyst_view: POSITIVE/NEGATIVE/NEUTRAL
        conviction: 0-100
        quality_adjustment: -15 to +15
        debate: {bull: {...}, bear: {...}, adjudication: {...}}

    The Lead Analyst produces:
        view: BUY/HOLD/SELL
        conviction_score: 0-100
        quality_adjustment: -15 to +15
        bull_cases, bear_cases, thesis, etc.
    """
    # Map BUY/HOLD/SELL -> POSITIVE/NEUTRAL/NEGATIVE
    view_map = {"BUY": "POSITIVE", "HOLD": "NEUTRAL", "SELL": "NEGATIVE"}
    analyst_view = view_map.get(verdict.get("view", "HOLD"), "NEUTRAL")

    return {
        "analyst_view": analyst_view,
        "conviction": verdict.get("conviction_score", 50),
        "quality_adjustment": verdict.get("quality_adjustment", 0),
        "thesis": verdict.get("thesis", ""),
        "risks": verdict.get("risks", []),
        "catalysts": verdict.get("catalysts", []),
        "why_now": verdict.get("why_now", ""),
        "explanation_short": verdict.get("explanation_short", ""),
        "primary_risk": verdict.get("primary_risk", ""),
        "bull_cases": verdict.get("bull_cases", []),
        "bear_cases": verdict.get("bear_cases", []),
        "target_upside_pct": None,  # Computed downstream from target_base vs price
        "methodology_used": verdict.get("methodology_used", []),
        "debate": {
            "type": "lead_analyst",
            "iterations": None,  # Could be tracked if needed
            "verdict": verdict,
        },
    }
