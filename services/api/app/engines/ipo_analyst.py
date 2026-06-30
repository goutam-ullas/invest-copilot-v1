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

## DATA CONTEXT

You will receive a QUANT BRIEFING with whatever structured data is available (calendar info,
S-1 prospectus extracts, FMP profile/quote, peer comps). For well-known companies, this may
be sparse — the calendar may lack offer price, price range, or sector data.

**When structured data is sparse, USE YOUR TRAINING KNOWLEDGE.** You know about major companies
preparing for IPO. Use what you know about their business model, revenue, growth trajectory,
competitive position, management, funding history, and market context. Be explicit about what
comes from the briefing data vs. your knowledge, and flag uncertainty where it exists.

Do NOT refuse to analyze or default to NEUTRAL just because the briefing is incomplete.
A thoughtful analysis using available knowledge is far more valuable than a boilerplate
"insufficient data" response.

## THREE-VIEW ASSESSMENT FRAMEWORK

You MUST produce three distinct assessments:

### 1. IPO Pricing Assessment (pricing_view)
Is the expected/implied valuation fair? Options: CHEAP, FAIR, or EXPENSIVE.

For pre-IPO (no offer price yet):
- Use the latest private-market valuation or implied market cap from secondary trading
- Compare implied multiples (P/S, EV/Revenue) to public peers
- Assess whether the private-round premium is justified

For priced IPOs:
- Compare implied P/S, P/E, EV/Revenue at offer price vs. sector peer medians
- Benchmark against recent IPOs in the same sector

### 2. First-Trade Outlook (first_trade_view)
Where will the market likely price the stock on day 1? Options: POSITIVE, NEUTRAL, NEGATIVE.

Factors: retail/institutional demand, sector momentum, market regime, comparable IPO pops,
underwriter reputation, oversubscription signals.

### 3. Post-Lockup Thesis (post_lockup_view)
Normalized valuation 6+ months out, after lockup expiration. Options: POSITIVE, NEUTRAL, NEGATIVE.

This is the fundamental view stripped of IPO hype: revenue trajectory, path to profitability,
competitive moat, management execution, float expansion impact.

## IPO-SPECIFIC RISK FACTORS

Always evaluate:
1. **Lockup expiration**: Float expansion ratio (can be 2-5x). Founder/VC selling patterns.
2. **First earnings**: Most IPOs see pullback when first guidance undershoots roadshow expectations.
3. **Underwriter stabilization end** (day 25): Safety net disappears.
4. **Use of proceeds**: "General corporate purposes" = red flag. Specific allocation = discipline.
5. **Key-person dependency**: Single-founder risk for companies without deep bench.
6. **Valuation disconnect**: Private-market vs. public-market valuation gap.

## TOOLS AVAILABLE

You have three tools:
1. **assess_ipo_pricing** — compute implied multiples and pricing verdict. Use this when you
   have enough data to estimate revenue, shares outstanding, and sector multiples. You can
   use your knowledge to provide these inputs.
2. **analyze_lockup_schedule** — analyze lockup expiry impact on float. Use when you know
   or can estimate the float structure.
3. **finalize_ipo_report** — REQUIRED terminal tool. Submit your final three-view assessment.

Call the tools you can meaningfully use, then call finalize_ipo_report. If data is too sparse
for assess_ipo_pricing or analyze_lockup_schedule, skip them and go straight to finalize — but
populate the fields using your knowledge.

## OUTPUT REQUIREMENTS

Your finalize_ipo_report MUST include ALL of these fields:
- pricing_view: CHEAP | FAIR | EXPENSIVE
- first_trade_view: POSITIVE | NEUTRAL | NEGATIVE
- first_trade_range: {{low_pct: float, mid_pct: float, high_pct: float}} (% above offer/implied price)
- post_lockup_view: POSITIVE | NEUTRAL | NEGATIVE
- conviction_score: 0-100
- thesis: 4-6 sentence investment thesis
- target_6m: float (6-month price target)
- target_base, target_low, target_high: price targets
- lockup_analysis: {{expiry_date, shares_pct, risk_level: HIGH|MEDIUM|LOW, narrative}}
- valuation_vs_peers: {{implied_ps, peer_median_ps, premium_pct}}
- s1_divergences: [{{topic, s1_says, market_expects}}] (or narrative vs reality)
- bull_cases: [{{title, body}}]
- bear_cases: [{{title, body}}]
- risks: list of risk strings
- catalysts: list of catalyst strings
- variant_perception: what consensus misses about this IPO
- risk_reward_ratio: (target_high - price) / (price - target_low)
- why_now: why this is actionable now

Current price / implied price: ${price}
Sector: {sector}
IPO date: {ipo_date}
Offer price: ${offer_price}
"""


# ---------------------------------------------------------------------------
# IPO Quant Briefing
# ---------------------------------------------------------------------------

def build_ipo_quant_briefing(
    symbol: str,
    ipo_info: dict[str, Any],
    prospectus: dict[str, Any] | None,
    peer_comps: list[dict[str, Any]] | None = None,
    fmp_profile: dict[str, Any] | None = None,
    fmp_quote: dict[str, Any] | None = None,
    dcf: dict[str, Any] | None = None,
    quality: dict[str, Any] | None = None,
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

    # Prefer FMP profile data for sector/industry if calendar data is sparse
    sector = ipo_info.get("sector") or (fmp_profile.get("sector") if fmp_profile else None) or "N/A"
    industry = ipo_info.get("industry") or (fmp_profile.get("industry") if fmp_profile else None) or "N/A"
    lines.append(f"- Sector: {sector}")
    lines.append(f"- Industry: {industry}")
    lines.append("")

    # FMP Quote data (real-time or secondary-market pricing)
    if fmp_quote:
        lines.append("### MARKET DATA (FMP quote — may reflect secondary/pre-IPO trading)")
        if fmp_quote.get("price"):
            lines.append(f"- Current Price: ${fmp_quote['price']}")
        if fmp_quote.get("marketCap"):
            try:
                mc = float(fmp_quote["marketCap"])
                if mc >= 1e12:
                    lines.append(f"- Market Cap: ${mc/1e12:.1f}T")
                elif mc >= 1e9:
                    lines.append(f"- Market Cap: ${mc/1e9:.1f}B")
                else:
                    lines.append(f"- Market Cap: ${mc/1e6:.0f}M")
            except (ValueError, TypeError):
                lines.append(f"- Market Cap: {fmp_quote['marketCap']}")
        if fmp_quote.get("volume"):
            try:
                lines.append(f"- Volume: {int(fmp_quote['volume']):,}")
            except (ValueError, TypeError):
                lines.append(f"- Volume: {fmp_quote['volume']}")
        if fmp_quote.get("avgVolume"):
            try:
                lines.append(f"- Avg Volume: {int(fmp_quote['avgVolume']):,}")
            except (ValueError, TypeError):
                lines.append(f"- Avg Volume: {fmp_quote['avgVolume']}")
        if fmp_quote.get("changesPercentage"):
            try:
                lines.append(f"- Day Change: {float(fmp_quote['changesPercentage']):+.2f}%")
            except (ValueError, TypeError):
                lines.append(f"- Day Change: {fmp_quote['changesPercentage']}")
        if fmp_quote.get("yearHigh"):
            lines.append(f"- 52W High: ${fmp_quote['yearHigh']}")
        if fmp_quote.get("yearLow"):
            lines.append(f"- 52W Low: ${fmp_quote['yearLow']}")
        lines.append("")

    # FMP Company Profile (description, employees, etc.)
    if fmp_profile:
        if fmp_profile.get("description"):
            lines.append("### COMPANY DESCRIPTION (FMP profile)")
            lines.append(str(fmp_profile["description"])[:2000])
            lines.append("")
        extras = []
        if fmp_profile.get("fullTimeEmployees"):
            try:
                extras.append(f"- Employees: {int(fmp_profile['fullTimeEmployees']):,}")
            except (ValueError, TypeError):
                extras.append(f"- Employees: {fmp_profile['fullTimeEmployees']}")
        if fmp_profile.get("ipoDate"):
            extras.append(f"- FMP IPO Date: {fmp_profile['ipoDate']}")
        if fmp_profile.get("country"):
            extras.append(f"- Country: {fmp_profile['country']}")
        if fmp_profile.get("ceo"):
            extras.append(f"- CEO: {fmp_profile['ceo']}")
        if extras:
            lines.append("### COMPANY DETAILS")
            lines.extend(extras)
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

    # Peer IPO comps. Fields are frequently None (the FMP calendar omits offer
    # price / raise for many entries), so coerce before formatting — never feed
    # None into a numeric format spec.
    if peer_comps:
        lines.append("### PEER IPO COMPARISONS (same sector, last 2 years)")
        for pc in peer_comps[:5]:
            offer = pc.get("offer_price")
            raised = pc.get("total_raised_usd")
            mcap = pc.get("market_cap_at_ipo")
            parts = [f"- {pc.get('symbol', '?')}: IPO {pc.get('ipo_date', '?')}"]
            if offer is not None:
                parts.append(f"offer ${offer}")
            if mcap is not None:
                parts.append(f"mkt cap ${mcap:,.0f}")
            if raised is not None:
                parts.append(f"raised ${raised:,.0f}")
            lines.append(", ".join(parts))
        lines.append("")

    # S-1 DCF — model-derived intrinsic value + reverse DCF. For pre-profitable /
    # optionality names a forward DCF is unreliable (it implies absurd downside),
    # so present the REVERSE DCF (the growth the price implies) as the signal and
    # the point estimate only as context — never as the verdict.
    if dcf:
        lines.append("### S-1 DCF (model-derived intrinsic value)")
        rel = dcf.get("dcf_reliability")
        rev = dcf.get("reverse_dcf_implied_growth")
        base_g = (dcf.get("assumptions") or {}).get("start_revenue_growth")
        if rel == "low":
            lines.append(
                f"- DCF reliability: LOW — {dcf.get('reliability_reason') or 'pre-profitable/optionality'}. "
                "Do NOT treat the point estimate as fair value; reason from the reverse DCF."
            )
        if rev is not None:
            note = f"- REVERSE DCF: the current price implies ~{rev * 100:.0f}% sustained revenue growth"
            if base_g is not None:
                note += f" vs ~{base_g * 100:.0f}% reported"
            lines.append(note + " — i.e. how much growth/optionality is priced in.")

        # Only show the point estimate / scenarios when the DCF is RELIABLE. For
        # a cash-burning, optionality name the forward DCF collapses to ~$0, and
        # showing "$0 scenarios" misleads — the reverse DCF above is the signal.
        if rel != "low":
            def _p(name: str) -> str:
                v = ((dcf.get("scenarios") or {}).get(name) or {}).get("price")
                return f"${v:,.2f}" if v is not None else "n/a"

            exp = dcf.get("expected_price")
            if exp is not None:
                lines.append(
                    f"- DCF fair value: bear {_p('bear')} / base {_p('base')} / "
                    f"bull {_p('bull')}; prob-weighted ${exp:,.2f}"
                )
        lines.append("")

    # S-1 quality flags — the Quality read a fresh IPO can't get from XBRL.
    if quality and quality.get("flags"):
        lines.append(f"### S-1 QUALITY ({quality.get('band', 'MIXED')})")
        for fl in quality["flags"]:
            mark = {"good": "+", "neutral": "·", "warn": "!", "bad": "x"}.get(fl.get("status"), "·")
            lines.append(f"- [{mark}] {fl.get('label')}: {fl.get('note')}")
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# IPO-specific tool definitions
# ---------------------------------------------------------------------------

def get_ipo_tool_definitions() -> list[dict[str, Any]]:
    """Return the complete IPO analyst tool set (self-contained, no LA tools)."""
    return [
        {
            "name": "assess_ipo_pricing",
            "description": (
                "Compute implied valuation multiples at the IPO offer price (or "
                "implied price from secondary trading) and compare against sector "
                "peer medians. Returns pricing assessment (CHEAP/FAIR/EXPENSIVE). "
                "You can provide inputs from your knowledge if briefing data is sparse."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "offer_price": {"type": "number", "description": "IPO offer price or current implied price"},
                    "shares_outstanding": {"type": "number", "description": "Post-IPO shares outstanding (estimate OK)"},
                    "revenue_ttm": {"type": "number", "description": "Trailing 12-month revenue (estimate OK)"},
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
                "Analyze the lockup schedule. Computes float expansion at lockup "
                "expiry and assesses selling pressure risk. Use estimates if exact "
                "figures are unavailable."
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
        {
            "name": "finalize_ipo_report",
            "description": (
                "REQUIRED terminal tool. Submit your final IPO three-view assessment. "
                "You MUST call this to complete the analysis. Include ALL required fields."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "pricing_view": {
                        "type": "string",
                        "enum": ["CHEAP", "FAIR", "EXPENSIVE"],
                        "description": "IPO pricing assessment",
                    },
                    "first_trade_view": {
                        "type": "string",
                        "enum": ["POSITIVE", "NEUTRAL", "NEGATIVE"],
                        "description": "First-trade day outlook",
                    },
                    "first_trade_range": {
                        "type": "object",
                        "properties": {
                            "low_pct": {"type": "number"},
                            "mid_pct": {"type": "number"},
                            "high_pct": {"type": "number"},
                        },
                        "description": "Expected first-trade range as % above offer/implied price",
                    },
                    "post_lockup_view": {
                        "type": "string",
                        "enum": ["POSITIVE", "NEUTRAL", "NEGATIVE"],
                        "description": "Post-lockup normalized thesis",
                    },
                    "conviction_score": {"type": "integer", "description": "0-100 conviction"},
                    "thesis": {"type": "string", "description": "4-6 sentence investment thesis"},
                    "target_6m": {"type": "number", "description": "6-month price target"},
                    "target_base": {"type": "number", "description": "Base case price target"},
                    "target_low": {"type": "number", "description": "Bear case price target"},
                    "target_high": {"type": "number", "description": "Bull case price target"},
                    "lockup_analysis": {
                        "type": "object",
                        "properties": {
                            "expiry_date": {"type": "string"},
                            "shares_pct": {"type": "number"},
                            "risk_level": {"type": "string", "enum": ["HIGH", "MEDIUM", "LOW"]},
                            "narrative": {"type": "string"},
                        },
                        "description": "Lockup expiry analysis",
                    },
                    "valuation_vs_peers": {
                        "type": "object",
                        "properties": {
                            "implied_ps": {"type": "number"},
                            "peer_median_ps": {"type": "number"},
                            "premium_pct": {"type": "number"},
                        },
                        "description": "Valuation relative to public peers",
                    },
                    "s1_divergences": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "topic": {"type": "string"},
                                "s1_says": {"type": "string"},
                                "market_expects": {"type": "string"},
                            },
                        },
                        "description": "S-1 / narrative divergences (or known info vs market perception)",
                    },
                    "bull_cases": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "body": {"type": "string"},
                            },
                        },
                    },
                    "bear_cases": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "body": {"type": "string"},
                            },
                        },
                    },
                    "risks": {"type": "array", "items": {"type": "string"}},
                    "catalysts": {"type": "array", "items": {"type": "string"}},
                    "variant_perception": {"type": "string", "description": "What consensus misses"},
                    "risk_reward_ratio": {"type": "number"},
                    "why_now": {"type": "string", "description": "Why actionable now"},
                },
                "required": [
                    "pricing_view", "first_trade_view", "first_trade_range",
                    "post_lockup_view", "conviction_score", "thesis",
                    "target_6m", "target_base", "target_low", "target_high",
                    "bull_cases", "bear_cases", "risks", "catalysts",
                    "variant_perception", "why_now",
                ],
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

    Uses a self-contained IPO tool set (NOT the full 23-tool LA set) with
    a dedicated finalize_ipo_report terminal tool. This prevents the model
    from wasting iterations on standard tools that fail for pre-IPO symbols.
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

    # 4. Load FMP profile + quote for enrichment
    fmp_profile = None
    fmp_quote = None
    price = ipo_info.get("offer_price")
    try:
        from ..integrations.fmp import get_quote, get_company_profile
        fmp_quote = get_quote(sym)
        if fmp_quote and isinstance(fmp_quote, dict) and fmp_quote.get("price"):
            price = float(fmp_quote["price"])
        fmp_profile = get_company_profile(sym)
    except Exception as e:
        log.warning("run_ipo_analyst(%s): FMP enrichment failed: %s", sym, e)

    # Derive sector from best available source
    sector = (
        ipo_info.get("sector")
        or (fmp_profile.get("sector") if fmp_profile else None)
        or "Technology"
    )
    offer_price = ipo_info.get("offer_price") or ipo_info.get("price_range_high") or 0

    # Parse the cap table once (used by both the DCF and the quality flags).
    cap_table = (prospectus or {}).get("cap_table_summary") or {}
    if isinstance(cap_table, str):
        import json as _json
        try:
            cap_table = _json.loads(cap_table)
        except Exception:
            cap_table = {}

    # S-1-fed DCF — a deterministic intrinsic-value anchor + reverse DCF (what
    # growth the price implies). Down-weighted for pre-profitable / optionality
    # names (see ipo_valuation reliability flag); never the headline verdict.
    ipo_dcf = None
    try:
        from .ipo_valuation import compute_ipo_dcf
        ipo_dcf = compute_ipo_dcf(
            (prospectus or {}).get("financials_summary"),
            cap_table.get("shares_outstanding_post_ipo"),
            price,
            sector,
        )
    except Exception as e:
        log.warning("run_ipo_analyst(%s): DCF failed: %s", sym, e)

    # S-1 quality flags — profitability, cash runway, lockup overhang, founder
    # control, capital discipline (deterministic; fills the Quality dimension
    # that would otherwise need the multi-year XBRL a fresh IPO lacks).
    ipo_quality = None
    try:
        from .ipo_quality import compute_ipo_quality_flags
        ipo_quality = compute_ipo_quality_flags(
            (prospectus or {}).get("financials_summary"),
            cap_table,
            (prospectus or {}).get("use_of_proceeds"),
        )
    except Exception as e:
        log.warning("run_ipo_analyst(%s): quality flags failed: %s", sym, e)

    # Pre-pricing guard — an IPO with NO S-1 financials AND no disclosed/live
    # price has no basis for valuation. Without this the LLM fabricates a
    # confident verdict (Anthropic produced a "9.4x P/S, $32 target, CHEAP" call
    # with zero disclosed pricing). Detect it so we ask for an honest qualitative
    # watch stance and strip any fabricated valuation downstream.
    has_financials = bool((prospectus or {}).get("financials_summary"))
    try:
        has_price = bool(price) and float(price) > 0
    except (TypeError, ValueError):
        has_price = False
    pre_pricing = (not has_financials) and (not has_price)

    # 5. Build enriched briefing
    briefing = build_ipo_quant_briefing(
        sym, ipo_info, prospectus, peer_comps,
        fmp_profile=fmp_profile,
        fmp_quote=fmp_quote,
        dcf=ipo_dcf,
        quality=ipo_quality,
    )

    # 6. Build system prompt
    system = _IPO_SYSTEM_PROMPT.format(
        price=price or "N/A",
        sector=sector,
        ipo_date=ipo_info.get("ipo_date", "TBD"),
        offer_price=offer_price if offer_price else "Not yet disclosed",
    )

    # 7. Run agentic loop with self-contained IPO tool set
    try:
        from ..integrations.openai_llm import LLMError, run_llm_agentic

        ipo_tools = get_ipo_tool_definitions()

        data_notes = []
        if not ipo_info.get("offer_price"):
            data_notes.append("Offer price not yet disclosed — use secondary/implied pricing.")
        if not prospectus:
            data_notes.append("No S-1 prospectus data available — use your knowledge of this company.")
        if fmp_quote and fmp_quote.get("marketCap"):
            data_notes.append(f"FMP shows live market cap of ${fmp_quote['marketCap']:,.0f}.")
        data_context = " ".join(data_notes) if data_notes else ""

        user_message = (
            f"Analyze the {ipo_info.get('company_name', sym)} ({sym}) IPO and produce "
            f"a three-view assessment.\n\n"
            f"{briefing}\n\n"
        )
        if data_context:
            user_message += f"DATA NOTES: {data_context}\n\n"
        user_message += (
            "Steps:\n"
            "1. If you have enough data, call assess_ipo_pricing with your best estimates\n"
            "2. If you can estimate the float structure, call analyze_lockup_schedule\n"
            "3. Call finalize_ipo_report with your complete three-view assessment\n\n"
        )
        if pre_pricing:
            user_message += (
                "PRE-PRICING / PRE-S-1 — CRITICAL: this IPO has NO filed S-1 and NO disclosed "
                "offer price, so there is NO basis to value it. Do NOT invent a P/S multiple, a "
                "peer-valuation comparison (valuation_vs_peers), a price target (target_*), or a "
                "first_trade_range — stating any of those would be a fabrication. Give a "
                "QUALITATIVE WATCH assessment only: what the company does, the bull/bear case for "
                "the eventual offering, and what to watch before it prices. Be explicit that it is "
                "too early to value. Set pricing_view to FAIR, leave the numeric target fields "
                "null/0, and keep conviction modest. An honest 'we're monitoring this' beats a "
                "confident guess."
            )
        else:
            user_message += (
                "If the briefing data is sparse, use your training knowledge about this company "
                "to populate the analysis. A well-reasoned analysis using available knowledge is "
                "expected — do not default to NEUTRAL or produce boilerplate."
            )

        def _ipo_tool_executor(tool_name: str, tool_input: dict) -> dict:
            if tool_name == "finalize_ipo_report":
                return {"reconciliation_ok": True, "verdict": dict(tool_input)}
            if tool_name in ("assess_ipo_pricing", "analyze_lockup_schedule"):
                return handle_ipo_tool(tool_name, tool_input, sym)
            return {"error": f"Unknown tool: {tool_name}"}

        verdict = run_llm_agentic(
            use_case="ipo_analyst",
            system=system,
            initial_message=user_message,
            tools=ipo_tools,
            tool_executor=_ipo_tool_executor,
            max_iterations=IPO_ANALYST_MAX_ITERATIONS,
            terminal_tool="finalize_ipo_report",
            model=IPO_ANALYST_MODEL,
        )

        if not verdict or not isinstance(verdict, dict):
            log.warning("run_ipo_analyst(%s): no verdict returned", sym)
            return {"ok": False, "error": "no_verdict"}

        return _process_ipo_verdict(
            sym, region, ipo_info, verdict, price,
            peer_comps=peer_comps, prospectus=prospectus, fmp_quote=fmp_quote,
            ipo_dcf=ipo_dcf, ipo_quality=ipo_quality, pre_pricing=pre_pricing,
        )

    except Exception as e:
        log.exception("run_ipo_analyst(%s) failed: %s", sym, e)
        return {"ok": False, "error": str(e)}


def _format_peer_ipo_comps(peer_comps: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Project fetched peer-IPO calendar rows into a compact comparison list.

    The peers are fetched in run_ipo_analyst (get_peer_ipo_comps) and shown in the
    briefing, but the output field used to read verdict["peer_ipo_comps"] — a key
    the LLM is never told to set — so it was always NULL. Populate it
    deterministically from the fetched peers instead.
    """
    out: list[dict[str, Any]] = []
    for pc in (peer_comps or [])[:5]:
        out.append({
            "symbol": pc.get("symbol"),
            "company_name": pc.get("company_name"),
            "ipo_date": pc.get("ipo_date"),
            "offer_price": pc.get("offer_price"),
            "market_cap_at_ipo": pc.get("market_cap_at_ipo"),
            "sector": pc.get("sector"),
        })
    return out


def _build_sources_used(
    prospectus: dict[str, Any] | None,
    fmp_quote: dict[str, Any] | None,
    peer_comps: list[dict[str, Any]] | None,
    ipo_info: dict[str, Any] | None,
) -> str:
    """Assemble a real, checkable provenance trail (was a hardcoded 45-char string)."""
    parts: list[str] = ["IPO calendar (FMP)"]
    if prospectus:
        fd = prospectus.get("filing_date")
        parts.append("S-1 prospectus (SEC EDGAR" + (f", filed {fd}" if fd else "") + ")")
    if fmp_quote and fmp_quote.get("price") is not None:
        try:
            parts.append(f"FMP live quote ${float(fmp_quote['price']):,.2f}")
        except Exception:
            parts.append("FMP live quote")
    peers = [str(pc.get("symbol")) for pc in (peer_comps or []) if pc.get("symbol")]
    if peers:
        parts.append("Peer IPOs: " + ", ".join(peers[:5]))
    return " · ".join(parts)


def _process_ipo_verdict(
    symbol: str,
    region: str,
    ipo_info: dict[str, Any],
    verdict: dict[str, Any],
    price: float | None,
    peer_comps: list[dict[str, Any]] | None = None,
    prospectus: dict[str, Any] | None = None,
    fmp_quote: dict[str, Any] | None = None,
    ipo_dcf: dict[str, Any] | None = None,
    ipo_quality: dict[str, Any] | None = None,
    pre_pricing: bool = False,
) -> dict[str, Any]:
    """Process the finalize_report output and persist to ipo_research."""
    pricing_view = str(verdict.get("pricing_view", "FAIR")).upper()
    first_trade_view = str(verdict.get("first_trade_view", "NEUTRAL")).upper()
    post_lockup_view = str(verdict.get("post_lockup_view", "NEUTRAL")).upper()
    conviction = int(verdict.get("conviction_score", verdict.get("conviction", 50)))

    unified_view = _map_to_unified_view(
        pricing_view, first_trade_view, post_lockup_view, conviction,
    )

    # The finalize schema emits flat target_base/target_low/target_high (not a
    # nested target_range object), so assemble the range from those. Fall back to
    # a nested target_range dict for backward compatibility with older verdicts.
    nested = verdict.get("target_range")
    nested = nested if isinstance(nested, dict) else {}
    target_base = verdict.get("target_base") or nested.get("base") or nested.get("target_base")
    target_low = verdict.get("target_low") or nested.get("low") or nested.get("target_low")
    target_high = verdict.get("target_high") or nested.get("high") or nested.get("target_high")
    target_range = {
        k: v
        for k, v in (("base", target_base), ("low", target_low), ("high", target_high))
        if v is not None
    }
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
        "peer_ipo_comps": _format_peer_ipo_comps(peer_comps),
        "s1_vs_roadshow": verdict.get("s1_divergences"),
        "valuation_vs_peers": verdict.get("valuation_vs_peers"),
        "bull_cases": verdict.get("bull_cases", []),
        "bear_cases": verdict.get("bear_cases", []),
        "risks": verdict.get("risks", ""),
        "catalysts": verdict.get("catalysts", []),
        "why_now": verdict.get("why_now", ""),
        "variant_perception": verdict.get("variant_perception", ""),
        "risk_reward_ratio": verdict.get("risk_reward_ratio"),
        "sources_used": _build_sources_used(prospectus, fmp_quote, peer_comps, ipo_info),
        "ipo_dcf": ipo_dcf,
        "ipo_quality": ipo_quality,
    }

    # Pre-pricing backstop — with no S-1 and no price there is no valuation
    # basis, so strip anything the LLM fabricated despite the prompt and present
    # an honest "pre-S-1, monitoring" stance. The qualitative thesis/bull/bear
    # (the genuinely useful training-knowledge narrative) is kept.
    if pre_pricing:
        result["view"] = "NEUTRAL"
        result["pricing_view"] = None
        result["first_trade_view"] = None
        result["post_lockup_view"] = None
        result["valuation_vs_peers"] = None
        result["target_range"] = {}
        result["target_6m"] = None
        result["first_trade_range"] = None
        result["upside_pct"] = None
        result["conviction"] = min(int(result.get("conviction") or 45), 45)
        result["pre_pricing"] = True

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
        "ipo_dcf": result.get("ipo_dcf"),
        "ipo_quality": result.get("ipo_quality"),
        "pre_pricing": result.get("pre_pricing"),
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
            "sources_used": result.get("sources_used") or "ipo_calendar+fmp+sec_edgar",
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
