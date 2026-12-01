"""運用コマンド（機能一覧: REQ-ADM-002・自動クローズの手動実行）。

  python -m app.cli create-admin --email admin@example.com   （パスワードは、対話で入力）
  python -m app.cli auto-close

パスワードは、引数に、含めない（シェルの履歴・プロセス一覧に、残るため）。対話で入力する。
"""
from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import load_settings
from app.context import AppContext
from app.db import Base, make_engine, make_session_factory, utcnow
from app.errors import ValidationFailed
from app.main import build_ai, build_mail
from app.models import Role, User
from app.security import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, hash_password
from app.services.auth_service import normalize_email


class AdminAlreadyExists(Exception):
    pass


def create_admin(db: Session, email: str, password: str, rounds: int = 12) -> User:
    """最初の管理者を作る。管理者が既にいる時は、失敗する（既存の管理者を、乗っ取らない）。"""
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        raise ValidationFailed(
            f"パスワードは、{PASSWORD_MIN_LENGTH}〜{PASSWORD_MAX_LENGTH} 文字にしてください"
        )
    existing = db.scalar(select(func.count()).select_from(User).where(User.role == Role.ADMIN.value))
    if existing:
        raise AdminAlreadyExists("管理者が、既に、います")
    user = User(
        email=normalize_email(email),
        password_hash=hash_password(password, rounds),
        role=Role.ADMIN.value,
        active=True,
        created_at=utcnow(),
    )
    db.add(user)
    db.commit()
    return user


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    admin = sub.add_parser("create-admin", help="最初の管理者を作る（パスワードは、対話で入力）")
    admin.add_argument("--email", required=True)
    sub.add_parser("auto-close", help="自動クローズを、手動で実行")
    retention = sub.add_parser("retention-list", help="保持期間を過ぎた問い合わせを、一覧する（削除は、しない）")
    retention.add_argument("--limit", type=int, default=1000)
    args = parser.parse_args(argv)

    settings = load_settings()
    engine = make_engine(settings.database_url, settings)
    if settings.auto_create_tables:  # 本番は、表を、マイグレーションが、作る
        Base.metadata.create_all(engine)
    factory = make_session_factory(engine)

    if args.command == "create-admin":
        password = getpass.getpass("パスワード: ")
        if password != getpass.getpass("パスワード（確認）: "):
            print("パスワードが、一致しません", file=sys.stderr)
            return 2
        with factory() as db:
            try:
                create_admin(db, args.email, password, settings.bcrypt_rounds)
            except (AdminAlreadyExists, ValidationFailed) as exc:
                print(f"作成できません: {exc.args[0]}", file=sys.stderr)
                return 1
        print("管理者を作成しました")
        return 0

    if args.command == "auto-close":
        from app.jobs import auto_close

        ctx = AppContext(
            settings=settings, session_factory=factory, ai=build_ai(settings), mail=build_mail(settings)
        )
        print(f"クローズした件数: {auto_close(ctx)}")
        return 0
    if args.command == "retention-list":
        from app.services.retention_service import retention_candidates, retention_cutoff

        now = utcnow()
        with factory() as db:
            rows = retention_candidates(db, now, args.limit)
        # 件名・本文は、出さない（ID と日時だけ。個人情報を、画面・履歴に、残さない）
        boundary = f"{retention_cutoff(now):%Y-%m-%d}"
        print(f"保持期間の境界: {boundary}（これより前に、クローズ）。対象: {len(rows)} 件（上限 {args.limit}）")
        for t in rows:
            print(f"  問い合わせ #{t.id}  クローズ {t.closed_at:%Y-%m-%d}  カテゴリ {t.category}")
        print("削除は、人の承認の後に、手順書（docs/db/保持と削除.md）に従って、行う")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
