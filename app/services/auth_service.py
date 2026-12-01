"""認証（処理詳細: register_user・authenticate）。"""
from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.context import LOCK_MINUTES, MAX_FAILED_LOGINS, AppContext
from app.errors import Conflict, TooManyAttempts, Unauthorized
from app.logging_setup import log_event
from app.models import Role, User
from app.security import create_token, hash_password, verify_password

_DUMMY_HASH = hash_password("dummy-password-for-timing", rounds=4)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def register_user(ctx: AppContext, db: Session, email: str, password: str) -> User:
    """利用者を、依頼者として、登録する。メールの一意は、DB の一意制約で、守る（競合でも、破れない）。"""
    email = normalize_email(email)
    user = User(
        email=email,
        password_hash=hash_password(password, ctx.settings.bcrypt_rounds),
        role=Role.REQUESTER.value,
        active=True,
        created_at=ctx.now(),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("そのメールアドレスは、既に、登録されています") from exc
    return user


def authenticate(ctx: AppContext, db: Session, email: str, password: str) -> tuple[str, str]:
    """ログイン。利用者の有無・無効・不一致は、同じ応答（401）。連続失敗は、ロック（429）。

    戻り値: (トークン, ロール)
    """
    email = normalize_email(email)
    now = ctx.now()
    user = db.scalar(select(User).where(User.email == email))

    if user is None:
        remaining = ctx.attempts.locked_seconds(email, now)
        if remaining:
            raise TooManyAttempts(remaining)
        verify_password(password, _DUMMY_HASH)  # 時間の差で、利用者の有無を、探られない
        ctx.attempts.record_failure(email, now)
        log_event(logging.WARNING, "auth.login_failed")
        raise Unauthorized()

    if user.locked_until and user.locked_until > now:
        raise TooManyAttempts(int((user.locked_until - now).total_seconds()) + 1)

    if not user.active or not verify_password(password, user.password_hash):
        user.failed_login_count += 1
        locked = user.failed_login_count >= MAX_FAILED_LOGINS
        if locked:
            user.locked_until = now + timedelta(minutes=LOCK_MINUTES)
            user.failed_login_count = 0
        db.commit()
        log_event(logging.WARNING, "auth.login_failed", user_id=user.id)
        if locked:
            log_event(logging.WARNING, "auth.locked", user_id=user.id)
        raise Unauthorized()

    user.failed_login_count = 0
    user.locked_until = None
    db.commit()
    ctx.attempts.clear(email)
    token = create_token(user.id, ctx.settings.secret_key, ctx.settings.token_ttl_seconds)
    return token, user.role
