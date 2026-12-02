"""REQ-AUTH-001（登録）・REQ-AUTH-002（ログイン）・REQ-AUTH-003（アクセス制御）の、受入基準。"""
from tests.conftest import PASSWORD


def register(env, email="new@example.com", password=PASSWORD):
    return env.client.post("/api/auth/register", json={"email": email, "password": password})


# --- REQ-AUTH-001 利用者の登録 ---
def test_register_succeeds_and_role_is_requester(env):
    r = register(env)
    assert r.status_code == 201
    body = r.json()
    assert body["role"] == "requester" and body["active"] is True
    assert "password" not in body and "password_hash" not in body


def test_register_rejects_bad_email_with_422(env):
    assert register(env, email="not-an-email").status_code == 422


def test_register_rejects_duplicate_email_with_409(env):
    assert register(env).status_code == 201
    r = register(env)
    assert r.status_code == 409 and r.json()["error"]["code"] == "conflict"


def test_register_treats_email_case_insensitively(env):
    assert register(env, email="Mixed@Example.com").status_code == 201
    assert register(env, email="mixed@example.COM").status_code == 409


def test_register_rejects_short_password_with_422(env):
    assert register(env, password="a" * 11).status_code == 422


def test_register_rejects_too_long_password_with_422(env):
    assert register(env, password="a" * 129).status_code == 422


def test_register_boundary_lengths_are_accepted(env):
    # 繰り返し・連続は、推測されやすいとして、拒否される（決定 0044）。長さの境界は、ばらけた文字で、確かめる
    twelve = "k7Qx2mVp9RtZ"
    long = ("k7Qx2mVp9RtZ-Hw4nB8s" * 7)[:127] + "L"
    assert len(twelve) == 12 and len(long) == 128
    assert register(env, email="a@example.com", password=twelve).status_code == 201
    assert register(env, email="b@example.com", password=long).status_code == 201


def test_japanese_password_can_register_and_login(env):
    # bcrypt は、72 バイトを超える入力を、受け付けない。日本語 30 文字は、90 バイト（決定 0026）
    password = "春夏秋冬朝昼夜晴雨雪風雲山川海空花鳥月星光影音色形線点面角円"
    assert register(env, password=password).status_code == 201
    r = env.client.post("/api/auth/login", json={"email": "new@example.com", "password": password})
    assert r.status_code == 200


def test_password_is_stored_as_hash(env):
    """NFR-SEC-001: パスワードは、平文で、保存しない（bcrypt）。"""
    register(env)
    from sqlalchemy import select

    from app.models import User

    with env.ctx.session_factory() as db:
        user = db.scalar(select(User).where(User.email == "new@example.com"))
        assert PASSWORD not in user.password_hash
        assert user.password_hash.startswith("$2")


# --- REQ-AUTH-002 ログイン ---
def test_login_returns_token(env, requester):
    r = env.client.post("/api/auth/login", json={"email": requester["email"], "password": PASSWORD})
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["expires_in"] == 28800 and body["role"] == "requester"
    assert body["access_token"]


def test_wrong_password_and_unknown_email_look_the_same(env, requester):
    wrong = env.client.post("/api/auth/login", json={"email": requester["email"], "password": "x" * 12})
    unknown = env.client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "x" * 12})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_five_consecutive_failures_lock_for_15_minutes(env, requester):
    bad = {"email": requester["email"], "password": "wrong-password-1"}
    for _ in range(5):
        assert env.client.post("/api/auth/login", json=bad).status_code == 401
    r = env.client.post("/api/auth/login", json=bad)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
    # ロック中は、正しいパスワードでも、ログインできない
    good = {"email": requester["email"], "password": PASSWORD}
    assert env.client.post("/api/auth/login", json=good).status_code == 429
    env.clock.advance(minutes=14)
    assert env.client.post("/api/auth/login", json=good).status_code == 429
    env.clock.advance(minutes=2)
    assert env.client.post("/api/auth/login", json=good).status_code == 200


def test_four_failures_do_not_lock_and_success_resets_the_count(env, requester):
    bad = {"email": requester["email"], "password": "wrong-password-1"}
    good = {"email": requester["email"], "password": PASSWORD}
    for _ in range(4):
        env.client.post("/api/auth/login", json=bad)
    assert env.client.post("/api/auth/login", json=good).status_code == 200
    for _ in range(4):
        assert env.client.post("/api/auth/login", json=bad).status_code == 401  # 回数は、0 に戻っている


def test_unknown_email_is_locked_with_the_same_count(env):
    # アカウントの有無を、429 の有無で、探られない（決定 0023）
    bad = {"email": "ghost@example.com", "password": "wrong-password-1"}
    for _ in range(5):
        assert env.client.post("/api/auth/login", json=bad).status_code == 401
    assert env.client.post("/api/auth/login", json=bad).status_code == 429


# --- REQ-AUTH-003 ロールによるアクセス制御 ---
def test_no_token_is_401(env):
    assert env.client.get("/api/tickets").status_code == 401


def test_invalid_and_tampered_tokens_are_401(env, requester):
    assert env.client.get("/api/tickets", headers={"Authorization": "Bearer abc"}).status_code == 401
    token = env.token(requester)
    tampered = token[:-3] + ("AAA" if not token.endswith("AAA") else "BBB")
    assert env.client.get("/api/tickets", headers={"Authorization": f"Bearer {tampered}"}).status_code == 401


def test_expired_token_is_401(env, requester):
    headers = env.headers(requester)
    env.clock.advance(hours=9)  # 有効期間は 8 時間
    # トークンの検証は、実時間（PyJWT）。時計を、進めても、期限は、変わらない → 別の方法で、期限切れを作る
    import jwt

    from app.security import ALGORITHM

    expired = jwt.encode(
        {"sub": str(requester["id"]), "exp": 1}, env.ctx.settings.secret_key, algorithm=ALGORITHM
    )
    assert env.client.get("/api/tickets", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    assert env.client.get("/api/tickets", headers=headers).status_code == 200


def test_requester_cannot_use_admin_operations(env, requester):
    headers = env.headers(requester)
    assert env.client.get("/api/users", headers=headers).status_code == 403
    assert env.client.get("/api/audit-logs", headers=headers).status_code == 403
    r = env.client.get(
        "/api/reports/ticket-counts?created_from=2026-01-01&created_to=2026-12-31", headers=headers
    )
    assert r.status_code == 403


def test_deactivated_user_cannot_login_and_existing_token_stops_working(env, requester, admin):
    headers = env.headers(requester)
    assert env.client.get("/api/tickets", headers=headers).status_code == 200
    r = env.client.patch(
        f"/api/users/{requester['id']}", json={"active": False}, headers=env.headers(admin)
    )
    assert r.status_code == 200
    assert env.client.get("/api/tickets", headers=headers).status_code == 401  # 既存のトークンも、使えない
    login = env.client.post("/api/auth/login", json={"email": requester["email"], "password": PASSWORD})
    assert login.status_code == 401
