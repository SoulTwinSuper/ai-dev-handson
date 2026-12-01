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
