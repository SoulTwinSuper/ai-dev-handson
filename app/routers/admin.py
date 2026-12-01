"""管理（listUsers・updateUser・listAuditLogs・getTicketCounts）。管理者のみ。"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import schemas
from app.deps import ADMIN_ONLY, get_db
from app.models import User
from app.services import report_service, ticket_service, user_service
from app.services.ticket_service import MAX_PAGE

router = APIRouter(tags=["admin"])

@router.get("/api/users", operation_id="listUsers", response_model=list[schemas.User])
def list_users(admin: User = ADMIN_ONLY, db: Session = Depends(get_db)):
    return user_service.list_users(db, admin)


@router.patch("/api/users/{user_id}", operation_id="updateUser", response_model=schemas.User)
def update_user(
    user_id: int, body: schemas.UserUpdate, admin: User = ADMIN_ONLY, db: Session = Depends(get_db)
):
    return user_service.update_user(db, admin, user_id, body.role, body.active)


@router.get("/api/audit-logs", operation_id="listAuditLogs", response_model=schemas.AuditLogList)
def list_audit_logs(
    page: int = Query(default=1, ge=1, le=MAX_PAGE), admin: User = ADMIN_ONLY, db: Session = Depends(get_db)
):
    items, total = report_service.list_audit_logs(db, admin, page)
    return schemas.AuditLogList(
        items=[schemas.AuditLog.model_validate(i) for i in items],
        page=page, page_size=ticket_service.PAGE_SIZE, total=total,
    )


@router.get(
    "/api/reports/ticket-counts", operation_id="getTicketCounts",
    response_model=schemas.TicketCounts,
)
def get_ticket_counts(
    created_from: date, created_to: date, admin: User = ADMIN_ONLY, db: Session = Depends(get_db)
):
    return report_service.ticket_counts(db, admin, created_from, created_to)
