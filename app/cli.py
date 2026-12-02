"""運用コマンド（機能一覧: REQ-ADM-002・自動クローズの手動実行）。

  python -m app.cli create-admin --email admin@example.com   （パスワードは、対話で入力）
  python -m app.cli auto-close
  python -m app.cli audit-seal                 （監査ログの封印。鍵は、環境変数 AUDIT_CHAIN_KEY。決定 0048）
  python -m app.cli audit-verify [--expect-head 通し番号:ハッシュ]
  python -m app.cli ai-metrics [--since 30d]   （回答案の、採用率・編集量・警告の率。本文は、出さない）
  python -m app.cli anonymize-user --user-id N [--execute --approved-by 氏名 --request 請求番号 [--redact-content]]
  python -m app.cli reapply-ledger --file 台帳        （バックアップから復元した後に、削除の請求を、再適用）

パスワードは、引数に、含めない（シェルの履歴・プロセス一覧に、残るため）。対話で入力する。
"""
from __future__ import annotations

import argparse
import getpass
import os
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
from app.weak_values import password_weakness, secret_key_weakness


class AdminAlreadyExists(Exception):
    pass


def create_admin(db: Session, email: str, password: str, rounds: int = 12) -> User:
    """最初の管理者を作る。管理者が既にいる時は、失敗する（既存の管理者を、乗っ取らない）。"""
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        raise ValidationFailed(
            f"パスワードは、{PASSWORD_MIN_LENGTH}〜{PASSWORD_MAX_LENGTH} 文字にしてください"
        )
    if reason := password_weakness(password, email):  # 最も強い権限の、アカウント。推測されやすい値は、使えない
        raise ValidationFailed(f"このパスワードは、使えません: {reason}")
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


def _audit_key() -> str | None:
    """封印の鍵。環境変数だけから、読む（引数・設定ファイルに、置かない）。弱い・短い値は、拒否。"""
    key = os.environ.get("AUDIT_CHAIN_KEY", "")
    if len(key) < 32 or secret_key_weakness(key):
        print("AUDIT_CHAIN_KEY が、ない・短い・推測されやすい（32 文字以上のランダムな値）", file=sys.stderr)
        return None
    return key


def _audit_command(args: argparse.Namespace, factory) -> int:
    from app.services import audit_seal

    key = _audit_key()
    if key is None:
        return 2
    with factory() as db:
        if args.command == "audit-seal":
            sealed = audit_seal.seal(db, key)
            # この「head」を、DB の外に、記録する（末尾の行の、削除を、見つけるため）。
            # docs/security/監査ログの改ざん検知.md
            print(f"封印した件数: {sealed.sealed}")
            print(f"head={sealed.head_seq}:{sealed.head_hash}")
            return 0
        expect = None
        if args.expect_head:
            try:
                expect = audit_seal.parse_head(args.expect_head)
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
        result = audit_seal.verify(db, key, expect)
    print(f"封印済み: {result.sealed_count} 件。未封印: {result.unsealed_count} 件。")
    print(f"head={result.head_seq}:{result.head_hash}")
    for problem in result.problems:
        print(f"NG: {problem}")
    print("検証: " + ("OK" if result.ok else "NG（改ざんの可能性）"))
    return 0 if result.ok else 1


def _read_ledger(path: str) -> list[tuple[int, bool]]:
    """台帳の行（LEDGER|日付|user_id=N|scope=identity か content|…）から、利用者の ID と、範囲を、読む。"""
    entries: list[tuple[int, bool]] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.startswith("LEDGER|"):
                continue
            fields = dict(part.split("=", 1) for part in line.strip().split("|")[2:] if "=" in part)
            if "user_id" in fields:
                entries.append((int(fields["user_id"]), fields.get("scope") == "content"))
    return entries


def _privacy_command(args: argparse.Namespace, factory, settings) -> int:
    from app.errors import AppError
    from app.services import privacy_service

    now = utcnow()
    if args.command == "reapply-ledger":
        entries = _read_ledger(args.file)
        done = 0
        with factory() as db:
            for user_id, content in entries:
                try:
                    privacy_service.anonymize_user(
                        db, user_id, execute=True, redact_content=content,
                        attachment_dir=settings.attachment_dir, now=now,
                    )
                    done += 1
                except AppError as exc:
                    print(f"再適用できない: user_id={user_id}: {exc.message}", file=sys.stderr)
        print(f"台帳の {len(entries)} 件のうち、再適用: {done} 件")
        return 0 if done == len(entries) else 1

    if args.execute and not (args.approved_by and args.request):
        print("実行には、--approved-by（承認した人）と --request（請求の番号）が、必要です", file=sys.stderr)
        return 2
    with factory() as db:
        try:
            report = privacy_service.anonymize_user(
                db, args.user_id, execute=args.execute, redact_content=args.redact_content,
                attachment_dir=settings.attachment_dir, now=now,
            )
        except AppError as exc:
            print(f"できません: {exc.message}", file=sys.stderr)
            return 1
    scope = "本人の特定を外す＋内容も伏せる" if report.redact_content else "本人の特定を外す"
    print(("実行した" if report.executed else "確認だけ（何も変えていない）") + f"。対象の範囲: {scope}")
    print(
        f"  利用者 {report.user_id}。件: {report.tickets}、コメント: {report.comments}、"
        f"回答案: {report.ai_drafts}、添付: {report.attachments}"
    )
    if report.already_anonymized:
        print("  （この利用者は、既に、匿名化されている）")
    if report.executed:
        print("次の 1 行を、台帳（運用の記録。個人情報を含まない）に、追記する:")
        print(report.ledger_line(now, args.approved_by, args.request))
        print("バックアップの中には、残る。復元した時は、台帳を、再適用する（reapply-ledger）")
    else:
        print("実行するには、--execute --approved-by 氏名 --request 請求番号 を、付ける")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    admin = sub.add_parser("create-admin", help="最初の管理者を作る（パスワードは、対話で入力）")
    admin.add_argument("--email", required=True)
    sub.add_parser("auto-close", help="自動クローズを、手動で実行")
    retention = sub.add_parser("retention-list", help="保持期間を過ぎた問い合わせを、一覧する（削除は、しない）")
    retention.add_argument("--limit", type=int, default=1000)
    sub.add_parser("audit-seal", help="監査ログを、封印する（改ざんの検知。冪等）")
    verify_cmd = sub.add_parser("audit-verify", help="監査ログの封印を、検証する（不一致があれば、終了コード 1）")
    verify_cmd.add_argument("--expect-head", help="DB の外に、記録しておいた、先頭（通し番号:ハッシュ）")
    metrics_cmd = sub.add_parser("ai-metrics", help="回答案の、運用の評価（件数と割合だけ。本文は、出さない）")
    metrics_cmd.add_argument("--since", help="この期間だけ（例: 30d）")
    anon = sub.add_parser("anonymize-user", help="個人情報の削除の請求への対応（既定は、確認だけ。決定 0052）")
    anon.add_argument("--user-id", type=int, required=True)
    anon.add_argument("--execute", action="store_true", help="実行する（承認者と請求番号が、必要）")
    anon.add_argument("--approved-by", help="承認した人（台帳に、記録する）")
    anon.add_argument("--request", help="請求の番号（台帳に、記録する。氏名・連絡先は、書かない）")
    anon.add_argument(
        "--redact-content", action="store_true", help="本人が書いた、件名・本文・コメント・添付も、伏せる・消す"
    )
    reapply = sub.add_parser("reapply-ledger", help="台帳の、削除の請求を、再適用する（復元の後）")
    reapply.add_argument("--file", required=True)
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

    if args.command in ("audit-seal", "audit-verify"):
        return _audit_command(args, factory)
    if args.command == "ai-metrics":
        from datetime import timedelta

        from app.services import ai_metrics

        since = None
        if args.since:
            digits, unit = args.since[:-1], args.since[-1:]
            if not digits.isdigit() or unit not in ("d", "h"):
                print("期間は、30d・12h の形で、指定する", file=sys.stderr)
                return 2
            since = utcnow() - (timedelta(days=int(digits)) if unit == "d" else timedelta(hours=int(digits)))
        with factory() as db:
            print(ai_metrics.render(ai_metrics.compute(db, since)))
        return 0
    if args.command in ("anonymize-user", "reapply-ledger"):
        return _privacy_command(args, factory, settings)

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
