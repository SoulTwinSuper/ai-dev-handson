"""バッチ（REQ-TKT-008。機能一覧・処理詳細: auto_close）。冪等（再実行しても、同じ結果）。"""
from __future__ import annotations

import logging
import time
from datetime import timedelta

from sqlalchemy import select, update

from app.context import AppContext
from app.logging_setup import log_event
from app.models import Ticket
from app.services import audit
from app.transitions import CLOSED, RESOLVED, is_allowed

AUTO_CLOSE_DAYS = 7
TIME_BUDGET_SECONDS = 600  # 枠は 10 分。超えたら、警告


def auto_close(ctx: AppContext) -> int:
    """解決から 7 日以上の問い合わせを、クローズにする。クローズした件数を、返す。"""
    if not is_allowed(RESOLVED, CLOSED, "auto_close"):  # 遷移表との、一致（判断は、1 か所）
        raise RuntimeError("状態遷移表に、自動クローズの遷移がない")
    started = time.monotonic()
    log_event(logging.INFO, "job.started", job="auto_close")
    now = ctx.now()
    threshold = now - timedelta(days=AUTO_CLOSE_DAYS)
    closed = 0
    with ctx.session_factory() as db:
        ids = list(db.scalars(
            select(Ticket.id).where(Ticket.status == RESOLVED, Ticket.resolved_at <= threshold)
        ))
        for ticket_id in ids:
            # 条件付き更新（バッチの途中で、再依頼されたものは、対象外になる。再実行しても、同じ）
            result = db.execute(
                update(Ticket)
                .where(
                    Ticket.id == ticket_id,
                    Ticket.status == RESOLVED,
                    Ticket.resolved_at <= threshold,
                )
                .values(status=CLOSED, closed_at=now, updated_at=now)
            )
            if result.rowcount == 1:
                audit.record(db, None, "system_auto_close", "ticket", ticket_id)
                closed += 1
        db.commit()
    duration = time.monotonic() - started
    log_event(
        logging.WARNING if duration > TIME_BUDGET_SECONDS else logging.INFO,
        "job.finished", job="auto_close", count=closed, duration_ms=int(duration * 1000),
    )
    return closed
