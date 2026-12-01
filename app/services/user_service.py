"""利用者の管理（処理詳細: update_user）。最後の管理者を、守る（不変条件 I5）。"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import Conflict, Forbidden, NotFound
from app.models import Role, User
from app.services import audit


def list_users(db: Session, actor: User) -> list[User]:
    if actor.role != Role.ADMIN.value:
        raise Forbidden()
    return list(db.scalars(select(User).order_by(User.id)))


def update_user(
    db: Session, actor: User, user_id: int, role: Role | None, active: bool | None
) -> User:
    """ロールの変更・無効化。有効な管理者が、0 人になる変更は、409。"""
    if actor.role != Role.ADMIN.value:
        raise Forbidden()
    # 有効な管理者の行を、ロックして取得する（他の操作は、待つ。PostgreSQL では FOR UPDATE）
    admins = list(db.scalars(
        select(User).where(User.role == Role.ADMIN.value, User.active.is_(True)).with_for_update()
    ))
    target = db.get(User, user_id)
    if target is None:
        db.rollback()
        raise NotFound("利用者が、見つかりません")

    new_role = role.value if role else target.role
    new_active = target.active if active is None else active
    remaining = [a for a in admins if a.id != target.id]
    if new_role == Role.ADMIN.value and new_active:
        remaining.append(target)
    if not remaining:
        db.rollback()
        raise Conflict("最後の管理者は、降格・無効化できません")

    changed = new_role != target.role or new_active != target.active
    target.role, target.active = new_role, new_active
    if changed:
        audit.record(db, actor, "change_role", "user", target.id)
    db.commit()
    return target
