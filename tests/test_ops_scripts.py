"""運用の、補助のスクリプト（notify.sh・backup_status.sh）と、systemd の設定の検査（運用・保守編 第 5 章。要件 NFR-OPS-005・NFR-OPS-004）。

「通知が、届く」「古いバックアップを、見つける」ことを、実際に、異常を、作って、確かめる。
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NOTIFY = ROOT / "scripts" / "notify.sh"
STATUS = ROOT / "scripts" / "backup_status.sh"
SYSTEMD = ROOT / "deploy" / "systemd"


def sh(script: Path, *args: str, **env) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(script), *args], cwd=ROOT, env={**os.environ, **env},
        capture_output=True, text=True, encoding="utf-8",
    )


# ---------- notify.sh ----------


def test_notification_is_always_recorded_with_severity_subject_and_host(tmp_path):
    log = tmp_path / "n.log"
    result = sh(NOTIFY, "critical", "バックアップに失敗", "終了コード 1", NOTIFY_LOG=str(log))
    assert result.returncode == 0
    line = log.read_text(encoding="utf-8").strip()
    parts = [p.strip() for p in line.split("|")]
    assert parts[1] == "critical" and parts[3] == "バックアップに失敗" and parts[4] == "終了コード 1"
    assert parts[0].endswith("Z")  # UTC の時刻


def test_invalid_severity_is_refused(tmp_path):
    result = sh(NOTIFY, "urgent", "x", NOTIFY_LOG=str(tmp_path / "n.log"))
    assert result.returncode == 2 and not (tmp_path / "n.log").exists()


class Receiver(BaseHTTPRequestHandler):
    bodies: list[bytes] = []

    def do_POST(self):
        Receiver.bodies.append(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


def test_webhook_receives_the_json_and_never_a_secret(tmp_path):
    if not _has("curl"):
        pytest.skip("curl が、ない")
    Receiver.bodies = []
    server = HTTPServer(("127.0.0.1", 0), Receiver)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/hook"
        result = sh(NOTIFY, "warn", 'subject with "quotes"', "detail", NOTIFY_LOG=str(tmp_path / "n.log"), NOTIFY_WEBHOOK_URL=url)
        assert result.returncode == 0
    finally:
        server.shutdown()
    # 引用符を、含んでも、JSON として、読める（日本語は、Linux では、そのまま、送れる。Windows の curl は、引数を、別の文字コードに、変えるため、この検査は、英数字）
    payload = json.loads(Receiver.bodies[0])
    assert payload["severity"] == "warn" and payload["subject"] == 'subject with "quotes"' and "host" in payload


def test_failed_delivery_still_leaves_a_record_and_reports_failure(tmp_path):
    if not _has("curl"):
        pytest.skip("curl が、ない")
    log = tmp_path / "n.log"
    result = sh(NOTIFY, "critical", "停止", NOTIFY_LOG=str(log), NOTIFY_WEBHOOK_URL="http://127.0.0.1:1/none")
    assert result.returncode == 1  # 送れなかった
    text = log.read_text(encoding="utf-8")
    assert "| critical |" in text and "通知の送信に失敗" in text  # 記録は、残る（通知の失敗も、記録）


def _has(command: str) -> bool:
    return subprocess.run(["bash", "-c", f"command -v {command}"], capture_output=True).returncode == 0


# ---------- backup_status.sh ----------


def make_backup(directory: Path, name="helpdesk-20261203-030000.dump", size=5000, age_hours=1, checksum=True, corrupt=False):
    path = directory / name
    path.write_bytes(os.urandom(size))
    if checksum:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        (directory / f"{name}.sha256").write_text(f"{'0' * 64 if corrupt else digest}  {name}\n", encoding="utf-8")
    old = time.time() - age_hours * 3600
    os.utime(path, (old, old))
    return path


def test_fresh_backup_with_a_matching_checksum_is_healthy(tmp_path):
    make_backup(tmp_path, age_hours=2)
    result = sh(STATUS, str(tmp_path))
    assert result.returncode == 0 and "結果: 正常" in result.stdout and "チェックサム: 一致" in result.stdout


def test_a_stale_backup_is_reported_because_the_timer_may_have_stopped_silently(tmp_path):
    make_backup(tmp_path, age_hours=40)
    result = sh(STATUS, str(tmp_path))
    assert result.returncode == 1 and "古い" in result.stdout
    assert sh(STATUS, str(tmp_path), BACKUP_MAX_AGE_HOURS="48").returncode == 0  # 上限は、設定で、変える


def test_missing_backups_are_critical(tmp_path):
    result = sh(STATUS, str(tmp_path))
    assert result.returncode == 2 and "ない" in result.stdout


def test_corrupt_empty_and_unverifiable_backups_are_reported(tmp_path):
    make_backup(tmp_path, corrupt=True)
    assert "破損" in sh(STATUS, str(tmp_path)).stdout and sh(STATUS, str(tmp_path)).returncode == 1
    empty = tmp_path / "e"
    empty.mkdir()
    make_backup(empty, size=10)
    assert "小さすぎる" in sh(STATUS, str(empty)).stdout
    nosum = tmp_path / "n"
    nosum.mkdir()
    make_backup(nosum, checksum=False)
    assert "チェックサムの、ファイルが、ない" in sh(STATUS, str(nosum)).stdout


def test_the_newest_backup_is_the_one_judged(tmp_path):
    make_backup(tmp_path, name="helpdesk-20261201-030000.dump", age_hours=60)
    make_backup(tmp_path, name="helpdesk-20261203-030000.dump", age_hours=3)
    assert sh(STATUS, str(tmp_path)).returncode == 0  # 古い世代が、あっても、最新が、新しければ、正常


# ---------- systemd ----------


def test_every_scheduled_service_notifies_on_failure_and_the_template_exists():
    for name in ("helpdesk-backup.service", "helpdesk-audit-seal.service", "helpdesk-backup-check.service"):
        assert "OnFailure=helpdesk-notify@%n.service" in (SYSTEMD / name).read_text(encoding="utf-8"), name
    template = (SYSTEMD / "helpdesk-notify@.service").read_text(encoding="utf-8")
    assert "scripts/notify.sh critical" in template and "%i" in template
    live = [x for x in template.splitlines() if not x.lstrip().startswith("#")]
    assert not any("NOTIFY_WEBHOOK_URL=" in x for x in live)  # 値は、ユニットに、書かない（コメントでの、例のみ）


def test_the_backup_freshness_check_runs_after_the_backup_every_day():
    timer = (SYSTEMD / "helpdesk-backup-check.timer").read_text(encoding="utf-8")
    backup = (SYSTEMD / "helpdesk-backup.timer").read_text(encoding="utf-8")
    assert "09:00:00" in timer and "03:00:00" in backup and "Persistent=true" in timer


def test_shell_scripts_have_valid_syntax():
    for name in ("notify.sh", "backup_status.sh", "db_health.sh"):
        assert subprocess.run(["bash", "-n", str(ROOT / "scripts" / name)], capture_output=True).returncode == 0


# ---------- restore_drill.sh（壊す訓練。誤って、本番で、実行しない）----------

DRILL = ROOT / "scripts" / "restore_drill.sh"


def test_restore_drill_refuses_to_run_outside_a_drill_project():
    for project in ("helpdesk", "soul-twin", ""):
        result = sh(DRILL, COMPOSE_PROJECT_NAME=project, DRILL_CONFIRM=f"destroy-{project}")
        assert result.returncode == 2 and "訓練用" in result.stdout, project


def test_restore_drill_needs_an_explicit_confirmation_naming_the_project():
    assert sh(DRILL, COMPOSE_PROJECT_NAME="drill-x").returncode == 2
    wrong = sh(DRILL, COMPOSE_PROJECT_NAME="drill-x", DRILL_CONFIRM="destroy-drill-y")
    assert wrong.returncode == 2 and "DRILL_CONFIRM=destroy-drill-x" in wrong.stdout


def test_restore_drill_covers_the_whole_recovery_and_measures_rto_and_rpo():
    body = DRILL.read_text(encoding="utf-8")
    for needle in ("down -v", "pg_restore", "tar -C /data/attachments -xzf", "smoke.sh", "RTO", "RPO", "--wait"):
        assert needle in body, needle
    assert body.index("backup_db.sh") < body.index("down -v") < body.index("pg_restore")  # 順序: 取る → 壊す → 戻す


# ---------- 機器（ホスト）で、直接、動かす、スクリプトは、OS の、標準の Python でも、動く ----------

HOST_SCRIPTS = ("ops_report.py", "eol_check.py", "check_env_strength.py", "attack_probe.py")


def test_scripts_run_on_the_host_stay_compatible_with_python_3_10():
    """サーバー（Ubuntu 22.04）の標準の Python は、3.10。確認環境で、`datetime.UTC`（3.11 以降）が、使えず、報告が、動かなかった（#034）。"""
    import ast

    for name in HOST_SCRIPTS:
        source = (ROOT / "scripts" / name).read_text(encoding="utf-8")
        ast.parse(source, feature_version=(3, 10))  # 3.11 以降の、文法（except* など）を、使っていない
        for line in source.splitlines():
            if line.startswith("from datetime import"):
                names = [n.strip() for n in line.split("import", 1)[1].split(",")]
                assert "UTC" not in names, f"{name}: datetime.UTC は、3.11 以降（timezone.utc を、使う）"
        assert "tomllib" not in source and "datetime.UTC" not in source, name


def test_every_shell_script_is_committed_as_executable():
    """実行権限が無いと、Linux で `scripts/x.sh` が、Permission denied になる（確認環境で見つかった）。"""
    import subprocess

    out = subprocess.run(
        ["git", "ls-files", "-s", "scripts/*.sh"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    not_exec = [line.split("\t")[1] for line in out.splitlines() if not line.startswith("100755")]
    assert not_exec == []
