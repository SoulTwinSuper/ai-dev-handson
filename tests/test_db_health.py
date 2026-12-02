"""データベースの、健康診断（scripts/db_health.sh。運用・保守編 第 4 章。要件 NFR-OPS-004）の検査。PostgreSQL が必要。

「異常を、見つける」ことを、実際に、異常を、作って、確かめる（取引を、開いたまま・ロック待ち・接続の逼迫）。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from app.db import normalize_url

pytestmark = pytest.mark.postgres
ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "db_health.sh"


def _psql_path() -> str | None:
    found = shutil.which("psql")
    if found:
        return found
    for candidate in Path("C:/Program Files/PostgreSQL").glob("*/bin/psql.exe"):
        return str(candidate)
    return None


@pytest.fixture
def database():
    base = normalize_url(os.environ["TEST_DATABASE_URL"])
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    name = f"health_{uuid.uuid4().hex[:10]}"
    with admin.connect() as conn:
        conn.execute(text(f"CREATE DATABASE {name}"))
    prefix = base.rsplit("/", 1)[0]
    engine = create_engine(f"{prefix}/{name}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE t (id int PRIMARY KEY, v text)"))
        conn.execute(text("INSERT INTO t VALUES (1, 'a')"))
    yield engine, f"{prefix.replace('+psycopg', '')}/{name}"
    engine.dispose()
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
    admin.dispose()


def run_health(url: str, **env) -> subprocess.CompletedProcess:
    psql = _psql_path()
    if psql is None:
        pytest.skip("psql が、ない")
    merged = {**os.environ, "DB_HEALTH_URL": url, "PATH": str(Path(psql).parent) + os.pathsep + os.environ["PATH"], **env}
    return subprocess.run(["bash", str(SCRIPT)], cwd=ROOT, env=merged, capture_output=True, text=True, encoding="utf-8")


def test_a_quiet_database_is_healthy(database):
    _, url = database
    result = run_health(url)
    assert result.returncode == 0, result.stdout
    assert "結果: 正常" in result.stdout and "接続" in result.stdout


def test_a_transaction_left_open_is_reported(database):
    engine, url = database
    conn = engine.connect()
    conn.execute(text("SELECT 1"))  # 取引を、開いたまま、放置
    try:
        time.sleep(1.5)
        result = run_health(url, DBH_IDLE_TX_WARN_SEC="1")
        assert result.returncode == 1 and "取引を開いたまま" in result.stdout and "WARN" in result.stdout
    finally:
        conn.close()


def test_lock_waits_are_reported(database):
    engine, url = database
    holder = engine.connect()
    holder.execute(text("UPDATE t SET v = 'b' WHERE id = 1"))  # 行を、ロックしたまま

    def blocked():
        with engine.connect() as other:
            other.execute(text("SET lock_timeout = '6s'"))
            try:
                other.execute(text("UPDATE t SET v = 'c' WHERE id = 1"))
            except Exception:  # ロックの待ちが、切れる（この検査は、待っている間に、見る）
                other.rollback()

    thread = threading.Thread(target=blocked)
    thread.start()
    try:
        time.sleep(1.5)
        result = run_health(url)
        assert result.returncode == 1 and "ロック待ち" in result.stdout
    finally:
        holder.rollback()
        holder.close()
        thread.join()


def test_connection_pressure_goes_critical_with_a_low_threshold(database):
    _, url = database
    result = run_health(url, DBH_CONN_CRIT_PCT="1", DBH_CONN_WARN_PCT="1")
    assert result.returncode == 2 and "CRIT" in result.stdout  # 閾値を、下げる → 重大（終了コード 2）


def test_unreachable_database_is_critical():
    result = run_health("postgresql://nobody@127.0.0.1:1/none")
    assert result.returncode == 2 and "接続できない" in result.stdout


def test_script_is_read_only():
    """健康診断は、読み取りだけ（何も、変更しない・接続を、切らない）。全ての問い合わせが、SELECT か SHOW。"""
    import re

    body = SCRIPT.read_text(encoding="utf-8")
    queries = re.findall(r'q "([^"]+)"', body) + re.findall(r"q '([^']+)'", body)
    assert len(queries) >= 8
    for query in queries:
        assert query.lstrip().upper().startswith(("SELECT", "SHOW")), query
    assert "pg_terminate_backend" not in body and "pg_cancel_backend" not in body
