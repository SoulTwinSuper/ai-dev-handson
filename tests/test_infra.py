"""インフラの設定の検査（NFR-SEC-002・NFR-SEC-003・NFR-OPS-002・NFR-OPS-003・NFR-AVL-001・NFR-MNT-001・NFR-DATA-001）。

構成ファイル（Compose・nginx・スクリプト）は、動かさなくても、「してはいけないこと」を、機械で、検査できる。
実際に起動しての確認は、確認環境で行う（docs/infra/確認環境での確認結果.md）。
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent


ONE_SHOT = {"migrate", "audit"}  # 1 回だけ実行して終了するサービス（データベースの構造の変更・監査ログの封印）


class ComposeLoader(yaml.SafeLoader):
    """Compose の独自のタグ（!reset・!override）を、読める。"""


ComposeLoader.add_constructor("!reset", lambda loader, node: "!reset")
ComposeLoader.add_constructor("!override", lambda loader, node: loader.construct_sequence(node, deep=True))


def load(name: str) -> dict:
    return yaml.load((ROOT / name).read_text(encoding="utf-8"), Loader=ComposeLoader)  # noqa: S506


@pytest.fixture(scope="module")
def dev():
    return load("docker-compose.yml")


@pytest.fixture(scope="module")
def prod():
    return load("docker-compose.production.yml")


def merged_ports(dev, prod, service):
    """上書きを重ねた、結果の、公開ポート。"""
    override = prod.get("services", {}).get(service, {}).get("ports")
    if override == "!reset":
        return []
    if override is not None:
        return override
    return dev["services"].get(service, {}).get("ports", [])


# --- 通信の暗号化・公開の範囲（NFR-SEC-002）---
def test_only_the_edge_is_published_to_the_outside_in_production(dev, prod):
    services = set(dev["services"]) | set(prod["services"])
    published = {s: merged_ports(dev, prod, s) for s in services if merged_ports(dev, prod, s)}
    assert set(published) == {"edge"}, f"edge 以外が、公開されている: {published}"


def test_database_and_api_are_never_published_in_production(dev, prod):
    assert merged_ports(dev, prod, "db") == [] and merged_ports(dev, prod, "api") == []


def test_development_ports_are_limited_to_the_local_machine(dev):
    """Docker の ports は、ufw を迂回する。開発でも、公開範囲を、明示（Soul-Twin #120）。"""
    for name, service in dev["services"].items():
        for port in service.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), f"{name}: {port} が、0.0.0.0 に、公開される"


def test_edge_redirects_http_to_https_and_uses_modern_tls():
    conf = (ROOT / "deploy" / "nginx" / "edge.conf").read_text(encoding="utf-8")
    assert "return 301 https://$host$request_uri;" in conf
    assert "ssl_protocols TLSv1.2 TLSv1.3;" in conf
    assert not re.search(r"TLSv1[^.]|TLSv1\.1|SSLv", conf.replace("TLSv1.2", "").replace("TLSv1.3", ""))


def test_edge_sets_the_security_headers():
    conf = (ROOT / "deploy" / "nginx" / "edge.conf").read_text(encoding="utf-8")
    for header in ("Strict-Transport-Security", "X-Content-Type-Options", "X-Frame-Options",
                   "Content-Security-Policy", "Referrer-Policy"):
        assert f'add_header {header} ' in conf, f"{header} がない"
    assert "server_tokens off;" in conf


def test_edge_limits_login_attempts_and_upload_size():
    conf = (ROOT / "deploy" / "nginx" / "edge.conf").read_text(encoding="utf-8")
    assert "limit_req_zone" in conf and "location = /api/auth/login" in conf and "limit_req zone=login" in conf
    assert "client_max_body_size 6m;" in conf  # 添付 5MB ＋ 余裕


def test_the_private_key_is_passed_as_a_secret_not_committed():
    prod = load("docker-compose.production.yml")
    assert set(prod["secrets"]) == {"tls_fullchain", "tls_privkey"}
    assert set(prod["services"]["edge"]["secrets"]) == {"tls_fullchain", "tls_privkey"}
    ignore = (ROOT / "deploy" / "certs" / ".gitignore").read_text(encoding="utf-8")
    assert ignore.splitlines()[0] == "*"  # 証明書・鍵は、git に入れない
    tracked = subprocess.run(["git", "ls-files", "deploy/certs"], cwd=ROOT, capture_output=True, text=True).stdout
    assert [line for line in tracked.split() if not line.endswith(".gitignore")] == []


# --- 認証情報の外出し（NFR-SEC-003）---
def test_production_has_no_default_credentials(prod):
    text = (ROOT / "docker-compose.production.yml").read_text(encoding="utf-8")
    assert "change-me" not in text and "minioadmin" not in text
    for name in ("POSTGRES_PASSWORD", "SECRET_KEY"):
        assert f"${{{name}:?" in text, f"{name} が、必須（${{{name}:?…}}）になっていない"
    assert re.search(r"\$\{(?:POSTGRES_PASSWORD|SECRET_KEY):-", text) is None  # 既定値を、持たない


def test_secrets_are_not_written_in_the_compose_files(dev, prod):
    for name in ("docker-compose.yml", "docker-compose.production.yml"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert not re.search(r"(?i)(password|secret_key|api_key)\s*[:=]\s*[\"']?[A-Za-z0-9+/]{16,}", text), name


# --- 再起動と死活確認（NFR-AVL-001・NFR-OPS-003。Soul-Twin #118）---
def test_every_service_restarts_automatically_in_production(prod):
    """再起動の後に、戻らず、3 日間、停止した事故（Soul-Twin #118）の、再発防止。"""
    # 構造の変更（migrate）は、1 回だけ実行して、終了する（常駐しない）。それ以外は、全て、常駐
    missing = [name for name, service in prod["services"].items()
               if name not in ONE_SHOT and service.get("restart") != "always"]
    assert not missing, f"restart: always がない: {missing}"
    assert prod["services"]["migrate"]["restart"] == "no"  # 失敗した構造の変更を、繰り返さない


def test_every_service_has_a_health_check(dev, prod):
    for name in (set(dev["services"]) | set(prod["services"])) - ONE_SHOT:
        service = {**dev["services"].get(name, {}), **prod["services"].get(name, {})}
        assert "healthcheck" in service, f"{name} に、healthcheck がない"


def test_the_application_starts_only_after_the_migration_succeeded(prod):
    """構造の変更が失敗したら、アプリは、起動しない（古い構造に、新しいアプリが、つながらない）。決定 0038。"""
    assert prod["services"]["api"]["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert prod["services"]["api"]["environment"]["AUTO_CREATE_TABLES"] == "false"  # 表は、マイグレーションが作る
    assert prod["services"]["migrate"]["command"] == ["python", "-m", "app.migrate"]


def test_services_start_in_dependency_order_after_healthy(prod):
    assert prod["services"]["web"]["depends_on"]["api"]["condition"] == "service_healthy"
    assert prod["services"]["edge"]["depends_on"]["web"]["condition"] == "service_healthy"


def test_the_external_monitor_exists_and_checks_health():
    workflow = (ROOT / ".github" / "workflows" / "uptime.yml").read_text(encoding="utf-8")
    assert "schedule:" in workflow and "/health" in workflow and "UPTIME_URL" in workflow


def test_nginx_resolves_upstream_names_on_every_request():
    """接続先のコンテナを、作り直すと、IP が変わる。名前を、起動時に、固定すると、502 になる（#013）。"""
    for path in ("deploy/nginx/edge.conf", "frontend/nginx.conf"):
        lines = (ROOT / path).read_text(encoding="utf-8").splitlines()
        conf = chr(10).join(line for line in lines if not line.strip().startswith("#"))  # コメントは、除く
        assert "resolver 127.0.0.11" in conf, f"{path}: Docker の名前解決の指定がない"
        fixed = re.search(r"proxy_pass\s+http://(api|web):", conf)
        assert not fixed, f"{path}: 接続先が、固定の名前（起動時に、IP を覚える）"
        assert re.search(r"proxy_pass\s+\$\w+;", conf)


# --- 資源の制限・権限（セキュリティ・運用）---
def test_logs_are_rotated_and_memory_is_limited(prod):
    for name, service in prod["services"].items():
        assert service["logging"]["options"]["max-size"], f"{name}: ログに上限がない（ディスクを、埋める）"
        assert service["mem_limit"], f"{name}: メモリの上限がない"


def test_containers_drop_privileges(prod):
    for name in ("api", "web", "edge"):
        service = prod["services"][name]
        assert service["cap_drop"] == ["ALL"] and "no-new-privileges:true" in service["security_opt"], name


def test_images_are_pinned_and_run_as_non_root():
    for path in ("Dockerfile", "frontend/Dockerfile"):
        text = (ROOT / path).read_text(encoding="utf-8")
        for image in re.findall(r"^FROM\s+(\S+)", text, re.M):
            assert ":" in image and not image.endswith(":latest"), f"{path}: {image} のバージョンが、固定されていない"
    assert "USER appuser" in (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "nginx-unprivileged" in (ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    assert "nginx-unprivileged" in (ROOT / "docker-compose.production.yml").read_text(encoding="utf-8")


# --- 添付ファイルは、コンテナを作り直しても、消えない ---
def test_attachments_survive_recreating_the_container(prod):
    api = prod["services"]["api"]
    assert api["environment"]["ATTACHMENT_DIR"] == "/data/attachments"
    assert "attachments:/data/attachments" in api["volumes"] and "attachments" in prod["volumes"]


def test_image_files_are_readable_by_the_application_user_whatever_the_servers_umask():
    """サーバーの umask が厳しくても、イメージの中の、ファイルを、実行ユーザーが、読める（#019）。"""
    assert "chmod -R a+rX /srv/app" in (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "umask 022" in (ROOT / "scripts" / "deploy.sh").read_text(encoding="utf-8")


def test_the_application_user_can_write_the_attachment_directory():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "/data/attachments" in dockerfile and "chown" in dockerfile  # 権限のないユーザーが、書き込める


# --- 反映（NFR-MNT-001）---
def test_deploy_script_uses_both_compose_files_and_can_roll_back():
    script = (ROOT / "scripts" / "deploy.sh").read_text(encoding="utf-8")
    assert "-f docker-compose.yml -f docker-compose.production.yml" in script  # 片方だけで、起動しない
    for step in ("smoke.sh", "ロールバック", "git checkout --quiet \"$previous\"", "chmod", "disk_check.sh"):
        assert step in script or step == "chmod" and "600" in script, f"deploy.sh に、{step} がない"


def test_deploy_script_re_executes_the_fetched_version_of_itself():
    """取得した版の手順（事前のバックアップなど）で、反映する。古い版の手順のままだと、新しい手順は、その反映に、効かない（#020）。"""
    script = (ROOT / "scripts" / "deploy.sh").read_text(encoding="utf-8")
    assert "DEPLOY_REEXECED" in script and "DEPLOY_PREVIOUS" in script and 'exec "$ROOT/scripts/deploy.sh"' in script
    assert "backup_db.sh" in script and "migrations" in script  # 構造の変更を含む時の、事前のバックアップ


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash がない")
@pytest.mark.parametrize("name", ["deploy.sh", "smoke.sh", "disk_check.sh", "backup_db.sh", "gen_selfsigned_cert.sh"])
def test_shell_scripts_have_valid_syntax(name):
    result = subprocess.run(["bash", "-n", str(ROOT / "scripts" / name)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_the_restore_script_refuses_to_overwrite_the_production_database():
    script = (ROOT / "scripts" / "backup_db.sh").read_text(encoding="utf-8")
    assert '[ "$name" != "$db_name" ]' in script


# --- 設計書と、設定の、一致 ---
def test_environment_variables_in_compose_are_documented_in_the_example():
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    text = (ROOT / "docker-compose.production.yml").read_text(encoding="utf-8")
    for name in set(re.findall(r"\$\{([A-Z_]+)[:}-]", text)):
        assert name in example, f"{name} が、.env.example にない"


def test_nginx_config_is_mounted_as_a_directory_not_as_single_files(prod):
    """1 つのファイルだけを、マウントすると、git checkout で置き換わった時、古い内容が、見え続ける（#015）。"""
    volumes = prod["services"]["edge"]["volumes"]
    assert "./deploy/nginx:/etc/nginx/conf.d:ro" in volumes
    assert not any(v.endswith(".conf:ro") or v.endswith(".inc:ro") for v in volumes)


def test_a_failed_precheck_in_the_reexecuted_deploy_restores_the_previous_version():
    """取得した版の手順が、事前の確認で、失敗した時は、取得前の版に、戻す（#028。コードだけ、進んだ状態を、残さない）。"""
    script = (ROOT / "scripts" / "deploy.sh").read_text(encoding="utf-8")
    assert "trap " in script and "EXIT" in script
    trap = script[script.index("trap "):script.index("# ① 事前の確認")]
    assert 'git checkout --quiet "$previous"' in trap and "DEPLOY_REEXECED" in trap and '"$rc" = "2"' in trap


def test_production_turns_off_the_development_only_settings_it_inherits(dev, prod):
    """本番は、開発の compose に、重ねて、使う。**開発だけの設定は、本番で、明示的に、上書きする**（#029）。"""
    dev_env = dev["services"]["api"]["environment"]
    prod_env = prod["services"]["api"]["environment"]
    assert dev_env["API_DOCS_ENABLED"] == "true"  # 開発は、API の文書が、見える
    assert prod_env["API_DOCS_ENABLED"] == "false"  # 本番は、重ねても、見えない
    assert prod_env["AUTO_CREATE_TABLES"] == "false"


def test_smoke_does_not_combine_pipefail_with_grep_q_on_commands_that_keep_writing():
    """`set -o pipefail` の下で、`コマンド | grep -q` は、左側が、SIGPIPE で、失敗する（#030）。"""
    smoke = (ROOT / "scripts" / "smoke.sh").read_text(encoding="utf-8")
    assert "pipefail" in smoke
    assert 'dbx "$sql" |' not in smoke and 'dbx "$sql"|' not in smoke


def test_deploy_refuses_to_run_twice_at_the_same_time_and_keeps_the_lock_across_the_reexec():
    """同時に、2 つの反映を、実行しない（#031）。やり直し（exec）の後も、ロックは、開いたまま、引き継がれる。"""
    script = (ROOT / "scripts" / "deploy.sh").read_text(encoding="utf-8")
    lock = script[script.index("exec 9>"):script.index("# 「前の状態」")]
    assert 'flock -n 9' in lock and "exit 3" in lock
    after = script[script.index("同時に、2 つの反映"):]
    assert 'if [ -z "${DEPLOY_REEXECED:-}" ]' in after  # やり直しでは、取り直さない
    assert ".deploy.lock" in (ROOT / ".gitignore").read_text(encoding="utf-8")

