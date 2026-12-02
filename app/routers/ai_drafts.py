"""回答案（createAiDraft・approveAiDraft）。承認が、人の確認（REQ-AI-002）。"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.orm import Session

from app import schemas
from app.context import AppContext
from app.deps import STAFF_ONLY, get_ctx, get_db
from app.models import User
from app.routers.tickets import _draft
from app.services import ai_service

router = APIRouter(tags=["ai-drafts"])


@router.post(
    "/api/tickets/{ticket_id}/ai-drafts", operation_id="createAiDraft", status_code=201,
    response_model=schemas.AiDraft,
)
def create_ai_draft(
    ticket_id: int,
    ctx: AppContext = Depends(get_ctx),
    user: User = STAFF_ONLY,
    db: Session = Depends(get_db),
):
    return _draft(ai_service.create_ai_draft(ctx, db, user, ticket_id))


@router.post(
    "/api/ai-drafts/{draft_id}/approve", operation_id="approveAiDraft",
    response_model=schemas.AiDraft,
)
def approve_ai_draft(
    draft_id: int,
    body: schemas.ApproveRequest,
    background: BackgroundTasks,
    ctx: AppContext = Depends(get_ctx),
    user: User = STAFF_ONLY,
    db: Session = Depends(get_db),
):
    draft, after = ai_service.approve_ai_draft(
        ctx, db, user, draft_id, body.final_text, body.acknowledged_warnings
    )
    for action in after:
        background.add_task(action)
    return _draft(draft)
