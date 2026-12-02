"""運用の、監視の報告（scripts/ops_report.py。運用・保守編 第 3 章。要件 NFR-OPS-004・NFR-OPS-006）の検査。

実際の、アプリのログ（構造化ログ）を、報告に、通す: ログの形式（ログ設計）と、報告が、ずれると、監視が、黙って、壊れる。
"""
from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("ops_report", ROOT / "scripts" / "ops_report.py")
ops = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
sys.modules["ops_report"] = ops
spec.loader.exec_module(ops)  # type: ignore[union-attr]

NOW = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)
T = ops.DEFAULT_THRESHOLDS


def line(event: str, minutes_ago: float = 1, **fields) -> str:
    ts = (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return json.dumps({"ts": ts, "level": "INFO", "correlation_id": fields.pop("cid", "c1"), "event": event, **fields})


def request(status=200, ms=50, path="/api/tickets", minutes_ago=1, cid="c1") -> str:
    return line("http.request", minutes_ago, cid=cid, method="GET", path=path, status_code=status, duration_ms=ms)


def run(lines, **kw):
    events, total, unparsed = ops.read_events(lines)
    summary = ops.summarize(events, total, unparsed)
    return summary, ops.evaluate(summary, kw.get("thresholds", T), NOW)


def rules(alerts) -> dict[str, str]:
    return {a.rule: a.level for a in alerts}


def test_healthy_traffic_has_no_alerts():
    _, alerts = run([request(ms=40 + i) for i in range(50)])
    assert alerts == []


def test_five_hundred_rate_warns_and_goes_critical():
    base = [request() for _ in range(100)]
    _, warn = run(base + [request(500) for _ in range(2)])
    assert rules(warn) == {"error_rate": "warn"}
    _, crit = run(base + [request(500) for _ in range(10)])
    assert rules(crit)["error_rate"] == "critical"


def test_small_samples_are_not_judged_by_rate():
    """3 件中 1 件の 500 は、33% だが、誤差。最小の件数に、満たなければ、率を、評価しない。"""
    _, alerts = run([request(), request(), request(500)])
    assert "error_rate" not in rules(alerts)


def test_latency_percentiles_and_thresholds():
    s, alerts = run([request(ms=100) for _ in range(95)] + [request(ms=4000) for _ in range(5)])
    assert s.p50_ms == 100 and s.p95_ms == 4000 and rules(alerts)["latency"] == "critical"
    s2, alerts2 = run([request(ms=100) for _ in range(80)] + [request(ms=1500) for _ in range(20)])
    assert s2.p95_ms == 1500 and rules(alerts2) == {"latency": "warn"}


def test_health_checks_are_excluded_from_traffic_but_keep_the_heartbeat():
    s, alerts = run([request(path="/health", minutes_ago=0.5) for _ in range(30)])
    assert s.requests == 0 and alerts == []  # 要求は、0 件。ただし、生きている（途絶では、ない）


def test_silence_is_critical_even_when_nothing_is_failing():
    """ログが、途絶えた（止まっている）ことが、最も、気づきにくい。失敗の、ログは、出ない。"""
    _, alerts = run([request(minutes_ago=30)])
    assert rules(alerts) == {"silence": "critical"}
    _, none = run([])
    assert rules(none) == {"silence": "critical"}


def test_login_failures_and_lockouts():
    _, warn = run([line("auth.login_failed", user_id=1) for _ in range(25)] + [request()])
    assert rules(warn) == {"login_failed": "warn"}
    _, crit = run([line("auth.login_failed") for _ in range(120)] + [line("auth.locked") for _ in range(3)] + [request()])
    assert rules(crit) == {"login_failed": "critical", "locked": "warn"}


def test_any_unhandled_error_is_critical():
    _, alerts = run([request(), line("error.unhandled", path="/api/x", exception="RuntimeError")])
    assert rules(alerts) == {"unhandled": "critical"}


def test_ai_warning_ratio_needs_enough_drafts():
    few = [line("ai_draft.created", warnings="external_url") for _ in range(5)] + [request()]
    assert "ai_warnings" not in rules(run(few)[1])
    many = [line("ai_draft.created", warnings="external_url") for _ in range(6)]
    many += [line("ai_draft.created", warnings="") for _ in range(6)] + [request()]
    assert rules(run(many)[1]) == {"ai_warnings": "warn"}


def test_unreadable_lines_are_counted_and_docker_prefixes_are_tolerated():
    prefixed = "api-1  | " + request()
    s, alerts = run([prefixed, "Traceback (most recent call last):", "  File x", "plain text", request()])
    assert s.requests == 2 and s.unparsed == 3
    assert rules(alerts) == {"log_format": "warn"}


def test_trace_follows_one_correlation_id():
    events, _, _ = ops.read_events([request(cid="aaa"), line("ai_draft.created", cid="bbb"), line("error.unhandled", cid="bbb")])
    assert [e["event"] for e in ops.trace(events, "bbb")] == ["ai_draft.created", "error.unhandled"]


def test_exit_codes_and_since_window(tmp_path, capsys):
    ok = tmp_path / "ok.log"
    ok.write_text("\n".join(request(ms=30 + i) for i in range(30)), encoding="utf-8")
    assert ops.main(["--file", str(ok), "--now", NOW.strftime("%Y-%m-%dT%H:%M:%SZ")]) == 0
    bad = tmp_path / "bad.log"
    bad.write_text("\n".join([request(), line("error.unhandled")]), encoding="utf-8")
    assert ops.main(["--file", str(bad), "--now", NOW.strftime("%Y-%m-%dT%H:%M:%SZ")]) == 2
    old = tmp_path / "old.log"  # 古い失敗は、窓の外
    old.write_text("\n".join([line("error.unhandled", minutes_ago=300)] + [request() for _ in range(25)]), encoding="utf-8")
    assert ops.main(["--file", str(old), "--since", "1h", "--now", NOW.strftime("%Y-%m-%dT%H:%M:%SZ")]) == 0
    capsys.readouterr()
    assert ops.main(["--file", str(bad), "--trace", "c1"]) == 0
    assert ops.main(["--file", str(bad), "--trace", "nope"]) == 1


def test_thresholds_file_lists_exactly_the_defaults():
    configured = json.loads((ROOT / "ops" / "thresholds.json").read_text(encoding="utf-8"))
    assert configured == T  # 閾値を、変える時は、ファイルを、直す。コードの既定と、ずれない


def test_duration_parser():
    assert ops.parse_duration("90m") == timedelta(minutes=90)
    with pytest.raises(ValueError):
        ops.parse_duration("1 hour")


# ---------- 実際の、アプリのログを、通す（形式の、ずれを、検出）----------


def test_real_application_logs_are_understood(env, requester, caplog):
    import logging

    from app.logging_setup import JsonFormatter

    caplog.set_level(logging.INFO, logger="helpdesk")
    env.client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "x" * 12})
    env.client.post("/api/auth/login", json={"email": requester["email"], "password": "y" * 12})
    env.client.get("/api/tickets", headers=env.headers(requester))
    env.client.get("/health")
    formatter = JsonFormatter()  # 実際に、標準出力へ出す、形式（1 行 1 件の JSON）
    out = [formatter.format(r) for r in caplog.records if r.name == "helpdesk"]
    events, total, unparsed = ops.read_events(out)
    summary = ops.summarize(events, total, unparsed)
    assert unparsed == 0
    assert summary.login_failed == 2  # ログのイベント名・項目が、報告と、一致している
    assert summary.requests >= 3 and summary.status_classes.get("2xx", 0) >= 1
    cid = next(e["correlation_id"] for e in events if e["event"] == "auth.login_failed")
    assert ops.trace(events, cid)  # 相関 ID で、同じ要求の、ログを、追える


def test_uvicorn_own_lines_are_not_a_format_problem_but_server_errors_are_reported():
    """実機の、ログには、uvicorn 自身の、文章の行（起動・アクセス）が、混ざる。読めない行に、数えると、誤った警告が、出た（#035）。"""
    lines = [
        "INFO:     Started server process [1]",
        'INFO:     172.20.0.4:59720 - "POST /api/auth/login HTTP/1.0" 401 Unauthorized',
        request(), request(),
    ]
    s, alerts = run(lines)
    assert s.unparsed == 0 and alerts == []
    _, bad = run(lines + ["ERROR:    Exception in ASGI application"])
    assert rules(bad) == {"server_error": "critical"}


def test_dockerfile_does_not_double_log_requests_with_the_access_log():
    """アプリが、要求を、構造化ログに、出す（http.request）。uvicorn の、アクセスログは、重複で、形式も、違う。"""
    assert "--no-access-log" in (ROOT / "Dockerfile").read_text(encoding="utf-8")


def test_every_threshold_is_documented():
    doc = (ROOT / "docs" / "ops" / "監視の設計.md").read_text(encoding="utf-8")
    missing = [key for key in T if f"`{key}`" not in doc]
    assert not missing, f"監視の設計に、ない閾値: {missing}"


def test_stack_trace_lines_after_a_server_error_are_not_counted_as_unreadable():
    """実機で、500 を、起こすと、uvicorn の ERROR の後に、スタックトレースが、数十行、続き、形式の乱れの、誤った警告が、出た（#035）。"""
    trace = ["ERROR:    Exception in ASGI application", "Traceback (most recent call last):", '  File "/x.py", line 1, in f',
             "    raise RuntimeError", "RuntimeError: boom"]
    s, alerts = run([request(), *trace, request(), request()])
    assert s.unparsed == 0 and rules(alerts) == {"server_error": "critical"}
    s2, _ = run([request(), "plain text that is not a trace", request()])
    assert s2.unparsed == 1  # トレースの、後でない、読めない行は、数える


def test_database_not_ready_is_critical():
    _, alerts = run([request(), line("health.not_ready", check="database")])
    assert rules(alerts) == {"not_ready": "critical"}
