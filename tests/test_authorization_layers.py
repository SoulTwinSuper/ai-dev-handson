"""権限の確認の、2 つ目の層（業務の処理。決定 0033）の検査。

入口（依存）が、先に、止めるため、API 経由のテストでは、2 つ目の層は、実行されない（カバレッジで、判明）。
片方の層が、抜けても、事故にならないように、業務の処理を、直接、呼んで、確かめる。
"""
from datetime import date

import pytest

from app.errors import Forbidden
from app.models import TicketStatus, User
from app.services import ai_service, report_service, ticket_service, user_service


def load(env, record) -> User:
    with env.ctx.session_factory() as db:
        user = db.get(User, record["id"])
        db.expunge(user)
        return user


def test_create_ticket_refuses_staff_even_when_called_directly(env, agent):
    with env.ctx.session_factory() as db, pytest.raises(Forbidden):
        ticket_service.create_ticket(env.ctx, db, load(env, agent), "件名", "本文", ticket_service.Category.OTHER)


@pytest.mark.parametrize("operation", ["change_status", "assign_ticket", "create_ai_draft", "approve_ai_draft"])
def test_staff_operations_refuse_requesters_even_when_called_directly(env, requester, operation):
    t = env.create_ticket(requester)
    user = load(env, requester)
    calls = {
        "change_status": lambda db: ticket_service.change_status(env.ctx, db, user, t["id"], TicketStatus.IN_PROGRESS),
        "assign_ticket": lambda db: ticket_service.assign_ticket(env.ctx, db, user, t["id"], user.id),
        "create_ai_draft": lambda db: ai_service.create_ai_draft(env.ctx, db, user, t["id"]),
        "approve_ai_draft": lambda db: ai_service.approve_ai_draft(env.ctx, db, user, 1, "文"),
    }
    with env.ctx.session_factory() as db, pytest.raises(Forbidden):
        calls[operation](db)


@pytest.mark.parametrize("role", ["requester", "agent"])
@pytest.mark.parametrize("operation", ["list_users", "update_user", "ticket_counts", "list_audit_logs"])
def test_admin_operations_refuse_everyone_else_even_when_called_directly(env, role, operation):
    user = load(env, env.create_user(role))
    calls = {
        "list_users": lambda db: user_service.list_users(db, user),
        "update_user": lambda db: user_service.update_user(db, user, user.id, None, False),
        "ticket_counts": lambda db: report_service.ticket_counts(db, user, date(2026, 1, 1), date(2026, 1, 2)),
        "list_audit_logs": lambda db: report_service.list_audit_logs(db, user, 1),
    }
    with env.ctx.session_factory() as db, pytest.raises(Forbidden):
        calls[operation](db)
