"""監査ログの封印（改ざんの検知。NFR-SEC-008。セキュリティ編 第 8 章。脅威 T-12。決定 0048）の検査。

「改ざんを、見つける」ことを、実際に、改ざんして、確かめる。**見つけられないもの（末尾の削除）も、明記する。**
"""
from __future__ import annotations

import os

import pytest
from sqlalchemy import delete, select, text, update

from app.cli import main as cli_main
from app.models import AuditLog
from app.services import audit_seal

KEY = "a8f3c2d9e1b74a60958d3c7e2f1b0a49d6c85e37"
OTHER_KEY = "0b7e9d4c1a8f26359e7d1c3b5a49f8e2d6c07a13"


def make_rows(env, n=5):
    r = env.create_user("requester", "r")
    for i in range(n):
        env.create_ticket(r, title=f"件名 {i}")


def with_db(env):
    return env.ctx.session_factory()


def test_seal_then_verify_is_ok_and_idempotent(env):
    make_rows(env)
    with with_db(env) as db:
        first = audit_seal.seal(db, KEY)
        again = audit_seal.seal(db, KEY)
        result = audit_seal.verify(db, KEY)
    assert first.sealed == 5 and first.head_seq == 5
    assert again.sealed == 0 and again.head_hash == first.head_hash  # 再実行しても、同じ
    assert result.ok and result.sealed_count == 5 and result.unsealed_count == 0
    assert result.head_hash == first.head_hash


def test_rows_added_after_sealing_continue_the_chain(env):
    make_rows(env, 3)
    with with_db(env) as db:
        audit_seal.seal(db, KEY)
    make_rows(env, 2)
    with with_db(env) as db:
        before = audit_seal.verify(db, KEY)
        assert before.ok and before.unsealed_count == 2  # 未封印は、異常ではない。件数を、報告する
        sealed = audit_seal.seal(db, KEY)
        after = audit_seal.verify(db, KEY)
    assert sealed.sealed == 2 and sealed.head_seq == 5
    assert after.ok and after.sealed_count == 5 and after.unsealed_count == 0


def test_changing_a_sealed_row_is_detected(env):
    make_rows(env)
    with with_db(env) as db:
        audit_seal.seal(db, KEY)
        target = db.scalars(select(AuditLog).order_by(AuditLog.id)).all()[2]
        db.execute(update(AuditLog).where(AuditLog.id == target.id).values(action="approve_draft"))
        db.commit()
        result = audit_seal.verify(db, KEY)
    assert not result.ok
    assert any("通し番号 3" in p for p in result.problems)
    assert len(result.problems) == 1  # 1 か所の改ざんは、1 か所として、報告（以降の全てを、不一致にしない）


def test_deleting_a_row_in_the_middle_is_detected(env):
    make_rows(env)
    with with_db(env) as db:
        audit_seal.seal(db, KEY)
        middle = db.scalars(select(AuditLog).order_by(AuditLog.id)).all()[2]
        db.execute(delete(AuditLog).where(AuditLog.id == middle.id))
        db.commit()
        result = audit_seal.verify(db, KEY)
    assert not result.ok and any("欠け" in p for p in result.problems)


def test_deleting_the_last_row_is_detected_only_with_the_recorded_head(env):
    """鎖だけでは、末尾の削除は、見つからない。DB の外に、記録した先頭（head）と、突き合わせて、初めて、見つかる。"""
    make_rows(env)
    with with_db(env) as db:
        head = audit_seal.seal(db, KEY)
        last = db.scalars(select(AuditLog).order_by(AuditLog.id.desc())).first()
        db.execute(delete(AuditLog).where(AuditLog.id == last.id))
        db.commit()
        without_anchor = audit_seal.verify(db, KEY)
        with_anchor = audit_seal.verify(db, KEY, (head.head_seq, head.head_hash))
    assert without_anchor.ok  # 限界: これだけでは、見つからない（本文・手順書で、明記）
    assert not with_anchor.ok and any("短い" in p for p in with_anchor.problems)


def test_forging_the_whole_chain_without_the_key_is_detected(env):
    """DB を、書き換えられる人が、封印を、全て、作り直しても、鍵がなければ、正しい値には、ならない。"""
    make_rows(env)
    with with_db(env) as db:
        audit_seal.seal(db, KEY)
        db.execute(update(AuditLog).where(AuditLog.id == 1).values(action="approve_draft"))
        db.execute(update(AuditLog).values(seal_seq=None, seal_hash=None))
        db.commit()
        forged = audit_seal.seal(db, OTHER_KEY)  # 攻撃者が、別の鍵で、つなぎ直す
        assert forged.sealed == 5
        result = audit_seal.verify(db, KEY)
    assert not result.ok


def test_the_recorded_head_catches_a_rebuilt_chain_even_with_a_valid_key(env):
    """鍵が、漏れても、記録した先頭（DB の外）と、突き合わせれば、書き換えは、見つかる。"""
    make_rows(env)
    with with_db(env) as db:
        head = audit_seal.seal(db, KEY)
        db.execute(update(AuditLog).where(AuditLog.id == 1).values(action="approve_draft"))
        db.execute(update(AuditLog).values(seal_seq=None, seal_hash=None))
        db.commit()
        audit_seal.seal(db, KEY)  # 鍵を、知っていて、正しく、つなぎ直す（検証だけでは、通る）
        plain = audit_seal.verify(db, KEY)
        anchored = audit_seal.verify(db, KEY, (head.head_seq, head.head_hash))
    assert plain.ok
    assert not anchored.ok and any("一致しない" in p for p in anchored.problems)


def test_parse_head_rejects_bad_values():
    with pytest.raises(ValueError):
        audit_seal.parse_head("abc")
    with pytest.raises(ValueError):
        audit_seal.parse_head("5:" + "z" * 10)
    assert audit_seal.parse_head("5:" + "a" * 64) == (5, "a" * 64)


# ---------- 運用コマンド ----------


@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'audit.db'}")
    monkeypatch.setenv("SECRET_KEY", "f3a9c1e07b5d42a8916c0de4b7a35f21e8d6c9b0")
    monkeypatch.setenv("AUDIT_CHAIN_KEY", KEY)
    return tmp_path


def _add_rows(n):
    from app.config import load_settings
    from app.db import make_engine, make_session_factory, utcnow
    from app.models import Base, User
    from app.services import audit

    settings = load_settings()
    engine = make_engine(settings.database_url, settings)
    Base.metadata.create_all(engine)
    with make_session_factory(engine)() as db:
        user = User(email="x@example.com", password_hash="x", role="agent", active=True, created_at=utcnow())
        db.add(user)
        db.flush()
        for i in range(n):
            audit.record(db, user, "assign", "ticket", i + 1)
        db.commit()


def test_cli_seal_and_verify(cli_env, capsys):
    _add_rows(4)
    assert cli_main(["audit-seal"]) == 0
    out = capsys.readouterr().out
    head = [line for line in out.splitlines() if line.startswith("head=")][0].removeprefix("head=")
    assert head.startswith("4:")
    assert cli_main(["audit-verify", "--expect-head", head]) == 0
    assert "検証: OK" in capsys.readouterr().out


def test_cli_verify_fails_with_exit_code_1_when_tampered(cli_env, capsys):
    from app.config import load_settings
    from app.db import make_engine

    _add_rows(3)
    assert cli_main(["audit-seal"]) == 0
    engine = make_engine(load_settings().database_url)
    with engine.begin() as conn:
        conn.execute(text("UPDATE audit_logs SET target_id = 999 WHERE id = 2"))
    capsys.readouterr()
    assert cli_main(["audit-verify"]) == 1
    assert "NG" in capsys.readouterr().out


def test_cli_refuses_to_run_without_a_strong_key(cli_env, monkeypatch, capsys):
    _add_rows(1)
    monkeypatch.delenv("AUDIT_CHAIN_KEY")
    assert cli_main(["audit-seal"]) == 2
    monkeypatch.setenv("AUDIT_CHAIN_KEY", "a" * 40)
    assert cli_main(["audit-verify"]) == 2
    assert "a" * 40 not in capsys.readouterr().err  # 鍵の値は、出さない


def test_the_api_process_does_not_need_the_seal_key(env):
    """API は、封印の鍵を、読まない（API が、乗っ取られても、封印を、作り直せない）。"""
    assert "audit_chain_key" not in vars(env.ctx.settings)


# ---------- PostgreSQL ----------


@pytest.fixture
def pg_database():
    """この、テストだけの、空の PostgreSQL（他のテストと、独立。終わったら、消す）。"""
    import uuid

    from sqlalchemy import create_engine

    from app.db import normalize_url

    base = normalize_url(os.environ["TEST_DATABASE_URL"])
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    name = f"seal_{uuid.uuid4().hex[:10]}"
    with admin.connect() as conn:
        conn.execute(text(f"CREATE DATABASE {name}"))
    yield base.rsplit("/", 1)[0] + "/" + name
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
    admin.dispose()


@pytest.mark.postgres
def test_only_one_sealer_runs_at_a_time(pg_database):
    """封印が、同時に、2 つ動くと、同じ番号を、取り合う。ロックで、1 つだけにする（もう 1 つは、何もしない）。"""
    from app.db import make_engine, make_session_factory, utcnow
    from app.models import Base

    engine = make_engine(pg_database)
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    with factory() as setup:
        for i in range(3):
            setup.add(AuditLog(actor_id=None, action="system_auto_close", target_type="ticket", target_id=i, at=utcnow()))
        setup.commit()
    with factory() as holder, factory() as other:
        holder.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": audit_seal.ADVISORY_LOCK_ID})
        assert audit_seal.seal(other, KEY).sealed == 0  # 別の封印が、実行中
        holder.rollback()
        assert audit_seal.seal(other, KEY).sealed == 3
        assert audit_seal.verify(other, KEY).ok
    engine.dispose()
