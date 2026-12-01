"""監査ログ（業務の記録）。追記のみ。パスワード・トークンは、含めない（REQ-AUD-001）。"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.db import utcnow
from app.models import AuditLog, User


def record(
    db: Session, actor: User | None, action: str, target_type: str, target_id: int
) -> AuditLog:
    """実行者が空（None）は、システムの実行（決定 0017）。コミットは、呼び出し側（同じトランザクション）。"""
    entry = AuditLog(
        actor_id=actor.id if actor else None,
        action=action,
        target_type=target_type,
        target_id=target_id,
        at=utcnow(),
    )
    db.add(entry)
    return entry
