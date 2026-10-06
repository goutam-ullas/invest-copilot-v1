"""API for the client-owned adviser review workspace."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..core.user_scope import get_authenticated_user_id
from ..engines import review_workspace


router = APIRouter(prefix="/reviews", tags=["reviews"])


class RelationshipInput(BaseModel):
    management_style: str = Field("advised", pattern="^(advised|hybrid|self_directed)$")
    adviser_name: str | None = Field(None, max_length=120)
    firm_name: str | None = Field(None, max_length=160)
    adviser_email: str | None = Field(None, max_length=240)
    base_currency: str = Field("USD", min_length=3, max_length=3)
    review_cadence: str = Field("quarterly", pattern="^(monthly|quarterly|semiannual|annual|as_needed)$")
    next_review_at: str | None = Field(None, max_length=40)


class ReviewInput(BaseModel):
    title: str = Field("Portfolio review", min_length=1, max_length=180)
    scheduled_for: str | None = Field(None, max_length=40)


class ReviewUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=180)
    scheduled_for: str | None = Field(None, max_length=40)
    status: str | None = Field(None, pattern="^(preparing|ready|held|complete|cancelled)$")
    meeting_notes: str | None = Field(None, max_length=20_000)
    outcome_summary: str | None = Field(None, max_length=8_000)


class ReviewItemInput(BaseModel):
    item_type: str = Field("question", pattern="^(priority|question|note|commitment)$")
    title: str = Field(..., min_length=1, max_length=500)
    detail: str | None = Field(None, max_length=8_000)
    source_ref: str | None = Field(None, max_length=240)
    owner_role: str = Field("client", pattern="^(client|adviser|shared)$")
    sort_order: int = Field(0, ge=0, le=10_000)
    due_at: str | None = Field(None, max_length=40)


class ReviewItemUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=500)
    detail: str | None = Field(None, max_length=8_000)
    owner_role: str | None = Field(None, pattern="^(client|adviser|shared)$")
    status: str | None = Field(None, pattern="^(open|discussed|done|deferred)$")
    sort_order: int | None = Field(None, ge=0, le=10_000)
    due_at: str | None = Field(None, max_length=40)


class ProposalInput(BaseModel):
    title: str = Field("Adviser proposal", min_length=1, max_length=240)
    source_filename: str | None = Field(None, max_length=300)
    source_format: str | None = Field(None, max_length=40)
    source_text: str | None = Field(None, max_length=120_000)
    unresolved_notes: str | None = Field(None, max_length=8_000)


class ProposalUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=240)
    extraction_status: str | None = Field(None, pattern="^(review_required|verified|incomplete)$")
    unresolved_notes: str | None = Field(None, max_length=8_000)
    status: str | None = Field(None, pattern="^(draft|ready|discussed|accepted|declined)$")


def _result_or_error(result: dict):
    if result.get("ok"):
        return result
    error = result.get("error", "review_workspace_error")
    status = 404 if error.endswith("_not_found") else 400
    raise HTTPException(status_code=status, detail=error)


@router.get("/workspace")
def get_review_workspace(user_id: str = Depends(get_authenticated_user_id)):
    return review_workspace.get_workspace(user_id)


@router.get("/today")
def get_review_today(user_id: str = Depends(get_authenticated_user_id)):
    return review_workspace.get_today(user_id)


@router.put("/relationship")
def save_review_relationship(
    body: RelationshipInput,
    user_id: str = Depends(get_authenticated_user_id),
):
    return _result_or_error(review_workspace.save_relationship(user_id, body.model_dump()))


@router.post("")
def create_review(
    body: ReviewInput,
    user_id: str = Depends(get_authenticated_user_id),
):
    return _result_or_error(review_workspace.create_review(
        user_id, title=body.title.strip(), scheduled_for=body.scheduled_for,
    ))


@router.patch("/{review_id}")
def update_review(
    review_id: str,
    body: ReviewUpdate,
    user_id: str = Depends(get_authenticated_user_id),
):
    return _result_or_error(review_workspace.update_review(
        user_id, review_id, body.model_dump(exclude_unset=True),
    ))


@router.post("/{review_id}/items")
def add_review_item(
    review_id: str,
    body: ReviewItemInput,
    user_id: str = Depends(get_authenticated_user_id),
):
    return _result_or_error(review_workspace.add_item(user_id, review_id, body.model_dump()))


@router.patch("/items/{item_id}")
def update_review_item(
    item_id: str,
    body: ReviewItemUpdate,
    user_id: str = Depends(get_authenticated_user_id),
):
    return _result_or_error(review_workspace.update_item(
        user_id, item_id, body.model_dump(exclude_unset=True),
    ))


@router.delete("/items/{item_id}")
def delete_review_item(
    item_id: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    return _result_or_error(review_workspace.delete_item(user_id, item_id))


@router.post("/{review_id}/proposals")
def add_review_proposal(
    review_id: str,
    body: ProposalInput,
    user_id: str = Depends(get_authenticated_user_id),
):
    return _result_or_error(review_workspace.add_proposal(user_id, review_id, body.model_dump()))


@router.patch("/proposals/{proposal_id}")
def update_review_proposal(
    proposal_id: str,
    body: ProposalUpdate,
    user_id: str = Depends(get_authenticated_user_id),
):
    return _result_or_error(review_workspace.update_proposal(
        user_id, proposal_id, body.model_dump(exclude_unset=True),
    ))
