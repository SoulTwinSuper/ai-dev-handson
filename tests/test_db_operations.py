"""データベースの運用の検査: 保持期間（NFR-DATA-001）・接続と時間の上限（決定 0042）・バックアップと復元（NFR-OPS-002）。"""
import os
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.config import ConfigError, load_settings
from app.db import make_engine, normalize_url
from app.models import Ticket
from app.services.retention_service import retention_candidates, retention_cutoff
from tests.conftest import make_settings
from tests.test_db_migrations import alembic_config, database  # noqa: F401  （同じ、データベースの準備を、使う）

ROOT = Path(__file__).resolve().parent.parent
VALID = {"DATABASE_URL": "sqlite://", "SECRET_KEY": "f3a9c1e07b5d42a8916c0de4b7a35f21e8d6c9b0"}


# --- 保持期間（NFR-DATA-001）---
def add_ticket(env, requester, *, status, closed_at):
    t = env.create_ticket(requester)
    with env.ctx.session_factory() as db:
        row = db.get(Ticket, t["id"])
        row.status, row.closed_at = status, closed_at
        db.commit()
    return t["id"]


def test_tickets_closed_more_than_3_years_ago_are_listed_oldest_first(env, requester):
    """NFR-DATA-001: クローズから 3 年を過ぎたものだけを、削除の対象として、一覧する（古い順）。"""
    now = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    older = add_ticket(env, requester, status="closed", closed_at=datetime(2023, 6, 1, tzinfo=UTC))
    oldest = add_ticket(env, requester, status="closed", closed_at=datetime(2022, 1, 1, tzinfo=UTC))
    add_ticket(env, requester, status="closed", closed_at=datetime(2024, 1, 1, tzinfo=UTC))  # 3 年以内
    add_ticket(env, requester, status="resolved", closed_at=None)
    with env.ctx.session_factory() as db:
        assert [t.id for t in retention_candidates(db, now)] == [oldest, older]
        assert [t.id for t in retention_candidates(db, now, limit=1)] == [oldest]


def test_the_retention_boundary_is_exactly_3_years(env, requester):
    now = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    just_over = add_ticket(env, requester, status="closed", closed_at=datetime(2023, 12, 5, 11, 59, tzinfo=UTC))
    add_ticket(env, requester, status="closed", closed_at=datetime(2023, 12, 5, 12, 0, tzinfo=UTC))  # ちょうど 3 年は、対象外
    with env.ctx.session_factory() as db:
        assert [t.id for t in retention_candidates(db, now)] == [just_over]


def test_leap_day_boundary_falls_back_to_february_28():
    assert retention_cutoff(datetime(2028, 2, 29, tzinfo=UTC)) == datetime(2025, 2, 28, tzinfo=UTC)


def test_retention_list_command_prints_ids_and_dates_but_never_titles(env, requester, tmp_path, monkeypatch, capsys):
    from app.cli import main

    add_ticket(env, requester, status="closed", closed_at=datetime(2020, 1, 1, tzinfo=UTC))
    db_file = tmp_path / "cli.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("SECRET_KEY", "f3a9c1e07b5d42a8916c0de4b7a35f21e8d6c9b0")
    engine = make_engine(f"sqlite:///{db_file}")
    from app.db import Base

    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text(
            "insert into users (id, email, password_hash, role, active, failed_login_count, created_at) "
            "values (1, 'a@example.com', 'x', 'requester', 1, 0, '2020-01-01')"))
        conn.execute(text(
            "insert into tickets (id, title, body, category, status, requester_id, created_at, updated_at, closed_at) "
            "values (7, '個人名を含む件名', 'b', 'device', 'closed', 1, '2020-01-01', '2020-01-01', '2020-01-02')"))
    assert main(["retention-list"]) == 0
    out = capsys.readouterr().out
    assert "#7" in out and "2020-01-02" in out and "個人名" not in out
    assert "削除は、人の承認" in out


# --- 設定（接続と時間の上限）---
def test_database_settings_have_designed_defaults():
    s = load_settings(VALID)
    assert (s.db_pool_size, s.db_max_overflow, s.db_pool_timeout_seconds) == (20, 10, 10)
    assert (s.db_statement_timeout_ms, s.db_lock_timeout_ms, s.db_idle_in_transaction_timeout_ms) == (30000, 5000, 60000)
    assert s.auto_create_tables is True


@pytest.mark.parametrize("name,value", [("DB_POOL_SIZE", "0"), ("DB_STATEMENT_TIMEOUT_MS", "-5"), ("DB_LOCK_TIMEOUT_MS", "abc"),
                                        ("AUTO_CREATE_TABLES", "maybe")])
def test_invalid_database_settings_fail_and_name_the_setting(name, value):
    with pytest.raises(ConfigError) as exc:
        load_settings({**VALID, name: value})
    assert name in str(exc.value)


def test_production_can_turn_off_automatic_table_creation():
    assert load_settings({**VALID, "AUTO_CREATE_TABLES": "false"}).auto_create_tables is False


# --- PostgreSQL での、接続の上限 ---
def pg_settings(**overrides):
    return make_settings(os.environ.get("TEST_DATABASE_URL", "sqlite://"), **overrides)


@pytest.mark.postgres
def test_connection_limits_are_applied_on_the_server_side():
    settings = pg_settings(db_statement_timeout_ms=1500, db_lock_timeout_ms=2500, db_idle_in_transaction_timeout_ms=3500)
    engine = make_engine(settings.database_url, settings)
    with engine.connect() as conn:
        shown = {name: conn.execute(text(f"show {name}")).scalar() for name in
                 ("statement_timeout", "lock_timeout", "idle_in_transaction_session_timeout")}
    assert shown == {"statement_timeout": "1500ms", "lock_timeout": "2500ms", "idle_in_transaction_session_timeout": "3500ms"}
    assert engine.pool.size() == settings.db_pool_size


@pytest.mark.postgres
def test_a_runaway_query_is_stopped_by_the_statement_timeout():
    settings = pg_settings(db_statement_timeout_ms=300)
    engine = make_engine(settings.database_url, settings)
    started = time.monotonic()
    with engine.connect() as conn, pytest.raises(OperationalError):
        conn.execute(text("select pg_sleep(5)"))
    assert time.monotonic() - started < 3


@pytest.mark.postgres
def test_a_transaction_left_open_is_closed_by_the_server():
    settings = pg_settings(db_idle_in_transaction_timeout_ms=500)
    engine = make_engine(settings.database_url, settings)
    with engine.connect() as conn:
        conn.execute(text("select 1"))  # 取引を、開いたまま
        time.sleep(1.2)
        with pytest.raises(OperationalError):
            conn.execute(text("select 1"))


# --- バックアップと復元 ---
BACKUP = ROOT / "scripts" / "backup_db.sh"
needs_tools = pytest.mark.skipif(
    not all(shutil.which(c) for c in ("bash", "pg_dump", "pg_restore", "psql", "sha256sum", "openssl")),
    reason="bash・PostgreSQL の道具・sha256sum・openssl が、ない")


@pytest.fixture
def migrated(database):  # noqa: F811
    url, engine = database
    command.upgrade(alembic_config(), "head")
    with engine.begin() as conn:
        conn.execute(text("insert into users (email, password_hash, role, active, failed_login_count, created_at) "
                          "values ('b@example.com', 'x', 'requester', true, 0, now())"))
        conn.execute(text("insert into tickets (title, body, category, status, requester_id, created_at, updated_at) "
                          "select 'バックアップの件 ' || g, 'b', 'device', 'new', 1, now(), now() from generate_series(1, 50) g"))
    return normalize_url(url).replace("postgresql+psycopg", "postgresql")


def script(url, *args, env=None, check=True):
    environment = {**os.environ, "BACKUP_DATABASE_URL": url, **(env or {})}
    return subprocess.run(["bash", str(BACKUP), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=environment, check=check, cwd=ROOT)


@pytest.mark.postgres
@needs_tools
def test_backup_then_verify_restores_into_a_temporary_database_and_checks_the_contents(migrated, tmp_path):
    """NFR-OPS-002: 取ったバックアップを、別の DB に、復元して、中身を、検査する（復元の訓練）。"""
    out = script(migrated, "backup", str(tmp_path)).stdout
    dump = next(tmp_path.glob("helpdesk-*.dump"))
    assert "作成した" in out and dump.with_name(dump.name + ".sha256").exists()
    verified = script(migrated, "verify", str(dump)).stdout
    assert "問い合わせ 50 件" in verified and "マイグレーションの版 0006" in verified and "復元に要した時間" in verified


@pytest.mark.postgres
@needs_tools
def test_only_the_newest_seven_generations_are_kept(migrated, tmp_path):
    """NFR-OPS-002: 日次で、7 世代。古いものから、消える。"""
    for _ in range(4):
        script(migrated, "backup", str(tmp_path), env={"BACKUP_KEEP": "2"})
        time.sleep(1.1)  # ファイル名は、秒まで。世代の、順序を、確実に
    kept = sorted(p.name for p in tmp_path.glob("helpdesk-*.dump"))
    assert len(kept) == 2 and len(list(tmp_path.glob("*.sha256"))) == 2


@pytest.mark.postgres
@needs_tools
def test_a_corrupted_backup_is_detected_by_the_checksum(migrated, tmp_path):
    script(migrated, "backup", str(tmp_path))
    dump = next(tmp_path.glob("helpdesk-*.dump"))
    data = bytearray(dump.read_bytes())
    data[len(data) // 2] ^= 0xFF
    dump.write_bytes(bytes(data))
    result = script(migrated, "verify", str(dump), check=False)
    assert result.returncode != 0 and "チェックサム" in result.stdout


@pytest.mark.postgres
@needs_tools
def test_the_production_database_is_never_overwritten_by_restore(migrated, tmp_path):
    script(migrated, "backup", str(tmp_path))
    dump = next(tmp_path.glob("helpdesk-*.dump"))
    live = migrated.rsplit("/", 1)[1]
    result = script(migrated, "restore", str(dump), live, check=False)
    assert result.returncode != 0 and "本番の DB" in result.stdout


@pytest.mark.postgres
@needs_tools
@pytest.mark.skipif(os.name == "nt", reason="Windows では、ファイルの権限（600）を、設定できない（パスフレーズの権限の確認が、働く）")
def test_an_encrypted_backup_cannot_be_restored_without_the_passphrase(migrated, tmp_path):
    passphrase = tmp_path / "pass"
    passphrase.write_text("test-passphrase-not-a-real-secret")
    passphrase.chmod(0o600)
    folder = tmp_path / "enc"
    script(migrated, "backup", str(folder), env={"BACKUP_PASSPHRASE_FILE": str(passphrase)})
    encrypted = next(folder.glob("helpdesk-*.dump.enc"))
    assert not list(folder.glob("helpdesk-*.dump"))  # 平文は、残さない
    assert b"PGDMP" not in encrypted.read_bytes()[:16]  # 中身が、見えない
    without = script(migrated, "verify", str(encrypted), check=False)
    assert without.returncode != 0
    ok = script(migrated, "verify", str(encrypted), env={"BACKUP_PASSPHRASE_FILE": str(passphrase)})
    assert "問い合わせ 50 件" in ok.stdout


@pytest.mark.postgres
@needs_tools
def test_the_passphrase_file_must_be_private(migrated, tmp_path):
    passphrase = tmp_path / "pass"
    passphrase.write_text("x")
    passphrase.chmod(0o644)
    result = script(migrated, "backup", str(tmp_path / "o"), env={"BACKUP_PASSPHRASE_FILE": str(passphrase)}, check=False)
    assert result.returncode != 0 and "600" in result.stdout


@pytest.mark.postgres
@needs_tools
def test_the_after_hook_receives_the_new_backup(migrated, tmp_path):
    """別の機器への複製（BACKUP_AFTER_HOOK）。失敗した時は、成功と、報告しない。"""
    copy = tmp_path / "remote"
    copy.mkdir()
    script(migrated, "backup", str(tmp_path / "o"), env={"BACKUP_AFTER_HOOK": f'cp "$BACKUP_FILE" "{copy.as_posix()}/"'})
    assert len(list(copy.glob("helpdesk-*.dump"))) == 1
    failing = script(migrated, "backup", str(tmp_path / "o"), env={"BACKUP_AFTER_HOOK": "false"}, check=False)
    assert failing.returncode == 3 and "後処理が失敗" in failing.stdout


def test_a_failed_backup_leaves_no_file_and_does_not_push_out_good_generations(tmp_path):
    """データベースが、落ちている時の、バックアップは、空のファイルを、残していた。世代に、数えられ、正常な、古い世代を、押し出す（#038）。"""
    good = tmp_path / "helpdesk-20261201-030000.dump"
    good.write_bytes(b"x" * 2000)
    (tmp_path / f"{good.name}.sha256").write_text("0" * 64 + "  " + good.name + chr(10), encoding="utf-8")
    environment = {**os.environ, "BACKUP_DATABASE_URL": "postgresql://nobody@127.0.0.1:1/none", "BACKUP_KEEP": "1"}
    result = subprocess.run(["bash", str(BACKUP), "backup", str(tmp_path)], cwd=ROOT, env=environment,
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode != 0
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == [good.name, f"{good.name}.sha256"], names  # 空のファイル・.partial が、残らず、正常な世代は、無傷
