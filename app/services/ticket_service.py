"""問い合わせ（処理詳細）。遷移の判断は、transitions.py の、表だけ。

規則:
- 依頼者は、自分の問い合わせだけ（他人のものは、404。存在を示さない）
- 状態の更新・コメント・監査ログは、同じトランザクション。通知は、コミット後
- クローズ済みへの、書き込みは、全て、409（決定 0022）
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from app.adapters.mail import MailMessage
from app.context import AppContext
from app.db import affected_rows
from app.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.models import (
    Attachment,
    Category,
    Comment,
    Role,
    Ticket,
    TicketStatus,
    User,
)
from app.services import audit
from app.transitions import (
    CLOSED,
    IN_PROGRESS,
    NEW,
    RESOLVED,
    require_not_closed,
    require_transition,
)

PAGE_SIZE = 20
MAX_PAGE = 500  # 10,000 件まで。深いページは、読み飛ばしで、遅くなる（決定 0041）
JST = timezone(timedelta(hours=9))
MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024
ATTACHMENT_SIGNATURES = {
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
    "application/pdf": b"%PDF-",
}
STAFF = (Role.AGENT.value, Role.ADMIN.value)

AfterCommit = Callable[[], None]


@dataclass
class Page:
    items: list[Ticket]
    page: int
    total: int


def is_staff(user: User) -> bool:
    return user.role in STAFF


def jst_day_start_utc(day: date) -> datetime:
    """日本時間の日付の、0 時を、UTC に直す（決定 0025）。"""
    return datetime(day.year, day.month, day.day, tzinfo=JST).astimezone(UTC)


def _load_visible(db: Session, user: User, ticket_id: int) -> Ticket:
    """見る権限のある、問い合わせ。なければ、404（他人の問い合わせも、存在を示さない）。"""
    ticket = db.get(Ticket, ticket_id)
    if ticket is None or (not is_staff(user) and ticket.requester_id != user.id):
        raise NotFound("問い合わせが、見つかりません")
    return ticket


def get_ticket(db: Session, user: User, ticket_id: int) -> Ticket:
    return _load_visible(db, user, ticket_id)


def create_ticket(
    ctx: AppContext, db: Session, user: User, title: str, body: str, category: Category
) -> tuple[Ticket, list[AfterCommit]]:
    """依頼者が、作成する（状態は、新規）。担当者全員へ、通知（コミット後）。"""
    if user.role != Role.REQUESTER.value:
        raise Forbidden()
    now = ctx.now()
    ticket = Ticket(
        title=title, body=body, category=category.value, status=NEW,
        requester_id=user.id, created_at=now, updated_at=now,
    )
    db.add(ticket)
    db.flush()
    audit.record(db, user, "create_ticket", "ticket", ticket.id)
    recipients = [
        a.email for a in db.scalars(
            select(User).where(User.role.in_(STAFF), User.active.is_(True))
        )
    ]
    db.commit()
    messages = [
        MailMessage(
            to, f"新しい問い合わせ #{ticket.id}",
            f"問い合わせ #{ticket.id}「{title}」が作成されました。画面で確認してください。",
        )
        for to in recipients
    ]
    return ticket, [_mail_sender(ctx, m) for m in messages]


def list_tickets(
    db: Session,
    user: User,
    q: str | None = None,
    status: TicketStatus | None = None,
    category: Category | None = None,
    created_from: date | None = None,
    created_to: date | None = None,
    page: int = 1,
) -> Page:
    """一覧・検索。依頼者は、自分のものだけ。1 ページ 20 件、新しい順（決定 0013）。"""
    conditions = []
    if not is_staff(user):
        conditions.append(Ticket.requester_id == user.id)
    if q:
        like = f"%{_escape_like(q)}%"
        conditions.append(or_(Ticket.title.like(like, escape="\\"), Ticket.body.like(like, escape="\\")))
    if status:
        conditions.append(Ticket.status == status.value)
    if category:
        conditions.append(Ticket.category == category.value)
    if created_from:
        conditions.append(Ticket.created_at >= jst_day_start_utc(created_from))
    if created_to:
        conditions.append(Ticket.created_at < jst_day_start_utc(created_to + timedelta(days=1)))

    where = and_(*conditions) if conditions else None
    total_stmt = select(func.count()).select_from(Ticket)
    items_stmt = select(Ticket).order_by(Ticket.created_at.desc(), Ticket.id.desc())
    if where is not None:
        total_stmt, items_stmt = total_stmt.where(where), items_stmt.where(where)
    total = db.scalar(total_stmt) or 0
    items = list(db.scalars(items_stmt.limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE)))
    return Page(items=items, page=page, total=total)


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _conditional_status_update(
    db: Session, ticket: Ticket, expected: str, new_values: dict
) -> None:
    """状態が、期待どおりの時だけ、更新する（競合で、破れない。決定 0018）。0 件なら、Conflict。"""
    result = db.execute(
        update(Ticket)
        .where(Ticket.id == ticket.id, Ticket.status == expected)
        .values(**new_values)
    )
    if affected_rows(result) != 1:
        db.rollback()
        raise Conflict("他の操作で、状態が、変わりました。最新の状態を、確認してください")
    db.refresh(ticket)


def change_status(
    ctx: AppContext, db: Session, user: User, ticket_id: int, new_status: TicketStatus
) -> tuple[Ticket, list[AfterCommit]]:
    """状態の変更（担当者・管理者）。許される遷移だけ。解決なら、依頼者へ通知（コミット後）。"""
    if not is_staff(user):
        raise Forbidden()
    ticket = _load_visible(db, user, ticket_id)
    require_not_closed(ticket.status)
    current, target = ticket.status, new_status.value
    require_transition(current, target, "changeTicketStatus")

    now = ctx.now()
    values: dict = {"status": target, "updated_at": now}
    if target == IN_PROGRESS and ticket.assignee_id is None:
        values["assignee_id"] = user.id  # 着手: 担当者が空なら、操作した本人
    if target == RESOLVED:
        values["resolved_at"] = now
    if current == RESOLVED and target == IN_PROGRESS:
        values["resolved_at"] = None  # 戻し: 解決日時を、空に
    if target == CLOSED:
        values["closed_at"] = now

    _conditional_status_update(db, ticket, current, values)
    audit.record(db, user, "change_status", "ticket", ticket.id)
    requester = db.get(User, ticket.requester_id)
    db.commit()

    after: list[AfterCommit] = []
    if target == RESOLVED and requester:
        after.append(_mail_sender(ctx, MailMessage(
            requester.email, f"問い合わせ #{ticket.id} が、解決になりました",
            f"問い合わせ #{ticket.id}「{ticket.title}」が、解決になりました。画面で確認してください。",
        )))
    return ticket, after


def assign_ticket(
    ctx: AppContext, db: Session, user: User, ticket_id: int, assignee_id: int
) -> Ticket:
    """担当者の割当。状態が「新規」なら、「対応中」になる。クローズ済みは、409。"""
    if not is_staff(user):
        raise Forbidden()
    ticket = _load_visible(db, user, ticket_id)
    require_not_closed(ticket.status)
    assignee = db.get(User, assignee_id)
    if assignee is None or assignee.role not in STAFF or not assignee.active:
        raise ValidationFailed(
            "担当者・管理者を、指定してください",
            [{"field": "assignee_id", "message": "担当者または管理者の、利用者を、指定してください"}],
        )
    now = ctx.now()
    values: dict = {"assignee_id": assignee.id, "updated_at": now}
    if ticket.status == NEW:
        require_transition(NEW, IN_PROGRESS, "assignTicket")
        values["status"] = IN_PROGRESS
    _conditional_status_update(db, ticket, ticket.status, values)
    audit.record(db, user, "assign", "ticket", ticket.id)
    db.commit()
    return ticket


def add_comment(
    ctx: AppContext, db: Session, user: User, ticket_id: int, body: str
) -> tuple[Comment, list[AfterCommit]]:
    """コメントの追加。解決済みの問い合わせへの、依頼者のコメントは、再依頼（決定 0016）。"""
    ticket = _load_visible(db, user, ticket_id)
    require_not_closed(ticket.status)
    now = ctx.now()
    comment = Comment(ticket_id=ticket.id, author_id=user.id, body=body, created_at=now)
    db.add(comment)
    after: list[AfterCommit] = []
    if ticket.status == RESOLVED and ticket.requester_id == user.id:
        require_transition(RESOLVED, IN_PROGRESS, "addComment")
        _conditional_status_update(
            db, ticket, RESOLVED,
            {"status": IN_PROGRESS, "resolved_at": None, "updated_at": now},
        )
        audit.record(db, user, "reopen", "ticket", ticket.id)
        assignee = db.get(User, ticket.assignee_id) if ticket.assignee_id else None
        if assignee:
            after.append(_mail_sender(ctx, MailMessage(
                assignee.email, f"問い合わせ #{ticket.id} の、再依頼",
                f"問い合わせ #{ticket.id}「{ticket.title}」に、再依頼がありました。",
            )))
    else:
        ticket.updated_at = now
    db.commit()
    db.refresh(comment)
    return comment, after


def add_attachment(
    ctx: AppContext, db: Session, user: User, ticket_id: int,
    filename: str, content_type: str, data: bytes,
) -> Attachment:
    """添付（png・jpg・pdf、5MB 以下）。申告の形式と、先頭の署名の、両方を確かめる。"""
    ticket = _load_visible(db, user, ticket_id)
    require_not_closed(ticket.status)
    fail = lambda msg: ValidationFailed(msg, [{"field": "file", "message": msg}])  # noqa: E731
    if content_type not in ATTACHMENT_SIGNATURES:
        raise fail("png・jpg・pdf だけ、添付できます")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise fail("5MB 以下の、ファイルだけ、添付できます")
    if not data.startswith(ATTACHMENT_SIGNATURES[content_type]):
        raise fail("ファイルの内容が、形式と、一致しません")

    directory = Path(ctx.settings.attachment_dir)
    directory.mkdir(parents=True, exist_ok=True)
    storage_key = uuid.uuid4().hex  # 元のファイル名は、保存先に、使わない（パスの操作を、防ぐ）
    (directory / storage_key).write_bytes(data)
    safe_name = Path(filename).name[:255] or "file"
    attachment = Attachment(
        ticket_id=ticket.id, filename=safe_name, content_type=content_type,
        size=len(data), storage_key=storage_key, uploaded_by=user.id, created_at=ctx.now(),
    )
    db.add(attachment)
    ticket.updated_at = ctx.now()
    db.commit()
    return attachment


def _mail_sender(ctx: AppContext, message: MailMessage) -> AfterCommit:
    """コミット後に、バックグラウンドで、送る処理（失敗しても、本体は、成功。再試行つき）。"""
    from app.adapters.mail import send_with_retry

    def run() -> None:
        send_with_retry(ctx.mail, message, ctx.settings.mail_retry_delays, ctx.sleeper)

    return run
