"""論理 ER（docs/basic-design/論理ER.md）に、従うモデル。名前は、用語集の「コード上の名前」。"""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, UtcDateTime, utcnow


class Role(StrEnum):
    REQUESTER = "requester"
    AGENT = "agent"
    ADMIN = "admin"


class TicketStatus(StrEnum):
    NEW = "new"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    CLOSED = "closed"


class Category(StrEnum):
    ACCOUNT = "account"
    DEVICE = "device"
    APPLICATION = "application"
    OTHER = "other"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('requester', 'agent', 'admin')", name="ck_users_role"),
        CheckConstraint("failed_login_count >= 0", name="ck_users_failed_login_count"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    failed_login_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (
        CheckConstraint("category IN ('account', 'device', 'application', 'other')", name="ck_tickets_category"),
        CheckConstraint("status IN ('new', 'in_progress', 'resolved', 'closed')", name="ck_tickets_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=TicketStatus.NEW.value)
    requester_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)

    comments: Mapped[list[Comment]] = relationship(
        order_by="Comment.id", cascade="all, delete-orphan"
    )
    ai_drafts: Mapped[list[AiDraft]] = relationship(
        order_by="AiDraft.id", cascade="all, delete-orphan"
    )


class Comment(Base):
    __tablename__ = "comments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), nullable=False)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)


class AiDraft(Base):
    __tablename__ = "ai_drafts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), nullable=False)
    draft_text: Mapped[str] = mapped_column(Text, nullable=False)
    final_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    similar_ticket_ids: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    # 出力の検査の警告（コードを、カンマ区切り。app/ai_screen.py。決定 0047）。空 ＝ 警告なし
    warnings: Mapped[str] = mapped_column(String(100), nullable=False, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)


class Attachment(Base):
    __tablename__ = "attachments"
    __table_args__ = (CheckConstraint("size >= 0", name="ck_attachments_size"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(50), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(100), nullable=False)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)


class AuditLog(Base):
    """監査ログ（業務の記録）。追記のみ（更新・削除の経路を、作らない。I6）。実行者が空 ＝ システム。"""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    target_type: Mapped[str] = mapped_column(String(30), nullable=False)
    target_id: Mapped[int] = mapped_column(Integer, nullable=False)
    at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    # 封印（改ざんの検知。app/services/audit_seal.py。決定 0048）。封印前は、空。書き込みの経路は、触れない
    seal_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seal_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


# --- 索引（docs/db/物理設計.md。マイグレーション 0002 と、一致させる。`alembic check` が、差分を、検出する）---
# 検索（件名・本文の部分一致）の、pg_trgm の索引は、PostgreSQL の機能のため、マイグレーション 0003 だけで、管理する
Index("ix_tickets_created", Ticket.created_at.desc(), Ticket.id.desc())
Index("ix_tickets_requester_created", Ticket.requester_id, Ticket.created_at.desc(), Ticket.id.desc())
Index("ix_tickets_status_created", Ticket.status, Ticket.created_at.desc(), Ticket.id.desc())
Index("ix_tickets_closed_at", Ticket.closed_at,
      postgresql_where=text("status = 'closed'"), sqlite_where=text("status = 'closed'"))
Index("ix_tickets_similar", Ticket.category, Ticket.resolved_at.desc(), Ticket.id.desc(),
      postgresql_where=text("status IN ('resolved', 'closed')"), sqlite_where=text("status IN ('resolved', 'closed')"))
Index("ix_comments_ticket", Comment.ticket_id, Comment.id)
Index("ix_ai_drafts_ticket", AiDraft.ticket_id)
Index("ix_attachments_ticket", Attachment.ticket_id)
Index("ix_audit_logs_at", AuditLog.at.desc(), AuditLog.id.desc())
Index("ux_audit_logs_seal_seq", AuditLog.seal_seq, unique=True)
