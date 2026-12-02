"""データベースの、利用者（ロール）と、権限（NFR-SEC-007。セキュリティ編 第 7 章。脅威 T-11。決定 0049）。

  所有者（helpdesk）  : 構造の変更（マイグレーション）・バックアップ・封印。強い権限。人と、運用の処理だけが、使う
  アプリ（helpdesk_app）: API が、使う。**必要な表に、必要な操作だけ**。構造は、変えられない。監査ログは、追加と閲覧だけ

目的: API（外から、入力を、受ける部分）が、乗っ取られても、被害を、限る。
  - SQL の注入で、`DROP TABLE`・`ALTER`・`COPY ... PROGRAM` は、できない
  - 監査ログを、書き換え・削除できない（改ざんの検知 app/services/audit_seal.py と、あわせる）
  - 利用者・問い合わせの、削除は、できない（削除は、人の承認の後に、所有者の権限で、手順書に従って）

権限は、**表ごとに、明示する**（TABLE_GRANTS）。表を足すと、テストが、失敗し、権限を、決めさせる（既定は、拒否）。
適用は、冪等。マイグレーションの後に、毎回、実行する（python -m app.migrate が、行う）。
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

APP_ROLE_DEFAULT = "helpdesk_app"

# 表 → アプリに、許す操作。コードが、実際に、行う操作だけ（テストが、全ての業務を、この権限で、実行して、確かめる）
TABLE_GRANTS: dict[str, str] = {
    "users": "SELECT, INSERT, UPDATE",  # 削除しない（無効にする）
    "tickets": "SELECT, INSERT, UPDATE",  # 削除は、保持期間の後に、人の承認で、所有者が行う
    "comments": "SELECT, INSERT",  # 後から、直さない
    "ai_drafts": "SELECT, INSERT, UPDATE",  # 承認で、最終文を、書く
    "attachments": "SELECT, INSERT",
    "audit_logs": "SELECT, INSERT",  # 追記のみ。更新・削除は、与えない（封印は、所有者の権限の処理が行う）
}
# 権限を、与えない表（アプリは、存在を、知る必要がない）
NO_ACCESS = ("alembic_version",)


class RoleError(RuntimeError):
    pass


def _quote_ident(name: str) -> str:
    if not name.replace("_", "").isalnum():
        raise RoleError("ロール名は、英数字と、アンダースコアだけ")
    return '"' + name + '"'


def apply_roles(engine: Engine, app_role: str, app_password: str) -> list[str]:
    """アプリ用のロールを、作る（または、パスワードを、更新）し、権限を、表ごとに、合わせる。行ったことの一覧を、返す。"""
    if engine.dialect.name != "postgresql":
        raise RoleError("PostgreSQL だけ")
    role = _quote_ident(app_role)
    done: list[str] = []
    with engine.begin() as conn:
        exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :n"), {"n": app_role}).first()
        # パスワードは、format の %L で、安全に、引用する（DDL には、バインド変数が、使えない）
        if exists:
            stmt = conn.execute(
                text("SELECT format('ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L', "
                     "CAST(:n AS text), CAST(:p AS text))"), {"n": app_role, "p": app_password},
            ).scalar_one()
            done.append("ロールの、パスワードと属性を、更新")
        else:
            stmt = conn.execute(
                text("SELECT format('CREATE ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L', "
                     "CAST(:n AS text), CAST(:p AS text))"), {"n": app_role, "p": app_password},
            ).scalar_one()
            done.append("ロールを、作成")
        conn.execute(text(stmt))

        db_name = conn.execute(text("SELECT current_database()")).scalar_one()
        conn.execute(text(f'REVOKE ALL ON DATABASE "{db_name}" FROM PUBLIC'))
        conn.execute(text(f'GRANT CONNECT ON DATABASE "{db_name}" TO {role}'))
        conn.execute(text("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
        conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {role}"))

        present = {r[0] for r in conn.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"))}
        for table in sorted(present):
            conn.execute(text(f"REVOKE ALL ON TABLE {_quote_ident(table)} FROM {role}"))  # いったん、全て、外す
        for table, privileges in TABLE_GRANTS.items():
            if table in present:
                conn.execute(text(f"GRANT {privileges} ON TABLE {_quote_ident(table)} TO {role}"))
        conn.execute(text(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {role}"))
        conn.execute(text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}"))
        done.append(f"表の権限を、合わせた（{len([t for t in TABLE_GRANTS if t in present])} 表）")
        unknown = sorted(present - set(TABLE_GRANTS) - set(NO_ACCESS))
        if unknown:
            done.append("権限を決めていない表（アプリは、アクセスできない）: " + "、".join(unknown))
    return done
