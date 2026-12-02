"""個人情報の、削除の請求への対応（NFR-PRV-001。セキュリティ編 第 10 章。脅威 T-14。決定 0052）。

削除の請求は、人が、受け付け、人が、承認する（AI・API には、任せない）。この処理は、運用コマンドからだけ、動く
（app/cli.py の anonymize-user。所有者の権限）。API には、置かない。

2 つの段階:
  - 本人の特定を、外す（既定）: メールアドレス・パスワードを、無効にする。アカウントは、使えなくなる
  - 内容も、消す（--redact-content）: 本人が書いた、件名・本文・コメント・回答案・添付を、伏せる・消す。
    業務の記録（件の存在・状態・日時）は、残す。**法的な保持の義務との、兼ね合いは、人が、判断する**

実行しても、バックアップの中には、残る。**復元した時は、台帳（運用の記録）の、請求を、再適用する**（reapply）。
台帳の行には、個人情報を、含めない（利用者の ID・範囲・承認者・請求の番号だけ）。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.errors import Conflict, NotFound
from app.models import AiDraft, Attachment, Comment, Role, Ticket, User
from app.services import audit

REDACTED = "[削除済み]"
ANONYMIZED_DOMAIN = "deleted.example.com"
UNUSABLE_HASH = "!"  # bcrypt の、どの入力とも、一致しない（ログインできない）


@dataclass
class PrivacyReport:
    user_id: int
    executed: bool
    already_anonymized: bool
    redact_content: bool
    tickets: int = 0
    comments: int = 0
    ai_drafts: int = 0
    attachments: int = 0

    def ledger_line(self, at: datetime, approved_by: str, request_ref: str) -> str:
        """台帳の 1 行（個人情報を、含めない）。復元の後の、再適用の、入力にもなる。"""
        scope = "content" if self.redact_content else "identity"
        return (
            f"LEDGER|{at:%Y-%m-%d}|user_id={self.user_id}|scope={scope}"
            f"|approved_by={approved_by}|request={request_ref}"
        )


def anonymized_email(user_id: int) -> str:
    return f"deleted-{user_id}@{ANONYMIZED_DOMAIN}"


def anonymize_user(
    db: Session, user_id: int, *, execute: bool, redact_content: bool,
    attachment_dir: str, now: datetime,
) -> PrivacyReport:
    """execute=False は、対象の件数を、数えるだけ（何も、変えない）。冪等（何度、実行しても、同じ）。"""
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("利用者が、見つかりません")
    already = user.email == anonymized_email(user.id)
    if execute and user.role == Role.ADMIN.value and user.active:
        others = db.scalar(
            select(func.count()).select_from(User).where(
                User.role == Role.ADMIN.value, User.active.is_(True), User.id != user.id
            )
        )
        if not others:
            raise Conflict(
                "最後の、有効な管理者は、匿名化できません（誰も、管理できなくなる）。先に、別の管理者を、作る"
            )

    report = PrivacyReport(user_id=user.id, executed=execute, already_anonymized=already, redact_content=redact_content)
    ticket_ids = list(db.scalars(select(Ticket.id).where(Ticket.requester_id == user.id)))
    report.tickets = len(ticket_ids)
    comment_ids = list(db.scalars(select(Comment.id).where(Comment.author_id == user.id)))
    report.comments = len(comment_ids)
    draft_ids = list(db.scalars(select(AiDraft.id).where(AiDraft.ticket_id.in_(ticket_ids)))) if ticket_ids else []
    report.ai_drafts = len(draft_ids)
    attachments = list(db.scalars(select(Attachment).where(Attachment.uploaded_by == user.id)))
    report.attachments = len(attachments)
    if not execute:
        return report

    user.email = anonymized_email(user.id)
    user.password_hash = UNUSABLE_HASH
    user.active = False  # 既存のトークンも、使えなくなる（毎回、有効かを、確認している）
    user.locked_until = None
    user.failed_login_count = 0
    if redact_content:
        if ticket_ids:
            db.execute(update(Ticket).where(Ticket.id.in_(ticket_ids)).values(title=REDACTED, body=REDACTED))
        if comment_ids:
            db.execute(update(Comment).where(Comment.id.in_(comment_ids)).values(body=REDACTED))
        if draft_ids:
            db.execute(update(AiDraft).where(AiDraft.id.in_(draft_ids)).values(draft_text=REDACTED))
            approved = AiDraft.final_text.is_not(None)
            db.execute(update(AiDraft).where(AiDraft.id.in_(draft_ids), approved).values(final_text=REDACTED))
        for attachment in attachments:
            (Path(attachment_dir) / attachment.storage_key).unlink(missing_ok=True)
            db.delete(attachment)
    audit.record(db, None, "anonymize_user", "user", user.id)  # 実行者が、空 ＝ システム（運用コマンド）
    db.commit()
    return report
