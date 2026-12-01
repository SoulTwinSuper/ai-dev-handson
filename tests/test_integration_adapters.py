"""連携の結合テスト（連携仕様書 IF-001・IF-002）: モックではなく、実際の通信で、相手（の代役）と、つなぐ。

相手の代役は、手元で動く、本物のサーバー（HTTP・SMTP）。モックでは、確かめられない
通信の失敗（接続できない・応答が遅い・壊れた応答・認証の送り方）を、確かめる。
本物のサービス（有料の AI・メール基盤）とは、つながない（費用・個人情報・再現性）。
"""
import json
import socket
import threading
import time
from email import message_from_bytes, policy
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest
from aiosmtpd.controller import Controller
from fastapi.testclient import TestClient

from app.adapters.ai import AI_TIMEOUT_SECONDS, AiAdapterError, AiRequest, HttpAiAdapter
from app.adapters.mail import MailError, MailMessage, SmtpMailAdapter
from app.main import create_app
from tests.conftest import PASSWORD, RecordingMail, make_settings


class StubAiServer:
    """AI サービスの代役。応答の振る舞いを、テストごとに、決められる。"""

    def __init__(self):
        self.mode = "ok"
        self.received: list[dict] = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stub.received.append({"headers": dict(self.headers), "json": body})
                if stub.mode == "slow":
                    time.sleep(1.5)
                if stub.mode == "http500":
                    self.send_response(500)
                    self.end_headers()
                    return
                payload = {"ok": b"", "no_key": b'{"other": 1}', "broken": b"not json"}.get(stub.mode)
                if stub.mode in ("ok", "slow"):
                    draft = "ご連絡ありがとうございます。再起動をお試しください。"
                    payload = json.dumps({"draft_text": draft}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(payload or b"")

            def log_message(self, *args):  # 標準エラーに、出さない
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/generate"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def ai_server():
    stub = StubAiServer()
    yield stub
    stub.stop()


# --- IF-002 AI サービス ---
def test_http_ai_adapter_sends_the_designed_request_and_returns_the_draft(ai_server):
    adapter = HttpAiAdapter(ai_server.url, "test-api-key-value")
    text = adapter.generate(AiRequest(ticket_text="件名と本文", similar_answers=["過去の回答 1"]))
    assert "再起動" in text
    sent = ai_server.received[0]
    assert sent["headers"]["Authorization"] == "Bearer test-api-key-value"  # キーは、環境変数から（設定）
    assert sent["json"] == {"ticket_text": "件名と本文", "similar_answers": ["過去の回答 1"]}


@pytest.mark.parametrize("mode", ["http500", "broken", "no_key"])
def test_http_ai_adapter_turns_every_bad_response_into_a_typed_error(ai_server, mode):
    ai_server.mode = mode
    with pytest.raises(AiAdapterError):
        HttpAiAdapter(ai_server.url, "k").generate(AiRequest(ticket_text="x"))


def test_http_ai_adapter_times_out_instead_of_waiting_forever(ai_server):
    ai_server.mode = "slow"
    adapter = HttpAiAdapter(ai_server.url, "k", client=httpx.Client(timeout=0.3))
    started = time.monotonic()
    with pytest.raises(AiAdapterError):
        adapter.generate(AiRequest(ticket_text="x"))
    assert time.monotonic() - started < 1.2  # 相手が遅くても、待ち続けない


def test_the_default_timeout_is_the_designed_30_seconds():
    assert AI_TIMEOUT_SECONDS == 30  # 連携仕様書 IF-002


def test_unreachable_ai_service_is_a_typed_error():
    with pytest.raises(AiAdapterError):
        HttpAiAdapter("http://127.0.0.1:9/generate", "k", client=httpx.Client(timeout=1)).generate(
            AiRequest(ticket_text="x")
        )


def build(ai) -> tuple[TestClient, object]:
    app = create_app(make_settings(), ai=ai, mail=RecordingMail())
    app.state.ctx.sleeper = lambda s: None
    return TestClient(app, raise_server_exceptions=False), app


def login(client, ctx, role, name):
    from app.db import utcnow
    from app.models import User
    from app.security import hash_password

    with ctx.session_factory() as db:
        db.add(User(email=f"{name}@example.com", password_hash=hash_password(PASSWORD, 4), role=role,
                    active=True, created_at=utcnow()))
        db.commit()
    token = client.post("/api/auth/login", json={"email": f"{name}@example.com", "password": PASSWORD}).json()
    return {"Authorization": f"Bearer {token['access_token']}"}


def test_draft_creation_through_the_real_http_adapter_masks_personal_information(ai_server):
    """REQ-AI-001・REQ-AI-005: 実際に送られた通信の中身に、メール・電話番号が、ない。"""
    client, app = build(HttpAiAdapter(ai_server.url, "k"))
    with client:
        ctx = app.state.ctx
        requester, agent = login(client, ctx, "requester", "req"), login(client, ctx, "agent", "agt")
        t = client.post("/api/tickets", headers=requester, json={
            "title": "連絡先の件", "body": "taro@example.com か 03-1234-5678 へ", "category": "other"}).json()
        client.patch(f"/api/tickets/{t['id']}/status", json={"status": "in_progress"}, headers=agent)
        r = client.post(f"/api/tickets/{t['id']}/ai-drafts", headers=agent)
        assert r.status_code == 201 and "再起動" in r.json()["draft_text"]
    wire = json.dumps(ai_server.received[0]["json"], ensure_ascii=False)
    assert "taro@example.com" not in wire and "03-1234-5678" not in wire
    assert "[メール]" in wire and "[電話]" in wire


def test_draft_creation_returns_502_and_saves_nothing_when_the_service_is_down():
    """REQ-AI-001: 相手が、応答しない時は、502。何も保存しない。問い合わせは、変わらない。"""
    adapter = HttpAiAdapter("http://127.0.0.1:9/generate", "k", client=httpx.Client(timeout=1))
    client, app = build(adapter)
    with client:
        ctx = app.state.ctx
        requester, agent = login(client, ctx, "requester", "req"), login(client, ctx, "agent", "agt")
        t = client.post("/api/tickets", headers=requester, json={
            "title": "件名", "body": "本文", "category": "other"}).json()
        r = client.post(f"/api/tickets/{t['id']}/ai-drafts", headers=agent)
        assert r.status_code == 502 and r.json()["error"]["code"] == "upstream_error"
        detail = client.get(f"/api/tickets/{t['id']}", headers=agent).json()
        assert detail["ai_drafts"] == [] and detail["status"] == "new"


# --- IF-001 メール（SMTP）---
class Inbox:
    def __init__(self):
        self.messages = []

    async def handle_DATA(self, server, session, envelope):  # noqa: N802
        self.messages.append(envelope)
        return "250 OK"


@pytest.fixture
def smtp_server():
    inbox = Inbox()
    with socket.socket() as probe:  # 空いているポートを、OS に選ばせる
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    controller = Controller(inbox, hostname="127.0.0.1", port=port)
    controller.start()
    yield inbox, port
    controller.stop()


def test_smtp_adapter_delivers_a_mail_with_the_designed_fields(smtp_server):
    inbox, port = smtp_server
    SmtpMailAdapter("127.0.0.1", port, "helpdesk@example.invalid").send(
        MailMessage("user@example.com", "問い合わせ #1 が、解決になりました", "画面で確認してください。")
    )
    assert len(inbox.messages) == 1
    envelope = inbox.messages[0]
    assert envelope.rcpt_tos == ["user@example.com"] and envelope.mail_from == "helpdesk@example.invalid"
    parsed = message_from_bytes(envelope.content, policy=policy.default)
    assert parsed["Subject"] == "問い合わせ #1 が、解決になりました"
    assert "画面で確認してください" in parsed.get_content()


def test_smtp_adapter_turns_connection_failure_into_a_typed_error():
    with pytest.raises(MailError):
        SmtpMailAdapter("127.0.0.1", 9, "a@example.invalid", timeout=1).send(MailMessage("u@example.com", "s", "b"))


def test_full_notification_path_uses_the_real_smtp_adapter(smtp_server):
    """REQ-NTF-001: 解決の通知が、実際の SMTP で、依頼者に届く。"""
    inbox, port = smtp_server
    app = create_app(make_settings(), mail=SmtpMailAdapter("127.0.0.1", port, "helpdesk@example.invalid"))
    with TestClient(app, raise_server_exceptions=False) as client:
        ctx = app.state.ctx
        requester, agent = login(client, ctx, "requester", "req"), login(client, ctx, "agent", "agt")
        t = client.post("/api/tickets", headers=requester,
                        json={"title": "件名", "body": "本文", "category": "other"}).json()
        client.patch(f"/api/tickets/{t['id']}/status", json={"status": "in_progress"}, headers=agent)
        inbox.messages.clear()
        client.patch(f"/api/tickets/{t['id']}/status", json={"status": "resolved"}, headers=agent)
    assert [m.rcpt_tos for m in inbox.messages] == [["req@example.com"]]
