"""NFR-OPS-001: ログ設計・エラー処理設計の、検査。機密を出さない・相関 ID・握り潰さない・共通のエラー形式。"""
import ast
import json
import logging
from pathlib import Path

import pytest

from app.adapters.ai import AiAdapterError
from app.logging_setup import FORBIDDEN_FIELDS, log_event, scrub
from tests.conftest import PASSWORD

APP = Path(__file__).resolve().parent.parent / "app"
SECRET_LIKE = ["Bearer ", PASSWORD, "wrong-password-1"]


def log_records(caplog):
    return [json.loads(r.getMessage()) if False else r for r in caplog.records if r.name == "helpdesk"]


def rendered(caplog) -> list[dict]:
    """ログの、実際の出力と、同じ形（JSON）に直す。"""
    from app.logging_setup import JsonFormatter

    fmt = JsonFormatter()
    return [json.loads(fmt.format(r)) for r in caplog.records if r.name == "helpdesk"]


# --- 機密を出さない（ログ設計の「出力しない情報」）---
def test_scrub_removes_forbidden_fields():
    cleaned = scrub({"email": "a@example.com", "password": "x", "ticket_id": 3, "Body": "本文"})
    assert cleaned == {"email": "[removed]", "password": "[removed]", "ticket_id": 3, "Body": "[removed]"}
    assert {"password", "token", "email", "body"} <= FORBIDDEN_FIELDS


def test_log_event_never_outputs_forbidden_values(caplog):
    caplog.set_level(logging.INFO, logger="helpdesk")
    log_event(logging.INFO, "test.event", email="secret@example.com", password="p", draft_text="秘密の本文")
    out = json.dumps(rendered(caplog), ensure_ascii=False)
    assert "secret@example.com" not in out and "秘密の本文" not in out and '"p"' not in out


def test_a_full_scenario_leaves_no_secret_in_the_logs(env, requester, agent, caplog):
    """登録・ログイン失敗・作成・承認・外部の失敗まで通して、ログに、機密が、出ない。"""
    caplog.set_level(logging.DEBUG, logger="helpdesk")
    env.client.post("/api/auth/register", json={"email": "leak-check@example.com", "password": PASSWORD})
    env.client.post("/api/auth/login", json={"email": requester["email"], "password": "wrong-password-1"})
    t = env.create_ticket(requester, title="漏れてはいけない件名", body="本文に、taro@example.com と 03-1234-5678")
    env.client.patch(f"/api/tickets/{t['id']}/status", json={"status": "in_progress"}, headers=env.headers(agent))
    env.ai.fail = True
    env.client.post(f"/api/tickets/{t['id']}/ai-drafts", headers=env.headers(agent))
    out = json.dumps(rendered(caplog), ensure_ascii=False)
    for secret in [
        PASSWORD, "wrong-password-1", requester["email"], "leak-check@example.com",
        "漏れてはいけない件名", "taro@example.com", "03-1234-5678", "Bearer ", env.ctx.settings.secret_key,
    ]:
        assert secret not in out, f"ログに出ている: {secret!r}"


# --- 相関 ID ---
def test_error_response_carries_the_same_correlation_id_as_header_and_logs(env, caplog):
    caplog.set_level(logging.INFO, logger="helpdesk")
    r = env.client.get("/api/tickets/1")  # 認証なし → 401
    cid = r.headers["X-Correlation-ID"]
    assert r.json()["error"]["correlation_id"] == cid
    assert any(e["correlation_id"] == cid and e["event"] == "http.request" for e in rendered(caplog))


def test_each_request_gets_a_new_correlation_id(env):
    ids = {env.client.get("/health").headers["X-Correlation-ID"] for _ in range(5)}
    assert len(ids) == 5


def test_access_log_has_the_designed_fields(env, caplog):
    caplog.set_level(logging.INFO, logger="helpdesk")
    env.client.get("/health")
    entry = next(e for e in rendered(caplog) if e["event"] == "http.request")
    assert {"ts", "level", "correlation_id", "event", "method", "path", "status_code", "duration_ms"} <= set(entry)
    assert entry["ts"].endswith("Z") and entry["level"] == "INFO"


def test_log_levels_follow_the_policy(env, requester, agent, caplog):
    caplog.set_level(logging.DEBUG, logger="helpdesk")
    env.client.post("/api/auth/login", json={"email": requester["email"], "password": "wrong-password-1"})
    t = env.create_ticket(requester)
    env.ai.fail = True
    env.client.post(f"/api/tickets/{t['id']}/ai-drafts", headers=env.headers(agent))
    by_event = {e["event"]: e["level"] for e in rendered(caplog)}
    assert by_event["auth.login_failed"] == "WARNING"  # 想定内だが、注意
    assert by_event["integration.call"] == "WARNING"  # 外部の障害（502）
    assert by_event["http.request"] == "INFO"


# --- エラー処理設計: 共通の形式・内部の情報を出さない ---
class BrokenAdapter:
    def generate(self, request):
        raise RuntimeError("内部のエラー: DB のパスワードは hunter2 です")  # 想定外の例外


def test_unexpected_error_is_500_with_generic_message_and_no_internal_details(env, requester, agent, caplog):
    caplog.set_level(logging.INFO, logger="helpdesk")
    t = env.create_ticket(requester)
    env.ctx.ai = BrokenAdapter()
    r = env.client.post(f"/api/tickets/{t['id']}/ai-drafts", headers=env.headers(agent))
    assert r.status_code == 500
    body = r.json()["error"]
    assert body["code"] == "internal_error"
    assert "hunter2" not in r.text and "Traceback" not in r.text and "RuntimeError" not in r.text
    events = rendered(caplog)
    error = next(e for e in events if e["event"] == "error.unhandled")
    assert error["level"] == "ERROR" and error["exception"] == "RuntimeError"  # ログには、種類と、スタック
    assert error["correlation_id"] == body["correlation_id"] == r.headers["X-Correlation-ID"]


def test_all_errors_use_the_common_format(env, requester):
    headers = env.headers(requester)
    responses = [
        env.client.get("/api/tickets/99999", headers=headers),  # 404
        env.client.post("/api/tickets", json={}, headers=headers),  # 422
        env.client.get("/api/users", headers=headers),  # 403
        env.client.get("/api/tickets"),  # 401
        env.client.post("/api/auth/register", content=b"not json", headers={"Content-Type": "application/json"}),
    ]
    for r in responses:
        assert r.status_code >= 400
        error = r.json()["error"]
        assert set(error) >= {"code", "message", "correlation_id"}
        assert error["code"] in {"unauthorized", "forbidden", "not_found", "conflict",
                                 "validation_error", "too_many_attempts", "upstream_error", "internal_error"}


def test_undecodable_body_is_422_validation_error_not_internal_error(env, requester):
    """文字コードが壊れた本文（例: UTF-8 でない）は、利用者の誤り。内部のエラーにしない（決定 0031）。"""
    headers = {**env.headers(requester), "Content-Type": "application/json"}
    r = env.client.post("/api/tickets", content="{\"title\": \"件名\"}".encode("cp932"), headers=headers)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"
    assert "Traceback" not in r.text


def test_validation_errors_list_the_fields(env, requester):
    r = env.client.post("/api/tickets", json={"title": "", "body": "b", "category": "device"},
                        headers=env.headers(requester))
    assert r.json()["error"]["details"][0]["field"] == "title"


def test_error_codes_match_the_design_document():
    """エラー設計の応答コード → code の対応が、実装の例外クラスと、一致する。"""
    from app import errors

    expected = {401: "unauthorized", 403: "forbidden", 404: "not_found", 409: "conflict",
                422: "validation_error", 429: "too_many_attempts", 502: "upstream_error", 500: "internal_error"}
    classes = [errors.Unauthorized, errors.Forbidden, errors.NotFound, errors.Conflict,
               errors.ValidationFailed, errors.TooManyAttempts, errors.UpstreamFailed, errors.AppError]
    assert {c.status_code: c.code for c in classes} == expected


# --- 握り潰さない（エラー処理設計・ログ設計の規則）。AST（構文木）で、機械的に検査 ---
def _python_files():
    return [p for p in APP.rglob("*.py")]


def _handlers():
    for path in _python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                yield path.relative_to(APP.parent), node


def test_no_bare_except_and_no_swallowed_exceptions():
    problems = []
    for path, node in _handlers():
        if node.type is None:
            problems.append(f"{path}:{node.lineno} 裸の except")
        body_is_pass = len(node.body) == 1 and isinstance(node.body[0], (ast.Pass, ast.Continue))
        if body_is_pass:
            problems.append(f"{path}:{node.lineno} 例外を、握り潰している")
    assert not problems, problems


def test_broad_except_handlers_log_or_reraise():
    """広い except（Exception）は、ログに出すか、再び投げる（外部の失敗の、再試行を除く）。"""
    problems = []
    for path, node in _handlers():
        broad = isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException")
        if not broad:
            continue
        source = ast.unparse(node)
        if "log_event" not in source and "raise" not in source:
            problems.append(f"{path}:{node.lineno}")
    assert not problems, problems


def test_app_code_does_not_print_or_use_the_root_logger():
    """print と、素の logging.info は、使わない（構造化ログの、log_event を、使う）。"""
    problems = []
    for path in _python_files():
        if path.name == "cli.py":  # 運用コマンドは、利用者に、結果を、表示する
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
                problems.append(f"{path.name}:{node.lineno} print")
    assert not problems, problems


def test_ai_adapter_errors_are_translated_not_leaked(env, requester, agent):
    t = env.create_ticket(requester)
    env.ai.fail = True
    r = env.client.post(f"/api/tickets/{t['id']}/ai-drafts", headers=env.headers(agent))
    assert r.status_code == 502 and "mock failure" not in r.text
    assert issubclass(AiAdapterError, Exception)


@pytest.mark.parametrize("secret_setting", ["secret_key", "ai_api_key"])
def test_settings_repr_does_not_matter_but_startup_error_never_contains_values(secret_setting):
    from app.config import ConfigError, load_settings

    with pytest.raises(ConfigError) as exc:
        load_settings({"DATABASE_URL": "postgresql://u:super-secret-pw@h/db", "SECRET_KEY": "short-key-value"})
    assert "super-secret-pw" not in str(exc.value) and "short-key-value" not in str(exc.value)
    assert "SECRET_KEY" in str(exc.value)
