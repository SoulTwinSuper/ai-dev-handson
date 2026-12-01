"""競合（競合とトランザクション）: 同時に、操作しても、不変条件が、破れない。

SQLite では、行のロック（FOR UPDATE）が、効かない。ロックに頼る検査（最後の管理者）は、
PostgreSQL（TEST_DATABASE_URL）で、実行する。条件付き更新・一意制約の検査は、SQLite でも、実行できる。
"""
import os
import threading

import pytest
from fastapi.testclient import TestClient

from app.adapters.ai import MockAiAdapter
from app.main import create_app
from tests.conftest import PASSWORD, Env, FakeClock, RecordingMail, make_settings


def make_env(url: str) -> Env:
    ai, mail, clock = MockAiAdapter(), RecordingMail(), FakeClock()
    app = create_app(make_settings(url), ai=ai, mail=mail)
    app.state.ctx.now = clock
    app.state.ctx.sleeper = lambda s: None
    client = TestClient(app, raise_server_exceptions=False)
    client.__enter__()
    return Env(app=app, client=client, ai=ai, mail=mail, clock=clock)


def run_together(jobs):
    """同時に、動かす（全員が、そろってから、一斉に、開始）。"""
    barrier = threading.Barrier(len(jobs))
    results = [None] * len(jobs)

    def worker(i, job):
        barrier.wait()
        results[i] = job()

    threads = [threading.Thread(target=worker, args=(i, j)) for i, j in enumerate(jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)])
def shared_env(request, tmp_path):
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path / 'race.db'}"
    else:
        url = os.environ["TEST_DATABASE_URL"]
    env = make_env(url)
    if request.param == "postgres":  # 前回の、テストの、残りを消す
        from app.db import Base

        Base.metadata.drop_all(env.ctx.session_factory.kw["bind"])
        Base.metadata.create_all(env.ctx.session_factory.kw["bind"])
    yield env
    env.client.__exit__(None, None, None)


def test_concurrent_approval_succeeds_exactly_once(shared_env):
    env = shared_env
    requester = env.create_user("requester")
    agents = [env.create_user("agent", f"a{i}") for i in range(4)]
    t = env.create_ticket(requester)
    headers = [env.headers(a) for a in agents]
    env.client.patch(f"/api/tickets/{t['id']}/status", json={"status": "in_progress"}, headers=headers[0])
    draft = env.client.post(f"/api/tickets/{t['id']}/ai-drafts", headers=headers[0]).json()

    def approve(h):
        return lambda: env.client.post(
            f"/api/ai-drafts/{draft['id']}/approve", json={"final_text": "同時の承認"}, headers=h
        ).status_code

    codes = run_together([approve(h) for h in headers])
    assert sorted(codes) == [200, 409, 409, 409], codes
    detail = env.client.get(f"/api/tickets/{t['id']}", headers=headers[0]).json()
    assert len(detail["comments"]) == 1  # コメントが、2 件に、ならない
    assert detail["ai_drafts"][0]["approved_by"] in {a["id"] for a in agents}


def test_concurrent_registration_of_the_same_email_creates_one_user(shared_env):
    env = shared_env
    codes = run_together([
        lambda: env.client.post(
            "/api/auth/register", json={"email": "race@example.com", "password": PASSWORD}
        ).status_code
        for _ in range(4)
    ])
    assert sorted(codes) == [201, 409, 409, 409], codes


def test_concurrent_status_changes_leave_a_valid_state(shared_env):
    env = shared_env
    requester = env.create_user("requester")
    agents = [env.create_user("agent", f"s{i}") for i in range(3)]
    t = env.create_ticket(requester)
    headers = [env.headers(a) for a in agents]
    codes = run_together([
        lambda h=h: env.client.patch(
            f"/api/tickets/{t['id']}/status", json={"status": "in_progress"}, headers=h
        ).status_code
        for h in headers
    ])
    assert codes.count(200) == 1 and codes.count(409) == 2, codes


@pytest.mark.postgres
def test_two_admins_cannot_demote_each_other_at_the_same_time(shared_env):
    """行のロックが要る（PostgreSQL）。両方が、成功すると、管理者が、0 人になる。"""
    env = shared_env
    a, b = env.create_user("admin", "x"), env.create_user("admin", "y")
    ha, hb = env.headers(a), env.headers(b)
    codes = run_together([
        lambda: env.client.patch(f"/api/users/{b['id']}", json={"active": False}, headers=ha).status_code,
        lambda: env.client.patch(f"/api/users/{a['id']}", json={"active": False}, headers=hb).status_code,
    ])
    assert sorted(codes) in ([200, 401], [200, 409]), codes  # 片方だけ成功（もう片方は、無効化された後に、拒否される）
    users = env.client.get("/api/users", headers=ha if codes[0] == 200 else hb)
    active_admins = [u for u in users.json() if u["role"] == "admin" and u["active"]]
    assert len(active_admins) == 1
