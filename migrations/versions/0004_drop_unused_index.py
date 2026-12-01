"""使われていない索引を、消す（ix_tickets_resolved_at）。

測定（100 万件・scripts/db_explain.py・pg_stat_user_indexes）で、**この索引は、一度も、使われなかった**
（自動クローズの対象は、状態と作成日の索引で、足りる。解決済みの行は、少ない）。
**索引は、書き込みのたびに、更新される。使われない索引は、費用だけを、かける。** 測って、消す（決定 0039）。

Revision ID: 0004
Revises: 0003
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_tickets_resolved_at")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_tickets_resolved_at ON tickets (resolved_at) WHERE status = 'resolved'")
