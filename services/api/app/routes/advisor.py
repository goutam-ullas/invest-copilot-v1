from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional
import logging

from ..core.auth import require_api_key
from ..core.user_scope import get_authenticated_user_id
from ..engines.advisor import answer_question, set_screener_from_prompt

router = APIRouter(prefix="/advisor", tags=["advisor"])
logger = logging.getLogger(__name__)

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
