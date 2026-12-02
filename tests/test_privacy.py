"""個人情報の、削除の請求への対応（匿名化。NFR-PRV-001。セキュリティ編 第 10 章。脅威 T-14。決定 0052）の検査。"""
from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select, text

from app.cli import main as cli_main
from app.errors import Conflict, NotFound
from app.models import AiDraft, Attachment, AuditLog, Comment, Ticket, User
from app.services import privacy_service
from tests.conftest import PASSWORD


def prepare(env):
    """個人情報を含む、利用者・問い合わせ・コメント・回答案・添付を、用意する。"""
    target = env.create_user("requester", "target")
    other = env.create_user("requester", "other")
    agent = env.create_user("agent", "agent")
    t = env.create_ticket(target, title="山田太郎の PC が、壊れました", body="連絡は 090-1234-5678 まで")
    o = env.create_ticket(other, title="他の人の件", body="他の人の本文")
    ha = env.headers(agent)
    env.client.patch(f"/api/tickets/{t['id']}/status", json={"status": "in_progress"}, headers=ha)
    env.client.post(f"/api/tickets/{t['id']}/comments", json={"body": "追記: 山田です"}, headers=env.headers(target))
    draft = env.client.post(f"/api/tickets/{t['id']}/ai-drafts", headers=ha).json()
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 10
    att = env.client.post(
        f"/api/tickets/{t['id']}/attachments", files={"file": ("a.png", png, "image/png")}, headers=env.headers(target)
    ).json()
    return target, other, t, o, draft, att


def run(env, user_id, **kw):
    kw.setdefault("redact_content", False)
    with env.ctx.session_factory() as db:
        return privacy_service.anonymize_user(
            db, user_id, execute=kw.pop("execute", True), attachment_dir=env.ctx.settings.attachment_dir,
            now=env.clock(), **kw,
        )


def test_dry_run_counts_but_changes_nothing(env):
    target, *_ = prepare(env)
    report = run(env, target["id"], execute=False)
    assert report.executed is False and report.tickets == 1 and report.comments == 1 and report.attachments == 1
    with env.ctx.session_factory() as db:
        assert db.get(User, target["id"]).email == target["email"]


def test_identity_removal_disables_login_and_existing_tokens_and_keeps_the_record(env):
    target, other, t, *_ = prepare(env)
    token = env.headers(target)
    run(env, target["id"])
    with env.ctx.session_factory() as db:
        user = db.get(User, target["id"])
        assert user.email == f"deleted-{target['id']}@deleted.example.com" and user.active is False
        assert target["email"] not in (user.email, user.password_hash)
        assert db.get(Ticket, t["id"]).title == "山田太郎の PC が、壊れました"  # 既定では、内容は、残す
    assert env.client.post("/api/auth/login", json={"email": target["email"], "password": PASSWORD}).status_code == 401
    assert env.client.get("/api/tickets", headers=token).status_code == 401  # 既存のトークンも、使えない
    assert env.client.get("/api/tickets", headers=env.headers(other)).status_code == 200  # 他の人は、そのまま


def test_redacting_content_removes_text_drafts_and_files(env):
    target, other, t, o, draft, att = prepare(env)
    stored = Path(env.ctx.settings.attachment_dir)
    with env.ctx.session_factory() as db:
        key = db.get(Attachment, att["id"]).storage_key
    assert (stored / key).exists()
    run(env, target["id"], redact_content=True)
    with env.ctx.session_factory() as db:
        ticket = db.get(Ticket, t["id"])
        assert ticket.title == ticket.body == privacy_service.REDACTED
        assert db.scalars(select(Comment).where(Comment.author_id == target["id"])).one().body == privacy_service.REDACTED
        assert db.get(AiDraft, draft["id"]).draft_text == privacy_service.REDACTED
        assert db.scalar(select(func.count()).select_from(Attachment).where(Attachment.uploaded_by == target["id"])) == 0
        assert db.get(Ticket, o["id"]).title == "他の人の件"  # 他の人の内容は、触らない
    assert not (stored / key).exists()  # ファイルも、消える


def test_it_is_idempotent_and_leaves_an_audit_record_without_personal_data(env):
    target, *_ = prepare(env)
    run(env, target["id"])
    second = run(env, target["id"])
    assert second.already_anonymized is True
    with env.ctx.session_factory() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "anonymize_user")).all()
        assert len(rows) == 2 and all(r.actor_id is None and r.target_id == target["id"] for r in rows)


def test_the_last_active_admin_cannot_be_anonymized(env):
    admin = env.create_user("admin")
    with pytest.raises(Conflict):
        run(env, admin["id"])
    env.create_user("admin", "second")
    run(env, admin["id"])  # 別の管理者が、いれば、できる


def test_unknown_user_is_refused(env):
    with pytest.raises(NotFound):
        run(env, 99999)


def test_ledger_line_has_no_personal_data(env):
    target, *_ = prepare(env)
    report = run(env, target["id"], redact_content=True)
    line = report.ledger_line(env.clock(), "佐藤部長", "REQ-2026-001")
    assert line.startswith("LEDGER|") and f"user_id={target['id']}" in line and "scope=content" in line
    assert target["email"] not in line and "山田" not in line


# ---------- 運用コマンド ----------


@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'p.db'}")
    monkeypatch.setenv("SECRET_KEY", "f3a9c1e07b5d42a8916c0de4b7a35f21e8d6c9b0")
    monkeypatch.setenv("ATTACHMENT_DIR", str(tmp_path / "att"))
    return tmp_path


def _seed_users():
    from app.config import load_settings
    from app.db import make_engine, make_session_factory, utcnow
    from app.models import Base

    settings = load_settings()
    engine = make_engine(settings.database_url, settings)
    Base.metadata.create_all(engine)
    with make_session_factory(engine)() as db:
        for i in range(2):
            db.add(User(email=f"u{i}@example.com", password_hash="x", role="requester", active=True, created_at=utcnow()))
        db.commit()


def test_cli_default_is_a_dry_run(cli_env, capsys):
    _seed_users()
    assert cli_main(["anonymize-user", "--user-id", "1"]) == 0
    out = capsys.readouterr().out
    assert "確認だけ" in out and "LEDGER" not in out


def test_cli_execute_needs_approver_and_request_number(cli_env, capsys):
    _seed_users()
    assert cli_main(["anonymize-user", "--user-id", "1", "--execute"]) == 2
    assert "承認した人" in capsys.readouterr().err


def test_cli_execute_prints_a_ledger_line_and_reapply_works_after_a_restore(cli_env, capsys, tmp_path):
    from app.config import load_settings
    from app.db import make_engine

    _seed_users()
    assert cli_main(["anonymize-user", "--user-id", "1", "--execute", "--approved-by", "佐藤", "--request", "R-1"]) == 0
    ledger = [line for line in capsys.readouterr().out.splitlines() if line.startswith("LEDGER|")]
    assert len(ledger) == 1
    # バックアップの復元（匿名化の前の状態に、戻った）を、再現: 利用者を、元に戻す
    with make_engine(load_settings().database_url).begin() as conn:
        conn.execute(text("UPDATE users SET email = 'u0@example.com', active = 1 WHERE id = 1"))
    file = tmp_path / "ledger.txt"
    file.write_text(ledger[0] + "\n", encoding="utf-8")
    assert cli_main(["reapply-ledger", "--file", str(file)]) == 0
    with make_engine(load_settings().database_url).connect() as conn:
        assert conn.execute(text("SELECT email FROM users WHERE id = 1")).scalar_one() == "deleted-1@deleted.example.com"
