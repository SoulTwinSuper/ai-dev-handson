"""認証（registerUser・login）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import schemas
from app.context import AppContext
from app.deps import get_ctx, get_db
from app.models import Role
from app.services import auth_service

router = APIRouter(tags=["auth"])


@router.post(
    "/api/auth/register", operation_id="registerUser", status_code=201, response_model=schemas.User
)
def register_user(
    body: schemas.RegisterRequest,
    ctx: AppContext = Depends(get_ctx),
    db: Session = Depends(get_db),
):
    return auth_service.register_user(ctx, db, body.email, body.password)


@router.post("/api/auth/login", operation_id="login", response_model=schemas.Token)
def login(
    body: schemas.LoginRequest,
    ctx: AppContext = Depends(get_ctx),
    db: Session = Depends(get_db),
):
    token, role = auth_service.authenticate(ctx, db, body.email, body.password)
    return schemas.Token(
        access_token=token, expires_in=ctx.settings.token_ttl_seconds, role=Role(role)
    )
