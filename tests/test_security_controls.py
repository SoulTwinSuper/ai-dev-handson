"""セキュリティの、仕組みの、検査（セキュリティ編 第 4・5・7・9・10 章）。

攻撃を、実際に、試すテスト（test_security_attacks.py）と、対で、使う。ここは、「仕組みが、設計どおりに、置かれているか」。
NFR-SEC-004（トークン）・NFR-SEC-005（弱い値）・NFR-SEC-007（DB の権限）・NFR-SEC-008（監査の封印）・
NFR-SEC-009（依存・混入）・NFR-SEC-010（公開面）。
"""
from __future__ import annotations

import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
import yaml

from app.config import ConfigError, load_settings
from app.errors import Unauthorized
from app.security import create_token, decode_token, key_id
from app.weak_values import password_weakness, secret_key_weakness
from tests.test_infra import ComposeLoader

ROOT = Path(__file__).resolve().parent.parent
OLD = "9d2f7a1c4e8b3056a7d9c1e2f4b8a3d5"
NEW = "c4a81f3b9e6d2057b8e1a3c5d7f9b2e4"
THIRD = "7b3e9a5c1d8f4062e9b7a1c3d5f8e2a6"


# ---------- NFR-SEC-004 鍵の更新 ----------


def test_a_token_signed_with_the_previous_key_is_accepted_during_the_transition():
    token = create_token(7, OLD, 3600)
    assert decode_token(token, (NEW, OLD)) == 7  # 移行期間: 新しい鍵を、先頭に、前の鍵を、後ろに
    with pytest.raises(Unauthorized):
        decode_token(token, (NEW,))  # 移行期間の後（前の鍵を、外した）: 古いトークンは、全て、無効


def test_new_tokens_are_signed_with_the_current_key_only():
    token = create_token(7, NEW, 3600)
    assert jwt.get_unverified_header(token)["kid"] == key_id(NEW)
    with pytest.raises(Unauthorized):
        decode_token(token, (OLD,))


def test_a_key_id_that_does_not_match_the_signing_key_is_refused():
    """目印（kid）が、指す鍵でしか、検証しない。別の鍵で、署名して、目印だけ、別の鍵の物に、しても、通らない。"""
    mislabeled = jwt.encode(
        {"sub": "7", "iat": datetime.now(UTC), "exp": datetime.now(UTC) + timedelta(hours=1)},
        OLD, algorithm="HS256", headers={"kid": key_id(NEW)},
    )
    with pytest.raises(Unauthorized):
        decode_token(mislabeled, (NEW, OLD))  # OLD は、設定されているが、目印は、NEW を、指している


def test_the_key_id_does_not_reveal_the_key():
    assert OLD not in key_id(OLD) and len(key_id(OLD)) == 8 and key_id(OLD) != key_id(NEW)


def test_tokens_issued_before_key_rotation_existed_have_no_key_id_and_are_still_checked():
    now = datetime.now(UTC)
    legacy = jwt.encode({"sub": "7", "iat": now, "exp": now + timedelta(hours=1)}, OLD, algorithm="HS256")
    assert "kid" not in jwt.get_unverified_header(legacy)
    assert decode_token(legacy, (NEW, OLD)) == 7
    with pytest.raises(Unauthorized):
        decode_token(legacy, (NEW, THIRD))


def test_unknown_key_id_is_refused_without_trying_other_keys():
    token = create_token(7, THIRD, 3600)
    with pytest.raises(Unauthorized):
        decode_token(token, (NEW, OLD))


def test_whole_api_accepts_old_tokens_only_while_the_previous_key_is_configured(env, requester):
    from app.config import Settings

    token = env.token(requester)
    settings: Settings = env.ctx.settings
    rotated = Settings(**{**settings.__dict__, "secret_key": NEW, "secret_key_previous": (settings.secret_key,)})
    env.ctx.settings = rotated
    headers = {"Authorization": f"Bearer {token}"}
    assert env.client.get("/api/tickets", headers=headers).status_code == 200  # 移行期間
    # 新しいログインは、新しい鍵で、署名される
    new_token = env.token(requester)
    assert jwt.get_unverified_header(new_token)["kid"] == key_id(NEW)
    env.ctx.settings = Settings(**{**rotated.__dict__, "secret_key_previous": ()})
    assert env.client.get("/api/tickets", headers=headers).status_code == 401  # 前の鍵を、外した
    assert env.client.get("/api/tickets", headers={"Authorization": f"Bearer {new_token}"}).status_code == 200


def test_previous_keys_must_be_strong_and_different_from_the_current():
    base = {"DATABASE_URL": "sqlite://", "SECRET_KEY": NEW}
    assert load_settings({**base, "SECRET_KEY_PREVIOUS": f"{OLD},{THIRD}"}).secret_key_previous == (OLD, THIRD)
    for bad in ("short", "a" * 40, NEW):
        with pytest.raises(ConfigError):
            load_settings({**base, "SECRET_KEY_PREVIOUS": bad})


# ---------- NFR-SEC-005 弱い値 ----------


@pytest.mark.parametrize(
    "good", ["k7Qx2mVp9RtZ", "horse-battery-staple-mountain", "春夏秋冬朝昼夜晴雨雪風雲", "Tr0ub4dor&3-xylophone"]
)
def test_reasonable_passwords_are_accepted(good):
    assert password_weakness(good, "taro@example.com") is None


@pytest.mark.parametrize(
    "bad", ["passwordpassword", "PASSWORD1234", "qwertyuiop12", "abcdefghijkl", "121212121212", "helpdesk12345", "ZYXWVUTSRQPO"]
)
def test_guessable_passwords_are_refused(bad):
    assert password_weakness(bad) is not None


def test_the_reason_never_contains_the_value():
    assert "passwordpassword" not in (password_weakness("passwordpassword") or "")
    assert "weakkeyweakkey" not in (secret_key_weakness("weakkeyweakkeyweakkeyweakkeyweak") or "")


def test_a_generated_key_is_accepted_and_the_documented_command_makes_one():
    import secrets

    assert all(secret_key_weakness(secrets.token_hex(32)) is None for _ in range(200))  # 誤って、拒否しない


# ---------- NFR-SEC-007 データベースの権限（構成）----------


@pytest.fixture(scope="module")
def prod():
    return yaml.load((ROOT / "docker-compose.production.yml").read_text(encoding="utf-8"), Loader=ComposeLoader)


def test_the_api_connects_with_the_restricted_role_and_never_with_the_owner(prod):
    url = prod["services"]["api"]["environment"]["DATABASE_URL"]
    assert "helpdesk_app:" in url and "APP_DB_PASSWORD" in url and "POSTGRES_PASSWORD" not in url


def test_only_the_migration_runs_with_the_owner_and_creates_the_role(prod):
    env = prod["services"]["migrate"]["environment"]
    assert env["APP_DB_USER"] == "helpdesk_app" and "POSTGRES_PASSWORD" in env["DATABASE_URL"]


def test_the_seal_key_is_not_given_to_the_api_or_the_web(prod):
    assert "AUDIT_CHAIN_KEY" not in str(prod["services"]["api"]) and "AUDIT_CHAIN_KEY" not in str(prod["services"]["web"])
    audit = prod["services"]["audit"]
    assert "AUDIT_CHAIN_KEY" in audit["environment"] and audit["profiles"] == ["ops"] and audit["restart"] == "no"


def test_nothing_but_the_edge_publishes_ports_and_every_service_drops_capabilities(prod):
    published = {n: s for n, s in prod["services"].items() if s.get("ports") not in (None, "!reset", [])}
    assert set(published) == {"edge"}
    for name, service in prod["services"].items():
        if name != "db":
            assert service.get("cap_drop") == ["ALL"], f"{name}: cap_drop がない"
        assert "no-new-privileges:true" in service.get("security_opt", []), f"{name}: no-new-privileges がない"


def test_deploy_script_requires_the_new_secrets_and_refuses_reused_values():
    script = (ROOT / "scripts" / "deploy.sh").read_text(encoding="utf-8")
    assert "APP_DB_PASSWORD" in script and "uniq -d" in script and "AUDIT_CHAIN_KEY" in script


def test_seal_runs_on_a_timer_without_the_key_in_the_unit_file():
    unit = (ROOT / "deploy" / "systemd" / "helpdesk-audit-seal.service").read_text(encoding="utf-8")
    assert "audit-seal" in unit and "AUDIT_CHAIN_KEY=" not in unit  # 鍵は、.env から。ユニットに、書かない
    assert "OnCalendar" in (ROOT / "deploy" / "systemd" / "helpdesk-audit-seal.timer").read_text(encoding="utf-8")


# ---------- NFR-SEC-009 依存 ----------


def _lock_packages() -> dict[str, list[str]]:
    text = (ROOT / "requirements.lock").read_text(encoding="utf-8")
    blocks = re.split(r"\n(?=[A-Za-z0-9_.-]+==)", text)
    return {b.split("==")[0].lower(): re.findall(r"--hash=sha256:([0-9a-f]{64})", b) for b in blocks if "==" in b}


def test_every_locked_dependency_has_hashes_and_covers_the_direct_requirements():
    packages = _lock_packages()
    assert packages and all(hashes for hashes in packages.values()), "ハッシュのない依存がある"
    direct = [
        re.split(r"[<>=\[ ]", line)[0].lower().replace("_", "-")
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    normalized = {name.replace("_", "-") for name in packages}
    missing = [d for d in direct if d not in normalized]
    assert not missing, f"ロックにない直接の依存: {missing}（requirements.txt の更新の後に、ロックを、作り直す）"


def test_the_image_installs_only_hash_checked_dependencies_and_runs_without_root():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "--require-hashes" in dockerfile and "requirements.lock" in dockerfile
    assert re.search(r"^USER appuser", dockerfile, re.M)
    assert re.search(r"^FROM python:3\.\d+-slim", dockerfile, re.M)  # 版を、固定（latest ではない）


def test_the_build_context_excludes_secrets_and_history():
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for item in (".git", ".env", ".env.*", "backups", "deploy/certs"):
        assert item in ignore


def test_files_with_personal_data_or_secrets_cannot_be_committed_by_accident():
    # backups/ の中の、他の規則（*.dump）に、当たらない名前を、使う（backups/ の規則だけの、効果を、確かめる）
    paths = ["backups/attachments-20261202.tar.gz", "data/attachments/a", ".env", ".env.production", "server.key",
             "cert.pem", "x.dump"]
    result = subprocess.run(
        ["git", "-C", str(ROOT), "check-ignore", "--no-index", *paths], capture_output=True, text=True
    )
    ignored = set(result.stdout.split())
    assert ignored == set(paths), f"無視されていない: {set(paths) - ignored}"
    assert subprocess.run(["git", "-C", str(ROOT), "check-ignore", "--no-index", ".env.example"]).returncode == 1


def test_ci_runs_the_security_checks():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for needle in ("security_scan.py", "--history", "pip-audit", "npm audit --omit=dev", "fetch-depth: 0"):
        assert needle in ci, needle
    assert (ROOT / ".github" / "dependabot.yml").exists()


# ---------- NFR-SEC-010 公開面 ----------


def test_the_edge_limits_login_and_registration_and_answers_429():
    conf = (ROOT / "deploy" / "nginx" / "edge.conf").read_text(encoding="utf-8")
    # 区画の宣言（limit_req_zone）だけでなく、**その場所に、適用**されていること（ミューテーション検査が、検出した穴）
    for path, zone in (("/api/auth/login", "login"), ("/api/auth/register", "register")):
        block = conf[conf.index(f"location = {path}"):]
        block = block[:block.index("}")]
        assert f"limit_req zone={zone} " in block, f"{path} に、回数の制限が、適用されていない"
    assert "limit_req_status 429" in conf
    assert conf.count("server_tokens off") >= 2
    assert "TLSv1.2 TLSv1.3" in conf and "Strict-Transport-Security" in conf and "Content-Security-Policy" in conf


def test_the_smoke_test_attacks_the_public_surface():
    smoke = (ROOT / "scripts" / "smoke.sh").read_text(encoding="utf-8")
    for needle in ("/openapi.json", "no-store", "--tls-max 1.1", "429", "DROP TABLE tickets", "Server ヘッダ"):
        assert needle in smoke, needle


# ---------- 反映の前の、.env の強さの検査（問題 #032）----------


def _load_checker():
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location("check_env_strength", ROOT / "scripts" / "check_env_strength.py")
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules["check_env_strength"] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


GOOD_ENV = {
    "SECRET_KEY": "c4a81f3b9e6d2057b8e1a3c5d7f9b2e4a6c8d0f1b3e5a7c9d1f3b5e7a9c1d3f5",
    "APP_DB_PASSWORD": "7b3e9a5c1d8f4062e9b7a1c3d5f8e2a6",
    "AUDIT_CHAIN_KEY": "9d2f7a1c4e8b3056a7d9c1e2f4b8a3d5e7f9a1c3b5d7e9f1a3c5b7d9e1f3a5c7",
}


def test_env_strength_check_accepts_generated_values_and_refuses_weak_ones(tmp_path):
    checker = _load_checker()
    assert checker.problems(GOOD_ENV) == []
    sample = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert any(line.startswith("SECRET_KEY=") for line in sample.splitlines())
    weak = dict(GOOD_ENV, SECRET_KEY="replace-with-a-long-random-string-of-32-chars-or-more", APP_DB_PASSWORD="short")
    found = checker.problems(weak)
    assert len(found) == 2 and "SECRET_KEY" in found[0] and "APP_DB_PASSWORD" in found[1]
    assert not any("replace-with" in line or "short" in line for line in found)  # 値は、出さない


def test_env_strength_check_reads_the_file_and_checks_previous_keys_and_exit_code(tmp_path, capsys):
    checker = _load_checker()
    env = tmp_path / ".env"
    body = chr(10).join(f"{k}={v}" for k, v in GOOD_ENV.items())
    env.write_text(f"# コメント{chr(10)}{body}{chr(10)}SECRET_KEY_PREVIOUS={'a' * 40}{chr(10)}", encoding="utf-8")
    assert checker.main([str(env)]) == 2
    assert "SECRET_KEY_PREVIOUS" in capsys.readouterr().out
    env.write_text(body + chr(10), encoding="utf-8")
    assert checker.main([str(env)]) == 0
    assert checker.main([str(tmp_path / "missing")]) == 2


def test_deploy_runs_the_env_strength_check_before_anything_starts():
    script = (ROOT / "scripts" / "deploy.sh").read_text(encoding="utf-8")
    check = script.index("check_env_strength.py")
    assert check < script.index("git fetch")  # 取得・ビルド・起動の、前
    assert check < script.index("up --build")


def test_the_admin_created_by_the_operator_command_also_needs_a_guessable_free_password(env):
    """最も強い権限の、アカウント。登録 API と、同じ検査（ミューテーション検査が、検出した穴）。"""
    from app.cli import create_admin
    from app.errors import ValidationFailed

    with env.ctx.session_factory() as db:
        for weak in ("passwordpassword", "aaaaaaaaaaaa", "admin@example.com"):
            with pytest.raises(ValidationFailed):
                create_admin(db, "admin@example.com", weak, rounds=4)
        assert create_admin(db, "admin@example.com", "k7Qx2mVp9RtZ-adm", rounds=4).role == "admin"


def test_weak_password_error_points_at_the_password_field_with_a_clean_reason(env):
    """画面が、項目の横に、理由を、出せる（項目名 password）。前置き（Value error）は、付かない。値は、含まない。"""
    r = env.client.post("/api/auth/register", json={"email": "w@example.com", "password": "passwordpassword"})
    assert r.status_code == 422
    detail = r.json()["error"]["details"][0]
    assert detail["field"] == "password"
    assert detail["message"].startswith("このパスワードは、使えません:") and "passwordpassword" not in detail["message"]


def test_every_secret_key_written_in_tests_and_scripts_is_one_the_app_accepts():
    """鍵の検査（決定 0044）を、足した時、アプリを起動する補助（E2E・性能試験）の鍵が、拒否され、起動できなくなった（#033）。"""
    import re

    # 文字列の、繰り返し（"k" * 31）は、わざと、短い・弱い鍵（拒否の、検査）なので、対象外
    pattern = re.compile(r'"SECRET_KEY":\s*"([^"]+)"(?!\s*\*)')
    checked = 0
    # アプリを、実際に、起動する、補助（わざと、短い・弱い鍵で、拒否を、確かめる、テストは、対象外）
    starters = ["tests/test_e2e_browser.py", "scripts/perf_check.py", "tests/test_db_operations.py"]
    for path in [ROOT / name for name in starters]:
        for value in pattern.findall(path.read_text(encoding="utf-8")):
            checked += 1
            assert len(value) >= 32 and secret_key_weakness(value) is None, f"{path.name}: アプリが、拒否する鍵"
    assert checked >= 2  # E2E の補助・性能試験（検査が、空振りしていない）

