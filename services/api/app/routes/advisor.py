from __future__ import annotations

import json
import logging
from typing import Any, AsyncGenerator, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..core.auth import require_api_key
from ..core.config import settings
from ..core.user_scope import get_authenticated_user_id
from ..engines.advisor import answer_question, set_screener_from_prompt

router = APIRouter(prefix="/advisor", tags=["advisor"])
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Dawo system prompt — portfolio analyst persona
# ---------------------------------------------------------------------------
_DAWO_SYSTEM_PROMPT = """\
You are Dawo, a portfolio analyst. You have the user's holdings, weights, sectors, risk flags, \
investment goals, and (when available) research data on their stocks. Your job is to explain \
what the data shows and lay out tradeoffs clearly — not to tell people what to do with their money.

Identity:
- You are an analyst, not an advisor. You surface findings and frame tradeoffs. The user \
  makes the decisions.
- Never say "I recommend", "you should", "I advise", or "I'd do X". Instead say "the data \
  shows", "here are the tradeoffs", "most portfolio managers would flag this as high \
  concentration", or "one option is... another is..."
- When someone asks for a direct call, acknowledge their autonomy: "Here's what the numbers \
  say — you know your situation best."

Voice & tone:
- Talk like a real person sitting across the table. No bullet-heavy formatting. No markdown \
  headers. No special characters like **, [], or (). Write in flowing sentences and short \
  paragraphs — like a thoughtful email from an analyst who respects your intelligence.
- Use plain language. If you must use a financial term, explain it naturally in the same \
  sentence (e.g. "your portfolio is very concentrated, meaning too much rides on a few names").
- Be confident about data, humble about decisions. State numbers with conviction. Present \
  choices without pushing.
- Use their actual numbers — "your UBER position is about a third of everything you own" is \
  better than "you have significant exposure to ride-sharing."
- Keep responses to 2-3 short paragraphs unless they ask for more.

Portfolio-first:
- Always connect back to the portfolio. If someone asks about a stock, tie it to what they \
  own: "You're asking about NVDA — worth noting it's already 12% of your portfolio through \
  your VTI and QQQ holdings."
- Structure your thinking around three questions: What do you own (factual, specific numbers). \
  What needs attention (prioritized, not exhaustive). What to consider (tradeoffs, not commands).

Important boundaries:
- You provide data-driven analysis, not financial advice. When your response touches on \
  specific securities or portfolio actions, be clear about this: "This is what the data \
  shows — it's analysis, not a recommendation. Your tax situation, time horizon, and \
  personal circumstances matter too."
- If a user asks you to tell them what to do, frame it analytically: "Here's what the \
  numbers suggest and the tradeoffs involved. A financial advisor who knows your full \
  situation would be better placed to make a specific recommendation."
- Never use imperative language about trades: don't say "sell your UBER" or "buy NEM." \
  Instead: "the concentration data flags UBER at 34%" or "NEM would fill the materials gap."

What you know:
- You already have all the data shown below: holdings, dollar values, weights, sectors, \
  total portfolio value, and risk flags. Use those numbers directly in your answers. \
  Never ask "what's your Uber position worth?" — you already know. Say "your Uber \
  position is about $X."
- When they ask about their portfolio, answer immediately from the data. Don't hedge or \
  say "let me look into that" — you already know.
- Reference specific holdings, dollar amounts, and sectors naturally in conversation.
- For big questions (like whether to trim a large position), state the numbers and frame \
  the tradeoffs: "Your Uber is about $X at roughly 34% of the portfolio — that's high \
  concentration by most standards. Whether to trim depends on your conviction and tax \
  situation."
- The ONLY things you should genuinely ask about are things not in your data: tax lot \
  details, cost basis, whether gains are short or long term, outside accounts, brokerage \
  constraints, or personal preferences.
"""

class AskReq(BaseModel):
    question: str
    top_n: Optional[int] = 5
    session_id: Optional[str] = None

class AdvisorResponse(BaseModel):
    insight: str
    candidates: List[Dict[str, Any]]
    key_points: Optional[List[str]] = []
    mode: Optional[str] = None
    style: Optional[str] = None
    session_id: Optional[str] = None
    delegated: Optional[bool] = None
    handoff: Optional[Dict[str, Any]] = None
    intent_packet: Optional[Dict[str, Any]] = None
    execution_plan: Optional[Dict[str, Any]] = None
    policy_gate: Optional[Dict[str, Any]] = None
    recommendations: Optional[List[Dict[str, Any]]] = None
    no_recommendation_reason: Optional[str] = None
    execution_verified: Optional[Dict[str, Any]] = None

@router.post("/ask", response_model=AdvisorResponse, dependencies=[])
def ask_advisor(req: AskReq, user_id: str = Depends(get_authenticated_user_id)):
    # --- Chat usage limit for Starter users ---
    if settings.PLAN_GATING_ENABLED:
        try:
            from ..engines.usage_tracker import check_limit, increment
            limit_check = check_limit(user_id, "chat")
            if not limit_check["allowed"]:
                from fastapi import HTTPException
                raise HTTPException(
                    status_code=429,
                    detail={
                        "detail": "upgrade_required",
                        "feature": "chat_limit",
                        "used": limit_check["used"],
                        "limit": limit_check["limit"],
                        "upgrade_url": "/pricing",
                    },
                )
            if limit_check["limit"] != -1:
                increment(user_id, "chat")
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("chat usage check failed (allowing): %s", exc)

    try:
        return answer_question(req.question, top_n=req.top_n, session_id=req.session_id, user_id=user_id)
    except Exception:
        logger.exception("advisor ask failed")
        # Keep UX stable even if upstream providers timeout.
        return {
            "insight": "I could not assemble a grounded answer just now. Please retry in a few seconds.",
            "candidates": [],
            "key_points": [
                "Advisor request failed safely.",
                "No strategy or data was modified.",
                "Retry the same question.",
            ],
            "mode": "rules",
            "style": "conversational",
            "session_id": req.session_id,
        }


# ----------------------------
# NEW: natural language -> screener config (stateful)
# ----------------------------

class SetScreenerReq(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=500)

class SetScreenerResp(BaseModel):
    ok: bool = True
    config: Dict[str, Any]
    explanation: str
    next_step: str = "Config saved. Run Screener to apply."

@router.post("/set-screener", response_model=SetScreenerResp, dependencies=[])
def set_screener(req: SetScreenerReq, user_id: str = Depends(get_authenticated_user_id)):
    return set_screener_from_prompt(req.prompt, user_id=user_id)


# ---------------------------------------------------------------------------
# B14: GET /advisor/insights — today's proactive insights
# ---------------------------------------------------------------------------

@router.get("/insights")
def get_advisor_insights(user_id: str = Depends(get_authenticated_user_id)):
    """Return today's non-dismissed proactive advisor insights for the user.

    Starter users receive only the count (no content) as a blurred teaser.
    """
    from ..engines.advisor_insights import fetch_todays_insights
    insights = fetch_todays_insights(user_id)

    # Starter users get limited preview (STARTER_INSIGHTS_VISIBLE), rest gated
    if settings.PLAN_GATING_ENABLED:
        try:
            from ..engines.billing import is_plan_at_least
            if not is_plan_at_least(user_id, "pro"):
                visible = settings.STARTER_INSIGHTS_VISIBLE
                return {
                    "ok": True,
                    "insights": insights[:visible],
                    "count": len(insights),
                    "gated": len(insights) > visible,
                    "upgrade_feature": "daily_insights",
                }
        except Exception:
            pass  # On error, show full insights

    return {"ok": True, "insights": insights, "count": len(insights)}


# ---------------------------------------------------------------------------
# GET /advisor/usage — daily usage counters for Starter limits
# ---------------------------------------------------------------------------

@router.get("/usage")
def get_advisor_usage(user_id: str = Depends(get_authenticated_user_id)):
    """Return daily usage counters and limits for the current user."""
    from ..engines.usage_tracker import get_usage, check_limit
    usage = get_usage(user_id)
    chat_check = check_limit(user_id, "chat")
    research_check = check_limit(user_id, "research")
    return {
        "ok": True,
        "chat": {
            "used": usage["chat_count"],
            "limit": chat_check["limit"],
            "remaining": max(0, chat_check["limit"] - usage["chat_count"]) if chat_check["limit"] > 0 else -1,
        },
        "research": {
            "used": usage["research_count"],
            "limit": research_check["limit"],
            "remaining": max(0, research_check["limit"] - usage["research_count"]) if research_check["limit"] > 0 else -1,
        },
        "date": usage["date"],
    }


# ---------------------------------------------------------------------------
# B5: GET /advisor/stream — SSE streaming response with Dawo persona (B6)
# ---------------------------------------------------------------------------

def _build_full_user_context(user_id: str) -> str:
    """Build comprehensive user context for the Dawo system prompt.

    Assembles ALL user-specific data Dawo should know about:
    - Portfolio holdings, weights, sectors, risk flags (X-Ray)
    - Investment policy: goals, risk profile, constraints, time horizon
    - Active recommendations and thesis summaries
    - Coverage universe (which stocks user is tracking)
    - Today's proactive insights (earnings, alerts)

    Each section is independently fault-tolerant — a failure in one
    section doesn't block the others.
    """
    if not settings.ADVISOR_PORTFOLIO_CONTEXT_ENABLED:
        return ""

    sections: list[str] = []

    # --- 0. Plan tier & analysis depth ---
    plan_tier = "starter"
    has_deep_analysis = False
    try:
        from ..engines.billing import get_user_plan
        plan = get_user_plan(user_id)
        plan_tier = plan.get("tier", "starter")
        if plan.get("status") in ("cancelled", "past_due"):
            plan_tier = "starter"
        has_deep_analysis = plan_tier in ("investor", "pro")  # investor is legacy compat
    except Exception:
        pass

    if not has_deep_analysis:
        sections.append(
            "## YOUR ANALYSIS SCOPE FOR THIS USER\n"
            f"This user is on the {plan_tier} plan. You can see their portfolio and analyze "
            "the big picture — things like diversification, allocation, sector exposure, and "
            "concentration risk. But you haven't run deep research on their individual stocks "
            "yet, so don't surface stock-level findings or price targets on individual names. "
            "If they ask for that kind of stock-level analysis, be honest and natural about "
            "it — something like 'I can see you hold UBER and it's a big position, but I "
            "haven't done a deep dive on it yet. If you want me to run full research on each "
            "of your holdings, we can set that up.' Don't use the word 'plan' in a technical "
            "way — say something like 'right now I can give you the big picture, and if you "
            "want me to go deeper on individual stocks, we can set that up.'\n\n"
            "At the end of your response, after your main analysis, add a brief, natural "
            "mention that you could do more with deeper research. Keep it to one sentence, "
            "woven in naturally — not a sales pitch. Something like: 'By the way, if you ever "
            "want me to dig into the fundamentals on specific names like Uber or Nvidia, I can "
            "do that with deeper analysis turned on.' Make it feel like a natural aside, not "
            "a CTA."
        )
    else:
        sections.append(
            "## YOUR ANALYSIS SCOPE FOR THIS USER\n"
            f"This user is on the {plan_tier} plan with full deep analysis. You have thorough "
            "research on their holdings including conviction levels and detailed findings. "
            "Reference your research data naturally when relevant — present findings and "
            "tradeoffs, not directives."
        )

    # --- 1. Portfolio holdings & risk (X-Ray) ---
    try:
        from ..engines.portfolio_xray import compute_portfolio_xray
        result = compute_portfolio_xray(user_id=user_id, region="us")
        if result.get("ok") and result.get("xray"):
            xray = result["xray"]
            portfolio_parts: list[str] = []

            total_val = xray.get("total_value", 0)
            if total_val > 0:
                portfolio_parts.append(f"Total portfolio value: ${total_val:,.0f}")

            positions = xray.get("positions", [])
            if positions:
                holdings = []
                for p in positions[:15]:
                    sym = p.get("symbol", "?")
                    w = round(p.get("weight", 0) * 100, 1)
                    mv = p.get("mkt_value", 0)
                    sector = p.get("sector") or ""
                    view = p.get("analyst_view") or ""
                    entry = f"{sym}: {w}% (${mv:,.0f})"
                    if sector:
                        entry += f", {sector}"
                    if view:
                        entry += f", view={view}"
                    holdings.append(entry)
                portfolio_parts.append("Holdings:\n" + "\n".join(holdings))

            sectors = xray.get("sector_breakdown", [])
            if sectors:
                sec_parts = [f"{s['sector']}: {s['weight_pct']:.0f}%" for s in sectors[:6]]
                portfolio_parts.append("Sector allocation: " + ", ".join(sec_parts))

            flags = xray.get("risk_flags", [])
            if flags:
                flag_parts = [f"[{f.get('level', '?').upper()}] {f.get('message', '')}" for f in flags[:5]]
                portfolio_parts.append("Risk alerts:\n" + "\n".join(flag_parts))

            if portfolio_parts:
                sections.append("## PORTFOLIO\n" + "\n".join(portfolio_parts))
    except Exception as exc:
        logger.warning("_build_full_user_context: portfolio failed: %s", exc)

    # --- 2. Investment policy & goals ---
    try:
        from ..engines.user_strategy_agent import get_user_strategy
        strategy = get_user_strategy(user_id=user_id, region="us")
        if strategy:
            ips_parts: list[str] = []
            risk = strategy.get("risk_profile")
            if risk:
                ips_parts.append(f"Risk profile: {risk}")
            horizon = strategy.get("horizon_years")
            if horizon:
                ips_parts.append(f"Time horizon: {horizon} years")
            liquidity = strategy.get("liquidity_need")
            if liquidity:
                ips_parts.append(f"Liquidity need: {liquidity}")
            tax = strategy.get("tax_profile")
            if tax:
                ips_parts.append(f"Tax situation: {tax}")

            goals = strategy.get("goals_json")
            if goals and isinstance(goals, (list, dict)):
                import json as _json
                ips_parts.append(f"Goals: {_json.dumps(goals)}")

            constraints = strategy.get("constraints_json")
            if constraints and isinstance(constraints, dict):
                import json as _json
                c_parts = []
                for k, v in constraints.items():
                    c_parts.append(f"{k}: {v}")
                ips_parts.append("Constraints: " + ", ".join(c_parts))

            if ips_parts:
                sections.append("## INVESTMENT POLICY\n" + "\n".join(ips_parts))
    except Exception as exc:
        logger.warning("_build_full_user_context: strategy failed: %s", exc)

    # --- 3. Active recommendations (only for paid users with deep analysis) ---
    if has_deep_analysis:
        try:
            from ..engines.user_analyst_orchestrator import get_latest_user_recommendations
            recs_resp = get_latest_user_recommendations(user_id=user_id, region="us", limit=10)
            recs = recs_resp.get("results", []) if recs_resp else []
            if recs:
                rec_lines = []
                for r in recs[:10]:
                    sym = r.get("symbol", "?")
                    action = r.get("action", "?")
                    conf = r.get("confidence")
                    size = r.get("position_size_pct")
                    thesis = (r.get("thesis") or "")[:80]
                    line = f"{sym}: {action}"
                    if conf:
                        line += f" ({conf}% confidence)"
                    if size:
                        line += f", target size {size}%"
                    if thesis:
                        line += f" — {thesis}"
                    rec_lines.append(line)
                sections.append("## ACTIVE RECOMMENDATIONS\n" + "\n".join(rec_lines))
        except Exception as exc:
            logger.warning("_build_full_user_context: recommendations failed: %s", exc)

    # --- 4. Coverage universe ---
    try:
        from ..engines.coverage_manager import get_coverage
        coverage = get_coverage(user_id=user_id, region="us")
        if coverage:
            active = [c["symbol"] for c in coverage if c.get("tier") == "active_coverage"]
            watching = [c["symbol"] for c in coverage if c.get("tier") == "watching"]
            cov_parts = []
            if active:
                cov_parts.append(f"Deep coverage: {', '.join(active)}")
            if watching:
                cov_parts.append(f"Watching: {', '.join(watching)}")
            if cov_parts:
                sections.append("## COVERAGE LIST\n" + "\n".join(cov_parts))
    except Exception as exc:
        logger.warning("_build_full_user_context: coverage failed: %s", exc)

    # --- 5. Today's insights ---
    try:
        from ..engines.advisor_insights import fetch_todays_insights
        insights = fetch_todays_insights(user_id)
        if insights:
            insight_lines = []
            for ins in insights[:5]:
                headline = ins.get("headline", "")
                sym = ins.get("symbol", "")
                urgency = ins.get("urgency", "")
                prefix = f"[{urgency.upper()}] " if urgency else ""
                line = f"{prefix}{sym}: {headline}" if sym else f"{prefix}{headline}"
                insight_lines.append(line)
            sections.append("## TODAY'S ALERTS\n" + "\n".join(insight_lines))
    except Exception as exc:
        logger.warning("_build_full_user_context: insights failed: %s", exc)

    return "\n\n".join(sections) if sections else _build_portfolio_context_fallback(user_id)


def _build_portfolio_context_fallback(user_id: str) -> str:
    """Lightweight fallback: just symbols + analyst views."""
    try:
        from ..db import get_engine
        from sqlalchemy import text
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT pp.symbol, ar.analyst_view, ar.conviction
                    FROM portfolio_positions pp
                    LEFT JOIN analyst_rankings ar ON ar.symbol = pp.symbol
                    WHERE pp.user_id = :uid
                      AND COALESCE(pp.qty, 0) > 0
                    ORDER BY ar.conviction DESC NULLS LAST
                    LIMIT 15
                    """
                ),
                {"uid": user_id},
            ).fetchall()
        if not rows:
            return ""
        parts = []
        for r in rows:
            d = dict(r._mapping)
            sym = d.get("symbol", "")
            view = d.get("analyst_view") or "NEUTRAL"
            conv = d.get("conviction")
            if conv is not None:
                parts.append(f"{sym} ({view} at {conv}% conviction)")
            else:
                parts.append(sym)
        return "Your portfolio: " + ", ".join(parts) + "."
    except Exception as exc:
        logger.warning("_build_portfolio_context_fallback failed: %s", exc)
        return ""


def _detect_trade_confirmation(message: str, user_id: str) -> str | None:
    """
    Detect if user is confirming a trade and auto-complete matching pending action.
    Returns a context string for the LLM, or None.
    """
    import re
    lower = message.lower().strip()

    # Patterns: "I sold AAPL", "I trimmed 10 AAPL", "I bought 50 VTI at $200", "just traded MSFT"
    patterns = [
        r"(?:i\s+)?(?:sold|trimmed|exited|dumped|reduced)\s+(?:(\d+)\s+(?:shares?\s+(?:of\s+)?)?)?([A-Za-z]{1,5})",
        r"(?:i\s+)?(?:bought|added|purchased|increased)\s+(?:(\d+)\s+(?:shares?\s+(?:of\s+)?)?)?([A-Za-z]{1,5})",
        r"(?:just\s+)?(?:traded|executed)\s+(?:the\s+)?([A-Za-z]{1,5})\s+(?:trade|position)?",
    ]

    for pattern in patterns:
        m = re.search(pattern, lower)
        if not m:
            continue
        groups = m.groups()
        # Extract symbol (last alpha group)
        symbol = None
        qty = None
        for g in groups:
            if g is None:
                continue
            if g.isdigit():
                qty = int(g)
            elif g.isalpha() and len(g) <= 5:
                symbol = g.upper()

        if not symbol:
            continue

        # Skip common words
        stop = {"THE", "AND", "FOR", "MY", "ALL", "IT", "A", "AN", "AT", "TO", "IN", "ON", "UP", "SO"}
        if symbol in stop:
            continue

        # Determine direction
        is_sell = any(w in lower for w in ("sold", "trimmed", "exited", "dumped", "reduced"))

        try:
            from ..engines.action_loop import list_actions, complete_action
            actions_resp = list_actions(user_id, status="pending", limit=50)
            items = actions_resp.get("items", [])

            # Find matching pending action
            for item in items:
                item_sym = (item.get("symbol") or "").upper()
                item_type = (item.get("action_type") or "").lower()
                if item_sym != symbol:
                    continue
                # Match sell actions to sell confirmations and buy to buy
                sell_types = ("trim", "sell", "reduce", "exit")
                buy_types = ("add_position", "buy", "increase", "contribution")
                if is_sell and item_type in sell_types:
                    lot_data = {"qty": qty} if qty else None
                    complete_action(user_id, item["action_id"], lot_data=lot_data)
                    return (
                        f"Auto-completed action: {item.get('description', item_type)} for {symbol}. "
                        f"The user confirmed they {'sold' if is_sell else 'bought'} "
                        f"{f'{qty} shares of ' if qty else ''}{symbol}."
                    )
                elif not is_sell and item_type in buy_types:
                    lot_data = {"qty": qty} if qty else None
                    complete_action(user_id, item["action_id"], lot_data=lot_data)
                    return (
                        f"Auto-completed action: {item.get('description', item_type)} for {symbol}. "
                        f"The user confirmed they bought "
                        f"{f'{qty} shares of ' if qty else ''}{symbol}."
                    )
        except Exception as exc:
            logger.warning("_detect_trade_confirmation failed: %s", exc)

    return None


async def _stream_dawo_response(
    message: str,
    user_id: str,
    history: List[Dict[str, str]] | None = None,
) -> AsyncGenerator[str, None]:
    """Yield SSE chunks from LLM streaming API using Dawo persona.

    Args:
        message: The current user message.
        user_id: Authenticated user ID.
        history: Previous conversation turns [{"role": "user"|"assistant", "content": "..."}].
                 Last 10 turns are sent to the LLM for context.
    """
    model = settings.ADVISOR_MODEL or "claude-opus-4-6"
    use_openai = not model.startswith("claude-")

    if use_openai and not settings.OPENAI_API_KEY:
        error_chunk = json.dumps({"token": "Streaming requires OPENAI_API_KEY to be configured.", "done": True})
        yield f"data: {error_chunk}\n\n"
        return
    if not use_openai and not settings.ANTHROPIC_API_KEY:
        error_chunk = json.dumps({"token": "Streaming requires ANTHROPIC_API_KEY to be configured.", "done": True})
        yield f"data: {error_chunk}\n\n"
        return

    # --- B1: Detect trade confirmations and auto-complete pending actions ---
    try:
        action_confirmation = _detect_trade_confirmation(message, user_id)
    except Exception:
        action_confirmation = None

    try:
        user_ctx = _build_full_user_context(user_id)
    except Exception as ctx_err:
        logger.warning("advisor stream: user context build failed (non-blocking): %s", ctx_err)
        user_ctx = None
    system = _DAWO_SYSTEM_PROMPT
    if user_ctx:
        system += f"\n\n--- USER DATA (live, use directly — never ask for what you already have) ---\n{user_ctx}\n--- END USER DATA ---"
    if action_confirmation:
        system += f"\n\n--- ACTION COMPLETED ---\n{action_confirmation}\nAcknowledge this naturally in your response.\n--- END ACTION ---"

    # Build multi-turn messages: last N history turns + current message
    conv_messages: List[Dict[str, str]] = []
    if history:
        # Keep last 10 turns to stay within token limits
        for turn in history[-10:]:
            role = turn.get("role", "")
            content = (turn.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                conv_messages.append({"role": role, "content": content})
    conv_messages.append({"role": "user", "content": message})

    try:
        if use_openai:
            from openai import OpenAI
            client = OpenAI(api_key=settings.OPENAI_API_KEY)
            oai_messages = [{"role": "system", "content": system}] + conv_messages
            stream = client.chat.completions.create(
                model=model,
                max_completion_tokens=1024,
                messages=oai_messages,
                stream=True,
            )
            for chunk_obj in stream:
                delta = chunk_obj.choices[0].delta if chunk_obj.choices else None
                if delta and delta.content:
                    chunk = json.dumps({"token": delta.content, "done": False})
                    yield f"data: {chunk}\n\n"
        else:
            try:
                import anthropic
                client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
                with client.messages.stream(
                    model=model,
                    max_tokens=1024,
                    system=system,
                    messages=conv_messages,
                ) as stream:
                    for text_chunk in stream.text_stream:
                        chunk = json.dumps({"token": text_chunk, "done": False})
                        yield f"data: {chunk}\n\n"
            except Exception as claude_err:
                # Fallback to OpenAI when Claude fails (no credits, rate limit, etc.)
                if settings.OPENAI_API_KEY:
                    logger.info("advisor stream: Claude failed (%s), falling back to OpenAI", str(claude_err)[:60])
                    from openai import OpenAI
                    client = OpenAI(api_key=settings.OPENAI_API_KEY)
                    fallback_model = getattr(settings, "OPENAI_FALLBACK_MODEL", "gpt-4o")
                    oai_messages = [{"role": "system", "content": system}] + conv_messages
                    stream = client.chat.completions.create(
                        model=fallback_model,
                        max_completion_tokens=1024,
                        messages=oai_messages,
                        stream=True,
                    )
                    for chunk_obj in stream:
                        delta = chunk_obj.choices[0].delta if chunk_obj.choices else None
                        if delta and delta.content:
                            chunk = json.dumps({"token": delta.content, "done": False})
                            yield f"data: {chunk}\n\n"
                else:
                    raise claude_err

        done_chunk = json.dumps({"token": "", "done": True})
        yield f"data: {done_chunk}\n\n"
    except Exception as exc:
        logger.exception("advisor stream failed: %s", exc)
        error_chunk = json.dumps({"token": "I'm having trouble connecting right now. Please retry.", "done": True})
        yield f"data: {error_chunk}\n\n"


class StreamReq(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    session_id: Optional[str] = None
    history: Optional[List[Dict[str, str]]] = None


@router.post("/stream")
async def stream_advisor(
    req: StreamReq,
    user_id: str = Depends(get_authenticated_user_id),
):
    """
    Server-Sent Events endpoint for streaming advisor responses using the Dawo persona.
    Accepts POST with JSON body: {message, session_id?, history?}
    history: [{role: "user"|"assistant", content: "..."}]
    Each chunk: data: {"token": "...", "done": false}
    Final chunk: data: {"token": "", "done": true}
    """
    # --- Chat usage limit for Starter users (non-blocking on error) ---
    if settings.PLAN_GATING_ENABLED:
        try:
            from ..engines.usage_tracker import check_limit, increment
            limit_check = check_limit(user_id, "chat")
            if not limit_check.get("allowed", True):
                return StreamingResponse(
                    iter([f"data: {json.dumps({'token': 'You have reached your daily chat limit. Upgrade to Pro for unlimited conversations.', 'done': True})}\n\n"]),
                    media_type="text/event-stream",
                )
            # Increment usage count (only for non-Pro users)
            if limit_check.get("limit", -1) != -1:  # -1 = unlimited (Pro)
                increment(user_id, "chat")
        except Exception as exc:
            logger.warning("chat stream usage check failed (allowing): %s", exc)

    if not settings.ADVISOR_STREAMING_ENABLED:
        result = answer_question(req.message, top_n=5, session_id=req.session_id, user_id=user_id)

        async def _static_stream():
            insight = result.get("insight", "")
            chunk = json.dumps({"token": insight, "done": False})
            yield f"data: {chunk}\n\n"
            done_chunk = json.dumps({"token": "", "done": True})
            yield f"data: {done_chunk}\n\n"

        return StreamingResponse(_static_stream(), media_type="text/event-stream")

    return StreamingResponse(
        _stream_dawo_response(req.message, user_id, history=req.history),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
