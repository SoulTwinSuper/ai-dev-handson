"""データベースの構造を、最新にする（反映の前に、migrate サービスが、実行する。決定 0038）。

- 空のデータベース: 最初から、順に、適用する。
- **マイグレーション導入前に、モデルから作られた、既存のデータベース**（版の記録が、ない）:
  基準（0001）に、合わせてから、続きを、適用する（表が、既に、あるのに、0001 を、適用すると、失敗する）。
- 既に、最新: 何もしない。
- アプリ用の、データベース利用者（権限を、絞った、ロール）: 環境変数 APP_DB_USER・APP_DB_PASSWORD が、ある時、
  構造の変更の後に、作る・権限を、合わせる（冪等。決定 0049。app/db_roles.py）。この処理は、所有者の権限で、動く。

使い方: python -m app.migrate     （接続先は、環境変数 DATABASE_URL。所有者の権限）
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.db import normalize_url
from app.weak_values import secret_key_weakness

ROOT = Path(__file__).resolve().parent.parent
BASELINE = "0001"


def is_legacy(url: str) -> bool:
    """版の記録（alembic_version）が、ないのに、アプリの表が、既にある、データベース。"""
    engine = create_engine(normalize_url(url))
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    return "alembic_version" not in tables and "users" in tables


def migrate(url: str) -> str:
    """構造を、最新にする。戻り値: 行ったこと（ログ用）。"""
    os.environ["DATABASE_URL"] = url
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    legacy = is_legacy(url)
    if legacy:
        command.stamp(config, BASELINE)  # 構造は、変えず、「基準の状態」と、記録するだけ
    command.upgrade(config, "head")
    return "既存のデータベースを、基準に合わせて、最新にした" if legacy else "最新にした"


def main() -> int:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        print("DATABASE_URL が、設定されていません（値は、表示しません）", file=sys.stderr)
        return 2
    print(migrate(url))
    app_user = os.environ.get("APP_DB_USER", "")
    if app_user:
        from app.db_roles import apply_roles

        password = os.environ.get("APP_DB_PASSWORD", "")
        if len(password) < 16 or secret_key_weakness(password):
            print(
                "APP_DB_PASSWORD が、ない・短い・推測されやすい（16 文字以上のランダムな値。値は、表示しません）",
                file=sys.stderr,
            )
            return 2
        engine = create_engine(normalize_url(url))
        try:
            for line in apply_roles(engine, app_user, password):
                print(line)
        finally:
            engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
