"""問い合わせ（createTicket・listTickets・getTicket・changeTicketStatus・assignTicket・
addComment・uploadAttachment）。"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, UploadFile
from sqlalchemy.orm import Session

from app import schemas
from app.context import AppContext
from app.deps import REQUESTER_ONLY, STAFF_ONLY, current_user, get_ctx, get_db
from app.models import Category, TicketStatus, User
from app.services import ticket_service
from app.services.ticket_service import MAX_PAGE, is_staff

router = APIRouter(tags=["tickets"])


def _run_after_commit(background: BackgroundTasks, actions) -> None:
    for action in actions:
        background.add_task(action)


@router.get("/api/tickets", operation_id="listTickets", response_model=schemas.TicketList)
def list_tickets(
    q: str | None = Query(default=None, max_length=100),
    status: TicketStatus | None = None,
    category: Category | None = None,
    created_from: date | None = None,
    created_to: date | None = None,
    page: int = Query(default=1, ge=1, le=MAX_PAGE),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    result = ticket_service.list_tickets(db, user, q, status, category, created_from, created_to, page)
    return schemas.TicketList(
        items=[schemas.Ticket.model_validate(t) for t in result.items],
        page=result.page,
        page_size=ticket_service.PAGE_SIZE,
        total=result.total,
    )


@router.post(
    "/api/tickets", operation_id="createTicket", status_code=201, response_model=schemas.Ticket
)
def create_ticket(
    body: schemas.TicketCreate,
    background: BackgroundTasks,
    ctx: AppContext = Depends(get_ctx),
    user: User = REQUESTER_ONLY,
    db: Session = Depends(get_db),
):
    ticket, after = ticket_service.create_ticket(ctx, db, user, body.title, body.body, body.category)
    _run_after_commit(background, after)
    return ticket


@router.get(
    "/api/tickets/{ticket_id}",
    operation_id="getTicket",
    response_model=schemas.TicketDetail,
    response_model_exclude_unset=True,
)
def get_ticket(
    ticket_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    ticket = ticket_service.get_ticket(db, user, ticket_id)
    base = schemas.Ticket.model_validate(ticket).model_dump()
    detail = schemas.TicketDetail(
        **base, comments=[schemas.Comment.model_validate(c) for c in ticket.comments]
    )
    if is_staff(user):  # 回答案は、担当者・管理者にだけ、含める（依頼者には、含めない。I3）
        detail.ai_drafts = [_draft(d) for d in ticket.ai_drafts]
    return detail


@router.patch(
    "/api/tickets/{ticket_id}/status", operation_id="changeTicketStatus",
    response_model=schemas.Ticket,
)
def change_status(
    ticket_id: int,
    body: schemas.StatusChange,
    background: BackgroundTasks,
    ctx: AppContext = Depends(get_ctx),
    user: User = STAFF_ONLY,
    db: Session = Depends(get_db),
):
    ticket, after = ticket_service.change_status(ctx, db, user, ticket_id, body.status)
    _run_after_commit(background, after)
    return ticket


@router.put(
    "/api/tickets/{ticket_id}/assignee", operation_id="assignTicket", response_model=schemas.Ticket
)
def assign_ticket(
    ticket_id: int,
    body: schemas.AssigneeChange,
    ctx: AppContext = Depends(get_ctx),
    user: User = STAFF_ONLY,
    db: Session = Depends(get_db),
):
    return ticket_service.assign_ticket(ctx, db, user, ticket_id, body.assignee_id)


@router.post(
    "/api/tickets/{ticket_id}/comments", operation_id="addComment", status_code=201,
    response_model=schemas.Comment,
)
def add_comment(
    ticket_id: int,
    body: schemas.CommentCreate,
    background: BackgroundTasks,
    ctx: AppContext = Depends(get_ctx),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    comment, after = ticket_service.add_comment(ctx, db, user, ticket_id, body.body)
    _run_after_commit(background, after)
    return comment


@router.post(
    "/api/tickets/{ticket_id}/attachments", operation_id="uploadAttachment", status_code=201,
    response_model=schemas.Attachment,
)
def upload_attachment(
    ticket_id: int,
    file: UploadFile = File(...),
    ctx: AppContext = Depends(get_ctx),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    data = file.file.read(ticket_service.MAX_ATTACHMENT_BYTES + 1)  # 上限 +1 バイトまで、読む
    return ticket_service.add_attachment(
        ctx, db, user, ticket_id, file.filename or "file", file.content_type or "", data
    )


def _draft(draft) -> schemas.AiDraft:
    ids = [int(x) for x in draft.similar_ticket_ids.split(",") if x]
    return schemas.AiDraft(
        id=draft.id, ticket_id=draft.ticket_id, draft_text=draft.draft_text,
        final_text=draft.final_text, approved_by=draft.approved_by,
        approved_at=draft.approved_at, similar_ticket_ids=ids,
        warnings=[w for w in draft.warnings.split(",") if w], created_at=draft.created_at,
    )
