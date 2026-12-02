"""データベースの、利用者と権限（NFR-SEC-007。セキュリティ編 第 7 章。脅威 T-11。決定 0049）の検査。PostgreSQL が必要。

「権限を、絞った」と、言うだけでなく、(1) その権限で、業務が、全て、動く (2) 動いてはいけない操作が、拒否される、の両方を、確かめる。
"""
from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.adapters.ai import MockAiAdapter
from app.db import normalize_url
from app.db_roles import NO_ACCESS, TABLE_GRANTS, RoleError, apply_roles
from app.main import create_app
from app.models import Base
from tests.conftest import PASSWORD, FakeClock, RecordingMail, make_settings

APP_ROLE = "helpdesk_app_t"
APP_PASSWORD = "p7Wq9Zr2Lx5Nc8Vb3Hd6"


def test_every_table_has_an_explicit_decision_about_app_access():
    """表を足したら、アプリの権限を、決める（既定は、拒否）。決め忘れを、テストが、止める。"""
    decided = set(TABLE_GRANTS) | set(NO_ACCESS)
    assert {t.name for t in Base.metadata.sorted_tables} <= decided


def test_audit_logs_are_append_only_and_nothing_is_deleted_by_the_app():
    assert TABLE_GRANTS["audit_logs"] == "SELECT, INSERT"
    assert all("DELETE" not in p and "TRUNCATE" not in p for p in TABLE_GRANTS.values())
    assert all(p.startswith("SELECT") for p in TABLE_GRANTS.values())


@pytest.fixture
def stack(monkeypatch):
    """所有者で、マイグレーション → 権限の適用 → アプリ用の、接続。専用の、空のデータベース。"""
    from alembic import command
    from alembic.config import Config

    from app.migrate import ROOT

    base = normalize_url(os.environ["TEST_DATABASE_URL"])
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    name = f"roles_{uuid.uuid4().hex[:10]}"
    with admin.connect() as conn:
        conn.execute(text(f"CREATE DATABASE {name}"))
    prefix = base.rsplit("/", 1)[0]
    owner_url = f"{prefix}/{name}"
    monkeypatch.setenv("DATABASE_URL", owner_url)
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    owner = create_engine(owner_url)
    apply_roles(owner, APP_ROLE, APP_PASSWORD)
    # アプリは、役割ごとの、接続（資格は、ロール名で、区別。テストの PostgreSQL は、信頼認証のため、パスワードは、検査されない）
    scheme_host = prefix.split("://", 1)
    app_url = f"{scheme_host[0]}://{APP_ROLE}:{APP_PASSWORD}@{scheme_host[1].split('@')[-1]}/{name}"
    app_engine = create_engine(app_url)
    yield owner, app_engine, app_url
    app_engine.dispose()
    owner.dispose()
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        conn.execute(text(f"DROP ROLE IF EXISTS {APP_ROLE}"))
    admin.dispose()


@pytest.mark.postgres
def test_role_has_no_dangerous_attributes(stack):
    owner, _, _ = stack
    with owner.connect() as conn:
        row = conn.execute(text(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolcanlogin FROM pg_roles WHERE rolname = :n"
        ), {"n": APP_ROLE}).one()
    assert tuple(row) == (False, False, False, True)


@pytest.mark.postgres
def test_password_is_stored_as_a_scram_hash_and_rotates(stack):
    owner, _, _ = stack
    with owner.connect() as conn:
        first = conn.execute(text("SELECT rolpassword FROM pg_authid WHERE rolname = :n"), {"n": APP_ROLE}).scalar_one()
    assert first.startswith("SCRAM-SHA-256$") and APP_PASSWORD not in first
    apply_roles(owner, APP_ROLE, "n3Kd8Fq1Zw6Pj4Rt9Xc2")  # 更新（ローテーション）。冪等
    with owner.connect() as conn:
        second = conn.execute(text("SELECT rolpassword FROM pg_authid WHERE rolname = :n"), {"n": APP_ROLE}).scalar_one()
    assert second != first


@pytest.mark.parametrize(
    "statement",
    [
        "DROP TABLE tickets",
        "ALTER TABLE tickets ADD COLUMN evil text",
        "CREATE TABLE evil (id int)",
        "TRUNCATE tickets",
        "DELETE FROM audit_logs",
        "UPDATE audit_logs SET action = 'x'",
        "DELETE FROM users",
        "DELETE FROM tickets",
        "DELETE FROM comments",
        "UPDATE comments SET body = 'x'",
        "SELECT * FROM alembic_version",
        "CREATE INDEX evil ON tickets (title)",
        "DROP INDEX ix_tickets_created",
        "COPY users TO PROGRAM 'id'",
        "CREATE ROLE evil SUPERUSER",
        "ALTER ROLE helpdesk_app_t SUPERUSER",
    ],
)
@pytest.mark.postgres
def test_destructive_operations_are_refused_for_the_app_role(stack, statement):
    _, app_engine, _ = stack
    with pytest.raises(DBAPIError) as error, app_engine.begin() as conn:
        conn.execute(text(statement))
    assert any(w in str(error.value).lower() for w in ("permission denied", "must be owner", "must be superuser", "only roles with"))


@pytest.mark.postgres
def test_a_new_table_is_invisible_to_the_app_until_a_decision_is_made(stack):
    owner, app_engine, _ = stack
    with owner.begin() as conn:
        conn.execute(text("CREATE TABLE brand_new (id int)"))
    apply_roles(owner, APP_ROLE, APP_PASSWORD)  # 表を、足した後に、権限を、合わせ直しても、決めていない表は、拒否のまま
    with pytest.raises(DBAPIError), app_engine.begin() as conn:
        conn.execute(text("SELECT * FROM brand_new"))


@pytest.mark.postgres
def test_the_whole_application_works_with_the_restricted_role(stack, monkeypatch):
    """権限を、絞った結果、業務が、動かなくなっては、意味がない。全ての業務を、この権限で、実行する。"""
    from app.jobs import auto_close
    from app.models import User
    from app.security import hash_password

    owner, _, app_url = stack
    ai, mail, clock = MockAiAdapter(), RecordingMail(), FakeClock()
    settings = make_settings(app_url, auto_create_tables=False)
    app = create_app(settings, ai=ai, mail=mail, create_tables=False)
    app.state.ctx.now = clock
    app.state.ctx.sleeper = lambda s: None

    # 利用者の準備は、所有者の権限で（管理者・担当者は、運用コマンドで、作る）
    from sqlalchemy.orm import sessionmaker
    with sessionmaker(bind=owner)() as seed:
        for role in ("agent", "admin"):
            seed.add(User(email=f"{role}@example.com", password_hash=hash_password(PASSWORD, 4), role=role,
                          active=True, created_at=clock()))
        seed.commit()

    def login(client, email):
        r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    with TestClient(app, raise_server_exceptions=False) as c:
        assert c.post("/api/auth/register", json={"email": "req@example.com", "password": PASSWORD}).status_code == 201
        rh, ah, mh = login(c, "req@example.com"), login(c, "agent@example.com"), login(c, "admin@example.com")
        t = c.post("/api/tickets", json={"title": "プリンタ", "body": "動きません", "category": "device"}, headers=rh)
        assert t.status_code == 201, t.text
        tid = t.json()["id"]
        assert c.post(f"/api/tickets/{tid}/comments", json={"body": "追記"}, headers=rh).status_code == 201
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
        assert c.post(f"/api/tickets/{tid}/attachments", files={"file": ("a.png", png, "image/png")}, headers=rh).status_code == 201
        assert c.get("/api/tickets?q=プリンタ", headers=rh).json()["total"] == 1
        agent_id = [u for u in c.get("/api/users", headers=mh).json() if u["role"] == "agent"][0]["id"]
        assert c.put(f"/api/tickets/{tid}/assignee", json={"assignee_id": agent_id}, headers=ah).status_code == 200
        assert c.get(f"/api/tickets/{tid}", headers=ah).json()["status"] == "in_progress"  # 担当者の割り当てで、対応中になる
        draft = c.post(f"/api/tickets/{tid}/ai-drafts", headers=ah)
        assert draft.status_code == 201, draft.text
        approved = c.post(f"/api/ai-drafts/{draft.json()['id']}/approve", json={"final_text": "回答します"}, headers=ah)
        assert approved.status_code == 200, approved.text
        assert c.patch(f"/api/users/{agent_id}", json={"active": True}, headers=mh).status_code == 200
        assert c.get("/api/audit-logs", headers=mh).json()["total"] >= 3  # 起票・割り当て・承認
        assert c.get("/api/reports/ticket-counts?created_from=2026-01-01&created_to=2030-01-01", headers=mh).status_code == 200
        clock.advance(days=8)
        assert auto_close(app.state.ctx) == 1  # バッチも、この権限で、動く
        assert c.get(f"/api/tickets/{tid}", headers=rh).json()["status"] == "closed"


def test_roles_cannot_be_applied_with_a_dangerous_name():
    with pytest.raises(RoleError):
        apply_roles(create_engine("postgresql+psycopg://x@localhost/none"), 'a"; DROP TABLE x; --', "p" * 20)


@pytest.mark.postgres
def test_reapplying_removes_privileges_that_were_granted_by_hand(stack):
    """過去に、手で、与えた権限（緊急の、対応の、名残）が、残らない。適用は、いったん、全て、外してから、与える。"""
    owner, app_engine, _ = stack
    with owner.begin() as conn:
        conn.execute(text(f"GRANT DELETE, UPDATE ON audit_logs TO {APP_ROLE}"))
        conn.execute(text(f"GRANT DELETE ON users TO {APP_ROLE}"))
    with app_engine.begin() as conn:  # 手で、与えたので、今は、できてしまう（前提の確認）
        conn.execute(text("UPDATE audit_logs SET action = action"))
    apply_roles(owner, APP_ROLE, APP_PASSWORD)
    for statement in ("DELETE FROM audit_logs", "UPDATE audit_logs SET action = action", "DELETE FROM users"):
        with pytest.raises(DBAPIError), app_engine.begin() as conn:
            conn.execute(text(statement))

