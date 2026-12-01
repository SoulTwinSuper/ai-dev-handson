"""状態の遷移（docs/detail-design/状態遷移表.md が「正」。ここは、その、コード上の、1 か所）。

遷移の判断は、サービス層が、この表だけで行う（ルーター・画面・バッチに、散らさない）。
自動テストが、状態遷移表（文書）と、この表の一致を、確かめる。
"""
from __future__ import annotations

from dataclasses import dataclass

from app.errors import Conflict
from app.models import TicketStatus

NEW = TicketStatus.NEW.value
IN_PROGRESS = TicketStatus.IN_PROGRESS.value
RESOLVED = TicketStatus.RESOLVED.value
CLOSED = TicketStatus.CLOSED.value


@dataclass(frozen=True)
class Transition:
    current: str
    next: str
    operation: str


ALLOWED: tuple[Transition, ...] = (
    Transition(NEW, IN_PROGRESS, "assignTicket"),
    Transition(NEW, IN_PROGRESS, "changeTicketStatus"),
    Transition(IN_PROGRESS, RESOLVED, "changeTicketStatus"),
    Transition(IN_PROGRESS, RESOLVED, "approveAiDraft"),
    Transition(RESOLVED, CLOSED, "changeTicketStatus"),
    Transition(RESOLVED, CLOSED, "auto_close"),
    Transition(RESOLVED, IN_PROGRESS, "addComment"),
    Transition(RESOLVED, IN_PROGRESS, "changeTicketStatus"),
)


def is_allowed(current: str, nxt: str, operation: str) -> bool:
    return Transition(current, nxt, operation) in ALLOWED


def require_transition(current: str, nxt: str, operation: str) -> None:
    """許されない遷移は、Conflict（409）。状態は、変えない。"""
    if not is_allowed(current, nxt, operation):
        raise Conflict("この状態からは、その状態に、変更できません")


def require_not_closed(current: str) -> None:
    """クローズ済みへの、書き込みは、全て、拒否（決定 0022）。"""
    if current == CLOSED:
        raise Conflict("クローズ済みの問い合わせは、変更できません")
