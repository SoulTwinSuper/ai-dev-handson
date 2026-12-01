"""検索（件名・本文の、部分一致）の、索引。pg_trgm（3 文字の組）による、GIN 索引（決定 0040）。

`LIKE '%語%'` は、通常の索引（B 木）では、使えない。pg_trgm の GIN 索引なら、使える。
**モデルには、書かない**（PostgreSQL の、拡張機能。SQLite には、ない）。マイグレーションだけで、管理する。
拡張機能の作成には、権限が、要る（pg_trgm は、PostgreSQL 13 以降、「信頼された」拡張機能。データベースの所有者が、作成できる）。

Revision ID: 0003
Revises: 0002
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    with op.get_context().autocommit_block():
        op.execute("CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_trgm_tickets_title ON tickets USING gin (title gin_trgm_ops)")
        op.execute("CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_trgm_tickets_body ON tickets USING gin (body gin_trgm_ops)")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_trgm_tickets_body")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_trgm_tickets_title")
    # 拡張機能は、残す（他で、使われている可能性。削除は、人が判断）
