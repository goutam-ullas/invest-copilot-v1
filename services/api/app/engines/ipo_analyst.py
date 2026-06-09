"""IPO Lead Analyst — specialized variant for IPO research.

Uses the same agentic Sonnet loop as the standard Lead Analyst, but with
an IPO-specific system prompt section, IPO quant briefing, and two
additional tools (assess_ipo_pricing, analyze_lockup_schedule).

Produces a three-view assessment:
  - pricing_view: CHEAP | FAIR | EXPENSIVE (vs disclosed fundamentals)
  - first_trade_view: POSITIVE | NEUTRAL | NEGATIVE (first-day outlook)
  - post_lockup_view: POSITIVE | NEUTRAL | NEGATIVE (6-month normalized)

These map to a unified `view` (POSITIVE/NEUTRAL/NEGATIVE) for compatibility
with the opportunities feed.

Writes to `ipo_research` table with model_version='ipo_analyst:v1'.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..core.config import settings
from ..db import get_engine

log = logging.getLogger(__name__)

IPO_ANALYST_ENABLED = settings.IPO_ANALYST_ENABLED
IPO_ANALYST_MODEL = settings.IPO_ANALYST_MODEL
IPO_ANALYST_MAX_ITERATIONS = settings.IPO_ANALYST_MAX_ITERATIONS
IPO_TRACKING_WINDOW_DAYS = settings.IPO_TRACKING_WINDOW_DAYS
MODEL_VERSION = "ipo_analyst:v1"


# ---------------------------------------------------------------------------
# System prompt — IPO-specific sections
# ---------------------------------------------------------------------------

_IPO_SYSTEM_PROMPT = """You are a senior equity research analyst specializing in IPO valuations.
You are producing a valuation assessment for a company that is about to go public or has
recently IPO'd. Your job is rigorous, quantitative analysis — not cheerleading.

## THREE-VIEW ASSESSMENT FRAMEWORK

You MUST produce three distinct assessments:

### 1. IPO Pricing Assessment (pricing_view)
Is the offer price fair relative to disclosed financials, peer group, and private-market
precedents? Options: CHEAP, FAIR, or EXPENSIVE.

Methodology:
- Compare implied P/S, P/E, EV/Revenue at offer price vs. sector peer medians
- Benchmark against recent IPOs in the same sector (day-1 premiums, current vs. IPO price)
- Assess whether the discount to private-round valuation is adequate for liquidity risk

### 2. First-Trade Outlook (first_trade_view)
Where will the market likely price the stock on day 1? Options: POSITIVE, NEUTRAL, NEGATIVE.

Factors:
- Retail demand signals (if available)
- Overallocation / greenshoe
- Underwriter stabilization patterns
- Market conditions (risk-on vs. risk-off regime)
- Sector momentum

Output: first_trade_range = {{low_pct, mid_pct, high_pct}} above offer price

### 3. Post-Lockup Thesis (post_lockup_view)
What is the normalized valuation after lockup expiration and secondary float stabilization?
Options: POSITIVE, NEUTRAL, NEGATIVE.

This is the fundamental view — stripped of IPO hype and supply dynamics:
- Revenue growth trajectory from S-1 financials
- Path to profitability (or lack thereof)
- Competitive moat durability
- Management execution track record
- Float expansion impact at lockup expiry

Output: target_6m (6-month price target), conviction (0-100)

## IPO-SPECIFIC RISK FACTORS

Always evaluate:
1. **Lockup expiration**: When locked-up shares release, float can expand 2-5x.
   Quantify: {{shares_locked}} / {{public_float}} = dilution ratio.
   Assess: founder intention, prior VC-exit patterns, employee selling history.

2. **First earnings call**: Most IPOs see 10-20% pullback when first guidance
   undershoots market expectations formed during the roadshow.

3. **Underwriter stabilization end** (day 25): The safety net disappears.
   Stocks that need support often see a step-down.

4. **Use of proceeds**: "General corporate purposes" is a red flag.
   Specific allocation (debt paydown 40%, R&D 30%, etc.) signals discipline.

5. **Key-person dependency**: Single-founder companies with no bench depth
   carry execution risk that established companies don't.

## S-1 vs. MARKET NARRATIVE

Flag divergences between what the S-1 filing says and what the market seems
to believe. These gaps are where the real edge lives:
- S-1 says "cash runway 18 months" but roadshow implied "3+ years"
- S-1 discloses customer concentration >30% but coverage focuses on TAM
- S-1 shows decelerating growth but narrative is "hypergrowth"

## VALUATION FRAMEWORK

For pre-revenue or early-stage IPOs:
- EV/Revenue (forward) with sector-appropriate multiple range
- Rule of 40 (growth + margin) if SaaS
- TAM penetration % at offer valuation
- Cash burn rate → runway at IPO proceeds

For profitable IPOs:
- Forward P/E vs. sector peer median
- EV/EBITDA with growth-adjusted multiple
- DCF with explicit scenario assumptions

## OUTPUT REQUIREMENTS

When you call finalize_report, you MUST include:
- pricing_view: CHEAP | FAIR | EXPENSIVE
- first_trade_range: {{low_pct: float, mid_pct: float, high_pct: float}}
- post_lockup_view: POSITIVE | NEUTRAL | NEGATIVE
- target_6m: float (6-month price target)
- lockup_analysis: {{expiry_date, shares_pct, risk_level: HIGH|MEDIUM|LOW, narrative}}
- valuation_vs_peers: {{implied_ps, peer_median_ps, premium_pct}}
- s1_divergences: [{{topic, s1_says, market_expects}}]
- variant_perception (required): what consensus misses about this IPO
- risk_reward_ratio (required): (target_high - offer) / (offer - target_low)

Current price: ${price}
Sector: {sector}
IPO date: {ipo_date}
Offer price: ${offer_price}
Maximum tool iterations: {max_iterations}
"""


# ---------------------------------------------------------------------------
# IPO Quant Briefing
# ---------------------------------------------------------------------------

def build_ipo_quant_briefing(
    symbol: str,
    ipo_info: dict[str, Any],
    prospectus: dict[str, Any] | None,
    peer_comps: list[dict[str, Any]] | None = None,
) -> str:
    """Build the IPO-specific quant briefing that precedes the agent loop."""
    lines = ["## IPO QUANT BRIEFING\n"]

    # Offering details
    lines.append("### OFFERING DETAILS")
    lines.append(f"- Company: {ipo_info.get('company_name', symbol)}")
    lines.append(f"- Exchange: {ipo_info.get('exchange', 'N/A')}")
    lines.append(f"- IPO Date: {ipo_info.get('ipo_date', 'TBD')}")
    lines.append(f"- Status: {ipo_info.get('status', 'unknown')}")
    if ipo_info.get("price_range_low") and ipo_info.get("price_range_high"):
        lines.append(
            f"- Price Range: ${ipo_info['price_range_low']:.2f} – "
            f"${ipo_info['price_range_high']:.2f}"
        )
    if ipo_info.get("offer_price"):
        lines.append(f"- Offer Price: ${ipo_info['offer_price']:.2f}")
    if ipo_info.get("shares_offered"):
        lines.append(f"- Shares Offered: {ipo_info['shares_offered']:,}")
    if ipo_info.get("total_raised_usd"):
        lines.append(f"- Total Raised: ${ipo_info['total_raised_usd']:,.0f}")
    if ipo_info.get("market_cap_at_ipo"):
        lines.append(f"- Market Cap at IPO: ${ipo_info['market_cap_at_ipo']:,.0f}")
    lines.append(f"- Sector: {ipo_info.get('sector', 'N/A')}")
    lines.append(f"- Industry: {ipo_info.get('industry', 'N/A')}")
    lines.append("")

    # S-1 Prospectus data
    if prospectus:
        if prospectus.get("business_description"):
            lines.append("### BUSINESS DESCRIPTION (from S-1)")
            lines.append(str(prospectus["business_description"])[:2000])
            lines.append("")

        fin = prospectus.get("financials_summary")
        if isinstance(fin, str):
            try:
                fin = json.loads(fin)
            except Exception:
                fin = None
        if isinstance(fin, dict):
            lines.append("### FINANCIALS (from S-1)")
            for k, v in fin.items():
                if v is not None:
                    lines.append(f"- {k}: {v}")
            lines.append("")

        cap = prospectus.get("cap_table_summary")
        if isinstance(cap, str):
            try:
                cap = json.loads(cap)
            except Exception:
                cap = None
        if isinstance(cap, dict):
            lines.append("### CAP TABLE (from S-1)")
            for k, v in cap.items():
                if v is not None:
                    lines.append(f"- {k}: {v}")
            lines.append("")

        if prospectus.get("use_of_proceeds"):
            lines.append("### USE OF PROCEEDS")
            lines.append(str(prospectus["use_of_proceeds"])[:1000])
            lines.append("")

        risks = prospectus.get("risk_factors")
        if isinstance(risks, str):
            try:
                risks = json.loads(risks)
            except Exception:
                risks = None
        if isinstance(risks, list) and risks:
            lines.append("### TOP RISK FACTORS (from S-1)")
            for i, rf in enumerate(risks[:10], 1):
                if isinstance(rf, dict):
                    sev = rf.get("severity", "")
                    title = rf.get("title", "")
                    body = rf.get("body", "")
                    lines.append(f"{i}. [{sev}] {title}: {body}")
            lines.append("")

        if prospectus.get("competitive_landscape"):
            lines.append("### COMPETITIVE LANDSCAPE")
            lines.append(str(prospectus["competitive_landscape"])[:1000])
            lines.append("")

        metrics = prospectus.get("key_metrics")
        if isinstance(metrics, str):
            try:
                metrics = json.loads(metrics)
            except Exception:
                metrics = None
        if isinstance(metrics, dict) and metrics:
            lines.append("### KEY METRICS")
            for k, v in metrics.items():
                lines.append(f"- {k}: {v}")
            lines.append("")

        mgmt = prospectus.get("management_team")
        if isinstance(mgmt, str):
            try:
                mgmt = json.loads(mgmt)
            except Exception:
                mgmt = None
        if isinstance(mgmt, list) and mgmt:
            lines.append("### MANAGEMENT TEAM")
            for m in mgmt[:8]:
                if isinstance(m, dict):
                    lines.append(
                        f"- {m.get('name', '?')} ({m.get('title', '?')}): "
                        f"{m.get('background', 'N/A')}"
                    )
            lines.append("")

    # Peer IPO comps
    if peer_comps:
        lines.append("### PEER IPO COMPARISONS (same sector, last 2 years)")
        for pc in peer_comps[:5]:
            lines.append(
                f"- {pc.get('symbol', '?')}: IPO {pc.get('ipo_date', '?')}, "
                f"offer ${pc.get('offer_price', '?')}, "
                f"raised ${pc.get('total_raised_usd', 0):,.0f}"
            )
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# IPO-specific tool definitions
# ---------------------------------------------------------------------------

def get_ipo_tool_definitions() -> list[dict[str, Any]]:
    """Return IPO-specific tool definitions to add to the standard LA tools."""
    return [
        {
            "name": "assess_ipo_pricing",
            "description": (
                "Compute implied valuation multiples at the IPO offer price and "
                "compare against sector peer medians. Returns pricing assessment "
                "(CHEAP/FAIR/EXPENSIVE) with supporting ratios."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "offer_price": {"type": "number", "description": "IPO offer price"},
                    "shares_outstanding": {"type": "number", "description": "Post-IPO shares outstanding"},
                    "revenue_ttm": {"type": "number", "description": "Trailing 12-month revenue"},
                    "net_income_ttm": {"type": ["number", "null"], "description": "Trailing 12-month net income (null if unprofitable)"},
                    "sector_median_ps": {"type": "number", "description": "Sector median P/S ratio"},
                    "sector_median_pe": {"type": ["number", "null"], "description": "Sector median P/E ratio"},
                    "revenue_growth_pct": {"type": "number", "description": "Year-over-year revenue growth %"},
                },
                "required": ["offer_price", "shares_outstanding", "revenue_ttm", "sector_median_ps"],
            },
        },
        {
            "name": "analyze_lockup_schedule",
            "description": (
                "Analyze the lockup schedule from S-1 data. Computes float "
                "expansion at each lockup expiry date and assesses selling "
                "pressure risk."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "public_float_shares": {"type": "number", "description": "Shares in public float at IPO"},
                    "total_shares_outstanding": {"type": "number", "description": "Total shares outstanding"},
                    "lockup_period_days": {"type": "integer", "description": "Lockup period in days (usually 180)"},
                    "ipo_date": {"type": "string", "description": "IPO date (YYYY-MM-DD)"},
                    "founder_ownership_pct": {"type": ["number", "null"], "description": "Founder ownership %"},
                    "vc_ownership_pct": {"type": ["number", "null"], "description": "VC ownership %"},
                },
                "required": ["public_float_shares", "total_shares_outstanding", "lockup_period_days", "ipo_date"],
            },
        },
    ]


def handle_ipo_tool(
    tool_name: str,
    tool_input: dict[str, Any],
    symbol: str,
) -> dict[str, Any]:
    """Handle IPO-specific tool calls."""
    if tool_name == "assess_ipo_pricing":
        return _handle_assess_ipo_pricing(tool_input)
    elif tool_name == "analyze_lockup_schedule":
        return _handle_analyze_lockup_schedule(tool_input, symbol)
    return {"error": f"Unknown IPO tool: {tool_name}"}


def _handle_assess_ipo_pricing(inp: dict[str, Any]) -> dict[str, Any]:
    """Deterministic IPO pricing assessment."""
    offer = float(inp.get("offer_price", 0))
    shares = float(inp.get("shares_outstanding", 0))
    revenue = float(inp.get("revenue_ttm", 0))
    net_income = inp.get("net_income_ttm")
    sector_ps = float(inp.get("sector_median_ps", 0))
    sector_pe = inp.get("sector_median_pe")
    growth = float(inp.get("revenue_growth_pct", 0))

    if not (offer > 0 and shares > 0 and revenue > 0):
        return {"error": "Invalid inputs — offer_price, shares, and revenue must be positive"}

    market_cap = offer * shares
    implied_ps = market_cap / revenue
    ps_premium = ((implied_ps / sector_ps) - 1) * 100 if sector_ps > 0 else 0

    result: dict[str, Any] = {
        "market_cap_at_offer": market_cap,
        "implied_ps": round(implied_ps, 2),
        "sector_median_ps": sector_ps,
        "ps_premium_pct": round(ps_premium, 1),
        "revenue_growth_pct": growth,
    }

    if net_income and isinstance(net_income, (int, float)) and net_income > 0:
        implied_pe = market_cap / net_income
        result["implied_pe"] = round(implied_pe, 1)
        if sector_pe and isinstance(sector_pe, (int, float)) and sector_pe > 0:
            pe_premium = ((implied_pe / sector_pe) - 1) * 100
            result["sector_median_pe"] = sector_pe
            result["pe_premium_pct"] = round(pe_premium, 1)
    else:
        result["implied_pe"] = None
        result["note_pe"] = "Company unprofitable — P/E not applicable"

    # Growth-adjusted assessment
    peg_like = implied_ps / (growth / 100) if growth > 5 else None
    if peg_like:
        result["ps_to_growth"] = round(peg_like, 2)

    # Pricing verdict
    if ps_premium <= -15:
        pricing = "CHEAP"
        rationale = f"IPO priced {abs(ps_premium):.0f}% below sector P/S median"
    elif ps_premium <= 20:
        pricing = "FAIR"
        rationale = f"IPO priced within ±20% of sector P/S median ({ps_premium:+.0f}%)"
    else:
        pricing = "EXPENSIVE"
        rationale = f"IPO priced {ps_premium:.0f}% above sector P/S median"

    if growth > 50 and pricing == "EXPENSIVE" and ps_premium < 50:
        pricing = "FAIR"
        rationale += f"; growth-adjusted ({growth:.0f}% YoY) justifies premium"

    result["pricing_assessment"] = pricing
    result["rationale"] = rationale

    return result


def _handle_analyze_lockup_schedule(
    inp: dict[str, Any],
    symbol: str,
) -> dict[str, Any]:
    """Analyze lockup expiry impact on float."""
    public_float = float(inp.get("public_float_shares", 0))
    total_shares = float(inp.get("total_shares_outstanding", 0))
    lockup_days = int(inp.get("lockup_period_days", 180))
    ipo_date_str = inp.get("ipo_date", "")
    founder_pct = inp.get("founder_ownership_pct")
    vc_pct = inp.get("vc_ownership_pct")

    if not (public_float > 0 and total_shares > 0):
        return {"error": "Invalid inputs — shares must be positive"}

    locked_shares = total_shares - public_float
    float_pct_at_ipo = (public_float / total_shares) * 100
    float_expansion_ratio = total_shares / public_float

    # Lockup expiry date
    lockup_expiry = None
    days_to_lockup = None
    if ipo_date_str:
        try:
            ipo_dt = datetime.strptime(ipo_date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            lockup_dt = ipo_dt + timedelta(days=lockup_days)
            lockup_expiry = lockup_dt.strftime("%Y-%m-%d")
            days_to_lockup = max(0, (lockup_dt - datetime.now(timezone.utc)).days)
        except ValueError:
            pass

    # Risk assessment
    if float_expansion_ratio > 4:
        risk_level = "HIGH"
        narrative = (
            f"Float expands {float_expansion_ratio:.1f}x at lockup expiry — "
            f"from {float_pct_at_ipo:.0f}% to ~100% of shares outstanding. "
            "Massive supply increase creates significant selling pressure risk."
        )
    elif float_expansion_ratio > 2:
        risk_level = "MEDIUM"
        narrative = (
            f"Float expands {float_expansion_ratio:.1f}x at lockup expiry — "
            f"moderate supply increase from {float_pct_at_ipo:.0f}% float."
        )
    else:
        risk_level = "LOW"
        narrative = (
            f"Float expands only {float_expansion_ratio:.1f}x — "
            f"relatively high initial float ({float_pct_at_ipo:.0f}%) limits lockup impact."
        )

    if founder_pct and float(founder_pct) > 30:
        narrative += f" Founder holds {founder_pct:.0f}% — watch for insider selling signals."
    if vc_pct and float(vc_pct) > 30:
        narrative += f" VC investors hold {vc_pct:.0f}% — distribution pressure likely."

    return {
        "public_float_shares": public_float,
        "locked_shares": locked_shares,
        "float_pct_at_ipo": round(float_pct_at_ipo, 1),
        "float_expansion_ratio": round(float_expansion_ratio, 1),
        "lockup_period_days": lockup_days,
        "lockup_expiry_date": lockup_expiry,
        "days_to_lockup": days_to_lockup,
        "risk_level": risk_level,
        "narrative": narrative,
        "founder_ownership_pct": founder_pct,
        "vc_ownership_pct": vc_pct,
    }


# ---------------------------------------------------------------------------
# Verdict mapping — three views → unified view
# ---------------------------------------------------------------------------

def _map_to_unified_view(
    pricing_view: str,
    first_trade_view: str,
    post_lockup_view: str,
    conviction: int,
) -> str:
    """Map three IPO-specific views to a single POSITIVE/NEUTRAL/NEGATIVE."""
    positive_count = sum(1 for v in [first_trade_view, post_lockup_view] if v == "POSITIVE")
    negative_count = sum(1 for v in [first_trade_view, post_lockup_view] if v == "NEGATIVE")

    if pricing_view == "EXPENSIVE" and conviction < 70:
        return "NEGATIVE"
    if pricing_view == "CHEAP" and positive_count >= 1:
        return "POSITIVE"
    if negative_count == 2:
        return "NEGATIVE"
    if positive_count == 2:
        return "POSITIVE"
    if post_lockup_view == "POSITIVE" and conviction >= 60:
        return "POSITIVE"
    if post_lockup_view == "NEGATIVE":
        return "NEGATIVE"
    return "NEUTRAL"


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def run_ipo_analyst(
    symbol: str,
    region: str = "us",
    conn: Any = None,
    db_engine: Any = None,
) -> dict[str, Any]:
    """Run the IPO Lead Analyst for a single symbol.

    Returns a verdict dict compatible with the opportunities feed.
    """
    if not IPO_ANALYST_ENABLED:
        return {"ok": False, "error": "IPO analyst disabled"}

    sym = symbol.strip().upper()
    log.info("run_ipo_analyst(%s): starting", sym)

    # 1. Load IPO info
    from .ipo_calendar_engine import get_ipo_info, get_peer_ipo_comps
    ipo_info = get_ipo_info(sym, region)
    if not ipo_info:
        return {"ok": False, "error": f"No IPO calendar entry for {sym}"}

    # 2. Load prospectus
    from .ipo_prospectus_engine import get_latest_prospectus
    prospectus = get_latest_prospectus(sym, region)

    # 3. Load peer comps
    peer_comps = get_peer_ipo_comps(sym, region)

    # 4. Get current price (for post-IPO symbols)
    price = ipo_info.get("offer_price")
    try:
        from ..integrations.fmp import get_quote
        quote = get_quote(sym)
        if quote and isinstance(quote, dict) and quote.get("price"):
            price = float(quote["price"])
    except Exception:
        pass

    sector = ipo_info.get("sector", "Technology")
    offer_price = ipo_info.get("offer_price") or ipo_info.get("price_range_high") or 0

    # 5. Build briefing
    briefing = build_ipo_quant_briefing(sym, ipo_info, prospectus, peer_comps)

    # 6. Build system prompt
    system = _IPO_SYSTEM_PROMPT.format(
        price=price or "N/A",
        sector=sector,
        ipo_date=ipo_info.get("ipo_date", "TBD"),
        offer_price=offer_price,
        max_iterations=IPO_ANALYST_MAX_ITERATIONS,
    )

    # 7. Run agentic loop
    try:
        from .analyst_tools import get_analyst_tool_definitions, run_analyst_tool
        from ..integrations.openai_llm import call_claude_agentic, LLMError

        # Merge standard LA tools + IPO tools
        standard_tools = get_analyst_tool_definitions()
        ipo_tools = get_ipo_tool_definitions()
        all_tools = standard_tools + ipo_tools

        user_message = (
            f"Analyze the {sym} IPO and produce a three-view assessment.\n\n"
            f"{briefing}\n\n"
            "Follow your mandatory tool sequence: understand_symbol → "
            "assess_ipo_pricing → analyze_lockup_schedule → run_custom_dcf → "
            "deep_comps → adversarial_challenge → bull_champion → "
            "submit_valuation_scorecard → finalize_report.\n\n"
            "Remember: your finalize_report MUST include pricing_view, "
            "first_trade_range, post_lockup_view, target_6m, lockup_analysis, "
            "valuation_vs_peers, and s1_divergences."
        )

        messages = [{"role": "user", "content": user_message}]

        for iteration in range(IPO_ANALYST_MAX_ITERATIONS):
            response = call_claude_agentic(
                system=system,
                messages=messages,
                tools=all_tools,
                model=IPO_ANALYST_MODEL,
            )

            if not response:
                break

            # Check for tool use
            tool_calls = []
            text_parts = []
            for block in (response.get("content") or []):
                if block.get("type") == "tool_use":
                    tool_calls.append(block)
                elif block.get("type") == "text":
                    text_parts.append(block.get("text", ""))

            if not tool_calls:
                break

            messages.append({"role": "assistant", "content": response.get("content", [])})

            tool_results = []
            for tc in tool_calls:
                tool_name = tc.get("name", "")
                tool_input = tc.get("input", {})
                tool_id = tc.get("id", "")

                if tool_name in ("assess_ipo_pricing", "analyze_lockup_schedule"):
                    result = handle_ipo_tool(tool_name, tool_input, sym)
                else:
                    try:
                        result = run_analyst_tool(
                            tool_name, tool_input, sym,
                            conn=conn, db_engine=db_engine,
                        )
                    except Exception as e:
                        result = {"error": str(e)}

                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tool_id,
                    "content": json.dumps(result, default=str) if isinstance(result, dict) else str(result),
                })

            messages.append({"role": "user", "content": tool_results})

            # Check if finalize_report was called
            for tc in tool_calls:
                if tc.get("name") == "finalize_report":
                    verdict = tc.get("input", {})
                    return _process_ipo_verdict(sym, region, ipo_info, verdict, price)

        # If we exhausted iterations without finalize, extract what we can
        log.warning("run_ipo_analyst(%s): exhausted %d iterations without finalize",
                     sym, IPO_ANALYST_MAX_ITERATIONS)
        return {"ok": False, "error": "exhausted_iterations"}

    except Exception as e:
        log.exception("run_ipo_analyst(%s) failed: %s", sym, e)
        return {"ok": False, "error": str(e)}


def _process_ipo_verdict(
    symbol: str,
    region: str,
    ipo_info: dict[str, Any],
    verdict: dict[str, Any],
    price: float | None,
) -> dict[str, Any]:
    """Process the finalize_report output and persist to ipo_research."""
    pricing_view = str(verdict.get("pricing_view", "FAIR")).upper()
    first_trade_view = str(verdict.get("first_trade_view", "NEUTRAL")).upper()
    post_lockup_view = str(verdict.get("post_lockup_view", "NEUTRAL")).upper()
    conviction = int(verdict.get("conviction_score", verdict.get("conviction", 50)))

    unified_view = _map_to_unified_view(
        pricing_view, first_trade_view, post_lockup_view, conviction,
    )

    target_range = verdict.get("target_range", {})
    if not isinstance(target_range, dict):
        target_range = {}
    target_base = target_range.get("base") or target_range.get("target_base")
    upside_pct = None
    if target_base and price and price > 0:
        upside_pct = (float(target_base) - price) / price

    result = {
        "ok": True,
        "symbol": symbol,
        "view": unified_view,
        "pricing_view": pricing_view,
        "first_trade_view": first_trade_view,
        "post_lockup_view": post_lockup_view,
        "conviction": conviction,
        "thesis": verdict.get("thesis", ""),
        "first_trade_range": verdict.get("first_trade_range"),
        "target_6m": verdict.get("target_6m"),
        "target_range": target_range,
        "upside_pct": upside_pct,
        "lockup_analysis": verdict.get("lockup_analysis"),
        "peer_ipo_comps": verdict.get("peer_ipo_comps"),
        "s1_vs_roadshow": verdict.get("s1_divergences"),
        "valuation_vs_peers": verdict.get("valuation_vs_peers"),
        "bull_cases": verdict.get("bull_cases", []),
        "bear_cases": verdict.get("bear_cases", []),
        "risks": verdict.get("risks", ""),
        "catalysts": verdict.get("catalysts", []),
        "why_now": verdict.get("why_now", ""),
        "variant_perception": verdict.get("variant_perception", ""),
        "risk_reward_ratio": verdict.get("risk_reward_ratio"),
    }

    # Persist
    try:
        _persist_ipo_research(symbol, region, ipo_info, result)
    except Exception as e:
        log.warning("ipo_analyst persist failed for %s: %s", symbol, e)

    return result


def _persist_ipo_research(
    symbol: str,
    region: str,
    ipo_info: dict[str, Any],
    result: dict[str, Any],
) -> None:
    """Write to ipo_research table."""
    now = datetime.now(timezone.utc).isoformat()
    eng = get_engine()

    checklist = {
        "variant_perception": result.get("variant_perception"),
        "risk_reward_ratio": result.get("risk_reward_ratio"),
        "pricing_view": result.get("pricing_view"),
        "first_trade_view": result.get("first_trade_view"),
        "post_lockup_view": result.get("post_lockup_view"),
    }

    price_snapshot = None
    try:
        from ..integrations.fmp import get_quote
        q = get_quote(symbol)
        if q:
            price_snapshot = json.dumps({
                "price": q.get("price"),
                "market_cap": q.get("marketCap"),
                "source": "fmp",
                "as_of": now,
            })
    except Exception:
        pass

    with eng.begin() as conn:
        conn.execute(text("""
            INSERT INTO ipo_research (
                symbol, region, run_ts, model_version, ipo_date,
                pricing_view, first_trade_view, post_lockup_view,
                view, conviction, thesis,
                first_trade_range, target_6m, target_range, upside_pct,
                lockup_analysis, peer_ipo_comps, s1_vs_roadshow, valuation_vs_peers,
                bull_cases, bear_cases, risks, catalysts,
                checklist_json, price_snapshot, why_now, sources_used
            ) VALUES (
                :sym, :region, :run_ts, :model_version, :ipo_date,
                :pricing_view, :first_trade_view, :post_lockup_view,
                :view, :conviction, :thesis,
                :first_trade_range, :target_6m, :target_range, :upside_pct,
                :lockup_analysis, :peer_ipo_comps, :s1_vs_roadshow, :valuation_vs_peers,
                :bull_cases, :bear_cases, :risks, :catalysts,
                :checklist_json, :price_snapshot, :why_now, :sources_used
            )
        """), {
            "sym": symbol,
            "region": region,
            "run_ts": now,
            "model_version": MODEL_VERSION,
            "ipo_date": ipo_info.get("ipo_date"),
            "pricing_view": result.get("pricing_view"),
            "first_trade_view": result.get("first_trade_view"),
            "post_lockup_view": result.get("post_lockup_view"),
            "view": result.get("view"),
            "conviction": result.get("conviction"),
            "thesis": result.get("thesis"),
            "first_trade_range": json.dumps(result.get("first_trade_range"), default=str) if result.get("first_trade_range") else None,
            "target_6m": result.get("target_6m"),
            "target_range": json.dumps(result.get("target_range"), default=str) if result.get("target_range") else None,
            "upside_pct": result.get("upside_pct"),
            "lockup_analysis": json.dumps(result.get("lockup_analysis"), default=str) if result.get("lockup_analysis") else None,
            "peer_ipo_comps": json.dumps(result.get("peer_ipo_comps"), default=str) if result.get("peer_ipo_comps") else None,
            "s1_vs_roadshow": json.dumps(result.get("s1_vs_roadshow"), default=str) if result.get("s1_vs_roadshow") else None,
            "valuation_vs_peers": json.dumps(result.get("valuation_vs_peers"), default=str) if result.get("valuation_vs_peers") else None,
            "bull_cases": json.dumps(result.get("bull_cases"), default=str) if result.get("bull_cases") else None,
            "bear_cases": json.dumps(result.get("bear_cases"), default=str) if result.get("bear_cases") else None,
            "risks": result.get("risks"),
            "catalysts": json.dumps(result.get("catalysts"), default=str) if result.get("catalysts") else None,
            "checklist_json": json.dumps(checklist, default=str),
            "price_snapshot": price_snapshot,
            "why_now": result.get("why_now"),
            "sources_used": "ipo_calendar+ipo_prospectus+fmp+sec_edgar+llm",
        })


# ---------------------------------------------------------------------------
# Read helpers
# ---------------------------------------------------------------------------

def get_latest_ipo_research(symbol: str, region: str = "us") -> dict[str, Any] | None:
    """Read the latest IPO research for a symbol."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT * FROM ipo_research
                WHERE symbol = :sym AND region = :region
                  AND model_version = :mv
                ORDER BY run_ts DESC LIMIT 1
            """), {"sym": symbol.upper(), "region": region, "mv": MODEL_VERSION}).fetchone()
        if not row:
            return None
        d = dict(row._mapping)
        for key in ("first_trade_range", "target_range", "lockup_analysis",
                     "peer_ipo_comps", "s1_vs_roadshow", "valuation_vs_peers",
                     "bull_cases", "bear_cases", "catalysts", "checklist_json",
                     "price_snapshot"):
            if isinstance(d.get(key), str):
                try:
                    d[key] = json.loads(d[key])
                except Exception:
                    pass
        return d
    except Exception as e:
        log.warning("get_latest_ipo_research(%s) failed: %s", symbol, e)
        return None


def get_ipo_research_for_opportunities(
    region: str = "us",
    lookback_days: int | None = None,
) -> list[dict[str, Any]]:
    """Load fresh POSITIVE IPO research rows for the opportunities feed."""
    if lookback_days is None:
        lookback_days = IPO_TRACKING_WINDOW_DAYS

    try:
        eng = get_engine()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT ir.*, ic.company_name, ic.ipo_date as cal_ipo_date,
                       ic.status as ipo_status, ic.sector, ic.industry,
                       ic.offer_price as cal_offer_price, ic.exchange
                FROM ipo_research ir
                JOIN ipo_calendar ic ON ir.symbol = ic.symbol AND ir.region = ic.region
                WHERE ir.region = :region
                  AND ir.model_version = :mv
                  AND ir.view = 'POSITIVE'
                  AND ir.run_ts >= :cutoff
                ORDER BY ir.conviction DESC, ir.run_ts DESC
            """), {"region": region, "mv": MODEL_VERSION, "cutoff": cutoff}).fetchall()

        results = []
        for row in rows:
            d = dict(row._mapping)
            for key in ("first_trade_range", "target_range", "lockup_analysis",
                         "peer_ipo_comps", "s1_vs_roadshow", "valuation_vs_peers",
                         "bull_cases", "bear_cases", "catalysts", "checklist_json",
                         "price_snapshot"):
                if isinstance(d.get(key), str):
                    try:
                        d[key] = json.loads(d[key])
                    except Exception:
                        pass
            d["is_ipo"] = True
            # Compute days since IPO
            ipo_date = d.get("cal_ipo_date") or d.get("ipo_date")
            if ipo_date:
                try:
                    ipo_dt = datetime.strptime(str(ipo_date), "%Y-%m-%d").replace(tzinfo=timezone.utc)
                    d["days_since_ipo"] = max(0, (datetime.now(timezone.utc) - ipo_dt).days)
                except ValueError:
                    d["days_since_ipo"] = 0
            # Compute days to lockup
            lockup = d.get("lockup_analysis")
            if isinstance(lockup, dict) and lockup.get("expiry_date"):
                try:
                    lock_dt = datetime.strptime(lockup["expiry_date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
                    d["days_to_lockup"] = max(0, (lock_dt - datetime.now(timezone.utc)).days)
                except ValueError:
                    pass
            results.append(d)
        return results
    except Exception as e:
        log.warning("get_ipo_research_for_opportunities failed: %s", e)
        return []


def get_unanalyzed_ipo_symbols(region: str = "us") -> list[str]:
    """Return IPO symbols from calendar (upcoming/priced/trading) without research.

    Prioritises symbols that also have prospectus data, but includes
    calendar-only symbols so the analyst can still produce a verdict
    using FMP quotes + peer comps even before the S-1 is extracted.
    """
    try:
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        date_filter = (
            "ic.ipo_date >= date('now', '-90 days')"
            if is_sqlite
            else "ic.ipo_date >= CURRENT_DATE - INTERVAL '90 days'"
        )
        with eng.connect() as conn:
            rows = conn.execute(text(f"""
                SELECT ic.symbol,
                       CASE WHEN ip.id IS NOT NULL THEN 1 ELSE 0 END AS has_prospectus
                FROM ipo_calendar ic
                LEFT JOIN ipo_prospectus ip
                    ON ic.symbol = ip.symbol AND ic.region = ip.region
                LEFT JOIN ipo_research ir
                    ON ic.symbol = ir.symbol AND ic.region = ir.region
                WHERE ic.region = :region
                  AND ic.status IN ('upcoming', 'priced', 'trading')
                  AND {date_filter}
                  AND ir.id IS NULL
                ORDER BY has_prospectus DESC, ic.ipo_date DESC
                LIMIT 20
            """), {"region": region}).fetchall()
        return [r[0] for r in rows]
    except Exception as e:
        log.warning("get_unanalyzed_ipo_symbols failed: %s", e)
        return []


def run_ipo_analyst_batch(region: str = "us") -> dict[str, Any]:
    """Run IPO analyst for all symbols with prospectus but no research."""
    if not IPO_ANALYST_ENABLED:
        return {"ok": True, "skipped": True, "reason": "ipo_analyst_disabled"}

    symbols = get_unanalyzed_ipo_symbols(region)
    if not symbols:
        return {"ok": True, "count": 0, "reason": "none_pending"}

    results = []
    for sym in symbols:
        r = run_ipo_analyst(sym, region)
        results.append({"symbol": sym, "ok": r.get("ok", False)})
        log.info("ipo_analyst(%s): %s", sym, "ok" if r.get("ok") else r.get("error"))

    succeeded = sum(1 for r in results if r["ok"])
    return {"ok": True, "count": len(symbols), "succeeded": succeeded, "results": results}
