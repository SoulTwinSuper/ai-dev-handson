"""攻撃者の目で、確かめる（セキュリティ編 第 3・4・5 章。脅威モデル docs/security/脅威モデル.md の T- 番号）。

「守っているはず」を、実際に、攻めて、確かめる（NFR-SEC-004・NFR-SEC-005・NFR-SEC-010）。各テストの名前の T-番号は、脅威モデルの行と対応する。
"""
from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest

from app.config import ConfigError, load_settings
from tests.conftest import PASSWORD, make_settings

SECRET = make_settings().secret_key
ROOT = Path(__file__).resolve().parent.parent


def _b64(data: dict) -> str:
    raw = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---------- T-01 トークンの偽造 ----------


def test_t01_token_with_alg_none_is_rejected(env, admin):
    forged = f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64({'sub': str(admin['id'])})}."
    assert env.client.get("/api/users", headers=_bearer(forged)).status_code == 401


def test_t01_token_signed_with_another_key_is_rejected(env, admin):
    now = datetime.now(UTC)
    token = jwt.encode(
        {"sub": str(admin["id"]), "iat": now, "exp": now + timedelta(hours=1)},
        "x" * 40, algorithm="HS256",
    )
    assert env.client.get("/api/users", headers=_bearer(token)).status_code == 401


def test_t01_token_with_other_algorithm_is_rejected(env, admin):
    now = datetime.now(UTC)
    token = jwt.encode(
        {"sub": str(admin["id"]), "iat": now, "exp": now + timedelta(hours=1)},
        SECRET, algorithm="HS512",
    )
    assert env.client.get("/api/users", headers=_bearer(token)).status_code == 401


def test_t01_token_without_expiry_is_rejected(env, admin):
    """期限のないトークンは、永久に、使える。署名が、正しくても、受け付けない。"""
    token = jwt.encode({"sub": str(admin["id"])}, SECRET, algorithm="HS256")
    assert env.client.get("/api/users", headers=_bearer(token)).status_code == 401


@pytest.mark.parametrize("sub", ["abc", "", "1; drop table users", "-1", "1.5"])
def test_t01_token_with_malformed_subject_is_rejected(env, admin, sub):
    now = datetime.now(UTC)
    token = jwt.encode(
        {"sub": sub, "iat": now, "exp": now + timedelta(hours=1)}, SECRET, algorithm="HS256"
    )
    assert env.client.get("/api/users", headers=_bearer(token)).status_code == 401


def test_t01_subject_written_in_a_non_canonical_form_is_rejected(env, admin):
    """int() は、`+1`・` 1 `・`1_0`・全角の数字も、数として、読む。同じ利用者を、別の書き方で、名乗らせない（ミューテーション検査が、検出した穴）。"""
    uid = str(admin["id"])
    fullwidth = uid.translate(str.maketrans("0123456789", "０１２３４５６７８９"))
    arabic = uid.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
    now = datetime.now(UTC)
    for sub in (f"+{uid}", f" {uid} ", f"{uid}{chr(10)}", f"{uid}_", fullwidth, arabic):
        token = jwt.encode({"sub": sub, "iat": now, "exp": now + timedelta(hours=1)}, SECRET, algorithm="HS256")
        assert env.client.get("/api/users", headers=_bearer(token)).status_code == 401, repr(sub)
    ok = jwt.encode({"sub": uid, "iat": now, "exp": now + timedelta(hours=1)}, SECRET, algorithm="HS256")
    assert env.client.get("/api/users", headers=_bearer(ok)).status_code == 200  # 対: 正しい書き方は、通る


def test_t01_expired_token_is_rejected(env, requester):
    now = datetime.now(UTC)  # トークンの期限は、実際の時計で、判定される（テストの時計は、効かない）
    expired = jwt.encode(
        {"sub": str(requester["id"]), "iat": now - timedelta(hours=9), "exp": now - timedelta(hours=1)},
        SECRET, algorithm="HS256",
    )
    assert env.client.get("/api/tickets", headers=_bearer(expired)).status_code == 401


def test_t01_token_in_query_string_is_not_accepted(env, requester):
    token = env.token(requester)
    assert env.client.get(f"/api/tickets?access_token={token}").status_code == 401


# ---------- T-02 権限の昇格 ----------


def test_t02_register_cannot_choose_a_role(env):
    r = env.client.post(
        "/api/auth/register",
        json={"email": "evil@example.com", "password": PASSWORD, "role": "admin", "active": True},
    )
    assert r.status_code in (201, 422)
    login = env.client.post("/api/auth/login", json={"email": "evil@example.com", "password": PASSWORD})
    if r.status_code == 201:
        assert r.json()["role"] == "requester"
        assert login.json()["role"] == "requester"


def test_t02_requester_cannot_call_admin_or_staff_endpoints(env, requester):
    h = env.headers(requester)
    assert env.client.get("/api/users", headers=h).status_code == 403
    assert env.client.get("/api/audit-logs", headers=h).status_code == 403
    t = env.create_ticket(requester)
    assert env.client.post(f"/api/tickets/{t['id']}/ai-drafts", headers=h).status_code == 403


# ---------- T-03 他人のデータ（IDOR） ----------


def test_t03_requester_cannot_read_or_change_another_requesters_ticket(env):
    a, b = env.create_user("requester", "a"), env.create_user("requester", "b")
    t = env.create_ticket(a)
    hb = env.headers(b)
    assert env.client.get(f"/api/tickets/{t['id']}", headers=hb).status_code == 404
    assert env.client.post(
        f"/api/tickets/{t['id']}/comments", json={"body": "割り込み"}, headers=hb
    ).status_code == 404
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 10
    assert env.client.post(
        f"/api/tickets/{t['id']}/attachments", files={"file": ("a.png", png, "image/png")}, headers=hb
    ).status_code == 404
    assert env.client.get("/api/tickets", headers=hb).json()["total"] == 0
    assert env.client.get("/api/tickets?q=プリンタ", headers=hb).json()["total"] == 0


def test_t03_ids_that_do_not_exist_look_the_same_as_other_peoples(env):
    a, b = env.create_user("requester", "a"), env.create_user("requester", "b")
    t = env.create_ticket(a)
    hb = env.headers(b)
    other = env.client.get(f"/api/tickets/{t['id']}", headers=hb)
    missing = env.client.get("/api/tickets/999999", headers=hb)
    assert other.status_code == missing.status_code == 404
    assert other.json()["error"]["message"] == missing.json()["error"]["message"]


# ---------- T-04 入力による攻撃 ----------


def test_t04_sql_in_search_is_data(env, requester):
    env.create_ticket(requester)
    h = env.headers(requester)
    for q in ["'; DROP TABLE tickets; --", "' OR '1'='1", "%' UNION SELECT password_hash FROM users --"]:
        r = env.client.get("/api/tickets", params={"q": q}, headers=h)
        assert r.status_code == 200 and r.json()["total"] == 0
    assert env.client.get("/api/tickets", headers=h).json()["total"] == 1


@pytest.mark.parametrize("field,limit", [("title", 100), ("body", 5000)])
def test_t04_oversized_text_is_rejected(env, requester, field, limit):
    payload = {"title": "件名", "body": "本文", "category": "device"}
    payload[field] = "あ" * (limit + 1)
    assert env.client.post("/api/tickets", json=payload, headers=env.headers(requester)).status_code == 422


def test_t04_attachment_name_cannot_escape_the_directory(env, requester):
    t = env.create_ticket(requester)
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 10
    r = env.client.post(
        f"/api/tickets/{t['id']}/attachments",
        files={"file": ("../../../etc/passwd.png", png, "image/png")},
        headers=env.headers(requester),
    )
    assert r.status_code == 201
    assert "/" not in r.json()["filename"] and ".." not in r.json()["filename"]


def test_t04_attachment_with_a_lying_content_type_is_rejected(env, requester):
    t = env.create_ticket(requester)
    html = b"<html><script>alert(1)</script></html>"
    r = env.client.post(
        f"/api/tickets/{t['id']}/attachments",
        files={"file": ("x.png", html, "image/png")}, headers=env.headers(requester),
    )
    assert r.status_code == 422


# ---------- T-05 認証の弱点 ----------


@pytest.mark.parametrize(
    "weak", ["passwordpassword", "123456789012", "qwertyuiopas", "aaaaaaaaaaaa", "Password1234"]
)
def test_t05_common_passwords_are_refused(env, weak):
    r = env.client.post("/api/auth/register", json={"email": "weak@example.com", "password": weak})
    assert r.status_code == 422


def test_t05_password_containing_the_email_is_refused(env):
    r = env.client.post(
        "/api/auth/register", json={"email": "taro.yamada@example.com", "password": "taro.yamada@example.com"}
    )
    assert r.status_code == 422


def test_t05_login_failures_look_the_same(env, requester):
    unknown = env.client.post("/api/auth/login", json={"email": "nobody@example.com", "password": PASSWORD})
    wrong = env.client.post("/api/auth/login", json={"email": requester["email"], "password": "x" * 12})
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json()["error"]["message"] == wrong.json()["error"]["message"]


# ---------- T-06 設定の弱点 ----------


def _env_with(secret: str) -> dict:
    return {"DATABASE_URL": "sqlite://", "SECRET_KEY": secret}


@pytest.mark.parametrize(
    "secret",
    [
        "a" * 32,
        "0123456789" * 4,
        "replace-with-a-long-random-string-of-32-chars-or-more",
        "change-me-change-me-change-me-change-me",
        "secretsecretsecretsecretsecretsecret",
    ],
)
def test_t06_obviously_weak_secret_keys_are_refused(secret):
    with pytest.raises(ConfigError) as error:
        load_settings(_env_with(secret))
    assert secret not in str(error.value)  # 値は、メッセージに、出さない


def test_t06_the_sample_env_file_cannot_be_used_as_is():
    """.env.example を、そのまま、コピーしても、起動しない（公開されている値で、署名してしまうため）。"""
    values = {}
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, _, v = line.partition("=")
            values[k.strip()] = v.strip()
    with pytest.raises(ConfigError):
        load_settings({"DATABASE_URL": "sqlite://", **values})


def test_t06_a_random_key_is_accepted():
    load_settings(_env_with("f3a9c1e07b5d42a8916c0de4b7a35f21e8d6c9b04a7f13e2"))


# ---------- T-07 応答からの情報漏れ ----------


def test_t07_api_responses_are_not_cached_and_not_sniffed(env, requester):
    login = env.client.post("/api/auth/login", json={"email": requester["email"], "password": PASSWORD})
    assert login.headers["Cache-Control"] == "no-store"
    assert login.headers["X-Content-Type-Options"] == "nosniff"
    listing = env.client.get("/api/tickets", headers=env.headers(requester))
    assert listing.headers["Cache-Control"] == "no-store"


def test_t07_api_documentation_is_not_published_by_default(env):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert env.client.get(path).status_code == 404


def test_t07_unexpected_error_does_not_show_internals(env, requester, monkeypatch):
    from app.services import ticket_service

    def boom(*args, **kwargs):
        raise RuntimeError("secret internal detail /srv/app/models.py")

    monkeypatch.setattr(ticket_service, "list_tickets", boom)
    r = env.client.get("/api/tickets", headers=env.headers(requester))
    assert r.status_code == 500
    assert "secret internal detail" not in r.text and "/srv/app" not in r.text and "Traceback" not in r.text
