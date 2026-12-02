"""NFR-OPS-003: 外形監視が、見に来る /health。"""
from app.config import APP_VERSION


def test_health_returns_ok(env):
    r = env.client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["version"] == APP_VERSION == "0.7.0"


def test_unknown_path_is_404_in_common_error_format(env):
    r = env.client.get("/no-such-path")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_every_response_has_correlation_id_header(env):
    r = env.client.get("/health")
    assert len(r.headers["X-Correlation-ID"]) == 32


def test_ready_is_ok_when_the_database_answers(env):
    r = env.client.get("/health/ready")
    assert r.status_code == 200 and r.json() == {"status": "ok", "checks": {"database": "ok"}}


def test_ready_is_503_and_reveals_nothing_when_the_database_is_down(env, monkeypatch):
    """/health は、データベースが、落ちても、200 のまま。実機で、確認し、外形監視が、DB の停止を、見逃す、穴だった（#037）。"""
    from sqlalchemy.orm import Session

    def broken(self, *args, **kwargs):
        raise RuntimeError("could not connect to server: host=secret-db.internal password=hunter2")

    monkeypatch.setattr(Session, "execute", broken)
    live = env.client.get("/health")
    ready = env.client.get("/health/ready")
    assert live.status_code == 200  # プロセスは、生きている（再起動の判断では、再起動しない）
    assert ready.status_code == 503 and ready.json() == {"status": "unavailable", "checks": {"database": "failed"}}
    assert "secret-db" not in ready.text and "hunter2" not in ready.text  # 内部の詳細は、返さない


def test_ready_needs_no_login_and_the_monitors_watch_it():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    assert "/health/ready" in (root / ".github" / "workflows" / "uptime.yml").read_text(encoding="utf-8")
    assert "/health/ready" in (root / "scripts" / "smoke.sh").read_text(encoding="utf-8")
