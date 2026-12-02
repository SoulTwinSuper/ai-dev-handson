"""回答案（処理詳細: create_ai_draft・approve_ai_draft）。

- 作成: マスク → AI アダプタ（タイムアウト 30 秒）。失敗は、502。何も保存しない
- 承認: 条件付き更新で、二重実行を防ぐ（決定 0018）。コメント追加・状態・監査ログは、同じトランザクション
"""
from __future__ import annotations

import logging
import time

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.adapters.ai import AiAdapterError, AiRequest, mask_pii, validate_output
from app.adapters.mail import MailMessage
from app.ai_screen import HIDDEN_CHARS, sanitize_for_ai, screen_output, strip_hidden
from app.context import AppContext
from app.db import affected_rows
from app.errors import Conflict, Forbidden, NotFound, UpstreamFailed, ValidationFailed
from app.logging_setup import log_event
from app.models import AiDraft, Comment, Ticket, User
from app.services import audit
from app.services.ticket_service import AfterCommit, _mail_sender, is_staff
from app.transitions import CLOSED, IN_PROGRESS, RESOLVED, require_transition

MAX_SIMILAR = 3


def _similar_tickets(db: Session, ticket: Ticket) -> list[Ticket]:
    """類似の解決済み（同じカテゴリの、解決・クローズ済み）。新しい順に、最大 3 件。"""
    return list(db.scalars(
        select(Ticket)
        .where(
            Ticket.category == ticket.category,
            Ticket.status.in_([RESOLVED, CLOSED]),
            Ticket.id != ticket.id,
        )
        .order_by(Ticket.resolved_at.desc(), Ticket.id.desc())
        .limit(MAX_SIMILAR)
    ))


def create_ai_draft(ctx: AppContext, db: Session, user: User, ticket_id: int) -> AiDraft:
    if not is_staff(user):
        raise Forbidden()
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise NotFound("問い合わせが、見つかりません")

    similar = _similar_tickets(db, ticket)
    # 隠し文字（見えない命令）を、取り除いてから、マスクして、渡す（決定 0047）
    ticket_text, masked_a = mask_pii(sanitize_for_ai(f"{ticket.title}\n{ticket.body}"))
    answers: list[str] = []
    masked_b = False
    for s in similar:
        text, m = mask_pii(sanitize_for_ai(f"{s.title}\n{s.body}"))
        answers.append(text)
        masked_b = masked_b or m

    started = time.monotonic()
    try:
        # 外部呼び出しは、トランザクションの外（この時点で、書き込みは、まだ、ない）
        raw = ctx.ai.generate(AiRequest(ticket_text=ticket_text, similar_answers=answers))
        draft_text = validate_output(raw)
    except AiAdapterError as exc:
        log_event(
            logging.WARNING, "integration.call", if_id="IF-002", result="failed",
            exception=type(exc).__name__,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        raise UpstreamFailed("AI サービスに、接続できません。ご自身で、回答を入力してください") from exc

    # 出力を、信じない: 根拠の文に、ない URL・連絡先・隠し文字・命令の写しは、警告にする。隠し文字は、取り除く
    warnings = screen_output(draft_text, (f"{ticket.title}\n{ticket.body}", *answers))
    draft_text = strip_hidden(draft_text)
    draft = AiDraft(
        ticket_id=ticket.id,
        draft_text=draft_text,
        warnings=",".join(warnings),
        similar_ticket_ids=",".join(str(s.id) for s in similar),
        created_at=ctx.now(),
    )
    db.add(draft)
    db.commit()
    log_event(
        logging.INFO, "ai_draft.created", ticket_id=ticket.id, draft_id=draft.id,
        masked=masked_a or masked_b, warnings=",".join(warnings),
        duration_ms=int((time.monotonic() - started) * 1000),
    )
    return draft


def approve_ai_draft(
    ctx: AppContext, db: Session, user: User, draft_id: int, final_text: str,
    acknowledged_warnings: bool = False,
) -> tuple[AiDraft, list[AfterCommit]]:
    if not is_staff(user):
        raise Forbidden()
    draft = db.get(AiDraft, draft_id)
    if draft is None:
        raise NotFound("回答案が、見つかりません")
    ticket = db.get(Ticket, draft.ticket_id)
    if ticket is None:
        raise NotFound("問い合わせが、見つかりません")
    require_transition(ticket.status, RESOLVED, "approveAiDraft")  # 対応中のときだけ

    # 最終文の検査（人が、書き換えても、通る）。見えない文字は、送らない。警告は、確認の明示が、必要
    if HIDDEN_CHARS.search(final_text):
        raise ValidationFailed("見えない文字が、含まれています。取り除いてください", [
            {"field": "final_text", "message": "見えない文字（ゼロ幅・向きの制御）は、送れません"}])
    similar = [db.get(Ticket, int(i)) for i in draft.similar_ticket_ids.split(",") if i]
    sources = (f"{ticket.title}\n{ticket.body}", *(f"{t.title}\n{t.body}" for t in similar if t))
    final_warnings = screen_output(final_text, sources)
    if final_warnings and not acknowledged_warnings:
        raise ValidationFailed("警告を確認してください", [
            {"field": "acknowledged_warnings", "message": "警告: " + "、".join(final_warnings)}])

    now = ctx.now()
    # 未承認の時だけ、承認済みに（条件付き更新）。0 件なら、他の担当者が、先に承認した
    result = db.execute(
        update(AiDraft)
        .where(AiDraft.id == draft.id, AiDraft.approved_at.is_(None))
        .values(final_text=final_text, approved_by=user.id, approved_at=now)
    )
    if affected_rows(result) != 1:
        db.rollback()
        raise Conflict("この回答案は、既に、承認されています")

    db.add(Comment(ticket_id=ticket.id, author_id=user.id, body=final_text, created_at=now))
    state = db.execute(
        update(Ticket)
        .where(Ticket.id == ticket.id, Ticket.status == IN_PROGRESS)
        .values(status=RESOLVED, resolved_at=now, updated_at=now)
    )
    if affected_rows(state) != 1:
        db.rollback()
        raise Conflict("他の操作で、状態が、変わりました。最新の状態を、確認してください")
    audit.record(db, user, "approve_draft", "ai_draft", draft.id)
    requester = db.get(User, ticket.requester_id)
    db.commit()
    db.refresh(draft)

    edited = final_text.strip() != draft.draft_text.strip()
    log_event(
        logging.INFO, "ai_draft.approved", draft_id=draft.id, ticket_id=ticket.id, edited=edited,
        warnings=",".join(final_warnings),
    )
    after: list[AfterCommit] = []
    if requester:
        after.append(_mail_sender(ctx, MailMessage(
            requester.email, f"問い合わせ #{ticket.id} に、回答がありました",
            f"問い合わせ #{ticket.id}「{ticket.title}」に、回答がありました。画面で確認してください。",
        )))
    return draft, after
