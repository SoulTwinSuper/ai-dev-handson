"""回答案に、出力の検査の警告を、残す（ai_drafts.warnings。決定 0047）。

既定値つきの追加（PostgreSQL 11 以降は、表の書き換えなし。ロックは、一瞬）。古い版の、アプリが、動いている間も、安全
（古い版は、この列を、知らないまま、行を作れる。既定値 ''）。

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ai_drafts", sa.Column("warnings", sa.String(100), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("ai_drafts", "warnings")
