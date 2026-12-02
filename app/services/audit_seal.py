"""監査ログの、封印と検証（NFR-SEC-008。セキュリティ編 第 8 章。脅威 T-12。決定 0048）。

目的: 監査ログが、後から、書き換えられた・消された、ことを、見つける（改ざんの検知）。防ぐのでは、ない。
  - 防ぐ: アプリの DB 利用者は、監査ログに、追加と閲覧だけ（更新・削除の権限を、与えない。app/db_roles.py）
  - 見つける: 封印（この処理）。行を、順番に、鍵つきのハッシュ（HMAC）で、つなぐ。
    1 行を変える・消すと、以降が、全て、合わなくなる

書き込みの経路には、触れない（ロックを、取らない）。封印は、別の処理（定期実行）。封印の前の行は、守られない（短い窓）。
鍵（AUDIT_CHAIN_KEY）は、封印・検証をする処理だけが、持つ。API のコンテナには、渡さない
（API が、乗っ取られても、封印を、作り直せない）。
先頭（head: 通し番号とハッシュ）は、DB の外に、記録する。末尾の行を、消されても、見つけるため。
"""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass, field
from datetime import UTC
from typing import cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditLog

GENESIS = "0" * 64
ADVISORY_LOCK_ID = 4_810_001  # 封印は、同時に、1 つだけ（PostgreSQL）
BATCH = 5000


def _canonical(prev_hash: str, seq: int, row: AuditLog) -> bytes:
    at = row.at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    actor = "" if row.actor_id is None else str(row.actor_id)
    return "|".join(
        [prev_hash, str(seq), str(row.id), actor, row.action, row.target_type, str(row.target_id), at]
    ).encode("utf-8")


def entry_digest(key: str, prev_hash: str, seq: int, row: AuditLog) -> str:
    return hmac.new(key.encode("utf-8"), _canonical(prev_hash, seq, row), hashlib.sha256).hexdigest()


@dataclass
class SealResult:
    sealed: int
    head_seq: int
    head_hash: str


@dataclass
class VerifyResult:
    sealed_count: int = 0
    unsealed_count: int = 0
    head_seq: int = 0
    head_hash: str = GENESIS
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def _head(db: Session) -> tuple[int, str]:
    row = db.execute(
        select(AuditLog.seal_seq, AuditLog.seal_hash)
        .where(AuditLog.seal_seq.is_not(None)).order_by(AuditLog.seal_seq.desc()).limit(1)
    ).first()
    return (0, GENESIS) if row is None else (cast(int, row[0]), str(row[1]))  # 封印済みの行だけを、選んでいる


def seal(db: Session, key: str, limit: int | None = None) -> SealResult:
    """封印されていない行を、id の順に、つなぐ。冪等（封印済みは、触らない。再実行しても、同じ）。"""
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        if not db.execute(select(func.pg_try_advisory_xact_lock(ADVISORY_LOCK_ID))).scalar():
            seq, head = _head(db)
            return SealResult(0, seq, head)  # 別の封印が、実行中
    seq, prev = _head(db)
    sealed = 0
    query = select(AuditLog).where(AuditLog.seal_seq.is_(None)).order_by(AuditLog.id)
    for row in db.scalars(query.limit(limit) if limit else query):
        seq += 1
        prev = entry_digest(key, prev, seq, row)
        row.seal_seq, row.seal_hash = seq, prev
        sealed += 1
    db.commit()
    return SealResult(sealed, seq, prev)


def verify(db: Session, key: str, expect_head: tuple[int, str] | None = None) -> VerifyResult:
    """封印の鎖を、先頭から、検証する。expect_head: DB の外に、記録しておいた、先頭（通し番号, ハッシュ）。"""
    result = VerifyResult()
    prev, expected_seq = GENESIS, 0
    anchor_hash: str | None = None
    rows = db.execute(
        select(AuditLog).where(AuditLog.seal_seq.is_not(None)).order_by(AuditLog.seal_seq)
    ).scalars().yield_per(BATCH)
    for row in rows:
        expected_seq += 1
        if row.seal_seq != expected_seq:
            result.problems.append(f"通し番号の欠け: {expected_seq} のはずが、{row.seal_seq}（行が、消された可能性）")
            expected_seq = cast(int, row.seal_seq)  # 以降の検査を、続ける
        digest = entry_digest(key, prev, cast(int, row.seal_seq), row)
        if not hmac.compare_digest(digest, str(row.seal_hash)):
            result.problems.append(
                f"封印の不一致: 通し番号 {row.seal_seq}（監査ログ id={row.id}。内容が、変えられた可能性）"
            )
            digest = str(row.seal_hash)  # 次の行から、検査を、続ける（1 か所の不一致で、全てを、不一致にしない）
        prev = digest
        if expect_head and row.seal_seq == expect_head[0]:
            anchor_hash = str(row.seal_hash)
        result.sealed_count += 1
        result.head_seq, result.head_hash = cast(int, row.seal_seq), str(row.seal_hash)
    result.unsealed_count = int(db.scalar(select(func.count()).where(AuditLog.seal_seq.is_(None))) or 0)
    if expect_head:
        if result.head_seq < expect_head[0]:
            result.problems.append(
                f"記録した先頭（通し番号 {expect_head[0]}）より、短い: {result.head_seq}（末尾の行が、消された可能性）"
            )
        elif anchor_hash != expect_head[1]:
            result.problems.append(f"記録した先頭（通し番号 {expect_head[0]}）と、ハッシュが、一致しない")
    return result


def parse_head(value: str) -> tuple[int, str]:
    seq, _, digest = value.partition(":")
    if not seq.isdigit() or len(digest) != 64:
        raise ValueError("先頭は、「通し番号:ハッシュ（64 文字）」の形で、指定する")
    return int(seq), digest
