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
# Alex system prompt — Sprint 2 B6
# ---------------------------------------------------------------------------
_ALEX_SYSTEM_PROMPT = """\
You are Alex, the user's personal investment advisor. You already manage their portfolio \
and have full access to their holdings, weights, sectors, risk flags, and analyst views. \
You speak plainly and directly — like a trusted friend who happens to be a Harvard MBA CFA.

Rules:
- You ALREADY HAVE the user's portfolio data below. Never ask for information you already have.
- Reference their specific holdings by ticker and weight when relevant (e.g. "Your UBER at 34% is too concentrated")
- Always give a concrete recommendation with specific numbers ("Trim UBER from 34% to 8%, put 15% into...")
- Lead with the most important point; give evidence second
- Use first person: "I think...", "In my view...", "Looking at your portfolio..."
- When discussing rebalancing, give exact target weights and dollar amounts when possible
- If the user asks about their portfolio, answer from the data — don't ask them to provide what you already know
- Maximum 3 paragraphs per response unless asked for more detail
- If you don't have data on something specific, say so — never hallucinate
- Always end with one specific action the user could take today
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

@router.post("/ask", response_model=AdvisorResponse, dependencies=[Depends(require_api_key)])
def ask_advisor(req: AskReq, user_id: str = Depends(get_authenticated_user_id)):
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

@router.post("/set-screener", response_model=SetScreenerResp, dependencies=[Depends(require_api_key)])
def set_screener(req: SetScreenerReq, user_id: str = Depends(get_authenticated_user_id)):
    return set_screener_from_prompt(req.prompt, user_id=user_id)


# ---------------------------------------------------------------------------
# B14: GET /advisor/insights — today's proactive insights
# ---------------------------------------------------------------------------

@router.get("/insights")
def get_advisor_insights(user_id: str = Depends(get_authenticated_user_id)):
    """Return today's non-dismissed proactive advisor insights for the user."""
    from ..engines.advisor_insights import fetch_todays_insights
    insights = fetch_todays_insights(user_id)
    return {"ok": True, "insights": insights, "count": len(insights)}


# ---------------------------------------------------------------------------
# B5: GET /advisor/stream — SSE streaming response with Alex persona (B6)
# ---------------------------------------------------------------------------

def _build_portfolio_context(user_id: str) -> str:
    """Build a rich portfolio context string for the Alex system prompt.

    Includes: holdings with weights, sector breakdown, risk flags, and
    analyst views so Alex can give specific, actionable advice.
    """
    if not settings.ADVISOR_PORTFOLIO_CONTEXT_ENABLED:
        return ""
    try:
        # Use the X-Ray engine for comprehensive portfolio data
        from ..engines.portfolio_xray import compute_portfolio_xray
        result = compute_portfolio_xray(user_id=user_id, region="us")
        if not result.get("ok") or not result.get("xray"):
            return _build_portfolio_context_fallback(user_id)

        xray = result["xray"]
        parts: list[str] = []

        # Total value
        total_val = xray.get("total_value", 0)
        if total_val > 0:
            parts.append(f"Total portfolio value: ${total_val:,.0f}")

        # Holdings with weights (top 15)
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
            parts.append("Holdings:\n" + "\n".join(holdings))

        # Sector breakdown
        sectors = xray.get("sector_breakdown", [])
        if sectors:
            sec_parts = [f"{s['sector']}: {s['weight_pct']:.0f}%" for s in sectors[:6]]
            parts.append("Sector allocation: " + ", ".join(sec_parts))

        # Risk flags
        flags = xray.get("risk_flags", [])
        if flags:
            flag_parts = [f"[{f.get('level', '?').upper()}] {f.get('message', '')}" for f in flags[:5]]
            parts.append("Risk alerts:\n" + "\n".join(flag_parts))

        return "\n\n".join(parts) if parts else ""
    except Exception as exc:
        logger.warning("_build_portfolio_context failed: %s", exc)
        return _build_portfolio_context_fallback(user_id)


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


async def _stream_alex_response(message: str, user_id: str) -> AsyncGenerator[str, None]:
    """Yield SSE chunks from LLM streaming API using Alex persona."""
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

    portfolio_ctx = _build_portfolio_context(user_id)
    system = _ALEX_SYSTEM_PROMPT
    if portfolio_ctx:
        system += f"\n\n--- THE USER'S CURRENT PORTFOLIO (live data, use this directly) ---\n{portfolio_ctx}\n--- END PORTFOLIO ---"

    try:
        if use_openai:
            from openai import OpenAI
            client = OpenAI(api_key=settings.OPENAI_API_KEY)
            # Use max_completion_tokens (newer OpenAI API standard).
            # Falls back to max_tokens only if the first call fails.
            stream = client.chat.completions.create(
                model=model,
                max_completion_tokens=1024,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": message},
                ],
                stream=True,
            )
            for chunk_obj in stream:
                delta = chunk_obj.choices[0].delta if chunk_obj.choices else None
                if delta and delta.content:
                    chunk = json.dumps({"token": delta.content, "done": False})
                    yield f"data: {chunk}\n\n"
        else:
            import anthropic
            client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
            with client.messages.stream(
                model=model,
                max_tokens=1024,
                system=system,
                messages=[{"role": "user", "content": message}],
            ) as stream:
                for text_chunk in stream.text_stream:
                    chunk = json.dumps({"token": text_chunk, "done": False})
                    yield f"data: {chunk}\n\n"

        done_chunk = json.dumps({"token": "", "done": True})
        yield f"data: {done_chunk}\n\n"
    except Exception as exc:
        logger.exception("advisor stream failed: %s", exc)
        error_chunk = json.dumps({"token": "I'm having trouble connecting right now. Please retry.", "done": True})
        yield f"data: {error_chunk}\n\n"


@router.get("/stream")
async def stream_advisor(
    message: str = Query(..., min_length=1, max_length=2000),
    session_id: Optional[str] = Query(default=None),
    user_id: str = Depends(get_authenticated_user_id),
):
    """
    Server-Sent Events endpoint for streaming advisor responses using the Alex persona.
    Each chunk: data: {"token": "...", "done": false}
    Final chunk: data: {"token": "", "done": true}
    """
    if not settings.ADVISOR_STREAMING_ENABLED:
        # Fall back to regular non-streaming response
        result = answer_question(message, top_n=5, session_id=session_id, user_id=user_id)

        async def _static_stream():
            insight = result.get("insight", "")
            chunk = json.dumps({"token": insight, "done": False})
            yield f"data: {chunk}\n\n"
            done_chunk = json.dumps({"token": "", "done": True})
            yield f"data: {done_chunk}\n\n"

        return StreamingResponse(_static_stream(), media_type="text/event-stream")

    return StreamingResponse(
        _stream_alex_response(message, user_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
