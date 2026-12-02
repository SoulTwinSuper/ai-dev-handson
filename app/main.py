"""実習システム「社内ヘルプデスク」の入口。起動: uvicorn app.main:create_app --factory"""
from __future__ import annotations

import logging
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import schemas
from app.adapters.ai import AiAdapter, HttpAiAdapter, MockAiAdapter
from app.adapters.mail import LogMailAdapter, MailAdapter, SmtpMailAdapter
from app.config import Settings, load_settings
from app.context import AppContext
from app.db import Base, make_engine, make_session_factory
from app.errors import register_error_handlers
from app.logging_setup import (
    configure_logging,
    log_event,
    new_correlation_id,
    reset_correlation_id,
    set_correlation_id,
)
from app.routers import admin, ai_drafts, auth, tickets


def build_ai(settings: Settings) -> AiAdapter:
    if settings.ai_mode == "http":
        return HttpAiAdapter(settings.ai_api_url, settings.ai_api_key)
    return MockAiAdapter()


def build_mail(settings: Settings) -> MailAdapter:
    if settings.mail_mode == "smtp":
        return SmtpMailAdapter(settings.smtp_host, settings.smtp_port, settings.smtp_from)
    return LogMailAdapter()


def create_app(
    settings: Settings | None = None,
    *,
    ai: AiAdapter | None = None,
    mail: MailAdapter | None = None,
    create_tables: bool = True,
) -> FastAPI:
    """アプリを作る。設定が、足りなければ、ここで、失敗する（決定 0024）。"""
    settings = settings or load_settings()
    configure_logging(settings.log_level)
    engine = make_engine(settings.database_url, settings)
    if create_tables and settings.auto_create_tables:
        Base.metadata.create_all(engine)  # 実習: 簡易。マイグレーションは、DB 編
    ctx = AppContext(
        settings=settings,
        session_factory=make_session_factory(engine),
        ai=ai or build_ai(settings),
        mail=mail or build_mail(settings),
    )

    # NFR-SEC-010 公開面の防御。API の文書（/docs・/openapi.json）は、開発だけ。
    # 公開すると、攻める側に、全ての入口を、教える（決定 0045）
    on = settings.api_docs_enabled
    app = FastAPI(
        title="社内ヘルプデスク API", version=settings.app_version,
        docs_url="/docs" if on else None, redoc_url="/redoc" if on else None,
        openapi_url="/openapi.json" if on else None,
    )
    app.state.ctx = ctx
    register_error_handlers(app)

    @app.middleware("http")
    async def access_log(request: Request, call_next):
        """相関 ID を付け、アクセスログを出す（本文・認証情報は、出さない）。"""
        correlation_id = new_correlation_id()
        request.state.correlation_id = correlation_id
        token = set_correlation_id(correlation_id)
        started = time.monotonic()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Correlation-ID"] = correlation_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            if request.url.path.startswith("/api/"):
                # 個人情報・トークンを含む応答は、共有のキャッシュ（社内のプロキシなど）に、残さない
                response.headers["Cache-Control"] = "no-store"
            return response
        finally:  # 想定外で、例外が、外へ出る場合も、アクセスログを、残す
            log_event(
                logging.INFO, "http.request", method=request.method, path=request.url.path,
                status_code=status_code,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            reset_correlation_id(token)

    # NFR-OPS-003: 外形監視が、見に来る
    @app.get("/health", operation_id="getHealth", tags=["system"], response_model=schemas.Health)
    def health():
        """生きているかの確認。外形監視が、この URL を見る。"""
        return schemas.Health(status="ok", version=settings.app_version)

    # NFR-OPS-003・NFR-OPS-004: 使える状態か。/health は、プロセスが、生きているか（再起動の、判断）。
    # データベースが、落ちても、/health は、200 のまま（実機で、確認: 運用・保守編 #037）。**外形監視は、こちらを、見る**
    @app.get(
        "/health/ready", operation_id="getReadiness", tags=["system"], response_model=schemas.Readiness,
        responses={503: {"model": schemas.Readiness}},
    )
    def ready():
        try:
            with ctx.session_factory() as db:
                db.execute(text("SELECT 1"))
            return schemas.Readiness(status="ok", checks={"database": "ok"})
        except Exception:  # 接続の失敗・タイムアウト。内部の詳細は、返さない（ログに、残す）
            log_event(logging.ERROR, "health.not_ready", check="database")
            body = schemas.Readiness(status="unavailable", checks={"database": "failed"})
            return JSONResponse(body.model_dump(), status_code=503)

    for router in (auth.router, tickets.router, ai_drafts.router, admin.router):
        app.include_router(router)
    return app
