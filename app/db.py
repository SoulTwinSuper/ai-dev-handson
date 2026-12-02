"""データベース（SQLAlchemy）。日時は、UTC で保持する（論理 ER）。"""
from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import DateTime, create_engine
from sqlalchemy.engine import CursorResult, Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator

if TYPE_CHECKING:
    from app.config import Settings


class Base(DeclarativeBase):
    pass


class UtcDateTime(TypeDecorator):
    """UTC の日時。保存は、タイムゾーンなしの UTC。取り出すと、UTC のタイムゾーンつき。"""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("タイムゾーンのない日時は、保存できない（UTC で渡す）")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect):
        return None if value is None else value.replace(tzinfo=UTC)


def utcnow() -> datetime:
    return datetime.now(UTC)


def normalize_url(url: str) -> str:
    """`postgresql://` を、psycopg（版 3）の書き方にする。"""
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def make_engine(url: str, settings: Settings | None = None) -> Engine:
    """データベースの接続。PostgreSQL は、接続の数・時間の上限を、設定する（決定 0042）。"""
    url = normalize_url(url)
    if url.startswith("sqlite"):
        kwargs: dict = {"connect_args": {"check_same_thread": False}}
        if ":memory:" in url or url in ("sqlite://", "sqlite:///"):
            kwargs["poolclass"] = StaticPool
        return create_engine(url, **kwargs)
    kwargs = {"pool_pre_ping": True}
    if settings is not None:
        kwargs.update(
            pool_size=settings.db_pool_size, max_overflow=settings.db_max_overflow,
            pool_timeout=settings.db_pool_timeout_seconds,
            # 接続ごとに、実行時間・ロック待ち・放置の上限を、サーバー側で、設定する
            # （暴走した問い合わせが、他を、巻き込まない）
            # 接続を、確立できない時（相手が、応答しない）に、待ち続けない（使える状態の確認が、固まらない）
            connect_args={"connect_timeout": 5, "options": (
                f"-c statement_timeout={settings.db_statement_timeout_ms} "
                f"-c lock_timeout={settings.db_lock_timeout_ms} "
                f"-c idle_in_transaction_session_timeout={settings.db_idle_in_transaction_timeout_ms}"
            )},
        )
    return create_engine(url, **kwargs)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """1 リクエスト 1 セッション。例外なら、巻き戻す（部分的な更新を、残さない）。"""
    db = factory()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def affected_rows(result: Any) -> int:
    """UPDATE・DELETE の、更新件数。条件付き更新で、「他の人が先に更新した（0 件）」を、見分ける（決定 0018）。"""
    return cast(CursorResult[Any], result).rowcount
