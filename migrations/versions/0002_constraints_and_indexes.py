"""値の制約（CHECK）と、索引。**大きな表でも、書き込みを、止めない**やり方で、行う（決定 0039）。

- CHECK 制約: `NOT VALID` で、追加（既存の行を、検査せず、すぐ終わる。短い排他ロック）→ `VALIDATE CONSTRAINT`
  （既存の行を、検査。**書き込みを、止めない**ロック）。
- 索引: `CREATE INDEX CONCURRENTLY`（表への書き込みを、止めない）。トランザクションの外（autocommit）で、実行。

索引は、実際の問い合わせ（scripts/db_explain.py）から、決めた。理由は、docs/db/物理設計.md。

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

CHECKS = [
    ("users", "ck_users_role", "role IN ('requester', 'agent', 'admin')"),
    ("users", "ck_users_failed_login_count", "failed_login_count >= 0"),
    ("tickets", "ck_tickets_category", "category IN ('account', 'device', 'application', 'other')"),
    ("tickets", "ck_tickets_status", "status IN ('new', 'in_progress', 'resolved', 'closed')"),
    ("attachments", "ck_attachments_size", "size >= 0"),
]

# (名前, 表, 列と並び順, 部分索引の条件)
INDEXES = [
    ("ix_tickets_created", "tickets", "created_at DESC, id DESC", None),
    ("ix_tickets_requester_created", "tickets", "requester_id, created_at DESC, id DESC", None),
    ("ix_tickets_status_created", "tickets", "status, created_at DESC, id DESC", None),
    ("ix_tickets_resolved_at", "tickets", "resolved_at", "status = 'resolved'"),
    ("ix_tickets_closed_at", "tickets", "closed_at", "status = 'closed'"),
    ("ix_tickets_similar", "tickets", "category, resolved_at DESC, id DESC", "status IN ('resolved', 'closed')"),
    ("ix_comments_ticket", "comments", "ticket_id, id", None),
    ("ix_ai_drafts_ticket", "ai_drafts", "ticket_id", None),
    ("ix_attachments_ticket", "attachments", "ticket_id", None),
    ("ix_audit_logs_at", "audit_logs", "at DESC, id DESC", None),
]


def upgrade() -> None:
    for table, name, expression in CHECKS:
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({expression}) NOT VALID")
    for table, name, _ in CHECKS:
        op.execute(f"ALTER TABLE {table} VALIDATE CONSTRAINT {name}")
    with op.get_context().autocommit_block():
        for name, table, columns, where in INDEXES:
            condition = f" WHERE {where}" if where else ""
            op.execute(f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {table} ({columns}){condition}")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        for name, *_ in INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
    for table, name, _ in CHECKS:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
