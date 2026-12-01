"""API の入出力（docs/basic-design/openapi.yaml の schemas）。項目名は、snake_case（決定 0012）。"""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models import Category, Role, TicketStatus
from app.security import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH


class Health(BaseModel):
    status: str
    version: str


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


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
