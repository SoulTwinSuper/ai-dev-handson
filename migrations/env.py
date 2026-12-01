"""マイグレーションの実行環境。接続先は、環境変数 DATABASE_URL（アプリと同じ）。PostgreSQL 専用（決定 0038）。"""
import os

from alembic import context
from sqlalchemy import create_engine, pool

import app.models  # noqa: F401  （表の定義を、読み込む）
from app.db import Base, normalize_url

target_metadata = Base.metadata


def database_url() -> str:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        raise SystemExit("DATABASE_URL が、設定されていません（接続先。値は、表示しません）")
    url = normalize_url(url)
    if not url.startswith("postgresql"):
        raise SystemExit("マイグレーションは、PostgreSQL 専用です（SQLite は、モデルから、直接作ります）")
    return url


def include_object(obj, name, type_, reflected, compare_to):
    # 全文検索の索引（pg_trgm）は、PostgreSQL の機能で、モデルには、書かない。マイグレーションだけで、管理（決定 0040）
    return not (type_ == "index" and name and name.startswith("ix_trgm_"))


def run_migrations_online() -> None:
    engine = create_engine(database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        # 構造の変更が、他の長い取引の後ろで、待ち続け、後から来た全ての書き込みを、止めない（ロックの待ちの上限）
        connection.exec_driver_sql("SET lock_timeout = '10s'")
        connection.commit()
        context.configure(
            connection=connection, target_metadata=target_metadata, compare_type=True,
            include_object=include_object, transaction_per_migration=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("オフラインのモードは、使いません")
run_migrations_online()
