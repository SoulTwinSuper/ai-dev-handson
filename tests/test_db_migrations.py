"""データベースの構造（マイグレーション・制約・索引）の検査。PostgreSQL が必要（TEST_DATABASE_URL）。

モデルと、マイグレーションの、一致・往復・既存データの保持・失敗した時の、取り消し・値の制約・索引の使用を、確かめる。
各テストは、専用の、空のデータベースを、作る（他のテストと、独立）。
"""
import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db import normalize_url

pytestmark = pytest.mark.postgres
ROOT = Path(__file__).resolve().parent.parent
HEAD = "0006"  # マイグレーションを、足したら、ここと、下の履歴の、一覧を、直す


@pytest.fixture
def database(monkeypatch):
    """この、テストだけの、空のデータベース。終わったら、消す。"""
    base = normalize_url(os.environ["TEST_DATABASE_URL"])
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    name = f"mig_{uuid.uuid4().hex[:10]}"
    with admin.connect() as conn:
        conn.execute(text(f"CREATE DATABASE {name}"))
    url = base.rsplit("/", 1)[0] + "/" + name
    monkeypatch.setenv("DATABASE_URL", url)
    engine = create_engine(url)
    yield url, engine
    engine.dispose()
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
    admin.dispose()


def alembic_config() -> Config:
    return Config(str(ROOT / "alembic.ini"))


def version(engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def run(engine, sql, **params):
    with engine.begin() as conn:
        return conn.execute(text(sql), params)


def test_there_is_exactly_one_head_and_a_linear_history():
    script = ScriptDirectory.from_config(alembic_config())
    assert len(script.get_heads()) == 1
    assert [rev.revision for rev in script.walk_revisions()][::-1] == ["0001", "0002", "0003", "0004", "0005", "0006"]


def test_models_and_migrations_describe_the_same_database(database):
    """モデルを直して、マイグレーションを、書き忘れる（または、逆）と、ここで、落ちる。"""
    _, engine = database
    command.upgrade(alembic_config(), "head")
    assert version(engine) == HEAD
    command.check(alembic_config())  # 差分があれば、例外


def test_upgrade_downgrade_and_upgrade_again(database):
    _, engine = database
    config = alembic_config()
    command.upgrade(config, "head")
    command.downgrade(config, "0001")  # 索引・制約を、外す（表は、残る）
    with engine.connect() as conn:
        assert not conn.execute(text("select 1 from pg_indexes where indexname = 'ix_tickets_created'")).first()
        assert conn.execute(text("select 1 from pg_tables where tablename = 'tickets'")).first()
    command.upgrade(config, "head")
    with engine.connect() as conn:
        assert conn.execute(text("select 1 from pg_indexes where indexname = 'ix_trgm_tickets_title'")).first()
    command.downgrade(config, "base")
    with engine.connect() as conn:
        assert not conn.execute(text("select 1 from pg_tables where tablename = 'tickets'")).first()


def insert_ticket(engine, **overrides):
    run(engine, "insert into users (email, password_hash, role, active, failed_login_count, created_at) "
                "values ('u@example.com', 'x', 'requester', true, 0, now()) on conflict do nothing")
    values = {"title": "t", "body": "b", "category": "device", "status": "new", **overrides}
    run(engine, "insert into tickets (title, body, category, status, requester_id, created_at, updated_at) "
                "values (:title, :body, :category, :status, (select id from users limit 1), now(), now())", **values)


def test_a_database_created_before_migrations_can_be_stamped_and_upgraded_keeping_its_data(database):
    """マイグレーション導入前に、モデルから作られた、データベース（既存の確認環境）の、移行の手順（stamp → upgrade）。"""
    _, engine = database
    config = alembic_config()
    command.upgrade(config, "0001")
    run(engine, "drop table alembic_version")  # 「版の記録が、ない」既存の、データベースを、再現
    insert_ticket(engine, title="導入前からある問い合わせ")
    command.stamp(config, "0001")
    command.upgrade(config, "head")
    assert version(engine) == HEAD
    with engine.connect() as conn:
        assert conn.execute(text("select title from tickets")).scalar() == "導入前からある問い合わせ"


def test_the_migrate_command_handles_empty_legacy_and_current_databases(database):
    """`python -m app.migrate`（反映の前に、実行）: 空・導入前の既存・既に最新、の、どれでも、最新になる。"""
    from app.migrate import is_legacy, migrate

    url, engine = database
    assert not is_legacy(url) and "最新にした" in migrate(url)  # 空 → 最新
    assert version(engine) == HEAD
    assert "最新にした" in migrate(url)  # 既に最新 → 何も変わらない
    command.downgrade(alembic_config(), "0001")  # 導入前の構造（制約・索引が、まだ、ない）に、戻し、
    run(engine, "drop table alembic_version")  # 版の記録を、消す ＝ 導入前に、作られた、データベースの再現
    assert is_legacy(url)
    insert_ticket(engine, title="導入前の問い合わせ")
    assert "既存のデータベース" in migrate(url)
    assert version(engine) == HEAD
    with engine.connect() as conn:
        assert conn.execute(text("select title from tickets")).scalar() == "導入前の問い合わせ"


def test_a_failed_migration_is_rolled_back_as_a_whole(database):
    """既存の行が、制約に違反していると、0002 は、失敗し、**途中まで、進んだ状態を、残さない**（版も、進まない）。"""
    _, engine = database
    config = alembic_config()
    command.upgrade(config, "0001")
    insert_ticket(engine, status="deleted")  # 制約の、前から、ある、違反する行
    with pytest.raises(DBAPIError):
        command.upgrade(config, "0002")
    assert version(engine) == "0001"
    with engine.connect() as conn:
        left = conn.execute(text("select 1 from pg_constraint where conname like 'ck\\_%'")).first()
    assert left is None, "途中まで、適用された制約が、残っている"
    run(engine, "update tickets set status = 'closed'")  # 違反を直せば、再実行できる
    command.upgrade(config, "head")
    assert version(engine) == HEAD


@pytest.mark.parametrize("table,column,value", [
    ("users", "role", "root"),
    ("tickets", "status", "deleted"),
    ("tickets", "category", "unknown"),
])
def test_invalid_values_are_rejected_by_the_database_itself(database, table, column, value):
    """アプリの検査を、すり抜けても、データベースが、不正な値を、拒否する（最後の砦）。"""
    _, engine = database
    command.upgrade(alembic_config(), "head")
    with pytest.raises(IntegrityError):
        if table == "users":
            run(engine, "insert into users (email, password_hash, role, active, failed_login_count, created_at) "
                        "values ('x@example.com', 'x', :v, true, 0, now())", v=value)
        else:
            insert_ticket(engine, **{column: value})


def test_negative_sizes_and_counts_are_rejected(database):
    _, engine = database
    command.upgrade(alembic_config(), "head")
    with pytest.raises(IntegrityError):
        run(engine, "insert into users (email, password_hash, role, active, failed_login_count, created_at) "
                    "values ('n@example.com', 'x', 'agent', true, -1, now())")


@pytest.fixture
def populated(database):
    """索引を、使えるか、確かめるための、データ（2 万件）。"""
    _, engine = database
    command.upgrade(alembic_config(), "head")
    run(engine, "insert into users (email, password_hash, role, active, failed_login_count, created_at) "
                "select 'u' || g || '@example.com', 'x', 'requester', true, 0, now() from generate_series(1, 20) g")
    run(engine, """
        insert into tickets (title, body, category, status, requester_id, created_at, updated_at, resolved_at, closed_at)
        select 'プリンタの件 ' || g, '詳細 ' || g,
               (array['account','device','application','other'])[1 + g % 4],
               case when g % 10 = 0 then 'closed' when g % 10 = 1 then 'resolved' else 'in_progress' end,
               1 + g % 20, now() - g * interval '1 hour', now(),
               case when g % 10 in (0, 1) then now() - g * interval '1 hour' end,
               case when g % 10 = 0 then now() - g * interval '1 hour' end
        from generate_series(1, 20000) g""")
    run(engine, "analyze")
    return engine


def plan(engine, sql):
    with engine.connect() as conn:
        conn.execute(text("set enable_seqscan = off"))  # 「索引を、使える」ことを、確かめる（使うかは、データ量による）
        return "\n".join(row[0] for row in conn.execute(text("explain " + sql)))


@pytest.mark.parametrize("sql,index", [
    ("select * from tickets order by created_at desc, id desc limit 20", "ix_tickets_created"),
    ("select * from tickets where requester_id = 3 order by created_at desc, id desc limit 20", "ix_tickets_requester_created"),
    ("select id from tickets where status = 'resolved' order by created_at desc limit 20", "ix_tickets_status_created"),
    ("select id from tickets where status = 'resolved' and created_at <= now() - interval '7 days'", "ix_tickets_status_created"),
    ("select * from tickets where status = 'closed' and closed_at < now() order by closed_at limit 100", "ix_tickets_closed_at"),
    ("select * from tickets where category = 'device' and status in ('resolved', 'closed') "
     "order by resolved_at desc, id desc limit 3", "ix_tickets_similar"),
    ("select * from tickets where title like '%プリンタ%'", "ix_trgm_tickets_title"),
    ("select * from tickets where body like '%詳細 77%'", "ix_trgm_tickets_body"),
    ("select * from audit_logs order by at desc, id desc limit 20", "ix_audit_logs_at"),
    ("select * from comments where ticket_id = 1 order by id", "ix_comments_ticket"),
])
def test_the_designed_indexes_are_usable_by_the_real_queries(populated, sql, index):
    assert index in plan(populated, sql), f"{index} が、使われない:\n{plan(populated, sql)}"


def test_every_index_in_the_models_exists_in_the_database(database):
    from app.models import Base

    _, engine = database
    command.upgrade(alembic_config(), "head")
    with engine.connect() as conn:
        existing = {row[0] for row in conn.execute(text("select indexname from pg_indexes where schemaname = 'public'"))}
    declared = {index.name for table in Base.metadata.tables.values() for index in table.indexes}
    assert declared <= existing, declared - existing
