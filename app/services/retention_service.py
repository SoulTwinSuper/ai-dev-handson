"""データの保持（NFR-DATA-001・決定 0005）: クローズから 3 年を過ぎた問い合わせを、削除の対象として、一覧する。

**一覧するだけ。削除は、しない**（削除の実行は、人が承認。手順: docs/db/保持と削除.md）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Ticket, TicketStatus

RETENTION_YEARS = 3


def retention_cutoff(now: datetime, years: int = RETENTION_YEARS) -> datetime:
    """保持期間の境界（now の、years 年前の、同じ日時）。2 月 29 日は、2 月 28 日に、寄せる。"""
    try:
        return now.replace(year=now.year - years)
    except ValueError:
        return now.replace(year=now.year - years, day=28)


def retention_candidates(db: Session, now: datetime, limit: int | None = None) -> list[Ticket]:
    """クローズから、保持期間を過ぎた問い合わせ（古い順）。"""
    statement = (
        select(Ticket)
        .where(Ticket.status == TicketStatus.CLOSED.value, Ticket.closed_at < retention_cutoff(now))
        .order_by(Ticket.closed_at, Ticket.id)
    )
    if limit is not None:
        statement = statement.limit(limit)
    return list(db.scalars(statement))
