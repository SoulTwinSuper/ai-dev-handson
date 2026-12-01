"""業務の例外と、共通のエラー形式への変換（エラー処理設計）。

層の責務: サービスは、業務の例外を投げる。ここ（共通のハンドラ）が、応答コードに変換する。
例外を握り潰さない。想定外は、500 と、ログ（内部の情報は、応答に出さない）。
"""
from __future__ import annotations

import logging
import traceback
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.logging_setup import (
    current_correlation_id,
    log_event,
    reset_correlation_id,
    set_correlation_id,
)


class AppError(Exception):
    """業務の例外の、基底。応答コードと code は、エラー設計と一致させる。"""

    status_code = 500
    code = "internal_error"
    default_message = "処理に失敗しました。時間をおいて、再度、お試しください"

    def __init__(self, message: str | None = None, details: list[dict[str, str]] | None = None):
        super().__init__(message or self.default_message)
        self.message = message or self.default_message
        self.details = details


class Unauthorized(AppError):
    status_code = 401
    code = "unauthorized"
    default_message = "認証に失敗しました"


class Forbidden(AppError):
    status_code = 403
    code = "forbidden"
    default_message = "この操作は、できません"


class NotFound(AppError):
    status_code = 404
    code = "not_found"
    default_message = "見つかりません"


class Conflict(AppError):
    status_code = 409
    code = "conflict"
    default_message = "現在の状態と、矛盾するため、実行できません"


class ValidationFailed(AppError):
    status_code = 422
    code = "validation_error"
    default_message = "入力が正しくありません"


class TooManyAttempts(AppError):
    status_code = 429
    code = "too_many_attempts"
    default_message = "失敗が続いたため、しばらく、ログインできません"

    def __init__(self, retry_after: int, message: str | None = None):
        super().__init__(message)
        self.retry_after = max(1, int(retry_after))


class UpstreamFailed(AppError):
    status_code = 502
    code = "upstream_error"
    default_message = "外部のサービスに、接続できません"


def request_correlation_id(request: Request) -> str:
    """リクエストの相関 ID（ミドルウェアが付ける）。例外ハンドラは、外側で動くため、request から読む。"""
    return getattr(request.state, "correlation_id", None) or current_correlation_id()


def error_body(
    code: str, message: str, details: list[dict[str, str]] | None = None, correlation_id: str = "-"
) -> dict[str, Any]:
    error: dict[str, Any] = {
        "code": code,
        "message": message,
        "correlation_id": correlation_id,
    }
    if details:
        error["details"] = details
    return {"error": error}


def _response(
    request: Request, status: int, code: str, message: str, details=None, headers=None
) -> JSONResponse:
    cid = request_correlation_id(request)
    headers = {**(headers or {}), "X-Correlation-ID": cid}
    return JSONResponse(
        error_body(code, message, details, cid), status_code=status, headers=headers
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        headers = None
        if isinstance(exc, TooManyAttempts):
            headers = {"Retry-After": str(exc.retry_after)}
        # 上流の失敗は、WARN。想定内の拒否（401〜422）は、INFO にしない（アクセスログで、足りる）
        if isinstance(exc, UpstreamFailed):
            log_event(logging.WARNING, "error.upstream_failed", path=request.url.path)
        return _response(request, exc.status_code, exc.code, exc.message, exc.details, headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {
                "field": ".".join(str(p) for p in err["loc"] if p not in ("body", "query", "path")),
                "message": str(err["msg"]),
            }
            for err in exc.errors()
        ]
        return _response(request, 422, "validation_error", ValidationFailed.default_message, details)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 400:  # 本文を読めない（文字コード・形式）。利用者の誤り（決定 0031）
            return _response(request, 422, "validation_error", ValidationFailed.default_message)
        mapping = {401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "not_found"}
        code = mapping.get(exc.status_code, "internal_error")
        status = 404 if exc.status_code == 405 else exc.status_code
        message = str(exc.detail) if status < 500 else "処理に失敗しました"
        return _response(request, status, code, message)

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        # 内部の情報は、応答に出さない。ログに、種類と、スタックを残す（相関 ID で結ぶ）
        token = set_correlation_id(request_correlation_id(request))
        log_event(
            logging.ERROR,
            "error.unhandled",
            path=request.url.path,
            exception=type(exc).__name__,
            stack="".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-4000:],
        )
        reset_correlation_id(token)
        return _response(request, 500, "internal_error", AppError.default_message)
