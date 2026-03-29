"""
Investigations API — REST endpoints for the portfolio analysis workspace.

Provides CRUD for investigations, findings, analysis runs, and change sets.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..core.auth import require_api_key
from ..core.user_scope import get_authenticated_user_id

router = APIRouter(prefix="/investigations", tags=["investigations"])


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

class CreateInvestigationReq(BaseModel):
    title: str
    question: str | None = None
    investigation_type: str = "custom"
    scope: dict | None = None
    priority: str = "normal"


class ConcludeInvestigationReq(BaseModel):
    conclusion: str
    conclusion_json: dict | None = None


class UpdateInvestigationReq(BaseModel):
    status: str | None = None
    title: str | None = None
    priority: str | None = None


class CreateChangeSetReq(BaseModel):
    title: str | None = None
    changes: list[dict] = Field(..., min_length=1)
    investigation_id: str | None = None


# ---------------------------------------------------------------------------
# Investigation endpoints
# ---------------------------------------------------------------------------

@router.get("")
def list_investigations_route(
    status: str | None = None,
    limit: int = Query(default=20, le=100),
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.investigation_engine import list_investigations
    return {"ok": True, "investigations": list_investigations(user_id, status=status, limit=limit)}


@router.post("")
def create_investigation_route(
    req: CreateInvestigationReq,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.investigation_engine import create_investigation
    result = create_investigation(
        user_id=user_id,
        title=req.title,
        question=req.question,
        investigation_type=req.investigation_type,
        scope=req.scope,
        priority=req.priority,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "Failed to create investigation"))
    return result


@router.get("/suggest")
def suggest_investigations_route(
    limit: int = Query(default=5, le=10),
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.investigation_engine import suggest_investigations
    return {"ok": True, "suggestions": suggest_investigations(user_id, limit=limit)}


@router.get("/findings")
def list_findings_route(
    investigation_id: str | None = None,
    status: str = "active",
    severity: str | None = None,
    limit: int = Query(default=50, le=200),
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.investigation_engine import list_findings
    return {
        "ok": True,
        "findings": list_findings(
            user_id, investigation_id=investigation_id,
            status=status, severity=severity, limit=limit,
        ),
    }


@router.post("/findings/{finding_id}/acknowledge")
def acknowledge_finding_route(
    finding_id: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.investigation_engine import acknowledge_finding
    return acknowledge_finding(finding_id)


@router.post("/findings/{finding_id}/dismiss")
def dismiss_finding_route(
    finding_id: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.investigation_engine import dismiss_finding
    return dismiss_finding(finding_id)


@router.get("/{investigation_id}")
def get_investigation_route(
    investigation_id: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.investigation_engine import get_investigation
    inv = get_investigation(investigation_id)
    if inv is None:
        raise HTTPException(status_code=404, detail="Investigation not found")
    return {"ok": True, "investigation": inv}


@router.put("/{investigation_id}")
def update_investigation_route(
    investigation_id: str,
    req: UpdateInvestigationReq,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.investigation_engine import update_investigation
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    return update_investigation(investigation_id, **updates)


@router.post("/{investigation_id}/conclude")
def conclude_investigation_route(
    investigation_id: str,
    req: ConcludeInvestigationReq,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.investigation_engine import conclude_investigation
    return conclude_investigation(
        investigation_id,
        conclusion=req.conclusion,
        conclusion_json=req.conclusion_json,
    )


# ---------------------------------------------------------------------------
# Analysis runs
# ---------------------------------------------------------------------------

@router.get("/{investigation_id}/runs")
def list_runs_route(
    investigation_id: str,
    limit: int = Query(default=20, le=100),
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.investigation_engine import list_analysis_runs
    return {"ok": True, "runs": list_analysis_runs(user_id, investigation_id=investigation_id, limit=limit)}


# ---------------------------------------------------------------------------
# Change sets
# ---------------------------------------------------------------------------

@router.get("/change-sets")
def list_change_sets_route(
    investigation_id: str | None = None,
    status: str | None = None,
    limit: int = Query(default=20, le=100),
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.investigation_engine import list_change_sets
    return {"ok": True, "change_sets": list_change_sets(user_id, investigation_id=investigation_id, status=status, limit=limit)}


@router.post("/change-sets")
def create_change_set_route(
    req: CreateChangeSetReq,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.investigation_engine import create_change_set
    return create_change_set(
        user_id=user_id,
        title=req.title,
        changes=req.changes,
        investigation_id=req.investigation_id,
    )


@router.post("/change-sets/{change_set_id}/evaluate")
def evaluate_change_set_route(
    change_set_id: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.investigation_engine import evaluate_change_set
    return evaluate_change_set(change_set_id)
