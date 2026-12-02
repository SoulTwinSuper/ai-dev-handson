"""依存（認証・ロール・DB セッション）。ロールの判断は、ここ（API）で、一元化（決定 0007）。"""
from __future__ import annotations

from collections.abc import Callable, Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.context import AppContext
from app.db import session_scope
from app.errors import Forbidden, Unauthorized
from app.models import Role, User
from app.security import decode_token


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def get_db(ctx: AppContext = Depends(get_ctx)) -> Iterator[Session]:
    yield from session_scope(ctx.session_factory)


def current_user(
    request: Request, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)
) -> User:
    """トークンの利用者。無効化された利用者は、既存のトークンも、使えない（REQ-ADM-001）。"""
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise Unauthorized()
    user = db.get(User, decode_token(token, (ctx.settings.secret_key, *ctx.settings.secret_key_previous)))
    if user is None or not user.active:
        raise Unauthorized()
    return user


def require_roles(*roles: str) -> Callable[[User], User]:
    def dependency(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise Forbidden()
        return user

    return dependency


# 引数の既定値に、そのまま書ける、共有の依存（ロールの判断は、API で、一元化）
REQUESTER_ONLY = Depends(require_roles(Role.REQUESTER.value))
STAFF_ONLY = Depends(require_roles(Role.AGENT.value, Role.ADMIN.value))
ADMIN_ONLY = Depends(require_roles(Role.ADMIN.value))
