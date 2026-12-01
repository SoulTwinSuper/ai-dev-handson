"""集計（REQ-RPT-001）と、監査ログの閲覧（REQ-AUD-002）。管理者のみ。"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import Forbidden, ValidationFailed
from app.models import AuditLog, Category, Role, Ticket, TicketStatus, User
from app.services.ticket_service import PAGE_SIZE, jst_day_start_utc


def _require_admin(actor: User) -> None:
    if actor.role != Role.ADMIN.value:
        raise Forbidden()


def ticket_counts(db: Session, actor: User, created_from: date, created_to: date) -> dict:
    _require_admin(actor)
    if created_to < created_from:
        raise ValidationFailed(
            "期間が、正しくありません",
            [{"field": "created_to", "message": "終了日は、開始日以降にしてください"}],
        )
    start = jst_day_start_utc(created_from)
    end = jst_day_start_utc(created_to + timedelta(days=1))
    in_range = (Ticket.created_at >= start, Ticket.created_at < end)

    def grouped(column, universe):
        rows = db.execute(select(column, func.count()).where(*in_range).group_by(column)).all()
        counts: dict[str, int] = {str(k): int(n) for k, n in rows}
        return {key.value: int(counts.get(key.value, 0)) for key in universe}

    return {
        "by_status": grouped(Ticket.status, TicketStatus),
        "by_category": grouped(Ticket.category, Category),
    }


def list_audit_logs(db: Session, actor: User, page: int) -> tuple[list[AuditLog], int]:
    _require_admin(actor)
    total = db.scalar(select(func.count()).select_from(AuditLog)) or 0
    items = list(db.scalars(
        select(AuditLog).order_by(AuditLog.at.desc(), AuditLog.id.desc())
        .limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE)
    ))
    return items, total
