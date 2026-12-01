"""テストの共通部品。SQLite（メモリ）で、API を、実際に動かす。
PostgreSQL 向けのテストは、TEST_DATABASE_URL がある時だけ。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.adapters.ai import MockAiAdapter
from app.adapters.mail import MailError, MailMessage
from app.config import Settings
from app.db import utcnow
from app.main import create_app

PASSWORD = "correct-horse-battery"


class RecordingMail:
    """送ったメールを、記録する。失敗を、再現できる。"""

    def __init__(self) -> None:
        self.sent: list[MailMessage] = []
        self.fail_times = 0
        self.attempts = 0

    def send(self, message: MailMessage) -> None:
        self.attempts += 1
        if self.fail_times > 0:
            self.fail_times -= 1
            raise MailError("simulated")
        self.sent.append(message)


class FakeClock:
    def __init__(self) -> None:
        self.current = utcnow()

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **kwargs) -> None:
        self.current += timedelta(**kwargs)


def make_settings(database_url: str = "sqlite://", **overrides) -> Settings:
    values = dict(
        database_url=database_url,
        secret_key="test-secret-key-test-secret-key-0123456789",
        bcrypt_rounds=4,  # テストを、速くする（本番は 12）
        mail_retry_delays=(0, 0, 0),
    )
    values.update(overrides)
    return Settings(**values)


@dataclass
class Env:
    app: object
    client: TestClient
    ai: MockAiAdapter
    mail: RecordingMail
    clock: FakeClock
    emails: dict = field(default_factory=dict)

    @property
    def ctx(self):
        return self.app.state.ctx

    def create_user(self, role: str, name: str | None = None, password: str = PASSWORD) -> dict:
        """利用者を、直接、作る（登録の API は、依頼者だけ。管理者は、運用コマンド）。"""
        from app.models import User
        from app.security import hash_password

        email = f"{name or role}-{len(self.emails)}@example.com"
        with self.ctx.session_factory() as db:
            user = User(
                email=email, password_hash=hash_password(password, 4), role=role,
                active=True, created_at=self.clock(),
            )
            db.add(user)
            db.commit()
            record = {"id": user.id, "email": email, "password": password, "role": role}
        self.emails[record["id"]] = email
        return record

    def token(self, user: dict) -> str:
        r = self.client.post("/api/auth/login", json={"email": user["email"], "password": user["password"]})
        assert r.status_code == 200, r.text
        return r.json()["access_token"]

    def headers(self, user: dict) -> dict:
        return {"Authorization": f"Bearer {self.token(user)}"}

    def create_ticket(self, requester: dict, title="プリンタが、使えません", body="印刷できません", category="device"):
        r = self.client.post(
            "/api/tickets", json={"title": title, "body": body, "category": category},
            headers=self.headers(requester),
        )
        assert r.status_code == 201, r.text
        return r.json()


@pytest.fixture
def env() -> Env:
    ai, mail, clock = MockAiAdapter(), RecordingMail(), FakeClock()
    app = create_app(make_settings(), ai=ai, mail=mail)
    app.state.ctx.now = clock
    app.state.ctx.sleeper = lambda seconds: None
    with TestClient(app, raise_server_exceptions=False) as client:
        yield Env(app=app, client=client, ai=ai, mail=mail, clock=clock)


@pytest.fixture
def requester(env):
    return env.create_user("requester")


@pytest.fixture
def agent(env):
    return env.create_user("agent")


@pytest.fixture
def admin(env):
    return env.create_user("admin")


def pytest_configure(config):
    config.addinivalue_line("markers", "postgres: PostgreSQL で、実行する（TEST_DATABASE_URL が必要）")
    config.addinivalue_line("markers", "perf: 性能を測る（PERF=1 の時だけ。時間がかかる）")
    config.addinivalue_line("markers", "e2e: ブラウザで、画面を操作する（E2E=1・Playwright・ビルド済みの画面が必要）")


def pytest_collection_modifyitems(config, items):
    skip_pg = pytest.mark.skip(reason="TEST_DATABASE_URL（PostgreSQL）が、設定されていない")
    skip_e2e = pytest.mark.skip(reason="E2E=1 が、設定されていない（ブラウザの操作は、実行しない）")
    for item in items:
        if "postgres" in item.keywords and not os.environ.get("TEST_DATABASE_URL"):
            item.add_marker(skip_pg)
        if "e2e" in item.keywords and os.environ.get("E2E") != "1":
            item.add_marker(skip_e2e)
