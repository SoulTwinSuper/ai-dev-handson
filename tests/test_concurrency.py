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


def _fresh_postgres():
    from app.db import Base

    env = make_env(os.environ["TEST_DATABASE_URL"])
    bind = env.ctx.session_factory.kw["bind"]
    Base.metadata.drop_all(bind)  # 前回のテストの、残りを消す
    Base.metadata.create_all(bind)
    return env


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)])
def shared_env(request, tmp_path):
    """複数の接続から、同時に使える DB。SQLite（ファイル）と PostgreSQL の、両方で、実行する。"""
    env = make_env(f"sqlite:///{tmp_path / 'race.db'}") if request.param == "sqlite" else _fresh_postgres()
    yield env
    env.client.__exit__(None, None, None)


@pytest.fixture
def postgres_env():
    """行のロックに頼る検査は、PostgreSQL だけ（SQLite には、行のロックが、ない）。"""
    env = _fresh_postgres()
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
@pytest.mark.parametrize("attempt", range(8))  # 競合は、毎回は、起きない。繰り返して、見つける確率を、上げる
def test_two_admins_cannot_demote_each_other_at_the_same_time(postgres_env, attempt):
    """行のロックが要る（PostgreSQL）。両方が、成功すると、管理者が、0 人になる。"""
    env = postgres_env
    a, b = env.create_user("admin", f"x{attempt}"), env.create_user("admin", f"y{attempt}")
    ha, hb = env.headers(a), env.headers(b)
    codes = run_together([
        lambda: env.client.patch(f"/api/users/{b['id']}", json={"active": False}, headers=ha).status_code,
        lambda: env.client.patch(f"/api/users/{a['id']}", json={"active": False}, headers=hb).status_code,
    ])
    assert sorted(codes) in ([200, 401], [200, 409]), codes  # 片方だけ成功（もう片方は、無効化された後に、拒否される）
    users = env.client.get("/api/users", headers=ha if codes[0] == 200 else hb)
    active_admins = [u for u in users.json() if u["role"] == "admin" and u["active"]]
    assert len(active_admins) == 1


@pytest.mark.postgres
def test_demotion_waits_while_another_transaction_holds_the_admin_rows(postgres_env):
    """決まった順序で、確かめる（上の、同時実行の検査は、競合が、毎回は、起きないため、取りこぼす）。

    別の取引が、**変更の対象ではない**管理者の行を、ロックしている間も、管理者の変更は、**待たされる**
    （有効な管理者の全員を、ロックして、数えるため）。ロック（FOR UPDATE）が、なければ、待たずに、すぐ、終わる。
    変更の対象の行は、ロックしない（対象を、ロックしていると、更新が、待たされて、ロックの有無が、区別できない）。
    """
    from sqlalchemy import select

    from app.models import User
    from app.services import user_service

    env = postgres_env
    a, b, c = (env.create_user("admin", n) for n in ("lock-a", "lock-b", "lock-c"))
    finished = threading.Event()
    result: list[object] = []

    def demote_b():
        with env.ctx.session_factory() as db:
            actor = db.get(User, a["id"])
            result.append(user_service.update_user(db, actor, b["id"], None, False).active)
        finished.set()

    with env.ctx.session_factory() as holder:
        holder.execute(select(User).where(User.id == c["id"]).with_for_update()).all()
        worker = threading.Thread(target=demote_b)
        worker.start()
        assert not finished.wait(timeout=1.5), "ロックを待たずに、変更が終わった（FOR UPDATE がない）"
        holder.commit()  # ロックを、手放す
    assert finished.wait(timeout=10), "ロックを手放しても、変更が、終わらない"
    worker.join()
    assert result == [False]
