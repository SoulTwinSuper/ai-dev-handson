"""監査ログに、封印の列を、足す（改ざんの検知。決定 0048）。

- 列の追加（空を、許す）は、表の書き換えが、ない。ロックは、一瞬
- 一意の索引は、止めない方法（CONCURRENTLY。決定 0039）。空（NULL）は、重複を、許す（封印の前の行）
- 既存の行は、そのまま（封印されていない）。最初の封印（`python -m app.cli audit-seal`）が、まとめて、つなぐ

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("audit_logs", sa.Column("seal_seq", sa.Integer(), nullable=True))
    op.add_column("audit_logs", sa.Column("seal_hash", sa.String(64), nullable=True))
    with op.get_context().autocommit_block():
        op.execute("CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS ux_audit_logs_seal_seq ON audit_logs (seal_seq)")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ux_audit_logs_seal_seq")
    op.drop_column("audit_logs", "seal_hash")
    op.drop_column("audit_logs", "seal_seq")
