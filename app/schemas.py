"""API の入出力（docs/basic-design/openapi.yaml の schemas）。項目名は、snake_case（決定 0012）。"""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationInfo, field_validator

from app.models import Category, Role, TicketStatus
from app.security import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH
from app.weak_values import password_weakness

WarningCode = Literal["external_url", "markdown_image", "contact_info", "instruction_echo", "hidden_characters"]


class Health(BaseModel):
    status: str
    version: str


class Readiness(BaseModel):
    """使える状態か（データベースに、つながるか）。内部の、詳細（接続先・エラーの文）は、含めない。"""

    status: Literal["ok", "unavailable"]
    checks: dict[str, Literal["ok", "failed"]]


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)

    @field_validator("password")
    @classmethod
    def password_is_not_guessable(cls, value: str, info: ValidationInfo) -> str:
        """推測されやすいパスワードは、登録できない（NIST SP 800-63B。決定 0044）。理由に、値は、含めない。

        項目（password）の、検査にする（画面が、項目の横に、理由を、出せる）。メールは、先に、検査済み（項目の順）。
        """
        email = info.data.get("email")
        if reason := password_weakness(value, str(email) if email else None):
            raise ValueError(f"このパスワードは、使えません: {reason}")
        return value


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(max_length=PASSWORD_MAX_LENGTH)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    role: Role


class User(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: EmailStr
    role: Role
    active: bool


class UserUpdate(BaseModel):
    role: Role | None = None
    active: bool | None = None


class TicketCreate(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    body: str = Field(min_length=1, max_length=5000)
    category: Category


class Ticket(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    body: str
    category: Category
    status: TicketStatus
    requester_id: int
    assignee_id: int | None = None
    created_at: datetime
    updated_at: datetime


class Comment(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ticket_id: int
    author_id: int
    body: str
    created_at: datetime


class AiDraft(BaseModel):
    id: int
    ticket_id: int
    draft_text: str
    final_text: str | None = None
    approved_by: int | None = None
    approved_at: datetime | None = None
    similar_ticket_ids: list[int] = []
    warnings: list[WarningCode] = []
    created_at: datetime


class TicketDetail(Ticket):
    comments: list[Comment] = []
    ai_drafts: list[AiDraft] | None = None  # 担当者・管理者にだけ、含める（依頼者には、含めない）


class TicketList(BaseModel):
    items: list[Ticket]
    page: int
    page_size: int
    total: int


class StatusChange(BaseModel):
    status: TicketStatus


class AssigneeChange(BaseModel):
    assignee_id: int


class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


class Attachment(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ticket_id: int
    filename: str
    content_type: str
    size: int


class ApproveRequest(BaseModel):
    final_text: str = Field(min_length=1, max_length=2000)
    # 最終文に、警告（外部の URL・連絡先など）が、ある時は、確認した、と明示しないと、送れない（決定 0047）
    acknowledged_warnings: bool = False


class AuditLog(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    actor_id: int | None = None
    action: str
    target_type: str
    target_id: int
    at: datetime


class AuditLogList(BaseModel):
    items: list[AuditLog]
    page: int
    page_size: int
    total: int


class TicketCounts(BaseModel):
    by_status: dict[str, int]
    by_category: dict[str, int]


class DateRange(BaseModel):
    created_from: date
    created_to: date
