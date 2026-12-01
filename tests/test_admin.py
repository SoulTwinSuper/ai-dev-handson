"""REQ-ADM-001・REQ-ADM-002・REQ-AUD-001・REQ-AUD-002・REQ-RPT-001 と、自動クローズ（REQ-TKT-008）の、受入基準。"""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.cli import AdminAlreadyExists, create_admin
from app.errors import ValidationFailed
from app.jobs import auto_close
from app.models import AuditLog, Ticket, User
from tests.conftest import PASSWORD


def set_status(env, staff, ticket_id, status):
    return env.client.patch(
        f"/api/tickets/{ticket_id}/status", json={"status": status}, headers=env.headers(staff)
    )


# --- REQ-ADM-001 ロールの変更と無効化 ---
def test_role_change_applies_from_the_next_request(env, requester, admin):
    assert env.client.get("/api/users", headers=env.headers(requester)).status_code == 403
    r = env.client.patch(f"/api/users/{requester['id']}", json={"role": "agent"}, headers=env.headers(admin))
    assert r.status_code == 200 and r.json()["role"] == "agent"
    assert env.client.get("/api/tickets", headers=env.headers(requester)).status_code == 200


def test_list_users_for_admin(env, requester, admin):
    users = env.client.get("/api/users", headers=env.headers(admin)).json()
    assert {u["id"] for u in users} == {requester["id"], admin["id"]}


def test_update_unknown_user_is_404_and_bad_role_is_422(env, admin):
    headers = env.headers(admin)
    assert env.client.patch("/api/users/99999", json={"active": False}, headers=headers).status_code == 404
    assert env.client.patch(f"/api/users/{admin['id']}", json={"role": "boss"}, headers=headers).status_code == 422


def test_last_admin_cannot_be_demoted_or_deactivated(env, admin):
    headers = env.headers(admin)
    r = env.client.patch(f"/api/users/{admin['id']}", json={"role": "agent"}, headers=headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "conflict"
    r = env.client.patch(f"/api/users/{admin['id']}", json={"active": False}, headers=headers)
    assert r.status_code == 409
    me = [u for u in env.client.get("/api/users", headers=headers).json() if u["id"] == admin["id"]][0]
    assert me["role"] == "admin" and me["active"] is True  # 状態は、変わらない


def test_an_admin_can_be_demoted_when_another_admin_exists(env, admin):
    second = env.create_user("admin", "second")
    r = env.client.patch(f"/api/users/{admin['id']}", json={"role": "agent"}, headers=env.headers(second))
    assert r.status_code == 200


def test_role_change_is_audited(env, requester, admin):
    env.client.patch(f"/api/users/{requester['id']}", json={"role": "agent"}, headers=env.headers(admin))
    logs = env.client.get("/api/audit-logs", headers=env.headers(admin)).json()["items"]
    assert any(i["action"] == "change_role" and i["target_id"] == requester["id"] for i in logs)


# --- REQ-ADM-002 最初の管理者の作成（運用コマンド）---
def test_create_admin_works_when_no_admin_exists_and_can_login(env):
    with env.ctx.session_factory() as db:
        create_admin(db, "First.Admin@Example.com", PASSWORD, rounds=4)
    r = env.client.post("/api/auth/login", json={"email": "first.admin@example.com", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["role"] == "admin"


def test_create_admin_fails_when_an_admin_already_exists(env, admin):
    with env.ctx.session_factory() as db:
        with pytest.raises(AdminAlreadyExists):
            create_admin(db, "another@example.com", PASSWORD, rounds=4)
        assert db.scalar(select(User).where(User.email == "another@example.com")) is None


def test_create_admin_rejects_weak_passwords(env):
    with env.ctx.session_factory() as db:
        with pytest.raises(ValidationFailed):
            create_admin(db, "a@example.com", "short", rounds=4)


def test_cli_does_not_accept_the_password_as_an_argument():
    from app.cli import main

    with pytest.raises(SystemExit):
        main(["create-admin", "--email", "a@example.com", "--password", "secret-secret-1"])


# --- REQ-AUD-001・REQ-AUD-002 監査ログ ---
def test_audit_log_has_actor_time_action_and_target_and_no_secrets(env, requester, agent, admin):
    t = env.create_ticket(requester)
    set_status(env, agent, t["id"], "in_progress")
    items = env.client.get("/api/audit-logs", headers=env.headers(admin)).json()["items"]
    entry = next(i for i in items if i["action"] == "change_status")
    assert set(entry) == {"id", "actor_id", "action", "target_type", "target_id", "at"}
    assert entry["actor_id"] == agent["id"] and entry["target_id"] == t["id"]
    flat = str(items)
    assert PASSWORD not in flat and "password" not in flat and "token" not in flat


def test_audit_log_is_newest_first_and_admin_only(env, requester, agent, admin):
    for _ in range(3):
        env.clock.advance(seconds=1)
        env.create_ticket(requester)
    items = env.client.get("/api/audit-logs", headers=env.headers(admin)).json()["items"]
    assert [i["at"] for i in items] == sorted((i["at"] for i in items), reverse=True)
    assert env.client.get("/api/audit-logs", headers=env.headers(agent)).status_code == 403


def test_audit_log_cannot_be_changed_or_deleted_through_the_api(env, admin):
    headers = env.headers(admin)
    for method in ("put", "patch", "delete", "post"):
        assert getattr(env.client, method)("/api/audit-logs", headers=headers).status_code in (404, 405)


# --- REQ-RPT-001 集計 ---
def test_counts_by_status_and_category_within_the_period(env, requester, agent, admin):
    env.clock.current = datetime(2026, 3, 15, 1, 0, tzinfo=UTC)  # 日本時間 3/15 10:00
    a = env.create_ticket(requester, category="account")
    env.create_ticket(requester, category="device")
    set_status(env, agent, a["id"], "in_progress")
    env.clock.current = datetime(2026, 3, 20, 1, 0, tzinfo=UTC)
    env.create_ticket(requester, category="account")  # 期間の外
    r = env.client.get(
        "/api/reports/ticket-counts?created_from=2026-03-15&created_to=2026-03-15", headers=env.headers(admin)
    )
    assert r.status_code == 200
    body = r.json()
    assert body["by_status"] == {"new": 1, "in_progress": 1, "resolved": 0, "closed": 0}
    assert body["by_category"] == {"account": 1, "device": 1, "application": 0, "other": 0}


def test_counts_require_a_valid_period_and_admin(env, agent, admin):
    url = "/api/reports/ticket-counts?created_from=2026-03-16&created_to=2026-03-15"
    assert env.client.get(url, headers=env.headers(admin)).status_code == 422
    assert env.client.get("/api/reports/ticket-counts", headers=env.headers(admin)).status_code == 422
    ok = "/api/reports/ticket-counts?created_from=2026-03-15&created_to=2026-03-15"
    assert env.client.get(ok, headers=env.headers(agent)).status_code == 403


# --- REQ-TKT-008 自動クローズ（バッチ。決定 0015・0017）---
def resolved_ticket(env, requester, agent):
    t = env.create_ticket(requester)
    set_status(env, agent, t["id"], "in_progress")
    set_status(env, agent, t["id"], "resolved")
    return t["id"]


def ticket_row(env, ticket_id):
    with env.ctx.session_factory() as db:
        return db.get(Ticket, ticket_id)


def test_auto_close_closes_only_tickets_resolved_7_days_ago_or_more(env, requester, agent):
    old = resolved_ticket(env, requester, agent)
    env.clock.advance(days=6, hours=23)
    young = resolved_ticket(env, requester, agent)
    env.clock.advance(hours=1)  # old は、ちょうど 7 日。young は、1 時間
    assert auto_close(env.ctx) == 1
    assert ticket_row(env, old).status == "closed" and ticket_row(env, old).closed_at is not None
    assert ticket_row(env, young).status == "resolved"


def test_auto_close_is_idempotent(env, requester, agent):
    resolved_ticket(env, requester, agent)
    env.clock.advance(days=8)
    assert auto_close(env.ctx) == 1
    assert auto_close(env.ctx) == 0  # 再実行しても、同じ結果


def test_reopened_ticket_is_not_auto_closed(env, requester, agent):
    tid = resolved_ticket(env, requester, agent)
    env.clock.advance(days=3)
    env.client.post(f"/api/tickets/{tid}/comments", json={"body": "まだです"}, headers=env.headers(requester))
    env.clock.advance(days=10)
    assert auto_close(env.ctx) == 0
    row = ticket_row(env, tid)
    assert row.status == "in_progress" and row.resolved_at is None  # 再依頼で、解決日時は、空


def test_auto_close_writes_system_audit_without_actor(env, requester, agent):
    tid = resolved_ticket(env, requester, agent)
    env.clock.advance(days=8)
    auto_close(env.ctx)
    with env.ctx.session_factory() as db:
        entry = db.scalar(select(AuditLog).where(AuditLog.action == "system_auto_close"))
        assert entry.actor_id is None and entry.target_id == tid


def test_audit_log_api_shows_system_actor_as_null(env, requester, agent, admin):
    resolved_ticket(env, requester, agent)
    env.clock.advance(days=8)
    auto_close(env.ctx)
    items = env.client.get("/api/audit-logs", headers=env.headers(admin)).json()["items"]
    assert next(i for i in items if i["action"] == "system_auto_close")["actor_id"] is None


def test_auto_close_handles_many_tickets(env, requester, agent):
    ids = [resolved_ticket(env, requester, agent) for _ in range(30)]
    env.clock.advance(days=8)
    assert auto_close(env.ctx) == 30
    assert all(ticket_row(env, i).status == "closed" for i in ids)
    assert timedelta(0) == timedelta(0)


def test_auto_close_boundary_is_exactly_7_days(env, requester, agent):
    """境界値: 解決から 6 日 23 時間 59 分では、閉じない。ちょうど 7 日で、閉じる（REQ-TKT-008）。"""
    tid = resolved_ticket(env, requester, agent)
    env.clock.advance(days=6, hours=23, minutes=59)
    assert auto_close(env.ctx) == 0 and ticket_row(env, tid).status == "resolved"
    env.clock.advance(minutes=1)
    assert auto_close(env.ctx) == 1 and ticket_row(env, tid).status == "closed"
